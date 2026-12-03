"""Tests de T15 (scripts/train_m3.py) : mise de côté, variables (aucune fuite), références,
format du modèle, graine fixe.

Sur l'échantillon versionné (120 lignes) avec une grille réduite ; contrôles sur les résultats
réels (results/m3_metrics.json, models/m3.joblib) quand ils sont présents.
"""

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from scripts import run_workload
from scripts import train_m1 as t1
from scripts import train_m3 as t
from src.features import ACT_FEATURES, EST_FEATURES

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CSV = ROOT / "data" / "sample" / "training" / "plans_features_sample.csv"
METRICS = ROOT / "results" / "m3_metrics.json"
MODEL = ROOT / "models" / "m3.joblib"


@pytest.fixture(scope="module")
def sample() -> pd.DataFrame:
    return pd.read_csv(SAMPLE_CSV)


@pytest.fixture(scope="module")
def quick_run(sample, tmp_path_factory):
    out = tmp_path_factory.mktemp("models")
    metrics, grid, _ = t.run(sample, t.QUICK_GRID, n_splits=3, models_dir=out)
    return metrics, grid, out


def test_same_holdout_as_t7_and_t9():
    assert t.HOLDOUT == t1.HOLDOUT == ("t05", "t11", "t14", "t19", "t21", "t23")


def test_features_are_est_only():
    assert t.FEATURES == EST_FEATURES
    assert all(f.startswith("est_") for f in t.FEATURES)
    assert not set(t.FEATURES) & set(ACT_FEATURES)


@pytest.mark.parametrize(
    "bad", [*ACT_FEATURES, *t1.META_COLUMNS, "sql", "plan_estime_path", "inconnue"]
)
def test_forbidden_variables_refused(bad):
    with pytest.raises(ValueError, match="interdite"):
        t.check_m3_features(EST_FEATURES + [bad])


def test_target_twin_is_forbidden(sample):
    """act_exec_time_ms est la cible elle-même : elle ne doit jamais entrer dans M3."""
    assert np.allclose(sample["act_exec_time_ms"], sample["exec_time_ms"])
    with pytest.raises(ValueError, match="interdite"):
        t.oof_predict(t.split_holdout(sample)[0], {"n_estimators": 5}, 3,
                      EST_FEATURES + ["act_exec_time_ms"])  # fmt: skip


def test_cv_refuses_holdout_templates(sample):
    with pytest.raises(ValueError, match="mis de côté"):
        t.oof_predict(sample, {"n_estimators": 5}, 3)


def test_search_never_sees_holdout(sample, monkeypatch):
    seen = set()
    original = t.folds

    def spy(train, n_splits):
        seen.update(train["template_id"])
        return original(train, n_splits)

    monkeypatch.setattr(t, "folds", spy)
    t.run(sample, t.QUICK_GRID, n_splits=3, models_dir=None)
    assert seen and not seen & set(t.HOLDOUT)


def test_no_leak_act_values_change_nothing(sample, quick_run):
    """Remplacer toutes les act_* (et l'identifiant du plan) par du bruit ne change rien."""
    first, _, _ = quick_run
    noisy = sample.copy()
    rng = np.random.default_rng(0)
    for col in ACT_FEATURES:
        noisy[col] = rng.uniform(0, 1e6, len(noisy))
    second, _, _ = t.run(noisy, t.QUICK_GRID, n_splits=3, models_dir=None)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_cost_reference_recovers_a_line():
    df = pd.DataFrame({"est_total_cost": [10.0, 100.0, 1000.0, 1e4]})
    df["exec_time_ms"] = 10 ** (0.5 * np.log10(df["est_total_cost"]) - 1)
    slope, intercept = t.cost_fit(df)
    assert slope == pytest.approx(0.5) and intercept == pytest.approx(-1)
    assert np.allclose(t.cost_apply((slope, intercept), df), np.log10(df["exec_time_ms"]))


def test_core_metrics_on_known_values():
    y = np.log10([10.0, 100.0, 1000.0])
    p = np.log10([20.0, 100.0, 4000.0])
    m = t._core(y, p, (-0.1, 0.1))
    assert m["erreur_relative_mediane"] == pytest.approx(1.0)  # 1, 0, 3 -> médiane 1
    # un facteur 2 exactement compte juste
    assert m["part_facteur_2"] == pytest.approx(2 / 3, abs=1e-4)
    assert m["couverture_fourchette"] == pytest.approx(1 / 3, abs=1e-4)


def test_bundle_format_and_interval(quick_run):
    metrics, _, out = quick_run
    bundle = joblib.load(out / "m3.joblib")
    assert set(bundle) == {"model", "features", "cible", "fourchette_log10"}
    assert bundle["features"] == EST_FEATURES
    lo, hi = bundle["fourchette_log10"]
    assert lo <= 0 <= hi
    assert metrics["modele"]["versionne"]


def test_leaf_bound_is_an_upper_bound(sample, quick_run):
    _, _, out = quick_run
    model = joblib.load(out / "m3.joblib")["model"]
    assert t.leaf_bound_log10(model) >= model.predict(sample[EST_FEATURES]).max() - 1e-9


def test_metrics_structure(quick_run):
    metrics, grid, _ = quick_run
    for part in ("validation_croisee", "gabarits_mis_de_cote"):
        assert set(metrics[part]) == {"m3", "cout_temps", "constante", "echelle_seule"}
        assert metrics[part]["m3"]["par_echelle"]
        assert "couverture_fourchette" in metrics[part]["m3"]
    ho = metrics["gabarits_mis_de_cote"]["m3"]
    assert set(ho["par_gabarit"]) <= set(t.HOLDOUT)
    assert grid["retenu"].sum() == 1
    assert metrics["seuil_lenteur"]["SLOW_MS"] == run_workload.SLOW_MS
    goal = metrics["objectif_L1"]
    assert {"atteint_r2", "atteint_erreur_relative", "bat_reference_cout_temps"} <= set(goal)
    assert "r2_par_echelle" in goal["lecture_r2"]


def test_scale_reading_flag():
    b = {"r2": 0.8, "par_echelle": {"SF 0.1": {"r2": 0.4}, "SF 1": {"r2": 0.5}}}
    assert t.scale_reading(b)["global_passe_seulement_grace_a_l_ecart_entre_echelles"]
    b["par_echelle"]["SF 1"]["r2"] = 0.75
    assert not t.scale_reading(b)["global_passe_seulement_grace_a_l_ecart_entre_echelles"]


def test_seed_gives_identical_metrics(sample, quick_run):
    first, _, _ = quick_run
    second, _, _ = t.run(sample, t.QUICK_GRID, n_splits=3, models_dir=None)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_real_results_meet_l1_objective():
    """Non-régression (T13) : objectifs de L1 dans les métriques versionnées."""
    if not METRICS.exists():
        pytest.skip("results/m3_metrics.json absent : lancer scripts/train_m3.py")
    m = json.loads(METRICS.read_text(encoding="utf-8"))
    assert m["liste_gabarits_mis_de_cote"] == list(t.HOLDOUT)
    assert m["variables"] == EST_FEATURES
    goal = m["objectif_L1"]
    assert goal["m3_r2"] >= 0.7
    assert goal["m3_erreur_relative_mediane"] <= 0.5
    assert goal["bat_reference_cout_temps"]


def test_real_model_loads():
    if not MODEL.exists():
        pytest.skip("models/m3.joblib absent : lancer scripts/train_m3.py")
    bundle = joblib.load(MODEL)
    assert bundle["features"] == EST_FEATURES
    assert MODEL.stat().st_size < t.MAX_MODEL_MB * 1e6
