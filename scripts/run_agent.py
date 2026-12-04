"""T10 : lance l'agent sur une requête de queries.jsonl et contrôle qu'il n'a rien modifié.

L'agent utilise DB_URL (readonly_user). Les relevés de contrôle (index réels, reltuples et
relpages, pg_stat_statements) sont faits avant et après avec DB_ADMIN_URL, en
pg_stat_statements.track = none.

    .venv/Scripts/python scripts/run_agent.py q18 --db tpch --out results/t10_q18.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.agent.graph import analyze_sql  # noqa: E402
from src.agent.tools import QUERIES_JSONL  # noqa: E402


def snapshot(conn: psycopg.Connection) -> dict:
    """Ce que l'agent ne doit jamais changer."""
    indexes = conn.execute(
        "SELECT schemaname, indexname, indexdef FROM pg_indexes ORDER BY 1, 2"
    ).fetchall()
    rel = conn.execute(
        "SELECT c.relname, c.reltuples, c.relpages FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'i') ORDER BY 1"
    ).fetchall()
    pgss = conn.execute(
        "SELECT count(*), coalesce(sum(calls), 0) FROM pg_stat_statements s "
        "JOIN pg_database d ON d.oid = s.dbid WHERE d.datname = current_database()"
    ).fetchone()
    return {
        "index": [list(r) for r in indexes],
        "pg_class": [[r[0], float(r[1]), int(r[2])] for r in rel],
        "pg_stat_statements": {"entrees": int(pgss[0]), "appels": int(pgss[1])},
    }


def with_db(url: str, dbname: str) -> str:
    return make_conninfo(url, dbname=dbname)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("query_name", help="nom dans queries.jsonl, par exemple q18")
    ap.add_argument("--db", default="tpch")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    load_dotenv(ROOT / ".env")
    db_url, admin_url = os.environ["DB_URL"], os.environ["DB_ADMIN_URL"]
    entries = [json.loads(x) for x in QUERIES_JSONL.read_text(encoding="utf-8").splitlines() if x]
    entry = next(
        e
        for e in entries
        if e["query_name"].lower() == args.query_name.lower() and e["db"] == args.db
    )

    with psycopg.connect(with_db(admin_url, args.db), autocommit=True) as admin:
        admin.execute("SET pg_stat_statements.track = 'none'")
        before = snapshot(admin)
        with psycopg.connect(with_db(db_url, args.db), autocommit=True) as ro:
            user = ro.execute("SELECT current_user, current_database()").fetchone()
            t0 = time.perf_counter()
            result = analyze_sql(ro, entry["sql"])
            duration = time.perf_counter() - t0
            hypo_left = ro.execute("SELECT count(*) FROM hypopg_list_indexes").fetchone()[0]
        after = snapshot(admin)

    checks = {
        "role": user[0],
        "base": user[1],
        "duree_s": round(duration, 1),
        "index_reels_identiques": before["index"] == after["index"],
        "reltuples_relpages_identiques": before["pg_class"] == after["pg_class"],
        "pg_stat_statements_identique": before["pg_stat_statements"] == after["pg_stat_statements"],
        "pg_stat_statements_avant": before["pg_stat_statements"],
        "pg_stat_statements_apres": after["pg_stat_statements"],
        "index_hypothetiques_restants": int(hypo_left),
    }
    plan = result["plan"]
    plan.pop("json")
    out = {"requete": entry["query_name"], "base": args.db, "controles": checks, **result}
    print("\n".join(result["explication"]))
    d = result["diagnostic"]
    print(f"\ncause {d['cause']} ({d['confiance']:.3f}, {d['modele']}) ; règles : {d['regles']}")
    print("décisives :", [(x["variable"], round(x["contribution"], 2)) for x in d["decisives"]])
    if result["recommandation"]:
        for v in result["recommandation"]["verifies"]:
            m2 = v["gain_predit_m2"]
            m2s = "   –  " if m2 is None else f"{m2:6.1f}"
            print(f"  [{v['origine']:12}] M2 {m2s} | HypoPG {v['gain_pct']:5.1f} % | {v['ddl']}")
    print("contrôles :", checks)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ok = (
        checks["index_reels_identiques"]
        and checks["reltuples_relpages_identiques"]
        and checks["pg_stat_statements_identique"]
        and checks["index_hypothetiques_restants"] == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
