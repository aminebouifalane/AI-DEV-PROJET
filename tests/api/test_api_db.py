"""T11 : API contre la vraie base, connectée avec DB_URL (readonly_user).

- les 4 routes répondent ; /recommend sur Q18 (SF 1) propose lineitem (l_orderkey, l_quantity) ;
- /estimate sur Q17 (SF 0,1, 16,6 s mesurées en T15) : réponse en moins de 5 s et plan en mode
  EXPLAIN, donc sans exécution, et signal « hors domaine appris » (SubPlan) ;
- base intacte : index réels, reltuples / relpages et pg_stat_statements identiques avant et
  après (relevés en admin, track = none). Ce relevé montre que la base et le classement E1 ne
  sont pas modifiés ; il ne prouve PAS la non-exécution : readonly_user a track = none (T10),
  ses requêtes ne sont jamais comptées. La non-exécution est prouvée par la durée ci-dessus et,
  sans base, par run_explain appelé avec analyze=False seulement (tests/api/test_api.py) ;
- l'API refuse de démarrer avec DB_ADMIN_URL.

Lancement : REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest tests/api/test_api_db.py -v  (≈ 1 min)
"""

import os
import time

import psycopg
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

import src.api.main as api
from scripts.run_agent import snapshot
from src.agent.tools import load_examples

load_dotenv()

pytestmark = [pytest.mark.db, pytest.mark.tpch]

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")


def _disponible() -> bool | None:
    try:
        with psycopg.connect(make_conninfo(DB_URL, dbname="tpch"), connect_timeout=3) as conn:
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


def _snap(db: str) -> dict:
    # track = none dès l'ouverture : un SET serait lui-même compté par pg_stat_statements.
    url = make_conninfo(ADMIN_URL, dbname=db, options="-c pg_stat_statements.track=none")
    with psycopg.connect(url, autocommit=True) as conn:
        return snapshot(conn)


def _queryid(db: str, name: str) -> int:
    return next(q for q, e in load_examples(db).items() if e["query_name"] == name)


def _sql(db: str, name: str) -> str:
    return next(e["sql"] for e in load_examples(db).values() if e["query_name"] == name)


@pytest.fixture(scope="module")
def client():
    os.environ["DB_URL"] = DB_URL
    with TestClient(api.app) as c:
        yield c


def test_api_connectee_en_readonly_user(client):
    with api.connect("tpch") as conn:
        assert conn.execute("SELECT current_user").fetchone()[0] == "readonly_user"


def test_refuse_de_demarrer_en_admin(monkeypatch):
    monkeypatch.setenv("DB_URL", ADMIN_URL)
    with pytest.raises(api.RoleRefuse):
        with TestClient(api.app):
            pass


def test_slow_queries(client):
    r = client.get("/slow-queries", params={"db": "tpch", "refresh": True})
    assert r.status_code == 200, r.text
    rows = r.json()["requetes"]
    assert 1 <= len(rows) <= 10
    assert all(not row["query"].lstrip().lower().startswith("explain") for row in rows)
    assert any(row["cause_estimee"] for row in rows)


def test_estimate_q17_sans_execution_et_hors_domaine(client):
    avant = _snap("tpch_sf01")
    t0 = time.perf_counter()
    r = client.post("/estimate", json={"sql": _sql("tpch_sf01", "q17"), "db": "tpch_sf01"})
    duree = time.perf_counter() - t0
    assert r.status_code == 200, r.text
    d = r.json()
    assert duree < 5, f"{duree:.1f} s : Q17 a-t-elle été exécutée ? (16,6 s mesurées en T15)"
    assert d["resume_plan"]["mode"] == "EXPLAIN"
    assert d["fiable"] is False and "non fiable" in d["avertissement"]
    assert d["bas_ms"] <= d["temps_ms"] <= d["haut_ms"]
    assert _snap("tpch_sf01") == avant


def test_estimate_refuse_ecriture_et_table_inconnue(client):
    avant = _snap("tpch_sf01")
    r = client.post("/estimate", json={"sql": "DROP TABLE nation", "db": "tpch_sf01"})
    assert r.status_code == 422
    r = client.post("/estimate", json={"sql": "SELECT * FROM nope", "db": "tpch_sf01"})
    assert r.status_code == 422 and "nope" in r.json()["detail"]
    assert _snap("tpch_sf01") == avant


def test_analyze_q06_m1_execute(client):
    q = _queryid("tpch_sf01", "q06")
    avant = _snap("tpch_sf01")
    r = client.get(f"/analyze/{q}", params={"db": "tpch_sf01"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["plan"]["execute"] is True and d["diagnostic"]["modele"] == "M1"
    assert 1 <= len(d["diagnostic"]["decisives"]) <= 3
    assert 3 <= len(d["explication"]) <= 5
    assert _snap("tpch_sf01") == avant


def test_queryid_inconnu_404(client):
    assert client.get("/analyze/1", params={"db": "tpch_sf01"}).status_code == 404
    assert client.get("/recommend/1", params={"db": "tpch_sf01"}).status_code == 404


def test_recommend_q18_base_intacte(client):
    q = _queryid("tpch", "q18")
    avant = _snap("tpch")
    r = client.get(f"/recommend/{q}", params={"db": "tpch"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert any(
        p["table"] == "lineitem" and p["colonnes"] == ["l_orderkey", "l_quantity"]
        for p in d["recommandation"]["proposes"]
    )
    assert all(p["gain_pct"] > 20 for p in d["recommandation"]["proposes"])
    assert d["script"]
    assert _snap("tpch") == avant
