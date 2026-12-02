"""Critères de fin de la tâche T2 : bases TPC-H chargées aux facteurs 0,1 et 1.

- nombre exact de lignes dans les 8 tables des deux bases ;
- un seul index par table, celui de la clé primaire (aucun index secondaire) ;
- statistiques de l'optimiseur présentes (ANALYZE fait) ;
- tables lisibles par readonly_user.

Lancement : python scripts/load_tpch.py,
puis REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest -m tpch -v
Base injoignable : ignorés, sauf si REQUIRE_DB=1. Tables absentes : ignorés, sauf si REQUIRE_TPCH=1.
"""

import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

load_dotenv()

pytestmark = [pytest.mark.db, pytest.mark.tpch]

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
DB_ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")
SF01_DB = os.getenv("TPCH_SF01_DB", "tpch_sf01")
MAIN_DB = conninfo_to_dict(DB_ADMIN_URL).get("dbname", "tpch")

TABLES = ["region", "nation", "part", "supplier", "partsupp", "customer", "orders", "lineitem"]

# Valeurs de la spécification TPC-H (section 4.2.5), écrites indépendamment de load_tpch.py.
EXPECTED = {
    SF01_DB: dict(
        zip(TABLES, [5, 25, 20_000, 1_000, 80_000, 15_000, 150_000, 600_572], strict=True)
    ),
    MAIN_DB: dict(
        zip(TABLES, [5, 25, 200_000, 10_000, 800_000, 150_000, 1_500_000, 6_001_215], strict=True)
    ),
}

PRIMARY_KEYS = {
    "region": ["r_regionkey"],
    "nation": ["n_nationkey"],
    "part": ["p_partkey"],
    "supplier": ["s_suppkey"],
    "partsupp": ["ps_partkey", "ps_suppkey"],
    "customer": ["c_custkey"],
    "orders": ["o_orderkey"],
    "lineitem": ["l_orderkey", "l_linenumber"],
}


def _connect(url: str, dbname: str) -> psycopg.Connection:
    conn = psycopg.connect(make_conninfo(url, dbname=dbname), autocommit=True, connect_timeout=3)
    if url == DB_ADMIN_URL:
        # Les count(*) des tests ne doivent pas entrer dans le classement de pg_stat_statements
        # que lit l'agent (réglage réservé au super-utilisateur, donc à la connexion admin).
        conn.execute("SET pg_stat_statements.track = 'none'")
    return conn


def _tables_chargees() -> bool | None:
    """None si la base est injoignable, sinon True si lineitem existe dans les deux bases."""
    try:
        for dbname in (MAIN_DB, SF01_DB):
            with _connect(DB_ADMIN_URL, dbname) as conn:
                if conn.execute("SELECT to_regclass('public.lineitem')").fetchone()[0] is None:
                    return False
        return True
    except psycopg.OperationalError:
        return None


_etat = _tables_chargees()
if _etat is None:
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("Base PostgreSQL injoignable alors que REQUIRE_DB=1", pytrace=False)
    pytest.skip("Base injoignable : lancer docker compose up -d db", allow_module_level=True)
if _etat is False:
    if os.getenv("REQUIRE_TPCH") == "1":
        pytest.fail("Tables TPC-H absentes alors que REQUIRE_TPCH=1", pytrace=False)
    pytest.skip("TPC-H non chargé : lancer scripts/load_tpch.py", allow_module_level=True)


@pytest.fixture(scope="module", params=[MAIN_DB, SF01_DB])
def admin(request):
    with _connect(DB_ADMIN_URL, request.param) as conn:
        yield request.param, conn


def test_nombre_exact_de_lignes(admin):
    dbname, conn = admin
    obtenu = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}
    assert obtenu == EXPECTED[dbname]


def test_seuls_index_les_cles_primaires(admin):
    _, conn = admin
    rows = conn.execute(
        """
        SELECT c.relname, i.indisprimary,
               array_agg(a.attname ORDER BY k.ord) AS colonnes
        FROM pg_index i
        JOIN pg_class c ON c.oid = i.indrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
        WHERE n.nspname = 'public' AND c.relname = ANY(%s)
        GROUP BY c.relname, i.indexrelid, i.indisprimary
        """,
        (TABLES,),
    ).fetchall()
    assert all(primary for _, primary, _ in rows), "index secondaire trouvé"
    assert {table: cols for table, _, cols in rows} == PRIMARY_KEYS


def test_statistiques_presentes(admin):
    _, conn = admin
    for table in TABLES:
        (n,) = conn.execute(
            "SELECT count(*) FROM pg_stats WHERE schemaname = 'public' AND tablename = %s",
            (table,),
        ).fetchone()
        assert n > 0, f"pas de statistiques pour {table} : ANALYZE non fait"


@pytest.mark.parametrize("dbname", [MAIN_DB, SF01_DB])
def test_lecture_par_readonly_user(dbname):
    with _connect(DB_URL, dbname) as conn:
        (n,) = conn.execute("SELECT count(*) FROM region").fetchone()
    assert n == 5
