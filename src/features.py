"""Extraction des caractéristiques d'un plan PostgreSQL (EXPLAIN ... FORMAT JSON).

T4 : 19 caractéristiques (11 est_*, 8 act_*) ; T6 : 25 (15 est_*, 10 act_*).

Ajustement de la liste en T6, décidé sur les 24 gabarits d'entraînement de D1 seulement (jamais sur
t05, t11, t14, t19, t21, t23) :
- retirée act_temp_written_blks (T4) : double act_sort_disk_kb (Spearman 0,999 ; aucun plan avec
  blocs temporaires sans tri sur disque) ;
- non retenue est_plan_width : constante à l'intérieur de chaque gabarit (16 valeurs pour
  24 gabarits), elle identifierait le gabarit sans rien dire de la cause ;
- gardée est_has_subplan bien que constante (0) dans D1 : les règles de T4 s'en servent pour les
  sous-requêtes corrélées des requêtes réelles (Q17, Q20).

Deux familles, séparées pour éviter toute fuite d'information (livrable 1, 1.8, point 3) :
- est_* : calculées uniquement à partir des champs du plan ESTIMÉ (EXPLAIN sans ANALYZE) ;
          disponibles pour une requête non exécutée (M1-est, M3).
- act_* : mesurées par EXPLAIN (ANALYZE, BUFFERS) ; absentes du résultat si le plan n'a pas été
          exécuté (M1 seul).

Règle commune : seuls les nœuds de l'arbre (clé "Plan") sont lus. Rien n'est lu au premier niveau
du document (Settings, JIT, Planning, Triggers) : ces champs dépendent des réglages de la session,
pas de la forme du plan. Le test anti-fuite le vérifie.

Seule exception : act_exec_time_ms lit "Execution Time" au premier niveau. C'est un champ produit
par ANALYZE (donc une act_*, jamais une est_*), celui que l'agent lira en production, et la même
mesure que exec_time_ms de D1 (cible de M3, qui n'utilise que les est_*).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

SCAN_INDEX = {"Index Scan", "Index Only Scan", "Bitmap Index Scan", "Bitmap Heap Scan"}
JOIN_TYPES = {"Nested Loop", "Hash Join", "Merge Join"}
SORT_TYPES = {"Sort", "Incremental Sort"}
# Fonction appliquée à une colonne dans un filtre : empêche l'usage d'un index B-tree classique.
FUNC_IN_FILTER = re.compile(
    r"\b(lower|upper|substr|substring|date_trunc|extract|coalesce|trim)\(", re.I
)

EST_FEATURES = [
    "est_total_cost",
    "est_plan_rows",
    "est_n_nodes",
    "est_n_seq_scan",
    "est_n_index_scan",
    "est_n_nested_loop",
    "est_n_join",
    "est_n_sort",
    "est_has_subplan",
    "est_max_seq_scan_cost_share",
    "est_func_in_filter",
    # Ajouts T6
    "est_n_hash_merge_join",
    "est_max_nl_outer_rows",
    "est_max_sort_bytes",
    "est_max_depth",
]
ACT_FEATURES = [
    "act_exec_time_ms",
    "act_max_seq_scan_rows_read",
    "act_top_seq_scan_removed_ratio",
    "act_sort_disk_kb",
    "act_shared_read_blks",
    "act_max_est_error",
    "act_max_inner_loops",
    # Ajouts T6
    "act_max_hash_batches",
    "act_root_est_error",
    "act_shared_hit_ratio",
]


def iter_nodes(node: dict, parent: dict | None = None) -> Iterator[tuple[dict, dict | None]]:
    """Parcourt l'arbre du plan : renvoie (nœud, parent)."""
    yield node, parent
    for child in node.get("Plans", []):
        yield from iter_nodes(child, node)


def _walk(node: dict, parent: dict | None = None, depth: int = 1):
    """Comme iter_nodes, avec la profondeur : (nœud, parent, profondeur)."""
    yield node, parent, depth
    for child in node.get("Plans", []):
        yield from _walk(child, node, depth + 1)


def root_of(plan: list | dict) -> tuple[dict, dict]:
    """Accepte la sortie brute de EXPLAIN (FORMAT JSON) : [{"Plan": {...}, ...}].

    Renvoie (document, racine). Utilisé par les générateurs D1 / D2, pas par les caractéristiques.
    """
    top = plan[0] if isinstance(plan, list) else plan
    return top, top["Plan"]


def plan_root(plan: list | dict) -> dict:
    """Racine de l'arbre seule : les caractéristiques ne lisent rien d'autre."""
    return root_of(plan)[1]


def is_analyzed(plan: list | dict) -> bool:
    """Plan exécuté ? Décidé sur la racine seule (la racine est toujours exécutée)."""
    return "Actual Loops" in plan_root(plan)


def _rows_read(node: dict) -> float:
    """Lignes lues par un balayage (sortie + lignes rejetées par le filtre), toutes boucles."""
    loops = node.get("Actual Loops", 1) or 1
    return float((node.get("Actual Rows", 0) + node.get("Rows Removed by Filter", 0)) * loops)


def _removed_ratio(node: dict) -> float:
    read = _rows_read(node)
    removed = node.get("Rows Removed by Filter", 0) * (node.get("Actual Loops", 1) or 1)
    return removed / read if read else 0.0


def _est_error(node: dict) -> float:
    """Écart (en facteur, ≥ 1) entre lignes estimées et lignes réelles, par boucle."""
    est, act = node["Plan Rows"], node["Actual Rows"]
    return (max(est, act) + 1) / (min(est, act) + 1)


def est_features(plan: list | dict) -> dict[str, float]:
    root = plan_root(plan)
    walked = list(_walk(root))
    nodes = [n for n, _, _ in walked]
    total_cost = float(root.get("Total Cost", 0.0)) or 1.0
    seq = [n for n in nodes if n["Node Type"] == "Seq Scan"]
    # Côté extérieur d'une boucle imbriquée : nombre de répétitions prévues du côté interne.
    nl_outer = [
        float(n.get("Plan Rows", 0))
        for n, parent, _ in walked
        if parent is not None
        and parent["Node Type"] == "Nested Loop"
        and n.get("Parent Relationship") == "Outer"
    ]
    return {
        "est_total_cost": float(root.get("Total Cost", 0.0)),
        "est_plan_rows": float(root.get("Plan Rows", 0)),
        "est_n_nodes": float(len(nodes)),
        "est_n_seq_scan": float(len(seq)),
        "est_n_index_scan": float(sum(n["Node Type"] in SCAN_INDEX for n in nodes)),
        "est_n_nested_loop": float(sum(n["Node Type"] == "Nested Loop" for n in nodes)),
        "est_n_join": float(sum(n["Node Type"] in JOIN_TYPES for n in nodes)),
        "est_n_sort": float(sum(n["Node Type"] in SORT_TYPES for n in nodes)),
        "est_has_subplan": float(any(n.get("Parent Relationship") == "SubPlan" for n in nodes)),
        "est_max_seq_scan_cost_share": max(
            (float(n.get("Total Cost", 0.0)) / total_cost for n in seq), default=0.0
        ),
        "est_func_in_filter": float(any(FUNC_IN_FILTER.search(n.get("Filter", "")) for n in seq)),
        "est_n_hash_merge_join": float(
            sum(n["Node Type"] in {"Hash Join", "Merge Join"} for n in nodes)
        ),
        "est_max_nl_outer_rows": max(nl_outer, default=0.0),
        # Volume à trier prévu (lignes × largeur en octets) : comparé à work_mem par l'optimiseur.
        "est_max_sort_bytes": max(
            (
                float(n.get("Plan Rows", 0)) * float(n.get("Plan Width", 0))
                for n in nodes
                if n["Node Type"] in SORT_TYPES
            ),
            default=0.0,
        ),
        "est_max_depth": float(max(d for _, _, d in walked)),
    }


def act_features(plan: list | dict) -> dict[str, float]:
    """Caractéristiques mesurées ; dictionnaire vide si le plan n'a pas été exécuté."""
    if not is_analyzed(plan):
        return {}

    top, root = root_of(plan)
    walked = list(_walk(root))
    nodes = [n for n, _, _ in walked]
    # Seuls les balayages de table comptent : un HAVING sur un agrégat a aussi
    # « Rows Removed by Filter », mais ne dit rien d'un index manquant.
    seq = [n for n in nodes if n["Node Type"] == "Seq Scan"]
    biggest = max(seq, key=_rows_read, default=None)
    est_errors = [
        _est_error(n)
        for n in nodes
        if "Plan Rows" in n
        and "Actual Rows" in n
        and n["Actual Rows"] * n.get("Actual Loops", 1) >= 1000
    ]
    inner_loops = [
        n.get("Actual Loops", 1)
        for n, parent, _ in walked
        if parent is not None
        and (parent["Node Type"] == "Nested Loop" or n.get("Parent Relationship") == "SubPlan")
    ]
    hit = float(root.get("Shared Hit Blocks", 0))
    read = float(root.get("Shared Read Blocks", 0))
    return {
        # Seule lecture hors de l'arbre (voir l'en-tête) : temps d'exécution mesuré par ANALYZE.
        "act_exec_time_ms": float(top.get("Execution Time", 0.0)),
        "act_max_seq_scan_rows_read": _rows_read(biggest) if biggest else 0.0,
        # Part des lignes rejetées par le filtre, pour CE balayage-là (le plus gros).
        "act_top_seq_scan_removed_ratio": _removed_ratio(biggest) if biggest else 0.0,
        "act_sort_disk_kb": float(
            sum(n.get("Sort Space Used", 0) for n in nodes if n.get("Sort Space Type") == "Disk")
        ),
        "act_shared_read_blks": read,
        "act_max_est_error": max(est_errors, default=1.0),
        "act_max_inner_loops": float(max(inner_loops, default=0)),
        # Table de hachage découpée en lots (> 1) : elle n'a pas tenu en mémoire.
        "act_max_hash_batches": float(max((n.get("Hash Batches", 0) for n in nodes), default=0)),
        "act_root_est_error": _est_error(root),
        "act_shared_hit_ratio": hit / (hit + read) if hit + read else 1.0,
    }


def extract_features(plan: list | dict) -> dict[str, float]:
    """Toutes les caractéristiques : est_* toujours, act_* seulement si le plan a été exécuté."""
    return est_features(plan) | act_features(plan)
