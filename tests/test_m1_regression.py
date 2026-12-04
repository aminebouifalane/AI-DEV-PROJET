"""Non-régression de M1 et M1-est (T13), sur les modèles et l'échantillon versionnés.

CE N'EST PAS UNE ÉVALUATION. Les 120 plans de data/sample/training/plans_features_sample.csv
(20 par classe) mélangent des gabarits d'entraînement et les 6 gabarits mis de côté : une
partie de ces plans a pu servir à entraîner les modèles. Le score obtenu ici est donc optimiste
et ne doit jamais être cité comme performance. L'évaluation de L1 (F1 macro sur les 6 gabarits
mis de côté) est dans results/m1_metrics.json (scripts/train_m1.py, D1 non versionné).

Ce test sert seulement à détecter une régression : un modèle versionné remplacé, abîmé, ou
incompatible avec les colonnes de src/features.py ferait chuter le score sous le plancher.
Planchers fixés un peu sous les valeurs mesurées le 4 décembre 2026 sur cet échantillon :
M1 0,9753 (117 / 120) -> 0,95 ; M1-est 0,9332 (112 / 120) -> 0,90.

En CI, REQUIRE_MODELS=1 : un fichier absent fait échouer le test au lieu de l'ignorer.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import joblib
import pandas as pd
import pytest
from sklearn.metrics import f1_score

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample" / "training" / "plans_features_sample.csv"
MODELS = ROOT / "models"
METRICS = ROOT / "results" / "m1_metrics.json"

FLOORS = {"m1": 0.95, "m1_est": 0.90}


def _require(path: Path) -> None:
    if path.exists():
        return
    if os.getenv("REQUIRE_MODELS") == "1":
        pytest.fail(f"{path.relative_to(ROOT)} absent alors que REQUIRE_MODELS=1", pytrace=False)
    pytest.skip(f"{path.relative_to(ROOT)} absent")


@pytest.mark.parametrize("name", sorted(FLOORS))
def test_versioned_model_keeps_its_score_on_sample(name):
    """Non-régression, pas évaluation : voir la docstring du module."""
    _require(SAMPLE)
    _require(MODELS / f"{name}.joblib")
    df = pd.read_csv(SAMPLE)
    bundle = joblib.load(MODELS / f"{name}.joblib")
    missing = [f for f in bundle["features"] if f not in df.columns]
    assert not missing, f"colonnes absentes de l'échantillon : {missing}"
    if name == "m1_est":
        assert all(f.startswith("est_") for f in bundle["features"])
    pred = bundle["model"].predict(df[bundle["features"]])
    score = f1_score(df["label"], pred, average="macro")
    assert score >= FLOORS[name], f"{name} : F1 macro {score:.4f} < plancher {FLOORS[name]}"


def test_versioned_metrics_meet_l1_objective():
    """Objectif de L1 (section 1.9) tel qu'écrit dans les métriques versionnées."""
    _require(METRICS)
    goal = json.loads(METRICS.read_text(encoding="utf-8"))["objectif_L1"]
    assert goal["m1"] >= 0.85
    assert goal["m1"] > goal["regles"]
