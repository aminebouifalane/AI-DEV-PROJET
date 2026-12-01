"""Tests de T4 sans base de données : caractéristiques et règles.

- caractéristiques extraites des 3 plans réels de data/sample/plans/ ;
- anti-fuite : les est_* ne dépendent que du plan estimé, les act_* valent None sans ANALYZE ;
- chaque règle se déclenche sur le cas qu'elle vise, dans l'ordre prévu.
"""

import copy
import json
import re
from pathlib import Path

import pytest

from src.features import extract_features
from src.rules import CLASSES, diagnose

PLANS = Path(__file__).resolve().parents[1] / "data" / "sample" / "plans"

EST_KEYS = {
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
}
ACT_KEYS = {
    "act_exec_time_ms",
    "act_max_seq_scan_rows_read",
    "act_top_seq_scan_removed_ratio",
    "act_sort_disk_kb",
    "act_temp_written_blks",
    "act_shared_read_blks",
    "act_max_est_error",
    "act_max_inner_loops",
}

# Clés que seul EXPLAIN ANALYZE (ou BUFFERS) produit.
ANALYZE_ONLY = re.compile(
    r"^(Actual|Rows Removed|Shared|Local|Temp|I/O|Sort Space|Sort Method|Peak Memory|"
    r"Hash Batches|Hash Buckets|Original Hash|Workers Launched|Heap Fetches|Exact Heap|"
    r"Lossy Heap|Execution Time|Planning|Triggers|WAL|Full-sort|Pre-sorted)"
)


def _strip_analyze(obj):
    """Transforme un plan EXPLAIN ANALYZE en plan EXPLAIN simple (mêmes nœuds, sans mesures)."""
    if isinstance(obj, dict):
        return {k: _strip_analyze(v) for k, v in obj.items() if not ANALYZE_ONLY.match(k)}
    if isinstance(obj, list):
        return [_strip_analyze(v) for v in obj]
    return obj


def _load(name: str) -> list:
    return json.loads((PLANS / f"{name}_explain.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["q03", "q09", "q18"])
def test_caracteristiques_plans_reels(name):
    f = extract_features(_load(name))
    assert set(f) == EST_KEYS | ACT_KEYS
    assert f["est_total_cost"] > 0 and f["est_n_nodes"] >= 1
    assert all(f[k] is not None for k in ACT_KEYS)
    assert f["act_exec_time_ms"] > 0
    assert 0.0 <= f["act_top_seq_scan_removed_ratio"] <= 1.0


@pytest.mark.parametrize("name", ["q03", "q09", "q18"])
def test_pas_de_fuite_entre_est_et_act(name):
    plan = _load(name)
    with_analyze = extract_features(plan)
    without = extract_features(_strip_analyze(copy.deepcopy(plan)))
    assert {k: without[k] for k in EST_KEYS} == {k: with_analyze[k] for k in EST_KEYS}
    assert all(without[k] is None for k in ACT_KEYS)


@pytest.mark.parametrize("name", ["q03", "q09", "q18"])
def test_diagnostic_plans_reels(name):
    label, reason = diagnose(extract_features(_load(name)))
    assert label in CLASSES
    assert reason


BASE = dict.fromkeys(EST_KEYS, 0.0) | dict.fromkeys(ACT_KEYS, 0.0) | {"act_max_est_error": 1.0}


@pytest.mark.parametrize(
    ("changes", "attendu"),
    [
        ({"act_sort_disk_kb": 51_200.0}, "tri_disque"),
        ({"est_func_in_filter": 1.0, "est_n_seq_scan": 1.0}, "fonction_colonne"),
        ({"est_n_nested_loop": 1.0, "act_max_inner_loops": 150_000.0}, "jointure_inadaptee"),
        (
            {"act_max_seq_scan_rows_read": 6_001_215.0, "act_top_seq_scan_removed_ratio": 0.98},
            "index_manquant",
        ),
        ({"est_has_subplan": 1.0, "act_max_inner_loops": 2_000.0}, "index_manquant"),
        ({"act_max_est_error": 450.0}, "mauvaise_estimation"),
        ({}, "saine"),
    ],
)
def test_chaque_regle(changes, attendu):
    label, reason = diagnose(BASE | changes)
    assert label == attendu
    assert reason


def test_ordre_des_regles():
    """Tri sur disque prioritaire sur l'index manquant quand les deux signaux sont présents."""
    f = BASE | {
        "act_sort_disk_kb": 10_000.0,
        "act_max_seq_scan_rows_read": 6_000_000.0,
        "act_top_seq_scan_removed_ratio": 0.99,
    }
    assert diagnose(f)[0] == "tri_disque"


def test_plan_non_execute_utilise_le_cout_estime():
    f = (
        dict.fromkeys(EST_KEYS, 0.0)
        | dict.fromkeys(ACT_KEYS)
        | {
            "est_n_seq_scan": 1.0,
            "est_max_seq_scan_cost_share": 0.8,
        }
    )
    assert diagnose(f)[0] == "index_manquant"


def test_having_ne_compte_pas_comme_filtre_de_balayage():
    """Régression (Q18) : un HAVING rejette des groupes, pas des lignes lues dans une table."""
    plan = [
        {
            "Execution Time": 1000.0,
            "Plan": {
                "Node Type": "Aggregate",
                "Total Cost": 100.0,
                "Plan Rows": 10,
                "Actual Rows": 57,
                "Actual Loops": 1,
                "Rows Removed by Filter": 1_499_943,
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "orders",
                        "Total Cost": 90.0,
                        "Plan Rows": 1_500_000,
                        "Actual Rows": 1_500_000,
                        "Actual Loops": 1,
                    }
                ],
            },
        }
    ]
    f = extract_features(plan)
    assert f["act_max_seq_scan_rows_read"] == 1_500_000
    assert f["act_top_seq_scan_removed_ratio"] == 0.0
    assert diagnose(f)[0] != "index_manquant"
