"""Critères de T10 vérifiés dans la base, avec le rôle de l'agent (readonly_user).

- Q18 (SF 1) : cause, confiance, 3 caractéristiques décisives, explication et index
  lineitem (l_orderkey, l_quantity) vérifié par HypoPG (gain > 20 %) ;
- aucune modification : index réels, reltuples et relpages, pg_stat_statements identiques avant
  et après (relevés en admin, track = none) ; hypopg_list_indexes vide après l'appel, même après
  une erreur ;
- readonly_user n'entre pas dans pg_stat_statements et ne peut pas le réactiver ;
- repli sur le plan estimé si le délai est dépassé ; DbStats = Stats de D2.

Lancement : REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest tests/db/test_t10_agent.py -v  (≈ 1 min)
"""

import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

from scripts.generate_d2 import Stats
from scripts.run_agent import snapshot
from src.agent.graph import analyze_sql, slow_queries
from src.agent.tools import DbStats, load_examples, run_explain, test_hypothetical_index
from src.candidates import Candidate

load_dotenv()

pytestmark = [pytest.mark.db, pytest.mark.tpch]

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")
TARGET = ("l_orderkey", "l_quantity")


def _url(url: str, db: str) -> str:
    return make_conninfo(url, dbname=db)


def _disponible() -> bool | None:
    try:
        with psycopg.connect(_url(DB_URL, "tpch"), connect_timeout=3) as conn:
            return bool(conn.execute("SELECT count(*) FROM lineitem LIMIT 1").fetchone())
    except psycopg.OperationalError:
        return None
    except psycopg.errors.UndefinedTable:
        return False


_etat = _disponible()
if _etat is None:
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("Base PostgreSQL injoignable alors que REQUIRE_DB=1", pytrace=False)
    pytest.skip("Base injoignable : lancer docker compose up -d db", allow_module_level=True)
if _etat is False:
    if os.getenv("REQUIRE_TPCH") == "1":
        pytest.fail("TPC-H non chargée alors que REQUIRE_TPCH=1", pytrace=False)
    pytest.skip("Base TPC-H non chargée", allow_module_level=True)


def _sql(name: str, db: str) -> str:
    return next(e["sql"] for e in load_examples(db).values() if e["query_name"] == name)


@pytest.fixture(scope="module")
def q18_run():
    """Un seul passage de l'agent sur Q18 (≈ 35 s), relevés admin avant et après."""
    with psycopg.connect(_url(ADMIN_URL, "tpch"), autocommit=True) as admin:
        admin.execute("SET pg_stat_statements.track = 'none'")
        before = snapshot(admin)
        with psycopg.connect(_url(DB_URL, "tpch"), autocommit=True) as ro:
            result = analyze_sql(ro, _sql("q18", "tpch"))
            hypo_left = ro.execute("SELECT count(*) FROM hypopg_list_indexes").fetchone()[0]
        after = snapshot(admin)
    return result, before, after, hypo_left


def test_q18_cause_confiance_decisives_explication(q18_run):
    result, *_ = q18_run
    d = result["diagnostic"]
    assert result["plan"]["execute"] and d["modele"] == "M1"
    assert d["cause"] and 0 < d["confiance"] <= 1
    assert len(d["decisives"]) == 3 and all(x["contribution"] > 0 for x in d["decisives"])
    assert 3 <= len(result["explication"]) <= 5


def test_q18_index_verifie_par_hypopg(q18_run):
    result, *_ = q18_run
    proposes = result["recommandation"]["proposes"]
    match = [p for p in proposes if p["table"] == "lineitem" and tuple(p["colonnes"]) == TARGET]
    assert match, proposes
    assert match[0]["gain_pct"] > 20 and match[0]["index_utilise"]
    assert "CREATE INDEX ON lineitem (l_orderkey, l_quantity);" in result["script"]
    assert all(v["gain_pct"] > 20 for v in proposes)


def test_q18_aucune_modification(q18_run):
    _, before, after, hypo_left = q18_run
    assert before["index"] == after["index"]
    assert before["pg_class"] == after["pg_class"]  # reltuples et relpages
    assert before["pg_stat_statements"] == after["pg_stat_statements"]
    assert hypo_left == 0


def test_readonly_hors_de_pg_stat_statements():
    with psycopg.connect(_url(DB_URL, "tpch_sf01"), autocommit=True) as ro:
        assert ro.execute("SHOW pg_stat_statements.track").fetchone()[0] == "none"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            ro.execute("SET pg_stat_statements.track = 'top'")


def test_explain_analyze_de_l_agent_non_compte():
    sql = "select count(*) from orders where o_orderdate < date '1993-01-01'"
    with psycopg.connect(_url(ADMIN_URL, "tpch_sf01"), autocommit=True) as admin:
        admin.execute("SET pg_stat_statements.track = 'none'")
        before = snapshot(admin)["pg_stat_statements"]
        with psycopg.connect(_url(DB_URL, "tpch_sf01"), autocommit=True) as ro:
            assert run_explain(ro, sql, analyze=True)["execute"]
            run_explain(ro, sql, analyze=False)
        assert snapshot(admin)["pg_stat_statements"] == before


def test_hypopg_vide_apres_une_erreur():
    with psycopg.connect(_url(DB_URL, "tpch_sf01"), autocommit=True) as ro:
        cand = Candidate("lineitem", TARGET, "group_by")
        with pytest.raises(psycopg.errors.UndefinedColumn):
            test_hypothetical_index(ro, "select colonne_absente from lineitem", cand, 1.0)
        assert ro.execute("SELECT count(*) FROM hypopg_list_indexes").fetchone()[0] == 0


def test_repli_plan_estime_si_delai_depasse():
    with psycopg.connect(_url(DB_URL, "tpch_sf01"), autocommit=True) as ro:
        out = run_explain(ro, _sql("q18", "tpch_sf01"), analyze=True, timeout_ms=50)
        assert not out["execute"] and "délai" in out["repli"]
        assert ro.execute("SHOW statement_timeout").fetchone()[0] == "2min"  # SET LOCAL


def test_dbstats_identique_a_d2():
    with psycopg.connect(_url(DB_URL, "tpch"), autocommit=True) as ro:
        ours, d2 = DbStats(ro), Stats(ro)
        for table, col in (("lineitem", "l_quantity"), ("orders", "o_custkey")):
            assert ours.table_rows(table) == d2.table_rows(table)
            assert ours.column(table, col) == d2.column(table, col)


def test_tableau_e1_cause_estimee_sans_execution():
    with psycopg.connect(_url(DB_URL, "tpch_sf01"), autocommit=True) as ro:
        rows = slow_queries(ro, 5)
    assert 1 <= len(rows) <= 5
    for r in rows:
        assert r["libelle"] == "cause estimée sans exécution" or r["cause_estimee"] is None
