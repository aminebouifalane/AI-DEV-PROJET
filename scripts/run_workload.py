"""T3 : exécute la charge de travail TPC-H et exporte le vrai contenu de pg_stat_statements.

Étapes :
  1. crée la table orders_skew dans tpch_sf01 et tpch si elle n'existe pas (avec
     --recreate-skew, la supprime et la recrée : nouvel OID, donc nouveaux queryid de s01 / s02) ;
  2. remet pg_stat_statements à zéro ;
  3. exécute les 22 requêtes TPC-H et les 2 requêtes sur orders_skew dans les deux bases
     (SF 0,1 : 1 à 5 appels par requête, tirés avec une graine fixe, un seul si l'appel dure
     plus de 30 s ; SF 1 : 1 appel), avec un délai maximal par exécution ;
  4. exporte pg_stat_statements (data/workload/pg_stat_statements.csv et l'échantillon) ;
  5. écrit data/workload/queries.jsonl : un exemplaire exécutable de chaque requête avec son
     queryid (calculé par EXPLAIN VERBOSE, puis vérifié dans pg_stat_statements) ;
  6. enregistre les plans EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) de Q3, Q9 et Q18 (SF 1).

Usage : python scripts/run_workload.py [--timeout 180] [--recreate-skew]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import shutil
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
QUERY_DIR = ROOT / "scripts" / "sql" / "queries"
SKEW_SQL = ROOT / "scripts" / "sql" / "orders_skew.sql"
WORKLOAD_DIR = ROOT / "data" / "workload"
SAMPLE_DIR = ROOT / "data" / "sample"

SEED = 11
MAX_CALLS_SF01 = 5
SLOW_MS = 30_000
PLAN_QUERIES = ["q03", "q09", "q18"]
SAMPLE_ROWS = 100

EXPORT_SQL = """
SELECT s.queryid, d.datname AS db, s.calls,
       round(s.total_exec_time::numeric, 3) AS total_exec_time_ms,
       round(s.mean_exec_time::numeric, 3) AS mean_exec_time_ms,
       s.rows, s.shared_blks_hit, s.shared_blks_read, s.temp_blks_written,
       s.query
FROM pg_stat_statements s
JOIN pg_database d ON d.oid = s.dbid
WHERE d.datname = ANY(%s)
  AND s.toplevel
  AND s.calls > 0
  AND s.query NOT ILIKE '%%pg_stat_statements%%'
ORDER BY s.total_exec_time DESC
"""


def read_queries() -> dict[str, str]:
    """Renvoie {nom: sql}, sans les lignes de commentaire d'en-tête ni le « ; » final."""
    queries = {}
    for path in sorted(QUERY_DIR.glob("*.sql")):
        lines = path.read_text(encoding="utf-8").splitlines()
        while lines and lines[0].startswith("--"):
            lines.pop(0)
        queries[path.stem] = "\n".join(lines).strip().rstrip(";").strip()
    return queries


def call_counts(names: list[str]) -> dict[str, int]:
    """Nombre d'appels par requête sur SF 0,1 : fréquences variées mais reproductibles."""
    rng = random.Random(SEED)
    return {name: rng.randint(1, MAX_CALLS_SF01) for name in names}


def explain_json(conn: psycopg.Connection, options: str, sql: str) -> list:
    (plan,) = conn.execute(f"EXPLAIN ({options}, FORMAT JSON) {sql}").fetchone()
    return json.loads(plan) if isinstance(plan, str) else plan


def query_id(conn: psycopg.Connection, sql: str) -> int:
    """Identifiant calculé par PostgreSQL ; c'est le même que le queryid de pg_stat_statements.

    Calculé avec pg_stat_statements.track = 'none' : sinon, en PostgreSQL 16, la première
    entrée créée pour cette requête garderait le texte « EXPLAIN (VERBOSE…) select … ».
    """
    conn.execute("SET pg_stat_statements.track = 'none'")
    try:
        return int(explain_json(conn, "VERBOSE", sql)[0]["Query Identifier"])
    finally:
        conn.execute("RESET pg_stat_statements.track")


def run_query(conn: psycopg.Connection, sql: str, calls: int, timeout_s: int) -> tuple[str, list]:
    durations = []
    conn.execute(f"SET statement_timeout = '{timeout_s}s'")
    try:
        for _ in range(calls):
            start = time.perf_counter()
            conn.execute(sql).fetchall()
            durations.append((time.perf_counter() - start) * 1000)
            if durations[-1] > SLOW_MS:
                break  # requête lente : un seul appel suffit, pour limiter la durée totale
    except psycopg.errors.QueryCanceled:
        return "timeout", durations
    finally:
        conn.execute("SET statement_timeout = 0")
    return "ok", durations


def prepare_session(conn: psycopg.Connection, track: bool = True) -> None:
    # Les commandes utilitaires (SET, EXPLAIN, CREATE…) de ce script restent hors des statistiques.
    conn.execute("SET pg_stat_statements.track_utility = off")
    if not track:
        # Session de service (export, plans) : rien de ce qu'elle exécute n'est enregistré.
        conn.execute("SET pg_stat_statements.track = 'none'")


def create_orders_skew(conn: psycopg.Connection, recreate: bool = False) -> tuple[bool, float]:
    """Crée orders_skew si elle est absente (ou si recreate) ; renvoie (créée, part déséquilibrée).

    Une table existante est gardée telle quelle : la recréer change son OID, donc les queryid
    de s01 et s02, et désaccorde data/workload/queries.jsonl de pg_stat_statements (issue #40).
    """
    (exists,) = conn.execute("SELECT to_regclass('public.orders_skew') IS NOT NULL").fetchone()
    created = recreate or not exists
    if created:
        conn.execute(SKEW_SQL.read_text(encoding="utf-8"))
        conn.execute("VACUUM (FREEZE, ANALYZE) orders_skew")
    (share,) = conn.execute(
        """
        SELECT avg((o_custkey <= (SELECT greatest(count(*) / 100, 1) FROM customer))::int)
        FROM orders_skew
        """
    ).fetchone()
    return created, float(share)


def write_csv(path: Path, header: list[str], rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timeout", type=int, default=180, help="délai max par exécution (s)")
    parser.add_argument(
        "--recreate-skew",
        action="store_true",
        help="supprimer et recréer orders_skew (change les queryid de s01 et s02)",
    )
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    admin_url = os.getenv("DB_ADMIN_URL")
    if not admin_url:
        print("ERREUR : DB_ADMIN_URL absent (copier .env.example en .env)", file=sys.stderr)
        return 1
    databases = [
        os.getenv("TPCH_SF01_DB", "tpch_sf01"),
        conninfo_to_dict(admin_url).get("dbname") or "tpch",
    ]
    main_db = databases[1]

    queries = read_queries()
    counts = call_counts(list(queries))
    print(f"{len(queries)} requêtes : {', '.join(queries)}")

    entries = []
    for dbname in databases:
        with psycopg.connect(make_conninfo(admin_url, dbname=dbname), autocommit=True) as conn:
            prepare_session(conn, track=False)
            created, share = create_orders_skew(conn, recreate=args.recreate_skew)
            etat = "créée" if created else "existante, conservée"
            print(
                f"== {dbname} : orders_skew {etat}, {share:.1%} des commandes sur 1 % des clients"
            )

    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute("SELECT pg_stat_statements_reset()")
    print("== pg_stat_statements remis à zéro")

    for dbname in databases:
        print(f"== Charge sur {dbname} (délai max {args.timeout} s par exécution)")
        with psycopg.connect(make_conninfo(admin_url, dbname=dbname), autocommit=True) as conn:
            prepare_session(conn)
            for name, sql in queries.items():
                calls = counts[name] if dbname != main_db else 1
                qid = query_id(conn, sql)
                status, durations = run_query(conn, sql, calls, args.timeout)
                mean = sum(durations) / len(durations) if durations else float("nan")
                print(f"   {name}  {status:<7} {len(durations)}/{calls} appel(s)  {mean:10.1f} ms")
                entries.append(
                    {"query_name": name, "db": dbname, "sql": sql, "queryid": qid, "status": status}
                )

    print("== Export de pg_stat_statements")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        prepare_session(conn, track=False)
        cur = conn.execute(EXPORT_SQL, (databases,))
        header = [c.name for c in cur.description]
        rows = cur.fetchall()
    write_csv(WORKLOAD_DIR / "pg_stat_statements.csv", header, rows)
    write_csv(SAMPLE_DIR / "pg_stat_statements_sample.csv", header, rows[:SAMPLE_ROWS])
    print(f"   {len(rows)} lignes exportées")

    exported = {(row[0], row[1]) for row in rows}
    missing = [
        f"{e['query_name']}@{e['db']}"
        for e in entries
        if e["status"] == "ok" and (e["queryid"], e["db"]) not in exported
    ]

    WORKLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with (WORKLOAD_DIR / "queries.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"== {WORKLOAD_DIR.relative_to(ROOT)}/queries.jsonl : {len(entries)} lignes")

    print("== Plans EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) sur", main_db)
    (SAMPLE_DIR / "plans").mkdir(parents=True, exist_ok=True)
    with psycopg.connect(admin_url, autocommit=True) as conn:
        prepare_session(conn, track=False)
        for name in PLAN_QUERIES:
            plan = explain_json(conn, "ANALYZE, BUFFERS", queries[name])
            out = SAMPLE_DIR / "plans" / f"{name}_explain.json"
            out.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"   {out.relative_to(ROOT)} : {plan[0]['Execution Time']:.0f} ms")

    (SAMPLE_DIR / "queries").mkdir(parents=True, exist_ok=True)
    for path in sorted(QUERY_DIR.glob("*.sql")):
        shutil.copyfile(path, SAMPLE_DIR / "queries" / path.name)

    timeouts = [f"{e['query_name']}@{e['db']}" for e in entries if e["status"] == "timeout"]
    if timeouts:
        print(f"Délai dépassé (absentes de pg_stat_statements) : {', '.join(timeouts)}")
    if missing:
        print(f"ÉCHEC : queryid introuvables dans pg_stat_statements : {missing}", file=sys.stderr)
        return 1
    print("OK : charge exécutée, queryid vérifiés, export et plans écrits.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
