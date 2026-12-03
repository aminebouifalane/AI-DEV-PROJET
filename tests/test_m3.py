"""Tests de src/m3.py (estimation de M3 utilisée par /estimate) : est_* seules, aucune fuite des
valeurs mesurées par ANALYZE, fourchette cohérente."""

import copy
import json
from pathlib import Path

import joblib
import pandas as pd
import pytest

from scripts import train_m3 as t
from src.features import is_analyzed
from src.m3 import estimate, load_m3

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CSV = ROOT / "data" / "sample" / "training" / "plans_features_sample.csv"
PLANS = sorted((ROOT / "data" / "sample" / "plans").glob("*_explain.json"))
MODEL = ROOT / "models" / "m3.joblib"

# Champs produits uniquement par EXPLAIN ANALYZE / BUFFERS (nœuds) et en tête du document.
ANALYZE_PREFIXES = ("Actual", "Shared", "Local", "Temp", "I/O", "Rows Removed", "Sort Space",
                    "Sort Method", "Hash Batches", "Original Hash", "Peak Memory", "Heap Fetches",
                    "Exact Heap", "Lossy Heap", "Workers Launched")  # fmt: skip
ANALYZE_TOP = ("Execution Time", "Planning Time", "Triggers", "Planning", "JIT")


def _map_nodes(node: dict, fn) -> dict:
    out = fn(dict(node))
    if "Plans" in out:
        out["Plans"] = [_map_nodes(c, fn) for c in out["Plans"]]
    return out


def strip_analyze(plan: list) -> list:
    """Le même plan, tel que l'aurait rendu EXPLAIN seul."""
    top = {k: v for k, v in plan[0].items() if k not in ANALYZE_TOP}
    top["Plan"] = _map_nodes(
        top["Plan"], lambda n: {k: v for k, v in n.items() if not k.startswith(ANALYZE_PREFIXES)}
    )
    return [top]


def scramble_analyze(plan: list) -> list:
    """Le même plan avec des valeurs mesurées absurdes."""

    def fn(n):
        return {k: (v * 1000 + 7 if k.startswith(ANALYZE_PREFIXES) and isinstance(v, int | float)
                    else v) for k, v in n.items()}  # fmt: skip

    out = copy.deepcopy(plan)
    out[0]["Execution Time"] = 123456.0
    out[0]["Plan"] = _map_nodes(out[0]["Plan"], fn)
    return out


@pytest.fixture(scope="module")
def bundle(tmp_path_factory) -> dict:
    out = tmp_path_factory.mktemp("m3")
    t.run(pd.read_csv(SAMPLE_CSV), t.QUICK_GRID, n_splits=3, models_dir=out)
    return load_m3(out / "m3.joblib")


@pytest.mark.parametrize("path", PLANS, ids=lambda p: p.stem)
def test_same_estimate_with_or_without_analyze(bundle, path):
    plan = json.loads(path.read_text(encoding="utf-8"))
    assert is_analyzed(plan)
    stripped = strip_analyze(plan)
    assert not is_analyzed(stripped)
    ref = estimate(plan, bundle)
    assert estimate(stripped, bundle) == ref
    assert estimate(scramble_analyze(plan), bundle) == ref


@pytest.mark.parametrize("path", PLANS, ids=lambda p: p.stem)
def test_interval_is_ordered_and_positive(bundle, path):
    e = estimate(json.loads(path.read_text(encoding="utf-8")), bundle)
    assert 0 < e["bas_ms"] <= e["temps_ms"] <= e["haut_ms"]


def test_load_refuses_measured_variables(bundle, tmp_path):
    bad = {**bundle, "features": bundle["features"] + ["act_exec_time_ms"]}
    joblib.dump(bad, tmp_path / "bad.joblib")
    with pytest.raises(ValueError, match="est_"):
        load_m3(tmp_path / "bad.joblib")


def test_real_model_estimates_sample_plans():
    if not MODEL.exists():
        pytest.skip("models/m3.joblib absent : lancer scripts/train_m3.py")
    real = load_m3(MODEL)
    for path in PLANS:
        e = estimate(json.loads(path.read_text(encoding="utf-8")), real)
        assert 0 < e["bas_ms"] <= e["temps_ms"] <= e["haut_ms"]
