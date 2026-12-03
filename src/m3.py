"""T15 : estimation du temps d'exécution d'une requête par M3, sans l'exécuter (F3).

Utilisé par /estimate (T11). Seules les est_* du plan sont lues (est_features) : un plan
EXPLAIN ANALYZE donne exactement la même estimation que le même plan EXPLAIN seul, ce que les
tests vérifient (aucune fuite des valeurs mesurées).

    bundle = load_m3()
    estimate(plan_json, bundle)  # {"temps_ms": ..., "bas_ms": ..., "haut_ms": ...}
"""

from __future__ import annotations

from pathlib import Path

import joblib
import pandas as pd

from src.features import EST_FEATURES, est_features

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / "models" / "m3.joblib"


def load_m3(path: Path = DEFAULT_PATH) -> dict:
    bundle = joblib.load(path)
    bad = [f for f in bundle["features"] if f not in EST_FEATURES]
    if bad:
        raise ValueError(f"M3 ne doit utiliser que des est_* : {bad}")
    return bundle


def estimate(plan: list | dict, bundle: dict) -> dict[str, float]:
    """Temps estimé (ms) et fourchette, à partir du plan estimé seul."""
    feats = est_features(plan)
    x = pd.DataFrame([feats])[bundle["features"]]
    p = float(bundle["model"].predict(x)[0])
    lo, hi = bundle["fourchette_log10"]
    return {
        "temps_ms": 10.0**p,
        "bas_ms": 10.0 ** (p + min(lo, 0.0)),
        "haut_ms": 10.0 ** (p + max(hi, 0.0)),
    }
