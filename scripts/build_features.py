"""T6 : caractéristiques de D1 (data/d1/plans_features.csv) et échantillon versionné.

Pour chaque ligne de data/d1/plans_meta.csv :
- est_* calculées sur le plan ESTIMÉ (data/d1/plans_est/<plan_id>.json, EXPLAIN seul), c'est-à-dire
  exactement ce que reçoivent M1-est et M3 en production ;
- act_* calculées sur le plan MESURÉ (data/d1/plans/<plan_id>.json, EXPLAIN ANALYZE).
Contrôle : les est_* recalculées sur le plan mesuré doivent être identiques (même plan choisi).

Échec (code 1) au moindre plan absent, plan non exécuté ou valeur manquante / non finie.
Écrit aussi data/sample/training/plans_features_sample.csv : 20 lignes par classe, graine fixe.

    .venv/Scripts/python scripts/build_features.py
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.features import ACT_FEATURES, EST_FEATURES, act_features, est_features  # noqa: E402

META_COLUMNS = ["plan_id", "template_id", "scale", "label", "exec_time_ms"]
SAMPLE_PER_CLASS = 20
SEED = 42


def _load(path: Path) -> list | dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build(d1: Path) -> tuple[pd.DataFrame, list[str]]:
    meta = pd.read_csv(d1 / "plans_meta.csv")
    rows, errors = [], []
    for r in meta.itertuples(index=False):
        measured_path = d1 / "plans" / f"{r.plan_id}.json"
        estimated_path = ROOT / r.plan_estime_path
        if not measured_path.exists() or not estimated_path.exists():
            errors.append(f"{r.plan_id} : plan absent")
            continue
        measured, estimated = _load(measured_path), _load(estimated_path)
        est = est_features(estimated)
        act = act_features(measured)
        if not act:
            errors.append(f"{r.plan_id} : plan mesuré sans ANALYZE")
            continue
        if est_features(measured) != est:
            errors.append(f"{r.plan_id} : est_* différentes entre plan estimé et plan mesuré")
        rows.append({c: getattr(r, c) for c in META_COLUMNS} | est | act)
    df = pd.DataFrame(rows, columns=META_COLUMNS + EST_FEATURES + ACT_FEATURES)
    for c in EST_FEATURES + ACT_FEATURES:
        bad = df[c].isna() | ~df[c].map(lambda v: isinstance(v, float) and math.isfinite(v))
        errors += [f"{pid} : {c} manquante ou non finie" for pid in df.loc[bad, "plan_id"]]
    return df, errors


def sample(df: pd.DataFrame) -> pd.DataFrame:
    return (
        df.groupby("label", group_keys=False)
        .sample(n=SAMPLE_PER_CLASS, random_state=SEED)
        .sort_values("plan_id")
        .reset_index(drop=True)
    )


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--d1", type=Path, default=ROOT / "data" / "d1")
    parser.add_argument(
        "--sample-out",
        type=Path,
        default=ROOT / "data" / "sample" / "training" / "plans_features_sample.csv",
    )
    args = parser.parse_args()

    df, errors = build(args.d1)
    if errors:
        print(f"ÉCHEC : {len(errors)} problème(s)", *errors[:20], sep="\n  ")
        return 1
    out = args.d1 / "plans_features.csv"
    df.to_csv(out, index=False, lineterminator="\n")
    sample(df).to_csv(args.sample_out, index=False, lineterminator="\n")
    n_missing = int(df.isna().sum().sum())
    print(
        f"{out.relative_to(ROOT)} : {len(df)} lignes, {len(EST_FEATURES)} est_* + "
        f"{len(ACT_FEATURES)} act_*, {n_missing} valeur manquante"
    )
    print(f"{args.sample_out.relative_to(ROOT)} : {SAMPLE_PER_CLASS} lignes par classe")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
