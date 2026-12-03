"""T15 : contrôle de M3 sur des plans NORMAUX, hors D1 (requêtes de data/workload/queries.jsonl).

M3 a appris sur les plans de D1, obtenus dans la session dégradée de T5. /estimate recevra le
plan normal d'une requête (réglages du serveur). Ce script mesure M3 sur ce cas :
  - session de service (DB_ADMIN_URL) avec les réglages du serveur, sauf :
    pg_stat_statements.track = none, track_utility = off, statement_timeout = 60 s ;
  - pour chaque requête : EXPLAIN (FORMAT JSON) -> estimation de M3 (src/m3.py), puis
    EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) deux fois : la première chauffe le cache, la
    seconde donne le temps mesuré (même protocole pour toutes les requêtes, fixé avant mesure) ;
  - Q17 et Q20 sont exclues à SF 1 (plus de 180 s dans T3) ;
  - work_mem réel du serveur relevé (pg_settings, réglages par rôle et par base) ;
  - pg_stat_statements relevé avant / après : il doit être inchangé.
Résultat rapporté tel quel : aucun seuil, aucun réglage de M3.

Sortie : results/m3_workload_check.json

    .venv/Scripts/python scripts/check_m3_workload.py   # ≈ 10 min, base requise
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.train_m1 import r4  # noqa: E402
from scripts.train_m3 import _core, cost_apply  # noqa: E402
from src.features import est_features  # noqa: E402
from src.m3 import DEFAULT_PATH, estimate, load_m3  # noqa: E402

STATEMENT_TIMEOUT_S = 60
SESSION_OPTIONS = (
    "-c pg_stat_statements.track=none -c pg_stat_statements.track_utility=off "
    f"-c statement_timeout={STATEMENT_TIMEOUT_S}s"
)
SCALES = {"tpch_sf01": 0.1, "tpch": 1.0}
EXCLUDED = {("tpch", "q17"), ("tpch", "q20")}


def connect(admin_url: str, dbname: str) -> psycopg.Connection:
    conn = psycopg.connect(
        make_conninfo(admin_url, dbname=dbname, options=SESSION_OPTIONS), autocommit=True
    )
    conn.prepare_threshold = None
    return conn


def server_settings(conn: psycopg.Connection) -> dict:
    rows = conn.execute(
        "SELECT name, setting, unit, source FROM pg_settings "
        "WHERE name IN ('work_mem', 'max_parallel_workers_per_gather', 'jit', "
        "'shared_buffers', 'random_page_cost') ORDER BY name"
    ).fetchall()
    role_db = conn.execute(
        "SELECT coalesce(r.rolname, '(tous)'), coalesce(d.datname, '(toutes)'), s.setconfig "
        "FROM pg_db_role_setting s LEFT JOIN pg_roles r ON r.oid = s.setrole "
        "LEFT JOIN pg_database d ON d.oid = s.setdatabase ORDER BY 1, 2"
    ).fetchall()
    (session_wm,) = conn.execute("SHOW work_mem").fetchone()
    return {
        "pg_settings": {n: {"valeur": v, "unite": u, "source": s} for n, v, u, s in rows},
        "reglages_par_role_ou_base": [
            {"role": r, "base": d, "reglages": list(c)} for r, d, c in role_db
        ],
        "work_mem_session_de_controle": session_wm,
    }


def pgss_state(conn: psycopg.Connection) -> list:
    (n, calls) = conn.execute(
        "SELECT count(*), coalesce(sum(calls), 0) FROM pg_stat_statements"
    ).fetchone()
    return [int(n), int(calls)]


def explain(conn: psycopg.Connection, options: str, sql: str) -> list:
    (plan,) = conn.execute(f"EXPLAIN ({options}FORMAT JSON) {sql}").fetchone()
    return plan if isinstance(plan, list) else json.loads(plan)


def measure(conn: psycopg.Connection, name: str, db: str, sql: str, bundle: dict) -> dict:
    row: dict = {"requete": name, "base": db, "echelle": SCALES[db]}
    est = explain(conn, "", sql)
    feats = est_features(est)
    pred = estimate(est, bundle)
    row |= {
        "temps_ms_predit": r4(pred["temps_ms"]),
        "bas_ms": r4(pred["bas_ms"]),
        "haut_ms": r4(pred["haut_ms"]),
        "est_total_cost": feats["est_total_cost"],
    }
    times = []
    t0 = time.perf_counter()
    try:
        for _ in range(2):
            plan = explain(conn, "ANALYZE, BUFFERS, ", sql)
            times.append(float(plan[0]["Execution Time"]))
    except psycopg.errors.QueryCanceled:
        row |= {"statut": "délai > 60 s", "temps_ms_mesures": [r4(t) for t in times]}
        return row
    row |= {
        "statut": "ok",
        "temps_ms_chauffe": r4(times[0]),
        "temps_ms": r4(times[1]),
        "meme_plan_que_explain": est_features(plan) == feats,
        "duree_s": round(time.perf_counter() - t0, 1),
    }
    row["dans_fourchette"] = bool(pred["bas_ms"] <= times[1] <= pred["haut_ms"])
    row["rapport_predit_sur_reel"] = r4(pred["temps_ms"] / times[1])
    return row


def summarize(rows: list[dict], bundle: dict, cost_coef: tuple[float, float]) -> dict:
    ok = [r for r in rows if r["statut"] == "ok"]
    df = pd.DataFrame(ok)
    lo, hi = bundle["fourchette_log10"]
    out: dict = {}
    for label, part in [("global", df)] + [
        (f"SF {s:g}", df[df["echelle"] == s]) for s in sorted(df["echelle"].unique())
    ]:
        y = np.log10(part["temps_ms"].to_numpy(dtype=float))
        p = np.log10(part["temps_ms_predit"].to_numpy(dtype=float))
        ref = cost_apply(cost_coef, part)
        out[label] = {
            "m3": _core(y, p, (min(lo, 0.0), max(hi, 0.0))),
            "reference_cout_temps": _core(y, ref, None),
            "temps_reel_ms_min_median_max": [
                r4(part["temps_ms"].min()),
                r4(part["temps_ms"].median()),
                r4(part["temps_ms"].max()),
            ],  # fmt: skip
        }
    return out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--queries", type=Path, default=ROOT / "data" / "workload" / "queries.jsonl")
    ap.add_argument("--model", type=Path, default=DEFAULT_PATH)
    ap.add_argument("--metrics", type=Path, default=ROOT / "results" / "m3_metrics.json")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "m3_workload_check.json")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    admin_url = os.getenv("DB_ADMIN_URL")
    if not admin_url:
        print("ERREUR : DB_ADMIN_URL absent (copier .env.example en .env)", file=sys.stderr)
        return 1
    bundle = load_m3(args.model)
    ref = json.loads(args.metrics.read_text(encoding="utf-8"))["references"]["cout_temps"]
    cost_coef = (ref["pente_exacte"], ref["ordonnee_exacte"])
    queries = [
        json.loads(line)
        for line in args.queries.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    t0 = time.perf_counter()
    settings, before, after, rows = {}, {}, {}, []
    for db in SCALES:
        with connect(admin_url, db) as conn:
            settings[db] = server_settings(conn)
            before[db] = pgss_state(conn)
            for q in queries:
                if q["db"] != db:
                    continue
                if (db, q["query_name"]) in EXCLUDED:
                    rows.append({"requete": q["query_name"], "base": db, "echelle": SCALES[db],
                                 "statut": "exclue (plus de 180 s dans T3)"})  # fmt: skip
                    continue
                row = measure(conn, q["query_name"], db, q["sql"], bundle)
                print(db, row["requete"], row["statut"], row.get("temps_ms"),
                      row.get("temps_ms_predit"), flush=True)  # fmt: skip
                rows.append(row)
            after[db] = pgss_state(conn)

    unchanged = before == after
    report = {
        "description": "T15 : M3 sur les plans normaux des requêtes de queries.jsonl "
        "(réglages du serveur), rapporté sans seuil ni réglage",
        "protocole": {
            "session": f"DB_ADMIN_URL, options : {SESSION_OPTIONS}",
            "mesure": "EXPLAIN seul -> M3 ; puis EXPLAIN (ANALYZE, BUFFERS) deux fois, la "
            "seconde donne le temps (Execution Time, comme exec_time_ms de D1)",
            "exclues": sorted(f"{db}:{q}" for db, q in EXCLUDED),
            "fourchette_log10": bundle["fourchette_log10"],
        },
        "reglages_serveur": settings,
        "pg_stat_statements_avant_apres": {
            "avant": before,
            "apres": after,
            "inchange": unchanged,
        },  # fmt: skip
        "resume": summarize(rows, bundle, cost_coef),
        "requetes": rows,
        "duree_s": round(time.perf_counter() - t0, 1),
    }
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["resume"], ensure_ascii=False, indent=1))
    print("work_mem :", {db: s["pg_settings"]["work_mem"] for db, s in settings.items()})
    print("pg_stat_statements inchangé :", unchanged)
    return 0 if unchanged else 1


if __name__ == "__main__":
    raise SystemExit(main())
