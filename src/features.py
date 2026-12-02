"""Extraction des caractéristiques d'un plan PostgreSQL (EXPLAIN ... FORMAT JSON).

Première version (T4) : une quinzaine de caractéristiques, complétée à environ 25 en T6.

Deux familles, séparées pour éviter toute fuite d'information (décision 4) :
- est_* : calculées uniquement à partir du plan ESTIMÉ (EXPLAIN sans ANALYZE) ;
          disponibles pour une requête non exécutée (M1-est, M3).
- act_* : mesurées par EXPLAIN ANALYZE ; valent None si le plan n'a pas été exécuté (M1 seul).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

SCAN_INDEX = {"Index Scan", "Index Only Scan", "Bitmap Index Scan", "Bitmap Heap Scan"}
JOIN_TYPES = {"Nested Loop", "Hash Join", "Merge Join"}
# Fonction appliquée à une colonne dans un filtre : empêche l'usage d'un index B-tree classique.
FUNC_IN_FILTER = re.compile(
    r"\b(lower|upper|substr|substring|date_trunc|extract|coalesce|trim)\(", re.I
)


def iter_nodes(node: dict, parent: dict | None = None) -> Iterator[tuple[dict, dict | None]]:
    """Parcourt l'arbre du plan : renvoie (nœud, parent)."""
    yield node, parent
    for child in node.get("Plans", []):
        yield from iter_nodes(child, node)


def root_of(plan: list | dict) -> tuple[dict, dict]:
    """Accepte la sortie brute de EXPLAIN (FORMAT JSON) : [{"Plan": {...}, ...}]."""
    top = plan[0] if isinstance(plan, list) else plan
    return top, top["Plan"]


def is_analyzed(plan: list | dict) -> bool:
    top, root = root_of(plan)
    return "Execution Time" in top or "Actual Rows" in root


def _rows_read(node: dict) -> float:
    """Lignes lues par un balayage (sortie + lignes rejetées par le filtre), toutes boucles."""
    loops = node.get("Actual Loops", 1) or 1
    return (node.get("Actual Rows", 0) + node.get("Rows Removed by Filter", 0)) * loops


def _removed_ratio(node: dict) -> float:
    read = _rows_read(node)
    removed = node.get("Rows Removed by Filter", 0) * (node.get("Actual Loops", 1) or 1)
    return removed / read if read else 0.0


def est_features(plan: list | dict) -> dict[str, float]:
    _, root = root_of(plan)
    nodes = [n for n, _ in iter_nodes(root)]
    total_cost = float(root.get("Total Cost", 0.0)) or 1.0
    seq = [n for n in nodes if n["Node Type"] == "Seq Scan"]
    return {
        "est_total_cost": float(root.get("Total Cost", 0.0)),
        "est_plan_rows": float(root.get("Plan Rows", 0)),
        "est_n_nodes": float(len(nodes)),
        "est_n_seq_scan": float(len(seq)),
        "est_n_index_scan": float(sum(n["Node Type"] in SCAN_INDEX for n in nodes)),
        "est_n_nested_loop": float(sum(n["Node Type"] == "Nested Loop" for n in nodes)),
        "est_n_join": float(sum(n["Node Type"] in JOIN_TYPES for n in nodes)),
        "est_n_sort": float(sum(n["Node Type"] in {"Sort", "Incremental Sort"} for n in nodes)),
        "est_has_subplan": float(any(n.get("Parent Relationship") == "SubPlan" for n in nodes)),
        "est_max_seq_scan_cost_share": max(
            (float(n.get("Total Cost", 0.0)) / total_cost for n in seq), default=0.0
        ),
        "est_func_in_filter": float(any(FUNC_IN_FILTER.search(n.get("Filter", "")) for n in seq)),
    }


def act_features(plan: list | dict) -> dict[str, float | None]:
    keys = [
        "act_exec_time_ms",
        "act_max_seq_scan_rows_read",
        "act_top_seq_scan_removed_ratio",
        "act_sort_disk_kb",
        "act_temp_written_blks",
        "act_shared_read_blks",
        "act_max_est_error",
        "act_max_inner_loops",
    ]
    if not is_analyzed(plan):
        return dict.fromkeys(keys)

    top, root = root_of(plan)
    pairs = list(iter_nodes(root))
    nodes = [n for n, _ in pairs]
    # Seuls les balayages de table comptent : un HAVING sur un agrégat a aussi
    # « Rows Removed by Filter », mais ne dit rien d'un index manquant.
    seq = [n for n in nodes if n["Node Type"] == "Seq Scan"]
    biggest = max(seq, key=_rows_read, default=None)
    # Erreur d'estimation : écart (en facteur) entre lignes estimées et réelles, par boucle.
    est_errors = [
        (max(n["Plan Rows"], n["Actual Rows"]) + 1) / (min(n["Plan Rows"], n["Actual Rows"]) + 1)
        for n in nodes
        if "Plan Rows" in n
        and "Actual Rows" in n
        and n["Actual Rows"] * n.get("Actual Loops", 1) >= 1000
    ]
    inner_loops = [
        n.get("Actual Loops", 1)
        for n, parent in pairs
        if parent is not None
        and (parent["Node Type"] == "Nested Loop" or n.get("Parent Relationship") == "SubPlan")
    ]
    return {
        "act_exec_time_ms": float(top.get("Execution Time", 0.0)),
        "act_max_seq_scan_rows_read": _rows_read(biggest) if biggest else 0.0,
        # Part des lignes rejetées par le filtre, pour CE balayage-là (le plus gros).
        "act_top_seq_scan_removed_ratio": _removed_ratio(biggest) if biggest else 0.0,
        "act_sort_disk_kb": float(
            sum(n.get("Sort Space Used", 0) for n in nodes if n.get("Sort Space Type") == "Disk")
        ),
        "act_temp_written_blks": float(root.get("Temp Written Blocks", 0)),
        "act_shared_read_blks": float(root.get("Shared Read Blocks", 0)),
        "act_max_est_error": max(est_errors, default=1.0),
        "act_max_inner_loops": float(max(inner_loops, default=0)),
    }


def extract_features(plan: list | dict) -> dict[str, float | None]:
    """Toutes les caractéristiques : est_* toujours, act_* si le plan a été exécuté."""
    return est_features(plan) | act_features(plan)
