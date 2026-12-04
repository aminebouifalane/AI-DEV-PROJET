"""Critères de T8 vérifiés dans la base (SF 0,1) : mesure HypoPG d'un candidat et état final.

- un index hypothétique sur lineitem (l_partkey) réduit le coût d'un filtre sur l_partkey de
  plus de 20 %, et hypopg_reset() le retire ;
- aucune requête de service n'entre dans pg_stat_statements ;
- les deux bases ne contiennent que les clés primaires (aucun index secondaire, aucun index
  d2_confirm_% resté d'une confirmation).

Lancement : REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest tests/db/test_t8_d2.py -v
"""

import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict

from scripts.generate_d2 import connect, gain_pct, index_report, uses_index
from src.features import root_of

load_dotenv()

pytestmark = [pytest.mark.db, pytest.mark.tpch]

ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")
DBS = {0.1: os.getenv("TPCH_SF01_DB", "tpch_sf01"),
       1.0: conninfo_to_dict(ADMIN_URL).get("dbname") or "tpch"}  # fmt: skip
SQL = "select l_orderkey, l_quantity from lineitem where l_partkey = 8100"


def _disponible() -> bool | None:
    try:
        with connect(ADMIN_URL, DBS[0.1]) as conn:
            # HypoPG est créée par init.sql même sans TPC-H (base neuve de la CI) :
            # il faut aussi les tables.
            (n, tables) = conn.execute(
                "SELECT count(*), to_regclass('public.lineitem') IS NOT NULL "
                "FROM pg_extension WHERE extname = 'hypopg'"
            ).fetchone()
            return n == 1 and tables
    except psycopg.OperationalError:
        return None


_etat = _disponible()
if _etat is None:
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("Base PostgreSQL injoignable alors que REQUIRE_DB=1", pytrace=False)
    pytest.skip("Base injoignable : lancer docker compose up -d db", allow_module_level=True)
if _etat is False:
    if os.getenv("REQUIRE_TPCH") == "1":
        pytest.fail("HypoPG absente de tpch_sf01 alors que REQUIRE_TPCH=1", pytrace=False)
    pytest.skip("Base TPC-H non chargée", allow_module_level=True)


def _pgss(conn):
    return conn.execute(
        "SELECT queryid, calls FROM pg_stat_statements WHERE dbid = "
        "(SELECT oid FROM pg_database WHERE datname = current_database()) ORDER BY 1"
    ).fetchall()


def test_gain_hypopg_et_reset():
    with connect(ADMIN_URL, DBS[0.1]) as conn:
        before_pgss = _pgss(conn)
        (plan,) = conn.execute(f"EXPLAIN (FORMAT JSON) {SQL}").fetchone()
        try:
            (oid, _) = conn.execute(
                "SELECT * FROM hypopg_create_index('CREATE INDEX ON lineitem (l_partkey)')"
            ).fetchone()
            (after,) = conn.execute(f"EXPLAIN (FORMAT JSON) {SQL}").fetchone()
        finally:
            conn.execute("SELECT hypopg_reset()")
        cost_before = root_of(plan)[1]["Total Cost"]
        cost_after = root_of(after)[1]["Total Cost"]
        assert uses_index(after, f"<{oid}>")
        assert gain_pct(cost_before, cost_after) > 20
        (left,) = conn.execute("SELECT count(*) FROM hypopg_list_indexes").fetchone()
        assert left == 0
        assert _pgss(conn) == before_pgss


def test_formule_du_gain():
    assert gain_pct(200.0, 50.0) == 75.0
    assert gain_pct(100.0, 100.0) == 0.0


def test_seules_les_cles_primaires_restent():
    report = index_report(ADMIN_URL, DBS)
    for dbname, r in report.items():
        assert r["secondary"] == [], f"{dbname} : index secondaires {r['secondary']}"
        assert r["total"] == 9, f"{dbname} : {r['total']} index (9 clés primaires attendues)"
