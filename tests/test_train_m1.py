"""Tests de T7 (scripts/train_m1.py) : mise de côté, variables, format des modèles, graine fixe.

Sur l'échantillon versionné (120 lignes) avec une grille réduite ; contrôles sur les résultats
réels (results/m1_metrics.json, models/*.joblib) quand ils sont présents.
"""

import json
from pathlib import Path

import joblib
import pandas as pd
import pytest

from scripts import train_m1 as t
from src.features import ACT_FEATURES, EST_FEATURES, est_features
from src.rules import CLASSES

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CSV = ROOT / "data" / "sample" / "training" / "plans_features_sample.csv"
D1_CSV = ROOT / "data" / "d1" / "plans_features.csv"
METRICS = ROOT / "results" / "m1_metrics.json"
MODELS = ROOT / "models"
PLAN = ROOT / "data" / "sample" / "plans"


@pytest.fixture(scope="module")
def sample() -> pd.DataFrame:
    return pd.read_csv(SAMPLE_CSV)


@pytest.fixture(scope="module")
def quick_run(sample, tmp_path_factory):
    out = tmp_path_factory.mktemp("models")
    metrics, grid, _ = t.run(sample, t.QUICK_GRIDS, n_splits=3, models_dir=out)
    return metrics, grid, out


def test_holdout_constant():
    assert t.HOLDOUT == ("t05", "t11", "t14", "t19", "t21", "t23")


def test_holdout_covers_six_classes_in_d1():
    if not D1_CSV.exists():
        pytest.skip("data/d1/plans_features.csv absent (D1 non versionné)")
    df = pd.read_csv(D1_CSV)
    train, holdout = t.split_holdout(df)
    assert set(holdout["label"]) == set(CLASSES)
    assert set(holdout["template_id"]) == set(t.HOLDOUT)
    assert not set(train["template_id"]) & set(t.HOLDOUT)
    assert train["template_id"].nunique() == 24


def test_split_holdout(sample):
    train, holdout = t.split_holdout(sample)
    assert len(train) + len(holdout) == len(sample)
    assert set(holdout["template_id"]) <= set(t.HOLDOUT)
    assert not train["template_id"].isin(t.HOLDOUT).any()


def test_cv_refuses_holdout_templates(sample):
    with pytest.raises(ValueError, match="mis de côté"):
        t.oof_predict(sample, EST_FEATURES, "random_forest", {"n_estimators": 5}, 3)


def test_search_never_sees_holdout(sample, monkeypatch):
    seen = set()
    original = t.oof_predict

    def spy(train, *args, **kwargs):
        seen.update(train["template_id"])
        return original(train, *args, **kwargs)

    monkeypatch.setattr(t, "oof_predict", spy)
    t.run(sample, t.QUICK_GRIDS, n_splits=3, models_dir=None)
    assert seen and not seen & set(t.HOLDOUT)


def test_feature_sets():
    assert t.FEATURE_SETS["m1"] == EST_FEATURES + ACT_FEATURES
    assert len(t.FEATURE_SETS["m1"]) == 25
    assert t.FEATURE_SETS["m1_est"] == EST_FEATURES
    assert all(f.startswith("est_") for f in t.FEATURE_SETS["m1_est"])
    for features in t.FEATURE_SETS.values():
        assert not set(features) & set(t.META_COLUMNS)


def test_metadata_refused():
    for col in t.META_COLUMNS:
        with pytest.raises(ValueError, match="métadonnées"):
            t.check_features(EST_FEATURES + [col])


def test_joblib_format(quick_run):
    _, _, out = quick_run
    for name, features in t.FEATURE_SETS.items():
        bundle = joblib.load(out / f"{name}.joblib")
        assert set(bundle) == {"model", "features", "classes"}
        assert bundle["features"] == features
        assert sorted(bundle["classes"]) == sorted(CLASSES)
        assert list(bundle["model"].classes_) == bundle["classes"]


def test_m1_est_predicts_from_explain_only(quick_run):
    """Plan EXPLAIN seul : seules les est_* existent, M1-est doit suffire."""
    _, _, out = quick_run
    bundle = joblib.load(out / "m1_est.joblib")
    plan = json.loads(next(PLAN.glob("*.json")).read_text(encoding="utf-8"))
    feats = est_features(plan)
    assert not any(k.startswith("act_") for k in feats)
    x = pd.DataFrame([feats])[bundle["features"]]
    assert bundle["model"].predict(x)[0] in CLASSES


def test_metrics_structure(quick_run, sample):
    metrics, grid, _ = quick_run
    n_holdout = int(sample["template_id"].isin(t.HOLDOUT).sum())
    for name in ("m1", "m1_est", "regles", "regles_est"):
        cv = metrics[name]["validation_croisee"]
        ho = metrics[name]["gabarits_mis_de_cote"]
        assert set(cv["f1_par_classe"]) == set(CLASSES)
        assert cv["f1_macro_par_echelle"] and ho["f1_macro_par_echelle"]
        assert set(ho["par_gabarit"]) <= set(t.HOLDOUT)
        cm = ho["confusion"]["matrice"]
        assert len(cm) == 6 and all(len(r) == 6 for r in cm)
        assert sum(map(sum, cm)) == n_holdout
    assert f"validation_croisee_sans_{t.ABLATION_FEATURE}" in metrics["m1"]
    assert "t19" in metrics["note_jointure_inadaptee"]
    assert grid["retenu"].sum() == 2
    assert set(metrics["objectif_L1"]) >= {"seuil", "m1", "regles", "atteint_seuil"}


def test_seed_gives_identical_metrics(sample, quick_run):
    first, _, _ = quick_run
    second, _, _ = t.run(sample, t.QUICK_GRIDS, n_splits=3, models_dir=None)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_real_results_meet_l1_objective():
    """Non-régression (T13) : objectif de L1 dans les métriques versionnées."""
    if not METRICS.exists():
        pytest.skip("results/m1_metrics.json absent : lancer scripts/train_m1.py")
    m = json.loads(METRICS.read_text(encoding="utf-8"))
    assert m["gabarits_mis_de_cote"] == list(t.HOLDOUT)
    goal = m["objectif_L1"]
    assert goal["m1"] >= 0.85
    assert goal["m1"] > goal["regles"]


def test_real_models_load():
    if not (MODELS / "m1.joblib").exists():
        pytest.skip("models/m1.joblib absent : lancer scripts/train_m1.py")
    for name, features in t.FEATURE_SETS.items():
        bundle = joblib.load(MODELS / f"{name}.joblib")
        assert bundle["features"] == features
        assert sorted(bundle["classes"]) == sorted(CLASSES)
