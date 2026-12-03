"""T9 : variables de M2 pour chaque paire de D2, calculées sur le plan SANS index.

Pourquoi rejouer les plans : les est_* de D1 viennent de plans obtenus avec work_mem = 64MB et
les défauts provoqués par T5 (SET LOCAL, faux n_distinct), alors que cost_before de D2 a été
mesuré avec les réglages du serveur et les vraies statistiques (generate_d2.py). L'agent verra
ce second plan : M2 doit apprendre sur lui.

Pour chaque requête de D2 (DB_ADMIN_URL, mêmes options de session que generate_d2.py :
pg_stat_statements.track = none, track_utility = off, statement_timeout = 60 s ; aucune écriture,
aucun index hypothétique) :
  EXPLAIN (FORMAT JSON) sql  -> plan sans index, enregistré dans data/d2/plans_before/ ;
  contrôle BLOQUANT : |coût total rejoué - cost_before| / cost_before <= 0,5 %, sinon le
  script échoue sans écrire pairs_features.csv (tolérance décidée par le binôme : depuis T8,
  reltuples a changé pour customer, part et partsupp, cause probable ci-dessous) ;
  variables : est_* du plan + variables du candidat (src/index_features.py).
Les deux bases sont relevées avant et après (index, pg_stats, options de colonnes,
pg_stat_statements) : le script échoue si quelque chose a changé.

Sorties :
  data/d2/pairs_features.csv          (non versionné) une ligne par paire
  data/d2/plans_before/<plan_id>.json (non versionné)
  results/d2_features_check.json      synthèse du contrôle (passage complet)
  data/sample/training/pairs_features_sample.csv : 2 requêtes par gabarit (passage complet)

Usage :
  python scripts/build_d2_features.py --limit 25   # essai, 25 requêtes par échelle
  python scripts/build_d2_features.py
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.generate_d1 import compare, snapshot  # noqa: E402
from scripts.generate_d2 import Stats, connect, node_cost_share, scale_key  # noqa: E402
from src.features import plan_root  # noqa: E402
from src.index_features import M2_FEATURES, pair_features  # noqa: E402

SEED = 9
COST_TOLERANCE_PCT = 0.5  # écart relatif maximal admis entre coût rejoué et cost_before
PROBABLE_CAUSE = (
    "reltuples (et relpages) de customer, part et partsupp sont passés de l'estimation "
    "d'ANALYZE au nombre exact de lignes depuis la génération de D2, sans nouvel ANALYZE : "
    "très probablement les CREATE INDEX des 50 confirmations de T8, qui mettent à jour pg_class "
    "sur place, ce que le ROLLBACK n'annule pas (hypothèse cohérente, non prouvée)"
)
SAMPLE_QUERIES_PER_TEMPLATE = 2

ID_COLUMNS = ["pair_id", "plan_id", "template_id", "scale", "label", "table", "columns"]
# Entrées de la règle de référence (docs/t9-regle-reference.md), toutes connues avant HypoPG.
RULE_COLUMNS = ["node_cost_share", "column_position", "n_distinct"]
TARGET = "gain_pct"
OUTPUT_COLUMNS = ID_COLUMNS + RULE_COLUMNS + [TARGET] + M2_FEATURES
# Seules colonnes d'une paire de D2 lues pour calculer les variables.
INPUT_KEYS = ("table", "columns")


def build_pair_rows(pairs: list[dict], plan, sql: str, stats, meta: dict) -> list[dict]:
    """Lignes de sortie des paires d'une requête. Les variables ne dépendent que du plan sans
    index, du SQL, des statistiques et de (table, colonnes) : jamais de cost_after ni du gain."""
    rows = []
    for pair in pairs:
        table, columns = (pair[k] for k in INPUT_KEYS)
        feats = pair_features(plan, sql, table, tuple(columns.split(",")), stats)
        rows.append(
            {
                "pair_id": pair["pair_id"],
                "plan_id": pair["plan_id"],
                "template_id": pair["template_id"],
                "scale": meta["scale"],
                "label": meta["label"],
                "table": table,
                "columns": columns,
                **{c: pair[c] for c in RULE_COLUMNS},
                TARGET: pair[TARGET],  # cible : copiée, jamais lue par pair_features
                **{f: round(feats[f], 6) for f in M2_FEATURES},
            }
        )
    return rows


def replay(admin_url, dbs, by_plan: dict, meta: dict, plans_dir: Path) -> tuple[list, list, dict]:
    rows, gaps = [], []
    info = {"n_requetes": 0, "n_paires": 0, "node_cost_share_differents": 0,
            "n_distinct_differents": 0, "duree_s": {}, "ecart_max_pct": {}}  # fmt: skip
    plans_dir.mkdir(parents=True, exist_ok=True)
    for scale in (0.1, 1.0):
        plan_ids = sorted(p for p in by_plan if scale_key(meta[p]["scale"]) == scale)
        if not plan_ids:
            continue
        t0 = time.perf_counter()
        with connect(admin_url, dbs[scale]) as conn:
            stats = Stats(conn)
            for i, plan_id in enumerate(plan_ids, 1):
                sql = meta[plan_id]["sql"]
                (plan,) = conn.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchone()
                (plans_dir / f"{plan_id}.json").write_text(json.dumps(plan), encoding="utf-8")
                pairs = by_plan[plan_id]
                cost = round(float(plan_root(plan)["Total Cost"]), 2)
                before = float(pairs[0]["cost_before"])
                gap_pct = abs(cost - before) / before * 100
                key = f"SF {scale:g}"
                info["ecart_max_pct"][key] = max(info["ecart_max_pct"].get(key, 0.0), gap_pct)
                if gap_pct > COST_TOLERANCE_PCT:
                    gaps.append({"plan_id": plan_id, "cost_before": before, "cout_rejoue": cost})
                for pair in pairs:
                    share = node_cost_share(plan, pair["table"])
                    if abs(share - float(pair["node_cost_share"])) > 1e-4:
                        info["node_cost_share_differents"] += 1
                    nd, _ = stats.column(pair["table"], pair["columns"].split(",")[0])
                    if nd is None or abs(float(nd) - float(pair["n_distinct"])) > 0.5:
                        info["n_distinct_differents"] += 1
                rows += build_pair_rows(pairs, plan, sql, stats, meta[plan_id])
                info["n_requetes"] += 1
                info["n_paires"] += len(pairs)
                if i % 500 == 0 or i == len(plan_ids):
                    print(f"  sf {scale:g} : {i}/{len(plan_ids)} requêtes "
                          f"({time.perf_counter() - t0:.0f} s)", flush=True)  # fmt: skip
        info["duree_s"][f"sf {scale:g}"] = round(time.perf_counter() - t0, 1)
    return rows, gaps, info


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def sample_rows(rows: list[dict]) -> list[dict]:
    """Toutes les paires de 2 requêtes tirées par gabarit (graine fixe)."""
    by_t: dict[str, set] = defaultdict(set)
    for r in rows:
        by_t[r["template_id"]].add(r["plan_id"])
    rng = random.Random(SEED)
    keep = set()
    for tid in sorted(by_t):
        ids = sorted(by_t[tid])
        keep |= set(rng.sample(ids, min(SAMPLE_QUERIES_PER_TEMPLATE, len(ids))))
    return [r for r in rows if r["plan_id"] in keep]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, help="essai : N requêtes par échelle")
    ap.add_argument("--out", type=Path, help="dossier de sortie (défaut : data/d2)")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    admin_url = os.getenv("DB_ADMIN_URL")
    if not admin_url:
        print("ERREUR : DB_ADMIN_URL absent (copier .env.example en .env)", file=sys.stderr)
        return 1
    dbs = {0.1: os.getenv("TPCH_SF01_DB", "tpch_sf01"),
           1.0: conninfo_to_dict(admin_url).get("dbname") or "tpch"}  # fmt: skip
    pilot = args.limit is not None
    out = (args.out or ROOT / "data" / "d2" / ("pilot_t9" if pilot else "")).resolve()

    with (ROOT / "data" / "d2" / "index_gains.csv").open(encoding="utf-8", newline="") as f:
        gains = list(csv.DictReader(f))
    with (ROOT / "data" / "d1" / "plans_meta.csv").open(encoding="utf-8", newline="") as f:
        meta = {r["plan_id"]: r for r in csv.DictReader(f)}
    by_plan: dict[str, list[dict]] = defaultdict(list)
    for g in gains:
        by_plan[g["plan_id"]].append(g)
    if pilot:
        kept = []
        for scale in (0.1, 1.0):
            ids = sorted(p for p in by_plan if scale_key(meta[p]["scale"]) == scale)
            kept += random.Random(SEED).sample(ids, min(args.limit, len(ids)))
        by_plan = {p: by_plan[p] for p in kept}

    before = snapshot(admin_url, dbs)
    t0 = time.perf_counter()
    rows, gaps, info = replay(admin_url, dbs, by_plan, meta, out / "plans_before")
    info["duree_totale_s"] = round(time.perf_counter() - t0, 1)
    problems = compare(before, snapshot(admin_url, dbs))

    check = {
        "controle": "|coût total du plan rejoué - cost_before de D2| / cost_before <= "
        f"{COST_TOLERANCE_PCT} % pour chaque requête (bloquant)",
        "tolerance_relative_pct": COST_TOLERANCE_PCT,
        "requetes_verifiees": info["n_requetes"],
        "ecart_relatif_max_pct_par_echelle": {
            k: round(v, 3) for k, v in info["ecart_max_pct"].items()
        },
        "cause_probable_des_ecarts": PROBABLE_CAUSE,
        "paires": info["n_paires"],
        "ecarts": len(gaps),
        "exemples_ecarts": gaps[:10],
        "information": {
            "node_cost_share_differents_de_D2": info["node_cost_share_differents"],
            "n_distinct_col1_differents_de_D2": info["n_distinct_differents"],
        },
        "base_inchangee": not problems,
    }
    print(json.dumps(check, ensure_ascii=False, indent=2))
    print("Durées (s) :", info["duree_s"], "total", info["duree_totale_s"])
    if problems:
        print("ERREUR : la base a changé :", *problems, sep="\n  ")
        return 1
    if gaps:
        print(f"ERREUR : {len(gaps)} requête(s) dont le plan rejoué n'a pas le coût de D2 : "
              "pairs_features.csv n'est pas écrit.")  # fmt: skip
        return 1

    write_csv(out / "pairs_features.csv", rows)
    print("Écrit :", out / "pairs_features.csv", f"({len(rows)} paires)")
    if not pilot:
        (ROOT / "results" / "d2_features_check.json").write_text(
            json.dumps(check, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        path = ROOT / "data" / "sample" / "training" / "pairs_features_sample.csv"
        write_csv(path, sorted(sample_rows(rows), key=lambda r: r["pair_id"]))
        print("Échantillon :", path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
