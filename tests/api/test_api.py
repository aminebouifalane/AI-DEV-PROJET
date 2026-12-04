"""T11 : API sans base. La connexion et l'agent sont simulés ; les modèles versionnés sont réels.

Vérifie les schémas de réponse, les codes d'erreur (422, 404, 503, 504), le contrôle SELECT
de /estimate fait AVANT tout appel à la base, l'alerte SLOW_MS, le signal SubPlan et le cache
de /slow-queries.

Lancement : python -m pytest tests/api/test_api.py -v
"""

import copy
import json
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

import src.api.main as api
from scripts.run_workload import SLOW_MS

ROOT = Path(__file__).resolve().parents[2]
PLAN = json.loads((ROOT / "data" / "sample" / "plans" / "q03_explain.json").read_text("utf-8"))


def _avec_subplan(plan: list) -> list:
    p = copy.deepcopy(plan)
    node = p[0]["Plan"]
    while node.get("Plans"):
        node = node["Plans"][0]
    node["Parent Relationship"] = "SubPlan"
    return p


class FakeConn:
    def __init__(self, role="readonly_user", pgss=None):
        self.role, self.pgss, self.closed, self.requetes = role, pgss or {}, False, []
        self.info = type("Info", (), {"user": role})()

    def execute(self, sql, params=None):
        self.requetes.append(sql)
        conn = self

        class Cur:
            def fetchone(self):
                if "current_user" in sql:
                    return (conn.role,)
                if "pg_stat_statements" in sql:
                    q = conn.pgss.get(params[0])
                    return (q,) if q else None
                return None

        return Cur()

    def close(self):
        self.closed = True


@pytest.fixture
def conns(monkeypatch):
    """Toute connexion ouverte par l'API est une FakeConn ; la liste permet de les compter."""
    ouvertes = []

    def connect(db):
        c = FakeConn(pgss={42: "select * from orders where o_orderkey = $1"})
        ouvertes.append(c)
        return c

    monkeypatch.setattr(api, "connect", connect)
    monkeypatch.setattr(api, "load_examples", lambda db: {})
    return ouvertes


@pytest.fixture
def client(conns):
    with TestClient(api.app) as c:
        conns.clear()  # connexion de contrôle du démarrage
        yield c


@pytest.fixture
def explain_q03(monkeypatch):
    appels = []

    def fake(conn, sql, analyze, timeout_ms=None):
        appels.append({"sql": sql, "analyze": analyze})
        plan = _avec_subplan(PLAN) if "subplan" in sql else PLAN
        return {"plan": plan, "execute": False, "mode": "EXPLAIN", "repli": None}

    monkeypatch.setattr(api, "run_explain", fake)
    return appels


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_quatre_routes_dans_openapi(client):
    paths = client.get("/openapi.json").json()["paths"]
    for p in ("/slow-queries", "/analyze/{queryid}", "/recommend/{queryid}", "/estimate"):
        assert p in paths
    assert client.get("/docs").status_code == 200


def test_modeles_charges_au_demarrage(client):
    assert set(api.STATE["modeles"]) == {"m1", "m1_est", "m2", "m3"}
    assert api.STATE["erreur_modeles"] is None


# ------------------------------------------------------------------ /estimate


def test_estimate_reponse(client, explain_q03):
    r = client.post("/estimate", json={"sql": "SELECT count(*) FROM orders", "db": "tpch_sf01"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["bas_ms"] <= d["temps_ms"] <= d["haut_ms"]
    assert d["slow_ms"] == SLOW_MS == 30_000
    assert d["fiable"] is True and d["avertissement"] is None
    assert d["cause_estimee"]["modele"] == "M1-est"
    assert d["resume_plan"]["noeud_le_plus_couteux"]["type"]
    assert d["resume_plan"]["cout_total"] == PLAN[0]["Plan"]["Total Cost"]
    # EXPLAIN seul : la requête n'est jamais exécutée.
    assert explain_q03 == [{"sql": "SELECT count(*) FROM orders", "analyze": False}]


def test_estimate_ignore_les_valeurs_mesurees(client, explain_q03):
    """Le plan de q03 contient des Actual * : M3 ne lit que les est_* (anti-fuite de T15)."""
    d = client.post("/estimate", json={"sql": "SELECT 1"}).json()
    assert d["temps_ms"] == pytest.approx(
        api.m3_estimate(PLAN, api.STATE["modeles"]["m3"])["temps_ms"]
    )


def test_estimate_subplan_non_fiable(client, explain_q03):
    d = client.post("/estimate", json={"sql": "SELECT 1 AS subplan"}).json()
    assert d["fiable"] is False
    assert "hors domaine appris, estimation non fiable" in d["avertissement"]


@pytest.mark.parametrize("haut, alerte", [(SLOW_MS + 1, True), (SLOW_MS, False), (100.0, False)])
def test_estimate_alerte_sur_borne_haute(client, explain_q03, monkeypatch, haut, alerte):
    monkeypatch.setattr(
        api, "m3_estimate", lambda plan, b: {"temps_ms": 50.0, "bas_ms": 10.0, "haut_ms": haut}
    )
    d = client.post("/estimate", json={"sql": "SELECT 1"}).json()
    assert (d["alerte_lente"] is not None) is alerte
    if alerte:
        assert d["alerte_lente"]["cause_probable"] == d["cause_estimee"]["cause"]
        assert d["alerte_lente"]["modele"] == "M1-est"


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE orders",
        "DELETE FROM orders",
        "INSERT INTO nation VALUES (1)",
        "UPDATE orders SET o_comment = ''",
        "CREATE INDEX ON orders (o_custkey)",
        "SELECT 1; DROP TABLE orders",
        "SELECT 1; SELECT 2",
        "SELECT * INTO copie FROM orders",
        "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
        "VACUUM orders",
        "SET work_mem = '1GB'",
        "SELECT (",
        "   ",
    ],
)
def test_estimate_refuse_sans_toucher_la_base(client, conns, explain_q03, sql):
    r = client.post("/estimate", json={"sql": sql})
    assert r.status_code == 422, r.text
    assert conns == [] and explain_q03 == []


def test_estimate_accepte_union_with_et_parametres(client, explain_q03):
    for sql in (
        "SELECT 1 UNION SELECT 2",
        "WITH t AS (SELECT 1 AS a) SELECT a FROM t",
        "SELECT * FROM orders WHERE o_orderkey = $1",
    ):
        assert client.post("/estimate", json={"sql": sql}).status_code == 200, sql


def test_base_hors_liste(client, explain_q03):
    assert client.post("/estimate", json={"sql": "SELECT 1", "db": "postgres"}).status_code == 422
    assert client.get("/slow-queries", params={"db": "postgres"}).status_code == 422


def test_estimate_erreur_postgres_422(client, monkeypatch):
    def boom(*a, **k):
        raise psycopg.errors.UndefinedTable('relation "nope" does not exist')

    monkeypatch.setattr(api, "run_explain", boom)
    r = client.post("/estimate", json={"sql": "SELECT * FROM nope"})
    assert r.status_code == 422
    assert r.json()["detail"] == 'plan impossible : relation "nope" does not exist'


def test_delai_504_et_base_injoignable_503(client, monkeypatch):
    def delai(*a, **k):
        raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")

    monkeypatch.setattr(api, "run_explain", delai)
    assert client.post("/estimate", json={"sql": "SELECT 1"}).status_code == 504

    def injoignable(db):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(api, "connect", injoignable)
    r = client.post("/estimate", json={"sql": "SELECT 1"})
    assert r.status_code == 503 and r.json()["detail"].startswith("base injoignable")
    assert client.get("/slow-queries").status_code == 503


def test_modele_absent_503(client, monkeypatch):
    monkeypatch.setitem(api.STATE, "erreur_modeles", "models/m3.joblib introuvable")
    assert client.post("/estimate", json={"sql": "SELECT 1"}).status_code == 503
    assert client.get("/analyze/42").status_code == 503


# ------------------------------------------------------------------ rôle readonly_user


def test_role_admin_refuse(monkeypatch):
    """connect() réelle, psycopg simulé : un rôle autre que readonly_user est refusé."""
    c = FakeConn(role="postgres")
    monkeypatch.setattr(api.psycopg, "connect", lambda *a, **k: c)
    with pytest.raises(api.RoleRefuse):
        api.connect("tpch")
    assert c.closed and c.requetes == []  # aucune requête envoyée sous un rôle refusé
    with pytest.raises(api.RoleRefuse):  # l'API refuse aussi de démarrer
        with TestClient(api.app):
            pass


# ------------------------------------------------------------------ /slow-queries


def test_slow_queries_cache(client, monkeypatch):
    appels = []
    ligne = {"queryid": 1, "query": "select 1", "query_name": "q01", "calls": 3,
             "total_exec_time": 30.0, "mean_exec_time": 10.0, "part_temps_total": 1.0,
             "cause_estimee": "saine", "confiance": 0.9,
             "libelle": "cause estimée sans exécution"}  # fmt: skip

    def fake(conn, n):
        appels.append(n)
        return [ligne]

    monkeypatch.setattr(api, "slow_queries", fake)
    d1 = client.get("/slow-queries", params={"n": 5}).json()
    d2 = client.get("/slow-queries", params={"n": 5}).json()
    d3 = client.get("/slow-queries", params={"n": 5, "refresh": True}).json()
    assert appels == [5, 5]
    assert (d1["en_cache"], d2["en_cache"], d3["en_cache"]) == (False, True, False)
    assert d2["requetes"][0]["cause_estimee"] == "saine"
    assert client.get("/slow-queries", params={"n": 0}).status_code == 422
    assert client.get("/slow-queries", params={"n": 51}).status_code == 422


# ------------------------------------------------------------------ /analyze, /recommend


def test_analyze_404(client, explain_q03):
    r = client.get("/analyze/7")
    assert r.status_code == 404 and "absent de pg_stat_statements" in r.json()["detail"]
    assert client.get("/recommend/7").status_code == 404
    assert client.get("/analyze/abc").status_code == 422
    assert explain_q03 == []


def test_analyze_sans_hypopg(client, explain_q03, monkeypatch):
    """Texte normalisé ($1) : plan générique, M1-est, et jamais de recherche d'index."""
    monkeypatch.setattr(api, "analyze_queryid", lambda *a: pytest.fail("agent complet appelé"))
    r = client.get("/analyze/42")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["source"] == "texte normalisé de pg_stat_statements"
    assert explain_q03 == [{"sql": d["sql"], "analyze": False}]
    assert d["diagnostic"]["modele"] == "M1-est"
    assert 3 <= len(d["explication"]) <= 5
    assert not any("testés par HypoPG" in ligne for ligne in d["explication"])
    if d["diagnostic"]["recherche_index"]:
        assert any("/recommend/42" in ligne for ligne in d["explication"])


def test_recommend_branche_agent(client, monkeypatch):
    rendu = {"queryid": 42, "source": "s", "sql": "select 1",
             "plan": {"mode": "EXPLAIN", "execute": False, "repli": None, "json": PLAN},
             "caracteristiques": {"est_total_cost": 1.0}, "diagnostic": {"cause": "saine"},
             "candidats": None, "recommandation": None, "explication": ["a", "b", "c"],
             "script": []}  # fmt: skip
    vus = []
    monkeypatch.setattr(api, "analyze_queryid", lambda conn, q: vus.append(q) or rendu)
    r = client.get("/recommend/42")
    assert r.status_code == 200, r.text
    assert vus == [42] and r.json()["script"] == []
