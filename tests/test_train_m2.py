"""Tests de T9 (scripts/train_m2.py) : mise de côté, plis par gabarit, métriques (ex aequo),
règle de référence, format du modèle, graine fixe."""

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from scripts import train_m1
from scripts import train_m2 as t
from src.index_features import M2_FEATURES

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample" / "training" / "pairs_features_sample.csv"
METRICS = ROOT / "results" / "m2_metrics.json"
MODEL = ROOT / "models" / "m2.joblib"


@pytest.fixture(scope="module")
def sample() -> pd.DataFrame:
    if not SAMPLE.exists():
        pytest.skip("échantillon absent : lancer scripts/build_d2_features.py")
    return pd.read_csv(SAMPLE)


@pytest.fixture(scope="module")
def quick_run(sample, tmp_path_factory):
    out = tmp_path_factory.mktemp("models")
    metrics, grid, _ = t.run(sample, t.QUICK_GRID, n_splits=3, models_dir=out)
    return metrics, grid, out


def toy(gains, scores, plan="q"):
    return (
        pd.DataFrame(
            {
                "plan_id": plan,
                "pair_id": [f"{plan}_{i}" for i in range(len(gains))],
                "gain_pct": gains,
            }
        ),  # fmt: skip
        np.array(scores, dtype=float),
    )


def test_same_holdout_as_t7():
    assert t.HOLDOUT == train_m1.HOLDOUT == ("t05", "t11", "t14", "t19", "t21", "t23")


def test_folds_refuse_holdout(sample):
    with pytest.raises(ValueError, match="mis de côté"):
        list(t.folds(sample, 3))


def test_folds_keep_queries_whole(sample):
    train, _ = t.split_holdout(sample)
    seen = {}
    for k, (_, val_idx) in enumerate(t.folds(train, 3)):
        for p in train.loc[val_idx, "plan_id"]:
            assert seen.setdefault(p, k) == k
    assert len(seen) == train["plan_id"].nunique()


def test_search_never_sees_holdout(sample, monkeypatch):
    seen = set()
    original = t.oof_predict

    def spy(train, *args, **kwargs):
        seen.update(train["template_id"])
        return original(train, *args, **kwargs)

    monkeypatch.setattr(t, "oof_predict", spy)
    t.run(sample, t.QUICK_GRID, n_splits=3, models_dir=None)
    assert seen and not seen & set(t.HOLDOUT)


def test_top1_counts_ties_as_correct():
    df, s = toy([50.0, 50.05, 10.0], [1, 3, 2])  # 1er : 50.05 = max
    assert t.per_query(df, s)["correct"].iloc[0]
    df, s = toy([50.0, 50.05, 10.0], [3, 1, 2])  # 1er : 50.0, à 0,05 point du max
    assert t.per_query(df, s)["correct"].iloc[0]
    df, s = toy([50.0, 60.0, 10.0], [3, 1, 2])
    assert not t.per_query(df, s)["correct"].iloc[0]


def test_equal_scores_broken_by_pair_id():
    df, s = toy([10.0, 80.0], [5, 5])
    q = t.per_query(df, s)
    assert q["chosen"].iloc[0] == 10.0  # q_0 avant q_1


def test_main_scope_excludes_trivial_queries():
    a, sa = toy([0.0, 0.0], [1, 2], "a")
    c, sc = toy([30.0, 5.0], [1, 2], "c")
    d, sd = toy([40.0], [1], "d")
    df = pd.concat([a, c, d], ignore_index=True)
    m = t.block(df, np.concatenate([sa, sc, sd]), regression=False)
    assert m["requetes_perimetre_principal"] == 1 and m["top1"] == 0.0
    assert m["top1_toutes_requetes_2_candidats"] == 0.5
    assert m["rappel_top3_20"] == 1.0  # c a 30 % dans son top 3 ; d aussi


def test_random_is_exact_expectation():
    df, _ = toy([30.0, 30.0, 5.0, 1.0], [0, 0, 0, 0])
    assert t.random_block(df)["top1"] == 0.5


def test_rule_follows_reference_doc():
    df = pd.DataFrame({
        "plan_id": "q", "pair_id": ["a", "b", "c", "d", "e"],
        "node_cost_share": [0.2, 0.9, 0.9, 0.9, 0.9],
        "column_position": ["where", "join", "where", "where", "where"],
        "n_distinct": [10, 10, 5, 50, 50], "cand_n_columns": [1, 1, 1, 1, 2],
    })  # fmt: skip
    rank = -t.rule_score(df)
    assert list(df["pair_id"][np.argsort(rank)]) == ["e", "d", "c", "b", "a"]
    doc = (ROOT / "docs" / "t9-regle-reference.md").read_text(encoding="utf-8")
    assert "node_cost_share" in doc and "where` = 3" in doc


def test_joblib_format(quick_run):
    _, _, out = quick_run
    bundle = joblib.load(out / "m2.joblib")
    assert set(bundle) == {"model", "features"}
    assert bundle["features"] == M2_FEATURES
    assert (out / "m2.joblib").stat().st_size < t.MAX_MODEL_MB * 1e6


def test_metrics_structure(quick_run):
    metrics, grid, _ = quick_run
    assert metrics["gabarits_mis_de_cote"]["m2"]["par_echelle"]
    assert metrics["gabarits_mis_de_cote"]["m2"]["par_table"]
    assert set(metrics["gabarits_mis_de_cote"]["m2"]["par_gabarit"]) <= set(t.HOLDOUT)
    assert {"m2", "regle_dba", "moyenne_clause_colonnes", "hasard"} <= set(
        metrics["gabarits_mis_de_cote"]
    )
    assert grid["retenu"].sum() == 1
    assert metrics["variables"] == M2_FEATURES


def test_seed_gives_identical_metrics(sample, quick_run):
    first, _, _ = quick_run
    second, _, _ = t.run(sample, t.QUICK_GRID, n_splits=3, models_dir=None)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_real_metrics():
    if not METRICS.exists():
        pytest.skip("results/m2_metrics.json absent : lancer scripts/train_m2.py")
    m = json.loads(METRICS.read_text(encoding="utf-8"))
    assert m["liste_gabarits_mis_de_cote"] == list(t.HOLDOUT)
    assert list(m) == t.KEY_ORDER and m["variables"] == M2_FEATURES
    assert m["contexte_mis_de_cote"]["candidats_par_requete_median"] > 0
    assert m["gabarits_mis_de_cote"]["hasard"]["rappel_top3_20"] is not None
    assert m["controle_plans_rejoues"]["ecarts"] == 0
    assert m["controle_plans_rejoues"]["tolerance_relative_pct"] == 0.5
    assert "reltuples" in m["note_T10"]
    assert m["modele"]["taille_mo"] < t.MAX_MODEL_MB


def test_real_model_loads():
    if not MODEL.exists():
        pytest.skip("models/m2.joblib absent")
    bundle = joblib.load(MODEL)
    assert set(bundle) == {"model", "features"} and bundle["features"] == M2_FEATURES


def test_random_top3_exact():
    assert t.random_top3(3, 1) == 1.0 and t.random_top3(2, 0) == 0.0
    assert t.random_top3(4, 1) == pytest.approx(0.75)  # 1 - C(3,3)/C(4,3)
    assert t.random_top3(6, 2) == pytest.approx(1 - 4 / 20)


def test_holdout_context_toy():
    a, _ = toy([30.0, 25.0, 5.0, 1.0], [0] * 4, "a")
    b, _ = toy([0.0, 0.0], [0] * 2, "b")
    c = t.holdout_context(pd.concat([a, b], ignore_index=True))
    assert c["candidats_par_requete_median"] == 3.0
    assert c["requetes_avec_candidat_sup_20"] == 1
    assert c["candidats_sup_20_par_requete_concernee_median"] == 2.0


def test_add_context_matches_full_run(sample, quick_run):
    """Ajouter le contexte sans réentraîner donne exactement le JSON d'une exécution complète."""
    full, _, _ = quick_run
    stripped = json.loads(json.dumps(full))
    del stripped["contexte_mis_de_cote"]
    del stripped["liste_gabarits_mis_de_cote"]
    for part in ("validation_croisee", "gabarits_mis_de_cote"):
        del stripped[part]["hasard"]["rappel_top3_20"]
    rebuilt = t.add_context(stripped, sample)
    assert json.dumps(rebuilt, ensure_ascii=False) == json.dumps(full, ensure_ascii=False)
