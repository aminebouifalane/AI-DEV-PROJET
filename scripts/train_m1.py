"""T7 : entraînement de M1 (est_* + act_*) et de M1-est (est_* seules), comparaison aux règles.

Protocole (livrable 1, 1.9 ; livrable 2, 2.5) :
1. Les 6 gabarits HOLDOUT sont séparés dès le chargement. Aucun réglage ni choix ne les regarde.
2. Sur les 24 autres : GroupKFold par gabarit (6 plis), grille Random Forest et LightGBM.
   Critère : F1 macro sur l'ensemble des prédictions hors pli (et non la moyenne des plis :
   jointure_inadaptee ne vient que de 4 gabarits d'entraînement, certains plis ne l'ont pas).
   Égalité à TIE près : la configuration la plus simple (borne du nombre de feuilles × arbres).
3. Le modèle retenu est réentraîné sur les 24 gabarits puis évalué UNE fois sur les 6 gabarits.
4. Référence : rules.diagnose sur les mêmes plans (avec est_* + act_*, et avec est_* seules).

Jamais utilisées comme variables : plan_id, template_id, scale, label, exec_time_ms.
Graine fixe : deux exécutions donnent le même results/m1_metrics.json.

    .venv/Scripts/python scripts/train_m1.py
"""

from __future__ import annotations

import argparse
import itertools
import json
import platform
import sys
import time
from pathlib import Path

import joblib
import lightgbm
import numpy as np
import pandas as pd
import sklearn
from lightgbm import LGBMClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.features import ACT_FEATURES, EST_FEATURES  # noqa: E402
from src.rules import CLASSES, diagnose  # noqa: E402

HOLDOUT = ("t05", "t11", "t14", "t19", "t21", "t23")
META_COLUMNS = ["plan_id", "template_id", "scale", "label", "exec_time_ms"]
FEATURE_SETS = {"m1": EST_FEATURES + ACT_FEATURES, "m1_est": list(EST_FEATURES)}
ABLATION_FEATURE = "act_exec_time_ms"
SEED = 42
N_SPLITS = 6
TIE = 0.005
N_JOBS = 4
PERM_REPEATS = 10

RF_GRID = {
    "n_estimators": [300],
    "max_depth": [None, 12],
    "min_samples_leaf": [1, 5],
    "max_features": ["sqrt", 0.5],
    "class_weight": [None, "balanced"],
}
LGBM_GRID = {
    "n_estimators": [200, 500],
    "learning_rate": [0.05, 0.1],
    "num_leaves": [15, 31],
    "min_child_samples": [10, 30],
    "class_weight": [None, "balanced"],
}
# Grille réduite pour les tests (échantillon de 120 lignes).
QUICK_GRIDS = {
    "random_forest": {"n_estimators": [20], "max_depth": [None, 4]},
    "lightgbm": {"n_estimators": [20], "num_leaves": [7], "min_child_samples": [5]},
}
FULL_GRIDS = {"random_forest": RF_GRID, "lightgbm": LGBM_GRID}


def expand(grid: dict) -> list[dict]:
    keys = list(grid)
    return [dict(zip(keys, values, strict=True)) for values in itertools.product(*grid.values())]


def split_holdout(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    is_holdout = df["template_id"].isin(HOLDOUT)
    return df[~is_holdout].reset_index(drop=True), df[is_holdout].reset_index(drop=True)


def check_features(features: list[str]) -> None:
    leaked = set(features) & set(META_COLUMNS)
    if leaked:
        raise ValueError(f"métadonnées utilisées comme variables : {sorted(leaked)}")


def make_model(family: str, params: dict):
    if family == "random_forest":
        return RandomForestClassifier(random_state=SEED, n_jobs=N_JOBS, **params)
    if family == "lightgbm":
        return LGBMClassifier(
            random_state=SEED,
            n_jobs=N_JOBS,
            deterministic=True,
            force_col_wise=True,
            verbose=-1,
            **params,
        )
    raise ValueError(family)


def complexity(family: str, params: dict, n_train: int) -> float:
    """Borne du nombre total de feuilles (critère de simplicité en cas d'égalité)."""
    if family == "random_forest":
        depth = params.get("max_depth")
        leaves = n_train / params.get("min_samples_leaf", 1)
        if depth is not None:
            leaves = min(leaves, 2**depth)
        return params.get("n_estimators", 100) * leaves
    return params.get("n_estimators", 100) * params.get("num_leaves", 31)


def oof_predict(
    train: pd.DataFrame, features: list[str], family: str, params: dict, n_splits: int
) -> np.ndarray:
    """Prédictions hors pli, GroupKFold par gabarit. Refuse tout gabarit mis de côté."""
    if train["template_id"].isin(HOLDOUT).any():
        raise ValueError("la validation croisée a reçu un gabarit mis de côté")
    check_features(features)
    pred = np.empty(len(train), dtype=object)
    for fit_idx, val_idx in GroupKFold(n_splits=n_splits).split(train, groups=train["template_id"]):
        model = make_model(family, params)
        model.fit(train.loc[fit_idx, features], train.loc[fit_idx, "label"])
        pred[val_idx] = model.predict(train.loc[val_idx, features])
    return pred


def f1_macro(y_true, y_pred) -> float:
    labels = [c for c in CLASSES if c in set(y_true)]
    return float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0))


def r4(x: float) -> float:
    return round(float(x), 4)


def scores(df: pd.DataFrame, pred, by_template: bool = False) -> dict:
    """F1 macro global et par échelle, F1 par classe ; par gabarit sur demande."""
    y = df["label"].to_numpy()
    pred = np.asarray(pred, dtype=object)
    per_class = f1_score(y, pred, labels=CLASSES, average=None, zero_division=0)
    out = {
        "n": len(df),
        "f1_macro": r4(f1_macro(y, pred)),
        "f1_macro_par_echelle": {},
        "f1_par_classe": {c: r4(v) for c, v in zip(CLASSES, per_class, strict=True)},
        "exactitude": r4((y == pred).mean()),
    }
    for scale in sorted(df["scale"].unique()):
        m = (df["scale"] == scale).to_numpy()
        out["f1_macro_par_echelle"][f"SF {scale:g}"] = r4(f1_macro(y[m], pred[m]))
    if by_template:
        out["par_gabarit"] = {}
        for tid in sorted(df["template_id"].unique()):
            m = (df["template_id"] == tid).to_numpy()
            out["par_gabarit"][tid] = {
                "n": int(m.sum()),
                "classes": [c for c in CLASSES if c in set(y[m])],
                "f1_macro": r4(f1_macro(y[m], pred[m])),
                "exactitude": r4((y[m] == pred[m]).mean()),
            }
    return out


def confusion(df: pd.DataFrame, pred) -> dict:
    cm = confusion_matrix(df["label"], pred, labels=CLASSES)
    return {"lignes_vraies_colonnes_predites": CLASSES, "matrice": cm.tolist()}


def rules_predict(df: pd.DataFrame, features: list[str]) -> np.ndarray:
    return np.array(
        [diagnose({c: float(v) for c, v in row.items()})[0] for _, row in df[features].iterrows()],
        dtype=object,
    )


def search(
    train: pd.DataFrame, features: list[str], grids: dict, n_splits: int
) -> tuple[dict, list[dict]]:
    rows = []
    for family, grid in grids.items():
        for params in expand(grid):
            pred = oof_predict(train, features, family, params, n_splits)
            rows.append(
                {
                    "famille": family,
                    "parametres": params,
                    "f1_macro_cv": f1_macro(train["label"].to_numpy(), pred),
                    "complexite": complexity(family, params, len(train)),
                    "pred": pred,
                }
            )
    best_f1 = max(r["f1_macro_cv"] for r in rows)
    near = [r for r in rows if r["f1_macro_cv"] >= best_f1 - TIE]
    chosen = min(near, key=lambda r: (r["complexite"], -r["f1_macro_cv"]))
    return chosen, rows


def importances(model, family: str, features: list[str], holdout: pd.DataFrame) -> dict:
    if family == "lightgbm":
        raw = model.booster_.feature_importance(importance_type="gain")
        kind = "gain LightGBM, normalisé"
    else:
        raw = model.feature_importances_
        kind = "diminution d'impureté (Gini), normalisée"
    raw = np.asarray(raw, dtype=float)
    raw = raw / raw.sum() if raw.sum() > 0 else raw
    perm = permutation_importance(
        model,
        holdout[features],
        holdout["label"],
        scoring="f1_macro",
        n_repeats=PERM_REPEATS,
        random_state=SEED,
        n_jobs=1,
    )

    def ranked(values) -> dict:
        order = sorted(range(len(features)), key=lambda i: (-values[i], features[i]))
        return {features[i]: r4(values[i]) for i in order}

    return {
        "modele": {"type": kind, "valeurs": ranked(raw)},
        "permutation_mis_de_cote": {
            "type": f"baisse du F1 macro sur les 6 gabarits, {PERM_REPEATS} répétitions "
            "(mesure seulement, aucun choix ne s'en sert)",
            "valeurs": ranked(perm.importances_mean),
        },
    }


def run(
    df: pd.DataFrame,
    grids: dict,
    n_splits: int,
    models_dir: Path | None,
) -> tuple[dict, pd.DataFrame, dict]:
    """Renvoie (métriques, grille complète, durées). Écrit les modèles si models_dir est donné."""
    timings = {}
    train, holdout = split_holdout(df)
    metrics: dict = {
        "description": "T7 : M1 et M1-est, GroupKFold par gabarit, comparaison aux règles de T4",
        "graine": SEED,
        "n_plis": n_splits,
        "critere_choix": f"F1 macro hors pli (prédictions réunies) ; égalité à {TIE} près : "
        "configuration la plus simple (borne du nombre de feuilles × arbres)",
        "gabarits_mis_de_cote": list(HOLDOUT),
        "note_jointure_inadaptee": "Sur les 6 gabarits mis de côté, jointure_inadaptee ne vient "
        "que de t19 : son F1 par classe repose sur un seul gabarit.",
        "effectifs": {
            name: {
                "plans": len(part),
                "gabarits": int(part["template_id"].nunique()),
                "par_classe": {c: int((part["label"] == c).sum()) for c in CLASSES},
                "par_echelle": {
                    f"SF {s:g}": int((part["scale"] == s).sum())
                    for s in sorted(part["scale"].unique())
                },
            }
            for name, part in (("entrainement", train), ("mis_de_cote", holdout))
        },
        "versions": {
            "python": platform.python_version(),
            "scikit-learn": sklearn.__version__,
            "lightgbm": lightgbm.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
    }
    grid_rows = []
    for name, features in FEATURE_SETS.items():
        check_features(features)
        t0 = time.perf_counter()
        chosen, rows = search(train, features, grids, n_splits)
        timings[f"recherche_{name}_s"] = time.perf_counter() - t0
        for r in rows:
            grid_rows.append(
                {
                    "modele": name,
                    "famille": r["famille"],
                    "parametres": json.dumps(r["parametres"], sort_keys=True),
                    "f1_macro_cv": r4(r["f1_macro_cv"]),
                    "complexite": r["complexite"],
                    "retenu": r is chosen,
                }
            )
        family, params = chosen["famille"], chosen["parametres"]
        best_by_family = {
            fam: r4(max(r["f1_macro_cv"] for r in rows if r["famille"] == fam)) for fam in grids
        }
        entry = {
            "variables": features,
            "famille": family,
            "parametres": params,
            "meilleur_f1_cv_par_famille": best_by_family,
            "validation_croisee": scores(train, chosen["pred"]),
        }
        if name == "m1":
            reduced = [f for f in features if f != ABLATION_FEATURE]
            pred = oof_predict(train, reduced, family, params, n_splits)
            entry[f"validation_croisee_sans_{ABLATION_FEATURE}"] = {
                "note": "même famille et mêmes paramètres, validation croisée seulement",
                **scores(train, pred),
            }
        t0 = time.perf_counter()
        model = make_model(family, params)
        model.fit(train[features], train["label"])
        timings[f"entrainement_final_{name}_s"] = time.perf_counter() - t0
        classes = [str(c) for c in model.classes_]
        if sorted(classes) != sorted(CLASSES):
            raise ValueError(f"classes inattendues : {classes}")
        # --- Seule lecture des gabarits mis de côté : évaluation finale, une fois. ---
        pred = model.predict(holdout[features])
        entry["gabarits_mis_de_cote"] = {
            **scores(holdout, pred, by_template=True),
            "confusion": confusion(holdout, pred),
        }
        t0 = time.perf_counter()
        entry["importances"] = importances(model, family, features, holdout)
        timings[f"permutation_{name}_s"] = time.perf_counter() - t0
        metrics[name] = entry
        if models_dir is not None:
            models_dir.mkdir(parents=True, exist_ok=True)
            joblib.dump(
                {"model": model, "features": features, "classes": classes},
                models_dir / f"{name}.joblib",
            )

    for name, features in (("regles", EST_FEATURES + ACT_FEATURES), ("regles_est", EST_FEATURES)):
        metrics[name] = {
            "description": "rules.diagnose (T4), seuils fixés à la main, aucun apprentissage"
            + ("" if name == "regles" else " ; ne reçoit que les est_* (plan non exécuté)"),
            "validation_croisee": scores(train, rules_predict(train, features)),
            "gabarits_mis_de_cote": {
                **scores(holdout, rules_predict(holdout, features), by_template=True),
                "confusion": confusion(holdout, rules_predict(holdout, features)),
            },
        }

    m1 = metrics["m1"]["gabarits_mis_de_cote"]["f1_macro"]
    rules = metrics["regles"]["gabarits_mis_de_cote"]["f1_macro"]
    metrics["objectif_L1"] = {
        "indicateur": "F1 macro de M1 sur les 6 gabarits mis de côté",
        "seuil": 0.85,
        "m1": m1,
        "regles": rules,
        "atteint_seuil": m1 >= 0.85,
        "superieur_aux_regles": m1 > rules,
        "m1_est": metrics["m1_est"]["gabarits_mis_de_cote"]["f1_macro"],
        "note_m1_est": "aucun seuil fixé par L1 pour M1-est : valeur rapportée seulement",
    }
    return metrics, pd.DataFrame(grid_rows), timings


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--features", type=Path, default=ROOT / "data" / "d1" / "plans_features.csv")
    ap.add_argument("--models", type=Path, default=ROOT / "models")
    ap.add_argument("--results", type=Path, default=ROOT / "results")
    args = ap.parse_args()

    t0 = time.perf_counter()
    df = pd.read_csv(args.features)
    metrics, grid, timings = run(df, FULL_GRIDS, N_SPLITS, args.models)
    args.results.mkdir(parents=True, exist_ok=True)
    (args.results / "m1_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    grid.to_csv(args.results / "m1_cv_search.csv", index=False, lineterminator="\n")
    timings["total_s"] = time.perf_counter() - t0

    for name in ("m1", "m1_est"):
        e = metrics[name]
        cv, ho = e["validation_croisee"]["f1_macro"], e["gabarits_mis_de_cote"]["f1_macro"]
        print(f"{name}: {e['famille']} {e['parametres']} | F1 CV {cv} | F1 mis de côté {ho}")
    print("objectif L1 :", metrics["objectif_L1"])
    print("durées (s) :", {k: round(v, 1) for k, v in timings.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
