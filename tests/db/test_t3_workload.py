"""Critères de fin de la tâche T3 vérifiés dans la base.

- orders_skew présente dans les deux bases : mêmes commandes que orders, 30 % d'entre elles
  sur 1 % des clients, clé primaire seule ;
- chaque queryid de data/workload/queries.jsonl est celui que PostgreSQL calcule aujourd'hui
  (à relancer après tout rechargement par load_tpch.py, qui change les OID des tables) ;
- readonly_user (l'agent) retrouve les requêtes de la charge dans pg_stat_statements.

Lancement : python scripts/run_workload.py,
puis REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest -m tpch -v
"""

import json
import os
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

load_dotenv()

pytestmark = [pytest.mark.db, pytest.mark.tpch]

ROOT = Path(__file__).resolve().parents[2]
QUERIES_JSONL = ROOT / "data" / "workload" / "queries.jsonl"

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
DB_ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")
SF01_DB = os.getenv("TPCH_SF01_DB", "tpch_sf01")
MAIN_DB = conninfo_to_dict(DB_ADMIN_URL).get("dbname", "tpch")


def _connect(url: str, dbname: str) -> psycopg.Connection:
    return psycopg.connect(make_conninfo(url, dbname=dbname), autocommit=True, connect_timeout=3)


def _skew_presente() -> bool | None:
    try:
        for dbname in (MAIN_DB, SF01_DB):
            with _connect(DB_ADMIN_URL, dbname) as conn:
                if conn.execute("SELECT to_regclass('public.orders_skew')").fetchone()[0] is None:
                    return False
        return True
    except psycopg.OperationalError:
        return None


_etat = _skew_presente()
if _etat is None:
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("Base PostgreSQL injoignable alors que REQUIRE_DB=1", pytrace=False)
    pytest.skip("Base injoignable : lancer docker compose up -d db", allow_module_level=True)
if _etat is False:
    if os.getenv("REQUIRE_TPCH") == "1":
        pytest.fail("orders_skew absente alors que REQUIRE_TPCH=1", pytrace=False)
    pytest.skip("Charge non exécutée : lancer scripts/run_workload.py", allow_module_level=True)


def _entries() -> list[dict]:
    with QUERIES_JSONL.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@pytest.fixture(scope="module", params=[MAIN_DB, SF01_DB])
def admin(request):
    with _connect(DB_ADMIN_URL, request.param) as conn:
        # Les EXPLAIN des tests ne doivent créer aucune entrée dans pg_stat_statements.
        conn.execute("SET pg_stat_statements.track = 'none'")
        yield request.param, conn


def test_orders_skew_memes_commandes_que_orders(admin):
    _, conn = admin
    (diff,) = conn.execute(
        """
        SELECT count(*) FROM (
            SELECT o_orderkey, o_totalprice FROM orders
            EXCEPT ALL
            SELECT o_orderkey, o_totalprice FROM orders_skew
        ) d
        """
    ).fetchone()
    assert diff == 0


def test_orders_skew_desequilibree(admin):
    _, conn = admin
    (share,) = conn.execute(
        """
        SELECT avg((o_custkey <= (SELECT count(*) / 100 FROM customer))::int)
        FROM orders_skew
        """
    ).fetchone()
    assert 0.29 <= float(share) <= 0.33


def test_orders_skew_cle_primaire_seule(admin):
    _, conn = admin
    rows = conn.execute(
        "SELECT indisprimary FROM pg_index WHERE indrelid = 'orders_skew'::regclass"
    ).fetchall()
    assert rows == [(True,)]


def test_orders_skew_conservee_si_existante(admin):
    """Sans --recreate-skew, run_workload.py garde la table : même OID, donc mêmes queryid."""
    from scripts.run_workload import create_orders_skew

    _, conn = admin
    oid_avant = conn.execute("SELECT 'orders_skew'::regclass::oid").fetchone()[0]
    created, share = create_orders_skew(conn)
    assert created is False
    assert conn.execute("SELECT 'orders_skew'::regclass::oid").fetchone()[0] == oid_avant
    assert 0.29 <= share <= 0.32


def test_queryid_a_jour(admin):
    dbname, conn = admin
    for e in (e for e in _entries() if e["db"] == dbname):
        (plan,) = conn.execute(f"EXPLAIN (VERBOSE, FORMAT JSON) {e['sql']}").fetchone()
        plan = json.loads(plan) if isinstance(plan, str) else plan
        assert plan[0]["Query Identifier"] == e["queryid"], e["query_name"]


def test_readonly_user_voit_la_charge():
    attendus = {(e["queryid"], e["db"]) for e in _entries() if e["status"] == "ok"}
    with _connect(DB_URL, MAIN_DB) as conn:
        vus = set(
            conn.execute(
                """
                SELECT s.queryid, d.datname
                FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid
                """
            ).fetchall()
        )
    assert attendus <= vus
