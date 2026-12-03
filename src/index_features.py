"""T9 : variables d'un index candidat pour M2, connues AVANT tout test HypoPG.

Utilisé par scripts/build_d2_features.py (construction de D2) et par l'agent (T10). Entrées :
- le plan ESTIMÉ de la requête sans index (EXPLAIN sans ANALYZE, sans index hypothétique) ;
- le texte SQL (clauses où apparaissent les colonnes, via src/candidates.py) ;
- la table et les colonnes du candidat ;
- les statistiques de la base (pg_class.reltuples, pg_stats), lues par un objet `stats` qui
  expose table_rows(table) et column(table, col) -> (n_distinct, null_frac).

Aucune fonction de ce module ne reçoit le plan avec l'index hypothétique, son coût ou le gain :
rien de ce que HypoPG mesure n'entre dans M2 (test : tests/test_index_features.py).
"""

from __future__ import annotations

import math
import re

from src.candidates import CLAUSES, extract_columns
from src.features import EST_FEATURES, est_features, iter_nodes, plan_root

CAND_FEATURES = [
    "cand_n_columns",
    "cand_log_table_rows",
    "cand_col1_log_n_distinct",
    "cand_col1_distinct_ratio",
    "cand_col1_null_frac",
    "cand_col1_in_where",
    "cand_col1_in_join",
    "cand_col1_in_order_by",
    "cand_col2_log_n_distinct",
    "cand_col2_distinct_ratio",
    "cand_col2_in_where",
    "cand_col2_in_join",
    "cand_col2_in_order_by",
    "cand_node_cost_share",
    "cand_scan_is_seq",
    "cand_scan_selectivity",
    "cand_scan_cost_share",
    "cand_col1_in_scan_filter",
    "cand_col2_in_scan_filter",
]
M2_FEATURES = EST_FEATURES + CAND_FEATURES

# Colonnes de D2 qui ne doivent jamais entrer dans les variables : résultat de HypoPG,
# identifiants, étiquette de génération, facteur d'échelle, noms propres au schéma TPC-H.
FORBIDDEN = (
    "cost_after",
    "gain_pct",
    "hypo_used",
    "pair_id",
    "plan_id",
    "query_id",
    "template_id",
    "scale",
    "label",
    "table",
    "columns",
)
FORBIDDEN_FRAGMENTS = ("after", "gain", "hypo")


def _scans(root: dict, table: str) -> list[dict]:
    """Nœuds qui lisent `table` (même définition que node_cost_share de T8)."""
    return [n for n, _ in iter_nodes(root) if n.get("Relation Name") == table]


def _in_filter(node: dict, col: str) -> bool:
    text = " ".join(str(node.get(k, "")) for k in ("Filter", "Index Cond", "Recheck Cond"))
    return re.search(rf"\b{re.escape(col)}\b", text) is not None


def _col_stats(stats, table: str, col: str, rows: float) -> tuple[float, float, float]:
    nd, nf = stats.column(table, col)
    nd = float(nd) if nd is not None else 0.0
    nf = float(nf) if nf is not None else 0.0
    return math.log1p(nd), (nd / rows if rows > 0 else 0.0), nf


def candidate_features(plan, sql: str, table: str, columns: tuple[str, ...], stats) -> dict:
    """Variables du candidat (table, colonnes) pour la requête `sql` de plan estimé `plan`."""
    root = plan_root(plan)
    total = float(root.get("Total Cost", 0.0)) or 1.0
    rows = float(stats.table_rows(table))
    clauses = extract_columns(sql)
    scans = _scans(root, table)
    scan_cost = sum(float(n.get("Total Cost", 0.0)) for n in scans)
    biggest = max(scans, key=lambda n: float(n.get("Total Cost", 0.0)), default=None)

    out: dict[str, float] = {
        "cand_n_columns": float(len(columns)),
        "cand_log_table_rows": math.log1p(rows),
        "cand_node_cost_share": min(scan_cost / total, 1.0),
        "cand_scan_is_seq": float(any(n["Node Type"] == "Seq Scan" for n in scans)),
        # Sélectivité estimée : lignes prévues en sortie du plus gros parcours / lignes de la table.
        "cand_scan_selectivity": (
            min(float(biggest.get("Plan Rows", 0)) / rows, 1.0) if biggest and rows > 0 else 1.0
        ),
        "cand_scan_cost_share": (
            min(float(biggest.get("Total Cost", 0.0)) / total, 1.0) if biggest else 0.0
        ),
    }
    for i, key in enumerate(("col1", "col2")):
        col = columns[i] if i < len(columns) else None
        if col is None:
            log_nd, ratio, nf = 0.0, 0.0, 0.0
            found = set()
            in_filter = 0.0
        else:
            log_nd, ratio, nf = _col_stats(stats, table, col, rows)
            found = clauses.get((table, col), set())
            in_filter = float(any(_in_filter(n, col) for n in scans))
        out[f"cand_{key}_log_n_distinct"] = log_nd
        out[f"cand_{key}_distinct_ratio"] = ratio
        if key == "col1":
            out["cand_col1_null_frac"] = nf
        for clause in CLAUSES:
            out[f"cand_{key}_in_{clause}"] = float(clause in found)
        out[f"cand_{key}_in_scan_filter"] = in_filter
    return {k: out[k] for k in CAND_FEATURES}


def pair_features(plan, sql: str, table: str, columns: tuple[str, ...], stats) -> dict:
    """Toutes les variables de M2 : est_* du plan sans index + variables du candidat."""
    return est_features(plan) | candidate_features(plan, sql, table, columns, stats)


def check_m2_features(features: list[str]) -> None:
    """Refuse toute variable interdite (résultat HypoPG, identifiant, étiquette)."""
    bad = [f for f in features if f in FORBIDDEN or any(s in f for s in FORBIDDEN_FRAGMENTS)]
    if bad:
        raise ValueError(f"variables interdites pour M2 : {bad}")
    if any(f.startswith("act_") for f in features):
        raise ValueError("M2 n'utilise que des est_* (plan non exécuté)")
