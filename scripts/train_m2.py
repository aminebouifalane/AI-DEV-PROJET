"""T9 : entraînement de M2 (régression LightGBM du gain d'un index candidat), comparaison aux
références.

Protocole (livrable 1, 1.5 et 1.9 ; livrable 2, 2.5) :
1. Les 6 gabarits HOLDOUT de T7 sont séparés dès le chargement. Aucun réglage ni choix ne les
   regarde.
2. Sur les 24 autres : GroupKFold par gabarit (6 plis). Une requête appartient à un seul
   gabarit : toutes ses paires restent dans le même pli (vérifié).
   Grille LightGBM ; critère : top-1 hors pli (requêtes du périmètre principal) ; à TIE près,
   le meilleur Spearman global, puis la configuration la plus simple.
3. Le modèle retenu est réentraîné sur les 24 gabarits puis évalué UNE fois sur les 6 gabarits.
4. Références : hasard (espérance exacte), règle de DBA fixée avant tout calcul
   (docs/t9-regle-reference.md), moyenne du gain par (clause, nombre de colonnes).

Variables : est_* du plan SANS index + variables du candidat (src/index_features.py), connues
avant HypoPG. Jamais : cost_after, gain_pct, identifiants, échelle, étiquette, noms de tables.
Graine fixe : deux exécutions donnent le même results/m2_metrics.json.

    .venv/Scripts/python scripts/train_m2.py
"""

from __future__ import annotations

import argparse
import io
import json
import math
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
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.train_m1 import HOLDOUT, expand, r4, split_holdout  # noqa: E402
from src.index_features import M2_FEATURES, check_m2_features  # noqa: E402

SEED = 42
N_SPLITS = 6
TIE = 0.005
N_JOBS = 4
TOL_BEST = 0.1  # points de gain : un choix à moins de 0,1 point du maximum est « le meilleur »
DECISION = 20.0  # seuil de F2 (sur le gain vérifié par HypoPG)
MAX_MODEL_MB = 10.0
TARGET = "gain_pct"
POSITION_SCORE = {"where": 3, "join": 2, "order_by": 1}

GRID = {
    "n_estimators": [200, 500],
    "learning_rate": [0.05, 0.1],
    "num_leaves": [15, 31],
    "min_child_samples": [10, 30],
}
QUICK_GRID = {"n_estimators": [20, 40], "num_leaves": [7], "min_child_samples": [5]}

NOTE_T10 = (
    "Pour T10 et T16 : chaque création réelle d'index (même annulée par ROLLBACK) met à jour "
    "reltuples et relpages de la table dans pg_class ; les coûts des plans, les variables de M2 "
    "et les gains HypoPG mesurés ensuite peuvent changer légèrement (jusqu'à 0,46 % du coût ici)."
)
DEFINITIONS = {
    "cible": "gain_pct = (cost_before - cost_after) / cost_before * 100, mesuré par HypoPG (T8)",
    "top1": f"part des requêtes où le candidat classé premier a un gain HypoPG >= gain maximal de "
    f"la requête - {TOL_BEST} point (ex aequo comptés justes) ; égalités de score départagées "
    "par ordre alphabétique de pair_id",
    "perimetre_principal": "requêtes ayant au moins 2 candidats et un gain maximal > 0 (sinon "
    "tout choix serait juste) ; variante sur toutes les requêtes à au moins 2 candidats",
    "spearman_global": "Spearman entre score et gain mesuré, sur toutes les paires (L2, 2.5)",
    "spearman_par_requete": "moyenne des Spearman calculés dans chaque requête ayant au moins 3 "
    "candidats, un gain et un score non constants (sans seuil)",
    "rappel_top3_20": f"parmi les requêtes ayant un candidat à gain > {DECISION:g} %, part où un "
    "tel candidat est dans les 3 premiers (l'agent vérifie les 3 meilleurs avec HypoPG)",
    "regret": "gain maximal - gain du candidat classé premier, en points (périmètre principal)",
    "decision_20": f"précision et rappel de « gain prédit > {DECISION:g} % » face au gain mesuré "
    "(scores en % seulement)",
}


# --- modèle et validation croisée ---------------------------------------------------------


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
    """Plis GroupKFold par gabarit ; refuse un gabarit mis de côté et vérifie qu'aucune requête
    n'est coupée entre deux plis."""
    if train["template_id"].isin(HOLDOUT).any():
        raise ValueError("la validation croisée a reçu un gabarit mis de côté")
    for fit_idx, val_idx in GroupKFold(n_splits=n_splits).split(train, groups=train["template_id"]):
        if set(train.loc[fit_idx, "plan_id"]) & set(train.loc[val_idx, "plan_id"]):
            raise ValueError("une requête est répartie sur deux plis")
        yield fit_idx, val_idx


def oof_predict(train: pd.DataFrame, params: dict, n_splits: int) -> np.ndarray:
    check_m2_features(M2_FEATURES)
    pred = np.empty(len(train))
    for fit_idx, val_idx in folds(train, n_splits):
        model = make_model(params)
        model.fit(train.loc[fit_idx, M2_FEATURES], train.loc[fit_idx, TARGET])
        pred[val_idx] = model.predict(train.loc[val_idx, M2_FEATURES])
    return pred


# --- références -----------------------------------------------------------------------------


def rule_score(df: pd.DataFrame) -> np.ndarray:
    """Règle de DBA de docs/t9-regle-reference.md (fixée avant tout calcul). Score = -rang."""
    d = pd.DataFrame(
        {
            "plan_id": df["plan_id"].to_numpy(),
            "pair_id": df["pair_id"].to_numpy(),
            "share": df["node_cost_share"].astype(float).to_numpy(),
            "pos": df["column_position"].map(POSITION_SCORE).to_numpy(),
            "nd": df["n_distinct"].astype(float).to_numpy(),
            "ncols": df["cand_n_columns"].to_numpy(),
        }
    )
    d = d.sort_values(
        ["plan_id", "share", "pos", "nd", "ncols", "pair_id"],
        ascending=[True, False, False, False, False, True],
        kind="mergesort",
    )
    rank = d.groupby("plan_id").cumcount() + 1
    return -rank.reindex(range(len(df))).to_numpy(dtype=float)


MEAN_KEYS = ["column_position", "cand_n_columns"]


def mean_fit(train: pd.DataFrame) -> tuple[dict, float]:
    return train.groupby(MEAN_KEYS)[TARGET].mean().to_dict(), float(train[TARGET].mean())


def mean_apply(table: tuple[dict, float], df: pd.DataFrame) -> np.ndarray:
    means, overall = table
    keys = zip(df["column_position"], df["cand_n_columns"], strict=True)
    return np.array([means.get(k, overall) for k in keys], dtype=float)


def mean_oof(train: pd.DataFrame, n_splits: int) -> np.ndarray:
    pred = np.empty(len(train))
    for fit_idx, val_idx in folds(train, n_splits):
        pred[val_idx] = mean_apply(mean_fit(train.loc[fit_idx]), train.loc[val_idx])
    return pred


# --- métriques ------------------------------------------------------------------------------


def per_query(df: pd.DataFrame, score) -> pd.DataFrame:
    """Une ligne par requête : n, gain max, gain du 1er, juste ?, candidat > 20 % dans le top 3 ?"""
    d = pd.DataFrame(
        {
            "plan_id": df["plan_id"].to_numpy(),
            "pair_id": df["pair_id"].to_numpy(),
            "gain": df[TARGET].astype(float).to_numpy(),
            "score": np.asarray(score, dtype=float),
        }
    ).sort_values(["plan_id", "score", "pair_id"], ascending=[True, False, True], kind="mergesort")
    d["rank"] = d.groupby("plan_id").cumcount() + 1
    q = d.groupby("plan_id").agg(n=("gain", "size"), best=("gain", "max"))
    q["chosen"] = d[d["rank"] == 1].set_index("plan_id")["gain"]
    q["correct"] = q["chosen"] >= q["best"] - TOL_BEST
    q["top3_20"] = d[d["rank"] <= 3].groupby("plan_id")["gain"].max() > DECISION
    q["n_best"] = (
        d.assign(b=d["gain"] >= d.groupby("plan_id")["gain"].transform("max") - TOL_BEST)
        .groupby("plan_id")["b"]
        .sum()
    )
    q["n_sup_20"] = (d["gain"] > DECISION).groupby(d["plan_id"]).sum()
    return q


def _mean(x) -> float | None:
    return r4(np.mean(x)) if len(x) else None


def spearman(a, b) -> float | None:
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if len(a) < 2 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return None
    return r4(spearmanr(a, b).statistic)


def spearman_per_query(df: pd.DataFrame, score) -> tuple[float | None, int]:
    d = pd.DataFrame({"p": df["plan_id"].to_numpy(), "g": df[TARGET].to_numpy(dtype=float),
                      "s": np.asarray(score, dtype=float)})  # fmt: skip
    values = []
    for _, grp in d.groupby("p", sort=True):
        if len(grp) >= 3:
            v = spearman(grp["g"], grp["s"])
            if v is not None:
                values.append(v)
    return (_mean(values), len(values))


def block(df: pd.DataFrame, score, regression: bool) -> dict:
    """Métriques d'un score sur un ensemble de requêtes entières."""
    q = per_query(df, score)
    main = q[(q["n"] >= 2) & (q["best"] > 0)]
    two = q[q["n"] >= 2]
    has20 = q[q["best"] > DECISION]
    sp_q, n_sp_q = spearman_per_query(df, score)
    out = {
        "paires": len(df),
        "requetes": len(q),
        "requetes_perimetre_principal": len(main),
        "top1": _mean(main["correct"]),
        "top1_toutes_requetes_2_candidats": _mean(two["correct"]),
        "spearman_global": spearman(df[TARGET], score),
        "spearman_par_requete_moyen": sp_q,
        "requetes_spearman_par_requete": n_sp_q,
        "rappel_top3_20": _mean(has20["top3_20"]),
        "requetes_avec_candidat_sup_20": len(has20),
        "regret_median_points": r4(np.median(main["best"] - main["chosen"])) if len(main) else None,
        "regret_moyen_points": _mean(main["best"] - main["chosen"]),
    }
    if regression:
        y, p = df[TARGET].to_numpy(dtype=float), np.asarray(score, dtype=float)
        pos_true, pos_pred = y > DECISION, p > DECISION
        out |= {
            "mae_points": r4(mean_absolute_error(y, p)),
            "r2": r4(r2_score(y, p)) if len(y) > 1 else None,
            "decision_20_precision": _mean(pos_true[pos_pred]) if pos_pred.any() else None,
            "decision_20_rappel": _mean(pos_pred[pos_true]) if pos_true.any() else None,
        }
    return out


def random_block(df: pd.DataFrame) -> dict:
    """Hasard : espérance exacte (aucun tirage)."""
    q = per_query(df, np.zeros(len(df)))
    main = q[(q["n"] >= 2) & (q["best"] > 0)]
    two = q[q["n"] >= 2]
    has20 = q[q["best"] > DECISION]
    return {
        "requetes_perimetre_principal": len(main),
        "top1": _mean(main["n_best"] / main["n"]),
        "top1_toutes_requetes_2_candidats": _mean(two["n_best"] / two["n"]),
        "rappel_top3_20": _mean(
            [random_top3(n, k) for n, k in zip(has20["n"], has20["n_sup_20"], strict=True)]
        ),
    }


def random_top3(n: int, k: int) -> float:
    """Probabilité qu'un tirage au hasard de 3 candidats parmi n contienne au moins un des k
    candidats à gain > 20 % : 1 - C(n-k, 3) / C(n, 3)."""
    if n <= 3:
        return 1.0 if k > 0 else 0.0
    return 1.0 - math.comb(n - k, 3) / math.comb(n, 3)


def holdout_context(df: pd.DataFrame) -> dict:
    """Données seules (aucun modèle) : nombre de candidats par requête."""
    q = per_query(df, np.zeros(len(df)))
    has20 = q[q["best"] > DECISION]
    return {
        "candidats_par_requete_median": float(np.median(q["n"])),
        "requetes_avec_candidat_sup_20": len(has20),
        "candidats_sup_20_par_requete_concernee_median": float(np.median(has20["n_sup_20"]))
        if len(has20)
        else None,
    }


def add_context(metrics: dict, df: pd.DataFrame) -> dict:
    """Ajoute les métriques tirées des données seules, sans réentraîner : rappel top-3 du hasard
    (validation croisée et gabarits mis de côté) et contexte des gabarits mis de côté. Même
    ordre des clés qu'une exécution complète."""
    train, holdout = split_holdout(df)
    metrics["liste_gabarits_mis_de_cote"] = list(HOLDOUT)
    metrics["validation_croisee"]["hasard"] = random_block(train)
    metrics["gabarits_mis_de_cote"]["hasard"] = random_block(holdout)
    metrics["contexte_mis_de_cote"] = holdout_context(holdout)
    return ordered(metrics)


KEY_ORDER = [
    "description", "graine", "n_plis", "critere_choix", "liste_gabarits_mis_de_cote",
    "variables", "definitions", "controle_plans_rejoues", "note_T10", "effectifs", "versions",
    "validation_croisee", "gabarits_mis_de_cote", "contexte_mis_de_cote", "importances",
    "modele", "objectif_L1",
]  # fmt: skip


def ordered(metrics: dict) -> dict:
    """Ordre fixe des clés du JSON (exécution complète ou ajout sans entraînement)."""
    if set(metrics) != set(KEY_ORDER):
        raise ValueError(f"clés inattendues : {sorted(set(metrics) ^ set(KEY_ORDER))}")
    return {k: metrics[k] for k in KEY_ORDER}


def breakdown(df: pd.DataFrame, score, regression: bool) -> dict:
    """Par échelle, gabarit et étiquette (requêtes entières) ; par table (paires, et top-1 selon
    la table du vrai meilleur candidat)."""
    score = np.asarray(score, dtype=float)
    out: dict = {"par_echelle": {}, "par_gabarit": {}, "par_label": {}, "par_table": {}}
    for col, key, fmt in (
        ("scale", "par_echelle", lambda s: f"SF {float(s):g}"),
        ("template_id", "par_gabarit", str),
        ("label", "par_label", str),
    ):
        for value in sorted(df[col].unique()):
            m = (df[col] == value).to_numpy()
            out[key][fmt(value)] = block(df[m], score[m], regression)
    q = per_query(df, score)
    best_table = (
        df.assign(_g=df[TARGET].astype(float))
        .sort_values(["plan_id", "_g", "pair_id"], ascending=[True, False, True], kind="mergesort")
        .groupby("plan_id")["table"]
        .first()
    )
    q["best_table"] = best_table
    main = q[(q["n"] >= 2) & (q["best"] > 0)]
    for table in sorted(df["table"].unique()):
        m = (df["table"] == table).to_numpy()
        y = df.loc[m, TARGET].to_numpy(dtype=float)
        entry = {
            "paires": int(m.sum()),
            "spearman_paires": spearman(y, score[m]),
            "requetes_dont_le_meilleur_est_sur_cette_table": int(
                (main["best_table"] == table).sum()
            ),
            "top1_de_ces_requetes": _mean(main.loc[main["best_table"] == table, "correct"]),
        }
        if regression:
            entry["mae_points"] = r4(mean_absolute_error(y, score[m]))
        out["par_table"][table] = entry
    return out


# --- recherche et exécution -----------------------------------------------------------------


def search(train: pd.DataFrame, grid: dict, n_splits: int) -> tuple[dict, list[dict]]:
    rows = []
    for params in expand(grid):
        pred = oof_predict(train, params, n_splits)
        m = block(train, pred, regression=True)
        rows.append({"parametres": params, "top1_cv": m["top1"] or 0.0,
                     "spearman_cv": m["spearman_global"] or 0.0,
                     "complexite": complexity(params), "pred": pred})  # fmt: skip
    best = max(r["top1_cv"] for r in rows)
    near = [r for r in rows if r["top1_cv"] >= best - TIE]
    chosen = min(near, key=lambda r: (-r["spearman_cv"], r["complexite"]))
    return chosen, rows


def model_size_mb(bundle: dict) -> float:
    buf = io.BytesIO()
    joblib.dump(bundle, buf)
    return buf.tell() / 1e6


def run(df: pd.DataFrame, grid: dict, n_splits: int, models_dir: Path | None,
        check: dict | None = None) -> tuple[dict, pd.DataFrame, dict]:  # fmt: skip
    """Renvoie (métriques, grille, durées). Écrit models/m2.joblib si models_dir est donné."""
    check_m2_features(M2_FEATURES)
    timings = {}
    train, holdout = split_holdout(df)
    metrics: dict = {
        "description": "T9 : M2, régression LightGBM du gain HypoPG d'un index candidat",
        "graine": SEED,
        "n_plis": n_splits,
        "critere_choix": f"top-1 hors pli (périmètre principal) ; à {TIE} près : meilleur "
        "Spearman global, puis configuration la plus simple (arbres × feuilles)",
        "liste_gabarits_mis_de_cote": list(HOLDOUT),
        "variables": M2_FEATURES,
        "definitions": DEFINITIONS,
        "controle_plans_rejoues": check,
        "note_T10": NOTE_T10,
        "effectifs": {
            name: {
                "paires": len(part),
                "requetes": int(part["plan_id"].nunique()),
                "gabarits": int(part["template_id"].nunique()),
                "par_echelle": {
                    f"SF {float(s):g}": int((part["scale"] == s).sum())
                    for s in sorted(part["scale"].unique())
                },
                "part_gain_sup_20": r4((part[TARGET] > DECISION).mean()),
                "part_gain_nul_ou_negatif": r4((part[TARGET] <= 0).mean()),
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
                "top1_cv": r4(r["top1_cv"]),
                "spearman_cv": r4(r["spearman_cv"]),
                "complexite": r["complexite"],
                "retenu": r is chosen,
            }
            for r in rows
        ]
    )
    params = chosen["parametres"]
    metrics["validation_croisee"] = {
        "m2": {"parametres": params, **block(train, chosen["pred"], regression=True)},
        "regle_dba": block(train, rule_score(train), regression=False),
        "moyenne_clause_colonnes": block(train, mean_oof(train, n_splits), regression=True),
        "hasard": random_block(train),
    }

    t0 = time.perf_counter()
    model = make_model(params)
    model.fit(train[M2_FEATURES], train[TARGET])
    timings["entrainement_final_s"] = time.perf_counter() - t0
    bundle = {"model": model, "features": list(M2_FEATURES)}
    size = model_size_mb(bundle)

    # --- Seule lecture des gabarits mis de côté : évaluation finale, une fois. ---
    scores = {
        "m2": (model.predict(holdout[M2_FEATURES]), True),
        "regle_dba": (rule_score(holdout), False),
        "moyenne_clause_colonnes": (mean_apply(mean_fit(train), holdout), True),
    }
    metrics["gabarits_mis_de_cote"] = {
        name: {**block(holdout, s, reg), **breakdown(holdout, s, reg)}
        for name, (s, reg) in scores.items()
    }
    metrics["gabarits_mis_de_cote"]["hasard"] = random_block(holdout)
    metrics["contexte_mis_de_cote"] = holdout_context(holdout)

    raw = np.asarray(model.booster_.feature_importance(importance_type="gain"), dtype=float)
    raw = raw / raw.sum() if raw.sum() > 0 else raw
    order = sorted(range(len(M2_FEATURES)), key=lambda i: (-raw[i], M2_FEATURES[i]))
    metrics["importances"] = {
        "type": "gain LightGBM, normalisé (mesure seulement)",
        "valeurs": {M2_FEATURES[i]: r4(raw[i]) for i in order},
    }
    metrics["modele"] = {"taille_mo": round(size, 2), "versionne": size < MAX_MODEL_MB}

    ho = metrics["gabarits_mis_de_cote"]
    metrics["objectif_L1"] = {
        "indicateurs": "top-1 >= 0,70 et Spearman global >= 0,7 sur les 6 gabarits mis de côté",
        "m2_top1": ho["m2"]["top1"],
        "m2_spearman_global": ho["m2"]["spearman_global"],
        "atteint_top1": (ho["m2"]["top1"] or 0) >= 0.70,
        "atteint_spearman": (ho["m2"]["spearman_global"] or 0) >= 0.7,
        "regle_dba_top1": ho["regle_dba"]["top1"],
        "regle_dba_spearman_global": ho["regle_dba"]["spearman_global"],
        "m2_superieur_a_la_regle_top1": (ho["m2"]["top1"] or 0) > (ho["regle_dba"]["top1"] or 0),
        "hasard_top1": ho["hasard"]["top1"],
    }
    if models_dir is not None:
        models_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, models_dir / "m2.joblib")
    return ordered(metrics), grid_df, timings


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--features", type=Path, default=ROOT / "data" / "d2" / "pairs_features.csv")
    ap.add_argument("--check", type=Path, default=ROOT / "results" / "d2_features_check.json")
    ap.add_argument("--models", type=Path, default=ROOT / "models")
    ap.add_argument("--results", type=Path, default=ROOT / "results")
    ap.add_argument(
        "--contexte-seul",
        action="store_true",
        help="sans entraînement : ajoute à m2_metrics.json existant les métriques tirées des "
        "données seules (rappel top-3 du hasard, nombre de candidats par requête)",
    )
    args = ap.parse_args()
    if args.contexte_seul:
        path = args.results / "m2_metrics.json"
        metrics = add_context(
            json.loads(path.read_text(encoding="utf-8")), pd.read_csv(args.features)
        )
        path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("hasard (mis de côté) :", metrics["gabarits_mis_de_cote"]["hasard"])
        print("contexte (mis de côté) :", metrics["contexte_mis_de_cote"])
        return 0

    t0 = time.perf_counter()
    df = pd.read_csv(args.features)
    check = json.loads(args.check.read_text(encoding="utf-8")) if args.check.exists() else None
    metrics, grid, timings = run(df, GRID, N_SPLITS, args.models, check)
    if not metrics["modele"]["versionne"]:
        print(f"ATTENTION : models/m2.joblib dépasse {MAX_MODEL_MB} Mo : ne pas le versionner")
    args.results.mkdir(parents=True, exist_ok=True)
    (args.results / "m2_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    grid.to_csv(args.results / "m2_cv_search.csv", index=False, lineterminator="\n")
    timings["total_s"] = time.perf_counter() - t0

    cv = metrics["validation_croisee"]["m2"]
    print(f"m2 : {cv['parametres']} | top-1 CV {cv['top1']} | Spearman CV {cv['spearman_global']}")
    print("objectif L1 :", metrics["objectif_L1"])
    print("durées (s) :", {k: round(v, 1) for k, v in timings.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
