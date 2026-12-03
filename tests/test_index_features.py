"""Tests de T9 (src/index_features.py, scripts/build_d2_features.py) : variables de M2 connues
avant HypoPG, absence de fuite, contrôle des plans rejoués."""

import inspect
import json
import random
from pathlib import Path

import pandas as pd
import pytest

from scripts import build_d2_features as b
from src import index_features as f
from src.candidates import candidates
from src.features import EST_FEATURES

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "data" / "sample" / "plans" / "q18_explain.json"
SQL = ROOT / "data" / "sample" / "queries" / "q18.sql"
SAMPLE = ROOT / "data" / "sample" / "training" / "pairs_features_sample.csv"
CHECK = ROOT / "results" / "d2_features_check.json"


class FakeStats:
    def table_rows(self, table):
        return {"lineitem": 6_001_215, "orders": 1_500_000, "customer": 150_000}.get(table, 1000)

    def column(self, table, col):
        return (1000.0 + len(col), 0.0)


@pytest.fixture(scope="module")
def q18():
    return json.loads(PLAN.read_text(encoding="utf-8")), SQL.read_text(encoding="utf-8")


def _pairs(sql, seed):
    rng = random.Random(seed)
    out = []
    for c in candidates(sql):
        before = 1000.0
        after = rng.uniform(0, 2000)
        out.append({
            "pair_id": f"p__{c.table}__{'_'.join(c.columns)}", "plan_id": "p", "query_id": "1",
            "template_id": "t99", "table": c.table, "columns": ",".join(c.columns),
            "n_distinct": 10, "null_frac": 0.0, "table_rows": 100,
            "node_cost_share": 0.5, "column_position": c.position, "cost_before": before,
            "cost_after": after, "gain_pct": (before - after) / before * 100,
            "hypo_used": rng.random() < 0.5,
        })  # fmt: skip
    return out


def test_feature_list():
    assert f.M2_FEATURES == EST_FEATURES + f.CAND_FEATURES
    assert len(set(f.M2_FEATURES)) == len(f.M2_FEATURES)
    assert not any(c.startswith("act_") for c in f.M2_FEATURES)
    f.check_m2_features(f.M2_FEATURES)


@pytest.mark.parametrize(
    "bad", list(f.FORBIDDEN) + ["cost_after_log", "est_gain", "cand_hypo_used", "act_exec_time_ms"]
)
def test_forbidden_features_refused(bad):
    with pytest.raises(ValueError):
        f.check_m2_features(f.M2_FEATURES + [bad])


def test_features_invariant_to_hypopg_results(q18):
    """Changer cost_after, gain_pct et hypo_used ne change aucune variable de M2."""
    plan, sql = q18
    meta = {"scale": 1.0, "label": "index_manquant"}
    a = pd.DataFrame(b.build_pair_rows(_pairs(sql, 1), plan, sql, FakeStats(), meta))
    c = pd.DataFrame(b.build_pair_rows(_pairs(sql, 2), plan, sql, FakeStats(), meta))
    assert len(a) >= 2
    pd.testing.assert_frame_equal(a[f.M2_FEATURES], c[f.M2_FEATURES])
    assert not a[b.TARGET].equals(c[b.TARGET])  # la cible, elle, a bien changé


def test_signatures_have_no_post_index_input():
    for fn in (f.candidate_features, f.pair_features):
        params = list(inspect.signature(fn).parameters)
        assert params == ["plan", "sql", "table", "columns", "stats"]
    assert b.INPUT_KEYS == ("table", "columns")


def test_no_hypopg_call_in_feature_code():
    for path in (ROOT / "src" / "index_features.py", ROOT / "scripts" / "build_d2_features.py"):
        text = path.read_text(encoding="utf-8").lower()
        assert "hypopg_" not in text and '["cost_after"]' not in text and 'hypo_used"]' not in text


def test_output_has_no_hypopg_result():
    assert "cost_after" not in b.OUTPUT_COLUMNS and "hypo_used" not in b.OUTPUT_COLUMNS
    assert b.OUTPUT_COLUMNS.count(b.TARGET) == 1


def test_candidate_features_values(q18):
    plan, sql = q18
    one = f.candidate_features(plan, sql, "lineitem", ("l_quantity",), FakeStats())
    two = f.candidate_features(plan, sql, "lineitem", ("l_quantity", "l_orderkey"), FakeStats())
    assert set(one) == set(f.CAND_FEATURES)
    assert one["cand_n_columns"] == 1 and two["cand_n_columns"] == 2
    assert one["cand_col2_log_n_distinct"] == 0 and two["cand_col2_log_n_distinct"] > 0
    assert 0 < one["cand_node_cost_share"] <= 1
    assert one["cand_scan_is_seq"] == 0.0  # Q18 lit lineitem par sa clé primaire (Index Scan)
    orders = f.candidate_features(plan, sql, "orders", ("o_orderdate",), FakeStats())
    assert orders["cand_scan_is_seq"] == 1.0
    assert 0 <= one["cand_scan_selectivity"] <= 1
    assert two["cand_col2_in_join"] == 1.0  # l_orderkey : jointure avec orders dans Q18


def test_sample_file():
    if not SAMPLE.exists():
        pytest.skip("échantillon absent : lancer scripts/build_d2_features.py")
    df = pd.read_csv(SAMPLE)
    assert list(df.columns) == b.OUTPUT_COLUMNS
    assert df.groupby("plan_id")["template_id"].nunique().max() == 1
    assert df["template_id"].nunique() == 30


def test_real_check_passed():
    if not CHECK.exists():
        pytest.skip("results/d2_features_check.json absent")
    c = json.loads(CHECK.read_text(encoding="utf-8"))
    assert c["ecarts"] == 0 and c["base_inchangee"]
    assert c["tolerance_relative_pct"] == 0.5
    assert c["requetes_verifiees"] == 2808
    assert max(c["ecart_relatif_max_pct_par_echelle"].values()) <= 0.5
