"""Critères de fin de T4 vérifiés dans la base, avec le rôle de l'agent (readonly_user).

- le top 5 de pg_stat_statements est lisible, trié, sans les EXPLAIN de l'agent ;
- une requête du top est analysée (EXPLAIN ANALYZE dans une transaction annulée) et reçoit
  une cause parmi les 6 classes ;
- la session reste en lecture seule.

Lancement : REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest tests/db/test_t4_prototype.py -v
"""

import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict

from prototype import analyse, load_examples, top_queries
from src.rules import CLASSES

load_dotenv()

pytestmark = [pytest.mark.db, pytest.mark.tpch]

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
DBNAME = conninfo_to_dict(DB_URL).get("dbname") or "tpch"


def _connect() -> psycopg.Connection:
    return psycopg.connect(DB_URL, autocommit=True, connect_timeout=3)


def _top_disponible() -> bool | None:
    try:
        with _connect() as conn:
            # Base neuve (CI) : pg_stat_statements n'est pas vide (requêtes des autres
            # tests), mais TPC-H est absente ; il faut les deux.
            (tables,) = conn.execute("SELECT to_regclass('public.lineitem') IS NOT NULL").fetchone()
            return tables and bool(top_queries(conn, 1))
    except psycopg.OperationalError:
        return None


_etat = _top_disponible()
if _etat is None:
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("Base PostgreSQL injoignable alors que REQUIRE_DB=1", pytrace=False)
    pytest.skip("Base injoignable : lancer docker compose up -d db", allow_module_level=True)
if _etat is False:
    if os.getenv("REQUIRE_TPCH") == "1":
        pytest.fail("pg_stat_statements vide alors que REQUIRE_TPCH=1", pytrace=False)
    pytest.skip("Charge non exécutée : lancer scripts/run_workload.py", allow_module_level=True)


@pytest.fixture(scope="module")
def ro():
    with _connect() as conn:
        yield conn


def test_top5_trie_sans_explain(ro):
    top = top_queries(ro, 5)
    assert 1 <= len(top) <= 5
    totals = [q["total_ms"] for q in top]
    assert totals == sorted(totals, reverse=True)
    assert not any(q["query"].lstrip().lower().startswith("explain") for q in top)


def test_analyse_une_requete_du_top(ro):
    q = top_queries(ro, 1)[0]
    result = analyse(ro, q, load_examples(DBNAME))
    assert result["cause"] in CLASSES
    assert result["justification"]
    assert result["features"]["est_total_cost"] > 0


def test_session_toujours_en_lecture_seule(ro):
    (mode,) = ro.execute("SHOW default_transaction_read_only").fetchone()
    assert mode == "on"
