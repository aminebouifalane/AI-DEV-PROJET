"""T4 : prototype en script du futur agent (sans modèle, diagnostic par règles).

1. Top 5 des requêtes les plus coûteuses de pg_stat_statements (rôle readonly_user, DB_URL).
2. Pour 3 d'entre elles : exemplaire exécutable lu dans data/workload/queries.jsonl, puis
   EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) dans une transaction annulée ; sans exemplaire,
   plan estimé par EXPLAIN (GENERIC_PLAN, FORMAT JSON) (livrable 1, 1.8, point 1).
3. Caractéristiques du plan (src/features.py) et cause trouvée par règles (src/rules.py).

Lecture seule : connexion avec readonly_user, aucune écriture possible (T1).

Usage : python prototype.py [--top 5] [--analyze 3] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict

from src.features import extract_features
from src.rules import diagnose

ROOT = Path(__file__).resolve().parent
QUERIES_JSONL = ROOT / "data" / "workload" / "queries.jsonl"

# Les EXPLAIN lancés par l'agent sont eux-mêmes enregistrés par pg_stat_statements
# (commandes utilitaires) : on les exclut du classement, ainsi que les requêtes de supervision.
TOP_SQL = """
SELECT s.queryid, s.calls,
       s.total_exec_time AS total_ms,
       s.mean_exec_time AS mean_ms,
       100 * s.total_exec_time / nullif(sum(s.total_exec_time) OVER (), 0) AS share_pct,
       s.query
FROM pg_stat_statements s
JOIN pg_database d ON d.oid = s.dbid
WHERE d.datname = current_database()
  AND s.toplevel
  AND s.calls > 0
  AND s.query !~* '^\\s*explain'
  AND s.query NOT ILIKE '%%pg_stat_statements%%'
ORDER BY s.total_exec_time DESC
LIMIT %s
"""


def load_examples(dbname: str) -> dict[int, dict]:
    """queryid -> entrée de queries.jsonl (exemplaire avec vraies valeurs) pour cette base."""
    if not QUERIES_JSONL.is_file():
        return {}
    examples = {}
    for line in QUERIES_JSONL.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            if entry["db"] == dbname:
                examples[entry["queryid"]] = entry
    return examples


def top_queries(conn: psycopg.Connection, n: int) -> list[dict]:
    cur = conn.execute(TOP_SQL, (n,))
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def get_plan(conn: psycopg.Connection, sql: str, analyze: bool) -> list:
    options = "ANALYZE, BUFFERS, FORMAT JSON" if analyze else "GENERIC_PLAN, FORMAT JSON"
    # Transaction annulée dans tous les cas : rien de ce que fait EXPLAIN ANALYZE n'est conservé.
    with conn.transaction(force_rollback=True):
        (plan,) = conn.execute(f"EXPLAIN ({options}) {sql}").fetchone()
    return json.loads(plan) if isinstance(plan, str) else plan


def short(sql: str, width: int = 60) -> str:
    text = " ".join(sql.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def analyse(conn: psycopg.Connection, q: dict, examples: dict[int, dict]) -> dict:
    example = examples.get(q["queryid"])
    if example:
        sql, analyze = example["sql"], True
        source = f"exemplaire {example['query_name']} de queries.jsonl, EXPLAIN ANALYZE"
    else:
        sql, analyze = q["query"], False
        source = "texte normalisé, EXPLAIN (GENERIC_PLAN) sans exécution"
    try:
        plan = get_plan(conn, sql, analyze=analyze)
    except psycopg.Error as exc:
        return {
            "queryid": q["queryid"],
            "query_name": example["query_name"] if example else None,
            "source": source,
            "features": {},
            "cause": "non_analysee",
            "justification": f"EXPLAIN impossible : {str(exc).splitlines()[0]}",
        }
    features = extract_features(plan)
    label, reason = diagnose(features)
    return {
        "queryid": q["queryid"],
        "query_name": example["query_name"] if example else None,
        "source": source,
        "features": features,
        "cause": label,
        "justification": reason,
    }


def print_report(top: list[dict], results: list[dict], dbname: str) -> None:
    print(f"== Top {len(top)} des requêtes les plus coûteuses (base {dbname}, lecture seule)")
    print(f"{'rang':>4}  {'appels':>6}  {'moyen (ms)':>11}  {'part':>6}  requête")
    for i, q in enumerate(top, 1):
        print(
            f"{i:>4}  {q['calls']:>6}  {q['mean_ms']:>11.1f}  {float(q['share_pct'] or 0):>5.1f}%"
            f"  {short(q['query'])}"
        )
    for r in results:
        name = r["query_name"] or f"queryid {r['queryid']}"
        print(f"\n== {name} ({r['source']})")
        for key, value in r["features"].items():
            shown = "—" if value is None else f"{value:,.2f}".replace(",", " ")
            print(f"   {key:<30} {shown:>18}")
        print(f"   → cause (règles) : {r['cause']}")
        print(f"     {r['justification']}")


def main() -> int:
    # Sortie redirigée sous Windows : forcer UTF-8 (sinon cp1252 refuse « → »).
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--top", type=int, default=5, help="nombre de requêtes du classement")
    parser.add_argument("--analyze", type=int, default=3, help="nombre de requêtes analysées")
    parser.add_argument("--json", action="store_true", help="sortie JSON au lieu du rapport")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    db_url = os.getenv("DB_URL")
    if not db_url:
        print("ERREUR : DB_URL absent (copier .env.example en .env)", file=sys.stderr)
        return 1
    dbname = conninfo_to_dict(db_url).get("dbname") or "tpch"

    with psycopg.connect(db_url, autocommit=True) as conn:
        top = top_queries(conn, args.top)
        if not top:
            print("pg_stat_statements est vide : lancer scripts/run_workload.py", file=sys.stderr)
            return 1
        examples = load_examples(dbname)
        results = [analyse(conn, q, examples) for q in top[: args.analyze]]

    if args.json:
        report = {"top": top, "results": results}
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        print_report(top, results, dbname)
    return 0


if __name__ == "__main__":
    sys.exit(main())
