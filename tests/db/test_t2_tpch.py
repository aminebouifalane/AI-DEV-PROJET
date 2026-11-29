"""Critères de fin de la tâche T2 : les deux bases TPC-H sont chargées, avec clés
primaires, sans index secondaire, avec des statistiques, et lisibles par readonly_user.

Lancement : docker compose up -d db, puis python -m pytest -m db -v
Sans base joignable, les tests sont ignorés (skip), sauf si REQUIRE_DB=1 (pour la CI).
"""

import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

load_dotenv()

pytestmark = pytest.mark.db

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
DB_ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")
SF01_DB = os.getenv("TPCH_SF01_DB", "tpch_sf01")
SF1_DB = conninfo_to_dict(DB_ADMIN_URL).get("dbname", "tpch")

TABLES = ["region", "nation", "part", "supplier", "partsupp", "customer", "orders", "lineitem"]

# Nombre exact de lignes produit par dbgen 2.13.0.
LIGNES = {
    SF01_DB: {
        "region": 5,
        "nation": 25,
        "part": 20_000,
        "supplier": 1_000,
        "partsupp": 80_000,
        "customer": 15_000,
        "orders": 150_000,
        "lineitem": 600_572,
    },
    SF1_DB: {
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

BASES = [SF01_DB, SF1_DB]


def _connect(url: str, dbname: str) -> psycopg.Connection:
    return psycopg.connect(make_conninfo(url, dbname=dbname), autocommit=True, connect_timeout=3)


def _base_joignable() -> bool:
    try:
        with _connect(DB_ADMIN_URL, SF01_DB):
            return True
    except psycopg.OperationalError:
        return False


if not _base_joignable():
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("Base PostgreSQL injoignable alors que REQUIRE_DB=1", pytrace=False)
    pytest.skip(
        "Base PostgreSQL injoignable : lancer docker compose up -d db", allow_module_level=True
    )


@pytest.mark.parametrize("dbname", BASES)
@pytest.mark.parametrize("table", TABLES)
def test_nombre_de_lignes(dbname, table):
    with _connect(DB_ADMIN_URL, dbname) as conn:
        n = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    assert n == LIGNES[dbname][table]


@pytest.mark.parametrize("dbname", BASES)
def test_une_cle_primaire_par_table(dbname):
    with _connect(DB_ADMIN_URL, dbname) as conn:
        tables_avec_pk = {
            r[0]
            for r in conn.execute(
                """
                SELECT conrelid::regclass::text
                FROM pg_constraint
                WHERE contype = 'p' AND connamespace = 'public'::regnamespace
                """
            )
        }
    assert tables_avec_pk == set(TABLES)


@pytest.mark.parametrize("dbname", BASES)
def test_aucun_index_secondaire(dbname):
    """Seuls les index des clés primaires existent : « index manquant » reste un défaut contrôlé."""
    with _connect(DB_ADMIN_URL, dbname) as conn:
        secondaires = conn.execute(
            """
            SELECT indexrelid::regclass::text
            FROM pg_index i
            JOIN pg_class c ON c.oid = i.indrelid
            WHERE c.relnamespace = 'public'::regnamespace
              AND NOT i.indisprimary
            """
        ).fetchall()
    assert secondaires == []


@pytest.mark.parametrize("dbname", BASES)
def test_statistiques_presentes(dbname):
    """ANALYZE a été lancé : l'optimiseur connaît la taille et la distribution des tables."""
    with _connect(DB_ADMIN_URL, dbname) as conn:
        sans_stats = conn.execute(
            """
            SELECT relname
            FROM pg_stat_user_tables
            WHERE schemaname = 'public'
              AND last_analyze IS NULL AND last_autoanalyze IS NULL
            """
        ).fetchall()
        colonnes_lineitem = conn.execute(
            "SELECT count(*) FROM pg_stats WHERE schemaname = 'public' AND tablename = 'lineitem'"
        ).fetchone()[0]
    assert sans_stats == []
    assert colonnes_lineitem == 16


@pytest.mark.parametrize("dbname", BASES)
def test_readonly_lit_les_tables_tpch(dbname):
    with _connect(DB_URL, dbname) as conn:
        assert conn.execute("SELECT count(*) FROM region").fetchone()[0] == 5
