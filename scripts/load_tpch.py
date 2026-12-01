"""T2 : charge les fichiers TPC-H générés par generate_tpch.sh dans PostgreSQL.

    data/raw/sf01/*.tbl -> base TPCH_SF01_DB (tpch_sf01), facteur d'échelle 0,1
    data/raw/sf1/*.tbl  -> base de DB_ADMIN_URL (tpch), facteur d'échelle 1

Étapes pour chaque base : (re)création des 8 tables, COPY par blocs de 1 Mo, clés primaires,
VACUUM (FREEZE, ANALYZE), puis vérification du nombre exact de lignes et de l'absence
d'index secondaire. Le script échoue (code 1) au moindre écart.

Usage : python scripts/load_tpch.py [--scale sf01|sf1|all]
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
SQL_DIR = ROOT / "scripts" / "sql"
BLOCK_SIZE = 1024 * 1024

# Ordre de chargement : petites tables d'abord.
TABLES = ["region", "nation", "part", "supplier", "partsupp", "customer", "orders", "lineitem"]

# Volumes produits par dbgen 2.14.0 (spécification TPC-H, section 4.2.5).
EXPECTED_ROWS = {
    "sf01": {
        "region": 5,
        "nation": 25,
        "part": 20_000,
        "supplier": 1_000,
        "partsupp": 80_000,
        "customer": 15_000,
        "orders": 150_000,
        "lineitem": 600_572,
    },
    "sf1": {
        "region": 5,
        "nation": 25,
        "part": 200_000,
        "supplier": 10_000,
        "partsupp": 800_000,
        "customer": 150_000,
        "orders": 1_500_000,
        "lineitem": 6_001_215,
    },
}


def target_databases(admin_url: str) -> dict[str, str]:
    """Associe chaque facteur d'échelle à sa base."""
    return {
        "sf01": os.getenv("TPCH_SF01_DB", "tpch_sf01"),
        "sf1": conninfo_to_dict(admin_url).get("dbname") or "tpch",
    }


def copy_table(conn: psycopg.Connection, table: str, path: Path) -> None:
    with conn.transaction(), conn.cursor() as cur:
        with cur.copy(f"COPY {table} FROM STDIN (FORMAT text, DELIMITER '|')") as copy:
            with path.open("rb") as f:
                while block := f.read(BLOCK_SIZE):
                    copy.write(block)


def check(conn: psycopg.Connection, scale: str) -> list[str]:
    """Renvoie la liste des écarts constatés (vide si tout est conforme)."""
    errors = []
    for table, expected in EXPECTED_ROWS[scale].items():
        (count,) = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        status = "OK " if count == expected else "ERR"
        print(f"   {status} {table:<9} {count:>10,} lignes (attendu {expected:,})")
        if count != expected:
            errors.append(f"{table} : {count} lignes au lieu de {expected}")

    (n_secondary,) = conn.execute(
        """
        SELECT count(*)
        FROM pg_index i
        JOIN pg_class c ON c.oid = i.indrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relname = ANY(%s) AND NOT i.indisprimary
        """,
        (TABLES,),
    ).fetchone()
    if n_secondary:
        errors.append(f"{n_secondary} index secondaire(s) présent(s)")
    return errors


def load(admin_url: str, scale: str, dbname: str) -> list[str]:
    src = RAW_DIR / scale
    missing = [t for t in TABLES if not (src / f"{t}.tbl").is_file()]
    if missing:
        return [f"fichiers absents dans {src} : {missing} (lancer scripts/generate_tpch.sh)"]

    print(f"== {scale} -> base {dbname}")
    url = make_conninfo(admin_url, dbname=dbname)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SET maintenance_work_mem = '512MB'")
        conn.execute((SQL_DIR / "tpch_schema.sql").read_text(encoding="utf-8"))

        for table in TABLES:
            start = time.perf_counter()
            copy_table(conn, table, src / f"{table}.tbl")
            print(f"   COPY {table:<9} {time.perf_counter() - start:6.1f} s")

        start = time.perf_counter()
        conn.execute((SQL_DIR / "tpch_constraints.sql").read_text(encoding="utf-8"))
        print(f"   clés primaires   {time.perf_counter() - start:6.1f} s")

        start = time.perf_counter()
        # FREEZE fige l'état des pages : l'autovacuum ne modifiera pas les plans plus tard.
        conn.execute(f"VACUUM (FREEZE, ANALYZE) {', '.join(TABLES)}")
        print(f"   VACUUM ANALYZE   {time.perf_counter() - start:6.1f} s")

        return check(conn, scale)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scale", choices=["sf01", "sf1", "all"], default="all")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    admin_url = os.getenv("DB_ADMIN_URL")
    if not admin_url:
        print("ERREUR : DB_ADMIN_URL absent (copier .env.example en .env)", file=sys.stderr)
        return 1

    databases = target_databases(admin_url)
    scales = ["sf01", "sf1"] if args.scale == "all" else [args.scale]
    errors = []
    for scale in scales:
        start = time.perf_counter()
        errors += [f"{scale} : {e}" for e in load(admin_url, scale, databases[scale])]
        print(f"   total {scale} : {time.perf_counter() - start:.0f} s")

    if errors:
        print("ÉCHEC :", *errors, sep="\n - ", file=sys.stderr)
        return 1
    print("OK : volumes exacts, clés primaires seules, statistiques à jour.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
