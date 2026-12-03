"""T15 : entraînement de M3 (régression LightGBM du log10 du temps d'exécution, est_* seules).

Protocole (livrable 1, 1.5, 1.8 point 3 et 1.9 ; livrable 2, 2.5) :
1. Les 6 gabarits HOLDOUT de T7 sont séparés dès le chargement. Aucun réglage ni choix ne les
   regarde.
2. Sur les 24 autres : GroupKFold par gabarit (6 plis), grille LightGBM. Critère : R² hors pli
   sur log10(temps) ; à TIE près, la configuration la plus simple (arbres × feuilles).
3. Fourchette : quantiles QUANTILES des résidus hors pli (log10) du modèle retenu, fixés sur
   les 24 gabarits seulement.
4. Le modèle retenu est réentraîné sur les 24 gabarits puis évalué UNE fois sur les 6 gabarits.
5. Références : coût -> temps (régression linéaire de log10(temps) sur log10(est_total_cost)),
   constante (médiane) ; diagnostic « échelle seule » (moyenne par facteur d'échelle, variable
   interdite à M3) pour savoir si le R² global vient surtout de l'écart entre échelles.

Plan normal ou dégradé : les est_* de D1 viennent du plan estimé (EXPLAIN seul) de la session
de T5 (défauts introduits, work_mem = 64MB ou 64kB) et exec_time_ms a été mesuré dans la même
session, sur le même plan : le couple (variables, cible) est cohérent. En production, /estimate
reçoit le plan NORMAL (réglages du serveur) : contrôle à part, scripts/check_m3_workload.py.

Variables : les 15 est_* (EXPLAIN sans exécution). Jamais : act_* (act_exec_time_ms EST la
cible), plan_id, template_id, scale, label, sql.
Graine fixe : deux exécutions donnent le même results/m3_metrics.json.

    .venv/Scripts/python scripts/train_m3.py
"""

from __future__ import annotations

import argparse
import io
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
from lightgbm import LGBMRegressor
from scipy.stats import spearmanr
from sklearn.metrics import r2_score
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.run_workload import SLOW_MS  # noqa: E402
from scripts.train_m1 import HOLDOUT, META_COLUMNS, expand, r4, split_holdout  # noqa: E402
from src.features import ACT_FEATURES, EST_FEATURES  # noqa: E402

FEATURES = list(EST_FEATURES)
FORBIDDEN = set(ACT_FEATURES) | set(META_COLUMNS) | {"sql", "plan_estime_path"}
TARGET = "exec_time_ms"
SEED = 42
N_SPLITS = 6
TIE = 0.005
N_JOBS = 4
QUANTILES = (0.10, 0.90)
LOG2 = float(np.log10(2))
R2_GOAL = 0.7
REL_ERR_GOAL = 0.5
MAX_MODEL_MB = 10.0

GRID = {
    "n_estimators": [200, 500],
    "learning_rate": [0.05, 0.1],
    "num_leaves": [15, 31],
    "min_child_samples": [10, 30],
}
QUICK_GRID = {"n_estimators": [20, 40], "num_leaves": [7], "min_child_samples": [5]}

DEFINITIONS = {
    "cible": "log10(exec_time_ms), temps mesuré par EXPLAIN ANALYZE (Execution Time) dans D1",
    "r2": "R² sur log10(temps) (indépendant de la base du logarithme)",
    "erreur_relative_mediane": "médiane de |temps prédit - temps réel| / temps réel, en ms",
    "part_facteur_2": "part des plans dont le temps prédit est entre la moitié et le double "
    "du réel",
    "couverture_fourchette": f"part des plans dont le temps réel est dans la fourchette "
    f"(quantiles {QUANTILES[0]:g} et {QUANTILES[1]:g} des résidus hors pli) ; visée "
    f"{QUANTILES[1] - QUANTILES[0]:.0%}",
}


# --- variables, modèle, plis ------------------------------------------------------------------


def check_m3_features(features: list[str]) -> None:
    """M3 n'utilise que des est_* (plan estimé) : refuse act_*, métadonnées et tout le reste."""
    bad = [f for f in features if f in FORBIDDEN or f not in EST_FEATURES]
    if bad:
        raise ValueError(f"variable interdite pour M3 (est_* seules) : {bad}")


def log_time(df: pd.DataFrame) -> np.ndarray:
    return np.log10(df[TARGET].to_numpy(dtype=float))


def make_model(params: dict) -> LGBMRegressor:
    return LGBMRegressor(
        random_state=SEED,
        n_jobs=N_JOBS,
        deterministic=True,
        force_col_wise=True,
        verbose=-1,
        **params,
    )


def complexity(params: dict) -> float:
    return params.get("n_estimators", 100) * params.get("num_leaves", 31)


def folds(train: pd.DataFrame, n_splits: int):
    if train["template_id"].isin(HOLDOUT).any():
        raise ValueError("la validation croisée a reçu un gabarit mis de côté")
    yield from GroupKFold(n_splits=n_splits).split(train, groups=train["template_id"])


def oof_predict(
    train: pd.DataFrame, params: dict, n_splits: int, features: list[str] = FEATURES
) -> np.ndarray:
    check_m3_features(features)
    y = log_time(train)
    pred = np.empty(len(train))
    for fit_idx, val_idx in folds(train, n_splits):
        model = make_model(params)
        model.fit(train.loc[fit_idx, features], y[fit_idx])
        pred[val_idx] = model.predict(train.loc[val_idx, features])
    return pred


# --- références -------------------------------------------------------------------------------


def _log_cost(df: pd.DataFrame) -> np.ndarray:
    return np.log10(np.maximum(df["est_total_cost"].to_numpy(dtype=float), 1e-3))


def cost_fit(train: pd.DataFrame) -> tuple[float, float]:
    """log10(temps) = pente * log10(est_total_cost) + ordonnée (moindres carrés)."""
    slope, intercept = np.polyfit(_log_cost(train), log_time(train), 1)
    return float(slope), float(intercept)


def cost_apply(coef: tuple[float, float], df: pd.DataFrame) -> np.ndarray:
    return coef[0] * _log_cost(df) + coef[1]


def constant_fit(train: pd.DataFrame) -> float:
    return float(np.median(log_time(train)))


def scale_fit(train: pd.DataFrame) -> dict:
    return pd.Series(log_time(train)).groupby(train["scale"].to_numpy()).mean().to_dict()


def scale_apply(means: dict, df: pd.DataFrame) -> np.ndarray:
    overall = float(np.mean(list(means.values())))
    return np.array([means.get(s, overall) for s in df["scale"]], dtype=float)


def reference_oof(train: pd.DataFrame, n_splits: int) -> dict[str, np.ndarray]:
    out = {k: np.empty(len(train)) for k in ("cout_temps", "constante", "echelle_seule")}
    for fit_idx, val_idx in folds(train, n_splits):
        fit, val = train.loc[fit_idx], train.loc[val_idx]
        out["cout_temps"][val_idx] = cost_apply(cost_fit(fit), val)
        out["constante"][val_idx] = constant_fit(fit)
        out["echelle_seule"][val_idx] = scale_apply(scale_fit(fit), val)
    return out


# --- métriques --------------------------------------------------------------------------------


def _core(y: np.ndarray, p: np.ndarray, interval: tuple[float, float] | None) -> dict:
    true_ms, pred_ms = 10.0**y, 10.0**p
    out = {
        "n": int(len(y)),
        "r2": r4(r2_score(y, p)) if len(y) > 1 else None,
        "erreur_relative_mediane": r4(np.median(np.abs(pred_ms - true_ms) / true_ms)),
        "part_facteur_2": r4(np.mean(np.abs(p - y) <= LOG2 + 1e-12)),
        "mae_log10": r4(np.mean(np.abs(p - y))),
        "spearman": r4(spearmanr(y, p).statistic)
        if len(y) > 2 and np.ptp(y) > 0 and np.ptp(p) > 0
        else None,
    }
    if interval is not None:
        lo, hi = interval
        out["couverture_fourchette"] = r4(np.mean((y >= p + lo) & (y <= p + hi)))
    return out


def block(df: pd.DataFrame, pred, interval: tuple[float, float] | None = None) -> dict:
    """Métriques globales et par échelle."""
    y, p = log_time(df), np.asarray(pred, dtype=float)
    out = _core(y, p, interval)
    out["par_echelle"] = {}
    for scale in sorted(df["scale"].unique()):
        m = (df["scale"] == scale).to_numpy()
        out["par_echelle"][f"SF {float(scale):g}"] = _core(y[m], p[m], interval)
    return out


def breakdown(df: pd.DataFrame, pred, interval: tuple[float, float] | None) -> dict:
    y, p = log_time(df), np.asarray(pred, dtype=float)
    out: dict = {"par_gabarit": {}, "par_label": {}}
    for col, key in (("template_id", "par_gabarit"), ("label", "par_label")):
        for value in sorted(df[col].unique()):
            m = (df[col] == value).to_numpy()
            out[key][str(value)] = _core(y[m], p[m], interval)
    return out


def scale_reading(b: dict) -> dict:
    """Le R² global ne passe-t-il que grâce à l'écart entre échelles ?"""
    per = {k: v["r2"] for k, v in b["par_echelle"].items()}
    passes = (b["r2"] or 0) >= R2_GOAL
    return {
        "r2_global": b["r2"],
        "r2_par_echelle": per,
        "global_passe_seulement_grace_a_l_ecart_entre_echelles": bool(
            passes and all((v or 0) < R2_GOAL for v in per.values())
        ),
    }


def leaf_bound_log10(model: LGBMRegressor) -> float:
    """Borne haute de toute prédiction : somme, arbre par arbre, de la plus grande feuille."""
    trees = model.booster_.trees_to_dataframe()
    leaves = trees[trees["split_feature"].isna()]
    return float(leaves.groupby("tree_index")["value"].max().sum())


def model_size_mb(bundle: dict) -> float:
    buf = io.BytesIO()
    joblib.dump(bundle, buf)
    return buf.tell() / 1e6


# --- recherche et exécution -------------------------------------------------------------------


def search(train: pd.DataFrame, grid: dict, n_splits: int) -> tuple[dict, list[dict]]:
    y = log_time(train)
    rows = []
    for params in expand(grid):
        pred = oof_predict(train, params, n_splits)
        rows.append({"parametres": params, "r2_cv": float(r2_score(y, pred)),
                     "complexite": complexity(params), "pred": pred})  # fmt: skip
    best = max(r["r2_cv"] for r in rows)
    near = [r for r in rows if r["r2_cv"] >= best - TIE]
    chosen = min(near, key=lambda r: (r["complexite"], -r["r2_cv"]))
    return chosen, rows


def run(
    df: pd.DataFrame, grid: dict, n_splits: int, models_dir: Path | None
) -> tuple[dict, pd.DataFrame, dict]:
    """Renvoie (métriques, grille, durées). Écrit models/m3.joblib si models_dir est donné."""
    check_m3_features(FEATURES)
    timings = {}
    train, holdout = split_holdout(df)
    y_train = log_time(train)
    metrics: dict = {
        "description": "T15 : M3, régression LightGBM de log10(temps) sur les est_* seules",
        "graine": SEED,
        "n_plis": n_splits,
        "critere_choix": f"R² hors pli sur log10(temps) ; à {TIE} près : configuration la plus "
        "simple (arbres × feuilles)",
        "liste_gabarits_mis_de_cote": list(HOLDOUT),
        "variables": FEATURES,
        "definitions": DEFINITIONS,
        "note_plans": "est_* et temps de D1 viennent du même plan, obtenu dans la session "
        "dégradée de T5 (défauts, work_mem 64MB ou 64kB) ; /estimate recevra le plan normal : "
        "voir results/m3_workload_check.json",
        "effectifs": {
            name: {
                "plans": len(part),
                "gabarits": int(part["template_id"].nunique()),
                "par_echelle": {
                    f"SF {float(s):g}": int((part["scale"] == s).sum())
                    for s in sorted(part["scale"].unique())
                },
                "temps_ms_min_median_max": [
                    r4(part[TARGET].min()),
                    r4(part[TARGET].median()),
                    r4(part[TARGET].max()),
                ],  # fmt: skip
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

    t0 = time.perf_counter()
    chosen, rows = search(train, grid, n_splits)
    timings["recherche_s"] = time.perf_counter() - t0
    grid_df = pd.DataFrame(
        [
            {
                "parametres": json.dumps(r["parametres"], sort_keys=True),
                "r2_cv": r4(r["r2_cv"]),
                "complexite": r["complexite"],
                "retenu": r is chosen,
            }
            for r in rows
        ]
    )
    params = chosen["parametres"]
    residuals = y_train - chosen["pred"]
    q_lo, q_hi = (float(v) for v in np.quantile(residuals, QUANTILES))
    interval = (min(q_lo, 0.0), max(q_hi, 0.0))
    refs_cv = reference_oof(train, n_splits)
    metrics["validation_croisee"] = {
        "m3": {"parametres": params, **block(train, chosen["pred"], interval)},
        **{name: block(train, p) for name, p in refs_cv.items()},
    }
    metrics["fourchette"] = {
        "quantiles": list(QUANTILES),
        "residus_log10": [r4(interval[0]), r4(interval[1])],
        "facteurs": [r4(10 ** interval[0]), r4(10 ** interval[1])],
        "note": "fixée sur les résidus hors pli des 24 gabarits d'entraînement ; "
        "temps bas = prédit × premier facteur, temps haut = prédit × second facteur",
    }

    t0 = time.perf_counter()
    model = make_model(params)
    model.fit(train[FEATURES], y_train)
    timings["entrainement_final_s"] = time.perf_counter() - t0
    bundle = {
        "model": model,
        "features": list(FEATURES),
        "cible": "log10(exec_time_ms)",
        "fourchette_log10": [interval[0], interval[1]],
    }
    size = model_size_mb(bundle)
    cost_coef = cost_fit(train)

    # --- Seule lecture des gabarits mis de côté : évaluation finale, une fois. ---
    pred_ho = model.predict(holdout[FEATURES])
    refs_ho = {
        "cout_temps": cost_apply(cost_coef, holdout),
        "constante": np.full(len(holdout), constant_fit(train)),
        "echelle_seule": scale_apply(scale_fit(train), holdout),
    }
    m3_ho = {**block(holdout, pred_ho, interval), **breakdown(holdout, pred_ho, interval)}
    metrics["gabarits_mis_de_cote"] = {
        "m3": m3_ho,
        **{name: block(holdout, p) for name, p in refs_ho.items()},
    }
    metrics["references"] = {
        "cout_temps": {
            "formule": "log10(temps) = pente * log10(est_total_cost) + ordonnee",
            "pente": r4(cost_coef[0]),
            "ordonnee": r4(cost_coef[1]),
            "pente_exacte": cost_coef[0],
            "ordonnee_exacte": cost_coef[1],
        },
        "constante": "médiane de log10(temps) des 24 gabarits",
        "echelle_seule": "moyenne de log10(temps) par facteur d'échelle (scale, variable "
        "interdite à M3) : diagnostic de la part du R² due à l'écart entre échelles",
    }

    raw = np.asarray(model.booster_.feature_importance(importance_type="gain"), dtype=float)
    raw = raw / raw.sum() if raw.sum() > 0 else raw
    order = sorted(range(len(FEATURES)), key=lambda i: (-raw[i], FEATURES[i]))
    metrics["importances"] = {
        "type": "gain LightGBM, normalisé (mesure seulement)",
        "valeurs": {FEATURES[i]: r4(raw[i]) for i in order},
    }
    bound = leaf_bound_log10(model)
    metrics["seuil_lenteur"] = {
        "SLOW_MS": SLOW_MS,
        "source": "scripts/run_workload.py (seule définition de la lenteur dans le projet)",
        "usage": "alerte « risque de lenteur » de /estimate, appliquée dans T11 ; seuil fixé "
        "avant toute mesure",
        "plans_d1_au_dessus": int((df[TARGET] > SLOW_MS).sum()),
        "temps_max_d1_ms": r4(df[TARGET].max()),
        "borne_haute_prediction_ms": r4(10**bound),
        "borne_haute_fourchette_ms": r4(10 ** (bound + interval[1])),
        "note": "un modèle à arbres ne prédit jamais au-delà de sa borne haute : si elle est "
        "sous SLOW_MS, seule la borne haute de la fourchette peut déclencher l'alerte",
    }
    metrics["modele"] = {"taille_mo": round(size, 2), "versionne": size < MAX_MODEL_MB}

    ho, ref_ho = m3_ho, metrics["gabarits_mis_de_cote"]["cout_temps"]
    metrics["objectif_L1"] = {
        "indicateurs": f"R² global >= {R2_GOAL} sur log10(temps) et erreur relative médiane "
        f"<= {REL_ERR_GOAL:.0%} sur les 6 gabarits mis de côté ; M3 doit battre la référence "
        "coût -> temps (R² plus haut et erreur relative médiane plus basse)",
        "m3_r2": ho["r2"],
        "m3_erreur_relative_mediane": ho["erreur_relative_mediane"],
        "atteint_r2": (ho["r2"] or 0) >= R2_GOAL,
        "atteint_erreur_relative": ho["erreur_relative_mediane"] <= REL_ERR_GOAL,
        "lecture_r2": scale_reading(ho),
        "reference_cout_temps_r2": ref_ho["r2"],
        "reference_cout_temps_erreur_relative_mediane": ref_ho["erreur_relative_mediane"],
        "bat_reference_cout_temps": (ho["r2"] or 0) > (ref_ho["r2"] or 0)
        and ho["erreur_relative_mediane"] < ref_ho["erreur_relative_mediane"],
    }
    if models_dir is not None:
        models_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, models_dir / "m3.joblib")
    return metrics, grid_df, timings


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
    metrics, grid, timings = run(df, GRID, N_SPLITS, args.models)
    if not metrics["modele"]["versionne"]:
        print(f"ATTENTION : models/m3.joblib dépasse {MAX_MODEL_MB} Mo : ne pas le versionner")
    args.results.mkdir(parents=True, exist_ok=True)
    (args.results / "m3_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    grid.to_csv(args.results / "m3_cv_search.csv", index=False, lineterminator="\n")
    timings["total_s"] = time.perf_counter() - t0

    cv = metrics["validation_croisee"]["m3"]
    print(f"m3 : {cv['parametres']} | R² CV {cv['r2']} | err. rel. méd. CV "
          f"{cv['erreur_relative_mediane']}")  # fmt: skip
    print("objectif L1 :", json.dumps(metrics["objectif_L1"], ensure_ascii=False))
    print("durées (s) :", {k: round(v, 1) for k, v in timings.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
