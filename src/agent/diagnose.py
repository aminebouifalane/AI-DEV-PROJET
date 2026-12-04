"""T10 : diagnostic de la cause (docs/t10-combinaison.md, sections 1, 2 et 4).

- Plan exécuté : M1 (est_* + act_*) ; sinon M1-est (est_* seules, « cause estimée sans exécution »).
- Confiance : probabilité de la classe prédite.
- 3 caractéristiques décisives : pred_contrib de LightGBM pour la classe prédite, contributions
  positives seulement, par ordre décroissant.
- Règles de T4 : second avis, ne changent jamais la cause affichée.
- Recherche d'index : cause corrigible par un index (M1) OU règles « index_manquant ».
- SubPlan (jamais vu dans D1) : signal « hors domaine appris ».
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from src.features import EST_FEATURES
from src.rules import diagnose as rules_diagnose

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
INDEX_CAUSES = frozenset({"index_manquant", "tri_disque", "jointure_inadaptee"})
N_DECISIVE = 3
HORS_DOMAINE = (
    "plan avec sous-requête (SubPlan), absente des 3 388 plans d'entraînement : "
    "confiance du modèle non fiable"
)


@lru_cache(maxsize=None)
def load_bundle(name: str) -> dict:
    """models/<name>.joblib = {"model", "features", "classes"} ; chargé une seule fois."""
    bundle = joblib.load(MODELS / f"{name}.joblib")
    if name == "m1_est" and any(f not in EST_FEATURES for f in bundle["features"]):
        raise ValueError("M1-est ne doit utiliser que des est_*")
    return bundle


def decisive_features(bundle: dict, x: pd.DataFrame, k: int, n: int = N_DECISIVE) -> list[dict]:
    """Contributions (log-odds LightGBM) des variables à la classe d'indice k, positives seules."""
    feats = bundle["features"]
    raw = np.asarray(bundle["model"].predict(x, pred_contrib=True), dtype=float)
    per_class = raw.reshape(len(bundle["classes"]), len(feats) + 1)[k][: len(feats)]
    order = sorted(range(len(feats)), key=lambda i: (-per_class[i], feats[i]))
    return [
        {
            "variable": feats[i],
            "valeur": float(x.iloc[0][feats[i]]),
            "contribution": float(per_class[i]),
        }
        for i in order[:n]
        if per_class[i] > 0
    ]


def needs_index_search(cause: str, rule_cause: str) -> bool:
    """Section 2 de docs/t10-combinaison.md : justifié par le coût (HypoPG bloque le reste)."""
    return cause in INDEX_CAUSES or rule_cause == "index_manquant"


def diagnose(features: dict[str, float], executed: bool) -> dict:
    name = "m1" if executed else "m1_est"
    bundle = load_bundle(name)
    x = pd.DataFrame([features])[bundle["features"]].astype(float)
    proba = bundle["model"].predict_proba(x)[0]
    k = int(np.argmax(proba))
    cause = str(bundle["classes"][k])
    rule_cause, rule_reason = rules_diagnose(features)
    subplan = features.get("est_has_subplan", 0.0) >= 1
    return {
        "modele": "M1" if executed else "M1-est",
        "libelle_modele": "cause prédite sur le plan exécuté"
        if executed
        else "cause estimée sans exécution",
        "cause": cause,
        "confiance": float(proba[k]),
        "probabilites": {str(c): float(p) for c, p in zip(bundle["classes"], proba, strict=True)},
        "decisives": decisive_features(bundle, x, k),
        "regles": {"cause": rule_cause, "justification": rule_reason},
        "hors_domaine": HORS_DOMAINE if subplan else None,
        "recherche_index": needs_index_search(cause, rule_cause),
    }
