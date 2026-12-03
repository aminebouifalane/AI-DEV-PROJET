"""T6 : tests de src/features.py, de build_features.py et de leurs usages sans ANALYZE.

- valeurs des caractéristiques sur des plans écrits à la main (sans base) ;
- anti-fuite : les est_* ne lisent aucun champ propre à ANALYZE ni rien hors de l'arbre "Plan"
  (Settings, JIT, Planning…) ; seule act_exec_time_ms lit "Execution Time" au premier niveau ;
- plan EXPLAIN seul : seules les colonnes est_* sont produites, et règles (T4) et prototype
  fonctionnent quand même ;
- data/d1/plans_features.csv (si D1 est présent) et l'échantillon versionné de 120 lignes.
"""

import copy
import json
import math
import re
from pathlib import Path

import pandas as pd
import pytest

import prototype
from src.features import ACT_FEATURES, EST_FEATURES, act_features, est_features, extract_features
from src.rules import CLASSES, diagnose

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "data" / "sample" / "plans"
D1 = ROOT / "data" / "d1"
SAMPLE_CSV = ROOT / "data" / "sample" / "training" / "plans_features_sample.csv"
META_COLUMNS = ["plan_id", "template_id", "scale", "label", "exec_time_ms"]
TEST_TEMPLATES = {"t05", "t11", "t14", "t19", "t21", "t23"}

# Clés que seul EXPLAIN ANALYZE (ou BUFFERS) produit, dans les nœuds comme au premier niveau.
ANALYZE_ONLY = re.compile(
    r"^(Actual|Rows Removed|Shared|Local|Temp|I/O|Sort Space|Sort Method|Peak Memory|"
    r"Hash Batches|Hash Buckets|Original Hash|HashAgg Batches|Disk Usage|"
    r"Workers Launched|Workers$|Heap Fetches|Exact Heap|Lossy Heap|Cache (Hits|Misses|Evictions|"
    r"Overflows)|Execution Time|Planning|Triggers|JIT|WAL|Full-sort|Pre-sorted)"
)
# Faux champs de premier niveau : réglages de session et mesures hors de l'arbre.
FAKE_TOP = {
    "Settings": {"work_mem": "64kB", "enable_hashjoin": "off", "enable_mergejoin": "off"},
    "JIT": {"Functions": 99, "Timing": {"Total": 1234.5}},
    "Planning": {"Shared Hit Blocks": 999_999},
    "Planning Time": 999.0,
    "Execution Time": 123_456.0,
    "Triggers": [{"Trigger Name": "faux", "Time": 1.0}],
}


def _strip_analyze(obj):
    """Plan EXPLAIN ANALYZE → plan EXPLAIN simple (mêmes nœuds, sans aucune mesure)."""
    if isinstance(obj, dict):
        return {k: _strip_analyze(v) for k, v in obj.items() if not ANALYZE_ONLY.match(k)}
    if isinstance(obj, list):
        return [_strip_analyze(v) for v in obj]
    return obj


def _with_fake_top(plan: list) -> list:
    out = copy.deepcopy(plan)
    out[0] = {**out[0], **FAKE_TOP}
    return out


def _load(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf-8"))


SAMPLE_PLANS = sorted(PLANS.glob("*_explain.json"))


def _d1_plans(n_per_label: int = 3) -> list[Path]:
    """Quelques plans mesurés de D1 par classe (gabarits d'entraînement), si D1 est présent."""
    meta = D1 / "plans_meta.csv"
    if not meta.exists():
        return []
    df = pd.read_csv(meta)
    df = df[~df.template_id.isin(TEST_TEMPLATES)]
    picked = df.groupby("label").head(n_per_label)
    return [D1 / "plans" / f"{pid}.json" for pid in picked.plan_id]


REAL_PLANS = SAMPLE_PLANS + _d1_plans()


# --- Listes de caractéristiques -------------------------------------------------------------


def test_listes_de_caracteristiques():
    assert len(EST_FEATURES) == 15 and len(ACT_FEATURES) == 10
    assert len(set(EST_FEATURES + ACT_FEATURES)) == 25
    assert all(c.startswith("est_") for c in EST_FEATURES)
    assert all(c.startswith("act_") for c in ACT_FEATURES)


# --- Plans réels : ANALYZE / EXPLAIN seul -----------------------------------------------------


@pytest.mark.parametrize("path", REAL_PLANS, ids=lambda p: p.stem)
def test_plan_analyse_toutes_colonnes(path):
    f = extract_features(_load(path))
    assert list(f) == EST_FEATURES + ACT_FEATURES
    assert all(isinstance(v, float) and math.isfinite(v) for v in f.values())
    assert f["est_total_cost"] > 0 and f["act_exec_time_ms"] > 0
    assert 0.0 <= f["act_top_seq_scan_removed_ratio"] <= 1.0
    assert 0.0 <= f["act_shared_hit_ratio"] <= 1.0
    assert f["act_root_est_error"] >= 1.0 and f["act_max_est_error"] >= 1.0


@pytest.mark.parametrize("path", REAL_PLANS, ids=lambda p: p.stem)
def test_plan_explain_seul_que_des_est(path):
    f = extract_features(_strip_analyze(_load(path)))
    assert list(f) == EST_FEATURES
    assert act_features(_strip_analyze(_load(path))) == {}


# --- Anti-fuite ------------------------------------------------------------------------------


@pytest.mark.parametrize("path", REAL_PLANS, ids=lambda p: p.stem)
def test_est_ne_lisent_aucun_champ_analyze(path):
    plan = _load(path)
    assert est_features(_strip_analyze(plan)) == est_features(plan)


@pytest.mark.parametrize("path", REAL_PLANS, ids=lambda p: p.stem)
def test_seul_execution_time_est_lu_hors_de_l_arbre(path):
    """Faux Settings, JIT, Planning, Triggers et Execution Time au premier niveau :
    les est_* ne bougent pas ; parmi les act_*, seule act_exec_time_ms suit Execution Time."""
    plan = _load(path)
    before, after = extract_features(plan), extract_features(_with_fake_top(plan))
    assert after["act_exec_time_ms"] == FAKE_TOP["Execution Time"]
    assert before["act_exec_time_ms"] == plan[0]["Execution Time"]
    assert {k: v for k, v in after.items() if k != "act_exec_time_ms"} == {
        k: v for k, v in before.items() if k != "act_exec_time_ms"
    }
    # Plan estimé (EXPLAIN seul) : un faux premier niveau ne fait apparaître aucune act_*.
    estimated = _strip_analyze(plan)
    assert extract_features(_with_fake_top(estimated)) == extract_features(estimated)
    # Premier niveau entièrement retiré : est_* identiques.
    bare = [{"Plan": plan[0]["Plan"]}]
    assert est_features(bare) == est_features(plan)


def test_plans_d1_sans_settings():
    """Constat sur D1 : les générateurs n'utilisent pas l'option SETTINGS d'EXPLAIN."""
    paths = _d1_plans(n_per_label=1000)
    if not paths:
        pytest.skip("D1 absent (data/d1/ n'est pas versionné)")
    for p in paths:
        assert '"Settings"' not in p.read_text(encoding="utf-8"), p.name


# --- Valeurs sur des plans écrits à la main ----------------------------------------------------


def _node(node_type: str, **kw) -> dict:
    return {"Node Type": node_type, "Total Cost": 10.0, "Plan Rows": 10, "Plan Width": 8} | kw


def test_nouvelles_est():
    plan = [
        {
            "Plan": _node(
                "Sort",
                **{"Total Cost": 1000.0, "Plan Rows": 5000, "Plan Width": 40},
                Plans=[
                    _node(
                        "Nested Loop",
                        Plans=[
                            _node("Seq Scan", **{"Parent Relationship": "Outer", "Plan Rows": 7}),
                            _node("Index Scan", **{"Parent Relationship": "Inner"}),
                        ],
                    ),
                ],
            )
        }
    ]
    f = extract_features(plan)
    assert list(f) == EST_FEATURES
    assert f["est_max_nl_outer_rows"] == 7.0
    assert f["est_max_sort_bytes"] == 5000 * 40
    assert f["est_max_depth"] == 3.0
    assert f["est_n_hash_merge_join"] == 0.0


def test_nouvelles_act():
    hash_node = _node("Hash", **{"Hash Batches": 16, "Actual Rows": 5, "Actual Loops": 1})
    plan = [
        {
            "Execution Time": 42.5,
            "Plan": _node(
                "Hash Join",
                **{
                    "Plan Rows": 9,
                    "Actual Rows": 999,
                    "Actual Loops": 1,
                    "Actual Total Time": 42.5,
                    "Shared Hit Blocks": 30,
                    "Shared Read Blocks": 10,
                },
                Plans=[_node("Seq Scan", **{"Actual Rows": 5, "Actual Loops": 1}), hash_node],
            ),
        }
    ]
    f = extract_features(plan)
    assert f["est_n_hash_merge_join"] == 1.0
    assert f["act_max_hash_batches"] == 16.0
    assert f["act_root_est_error"] == pytest.approx(1000 / 10)
    assert f["act_shared_hit_ratio"] == pytest.approx(0.75)
    assert f["act_exec_time_ms"] == 42.5


# --- Règles (T4) et prototype sur un plan EXPLAIN seul -------------------------------------------


@pytest.mark.parametrize("path", SAMPLE_PLANS, ids=lambda p: p.stem)
def test_regles_sans_act(path):
    label, reason = diagnose(extract_features(_strip_analyze(_load(path))))
    assert label in CLASSES and reason


def test_regle_plan_non_execute_sans_cle_act():
    f = extract_features(
        [{"Plan": _node("Seq Scan", **{"Total Cost": 100.0, "Filter": "(x = 1)"})}]
    )
    assert not any(k.startswith("act_") for k in f)
    label, reason = diagnose(f)
    assert label == "index_manquant" and "non exécuté" in reason


def test_prototype_sans_analyze(monkeypatch, capsys):
    """Chemin GENERIC_PLAN de prototype.py (pas d'exemplaire) : aucune clé act_* attendue."""
    estimated = _strip_analyze(_load(SAMPLE_PLANS[0]))

    def fake_get_plan(conn, sql, analyze):
        assert analyze is False
        return estimated

    monkeypatch.setattr(prototype, "get_plan", fake_get_plan)
    q = {"queryid": 1, "query": "select 1", "calls": 1, "mean_ms": 1.0, "share_pct": 1.0}
    result = prototype.analyse(None, q, examples={})
    assert set(result["features"]) == set(EST_FEATURES)
    assert result["cause"] in CLASSES
    prototype.print_report([q], [result], "tpch")
    out = capsys.readouterr().out
    assert "est_total_cost" in out and "act_" not in out


# --- Fichiers produits par scripts/build_features.py -------------------------------------------


def _check_features_csv(df: pd.DataFrame) -> None:
    assert list(df.columns) == META_COLUMNS + EST_FEATURES + ACT_FEATURES
    assert int(df.isna().sum().sum()) == 0
    assert df.plan_id.is_unique
    assert set(df.label) == set(CLASSES)


def test_plans_features_d1():
    path = D1 / "plans_features.csv"
    if not path.exists():
        pytest.skip("data/d1/plans_features.csv absent : lancer scripts/build_features.py")
    df = pd.read_csv(path)
    meta = pd.read_csv(D1 / "plans_meta.csv")
    _check_features_csv(df)
    assert len(df) == len(meta) and set(df.plan_id) == set(meta.plan_id)


def test_echantillon_versionne():
    df = pd.read_csv(SAMPLE_CSV)
    _check_features_csv(df)
    assert len(df) == 120
    assert df.label.value_counts().eq(20).all()
