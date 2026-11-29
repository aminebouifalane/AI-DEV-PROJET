"""T2 : charge les fichiers TPC-H (.tbl) dans PostgreSQL.

Pour chaque facteur d'échelle :
  1. recrée les 8 tables vides (scripts/sql/tpch_schema.sql) ;
  2. charge chaque fichier data/raw/<sf>/<table>.tbl avec COPY ;
  3. ajoute les clés primaires et étrangères (scripts/sql/tpch_constraints.sql) ;
  4. lance ANALYZE et vérifie le nombre de lignes de chaque table.

Connexion : DB_ADMIN_URL du fichier .env (compte postgres).
  facteur 0,1 -> base TPCH_SF01_DB (tpch_sf01)
  facteur 1   -> base de DB_ADMIN_URL (tpch)

Usage : python scripts/load_tpch.py              (les deux facteurs)
        python scripts/load_tpch.py --scale 0.1  (un seul facteur)
"""

import argparse
import os
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

RACINE = Path(__file__).resolve().parent.parent
SQL_DIR = RACINE / "scripts" / "sql"
RAW_DIR = RACINE / "data" / "raw"

TABLES = ["region", "nation", "part", "supplier", "partsupp", "customer", "orders", "lineitem"]

# Nombre de lignes produit par dbgen 2.13.0 (fixe : dbgen est déterministe).
LIGNES_ATTENDUES = {
    "0.1": {
        "region": 5,
        "nation": 25,
        "part": 20_000,
        "supplier": 1_000,
        "partsupp": 80_000,
        "customer": 15_000,
        "orders": 150_000,
        "lineitem": 600_572,
    },
    "1": {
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

TAILLE_BLOC = 1 << 20  # 1 Mo lu à la fois : le fichier n'est jamais chargé en mémoire


def cibles() -> dict[str, tuple[str, str]]:
    """Facteur -> (dossier des .tbl, nom de la base)."""
    admin_url = os.environ["DB_ADMIN_URL"]
    base_sf1 = conninfo_to_dict(admin_url).get("dbname", "tpch")
    base_sf01 = os.getenv("TPCH_SF01_DB", "tpch_sf01")
    return {"0.1": ("sf01", base_sf01), "1": ("sf1", base_sf1)}


def charger(scale: str) -> None:
    dossier, base = cibles()[scale]
    src = RAW_DIR / dossier
    manquants = [t for t in TABLES if not (src / f"{t}.tbl").is_file()]
    if manquants:
        sys.exit(f"Fichiers absents dans {src} : {manquants}. Lancer scripts/generate_tpch.sh")

    url = make_conninfo(os.environ["DB_ADMIN_URL"], dbname=base)
    print(f"== Facteur {scale} -> base {base}")
    debut = time.perf_counter()

    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SET maintenance_work_mem = '512MB'")  # construction des clés plus rapide
        conn.execute((SQL_DIR / "tpch_schema.sql").read_text(encoding="utf-8"))

        for table in TABLES:
            t0 = time.perf_counter()
            with conn.cursor() as cur, open(src / f"{table}.tbl", "rb") as f:
                with cur.copy(f"COPY {table} FROM STDIN WITH (FORMAT text, DELIMITER '|')") as cp:
                    while bloc := f.read(TAILLE_BLOC):
                        cp.write(bloc)
            print(f"   COPY {table:<9} {time.perf_counter() - t0:6.1f} s")

        t0 = time.perf_counter()
        conn.execute((SQL_DIR / "tpch_constraints.sql").read_text(encoding="utf-8"))
        print(f"   clés primaires et étrangères {time.perf_counter() - t0:6.1f} s")

        conn.execute("ANALYZE")

        erreurs = []
        for table in TABLES:
            n = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            attendu = LIGNES_ATTENDUES[scale][table]
            etat = "ok" if n == attendu else f"ERREUR (attendu {attendu})"
            print(f"   {table:<9} {n:>10,} lignes  {etat}".replace(",", " "))
            if n != attendu:
                erreurs.append(table)

    print(f"   terminé en {time.perf_counter() - debut:.0f} s")
    if erreurs:
        sys.exit(f"Nombre de lignes incorrect pour : {erreurs}")


def main() -> None:
    load_dotenv(RACINE / ".env")
    parser = argparse.ArgumentParser(description="Charge TPC-H dans PostgreSQL (T2).")
    parser.add_argument("--scale", choices=["0.1", "1"], help="un seul facteur (défaut : les deux)")
    args = parser.parse_args()
    for scale in [args.scale] if args.scale else ["0.1", "1"]:
        charger(scale)


if __name__ == "__main__":
    main()
