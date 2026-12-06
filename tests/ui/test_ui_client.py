"""T12 : client HTTP de l'interface, sans base ni API réelle (httpx.MockTransport).

Vérifie les routes appelées, le délai d'attente de /recommend (> 120 s), et la conversion des
erreurs 404, 422, 503, 504, des délais et de l'API injoignable en messages lisibles.
"""

import ast
import json
from pathlib import Path

import httpx
import pytest

from src.ui.client import TIMEOUT_RECOMMEND_S, ApiClient, ApiError

UI = Path(__file__).resolve().parents[2] / "src" / "ui"


def _client(handler) -> tuple[ApiClient, list[httpx.Request]]:
    vus: list[httpx.Request] = []

    def h(req: httpx.Request) -> httpx.Response:
        vus.append(req)
        return handler(req)

    return ApiClient("http://api.test", transport=httpx.MockTransport(h)), vus


def test_routes_et_parametres():
    c, vus = _client(lambda req: httpx.Response(200, json={"ok": True}))
    c.slow_queries("tpch_sf01", 10, refresh=True)
    c.analyze(-42, "tpch")
    c.recommend(7, "tpch")
    c.estimate("SELECT 1", "tpch_sf01")
    assert [(r.method, r.url.path) for r in vus] == [
        ("GET", "/slow-queries"),
        ("GET", "/analyze/-42"),
        ("GET", "/recommend/7"),
        ("POST", "/estimate"),
    ]
    assert dict(vus[0].url.params) == {"db": "tpch_sf01", "n": "10", "refresh": "true"}
    assert vus[2].url.params["db"] == "tpch"
    assert json.loads(vus[3].read()) == {"sql": "SELECT 1", "db": "tpch_sf01"}


def test_delai_de_recommend_superieur_a_120_s():
    c, vus = _client(lambda req: httpx.Response(200, json={}))
    c.recommend(1, "tpch")
    c.estimate("SELECT 1", "tpch")
    assert TIMEOUT_RECOMMEND_S > 120
    assert vus[0].extensions["timeout"]["read"] == TIMEOUT_RECOMMEND_S
    assert vus[1].extensions["timeout"]["read"] < TIMEOUT_RECOMMEND_S


@pytest.mark.parametrize(
    "code, detail, attendu",
    [
        (404, "queryid 5 absent de pg_stat_statements (tpch)", "introuvable (404) : queryid 5"),
        (422, "seule une requête SELECT est acceptée (DELETE)", "entrée refusée (422) : seule"),
        (503, "base injoignable : connection refused", "service indisponible (503) : base"),
        (504, "délai dépassé : canceling statement", "délai dépassé côté API (504)"),
    ],
)
def test_erreurs_http_lisibles(code, detail, attendu):
    c, _ = _client(lambda req: httpx.Response(code, json={"detail": detail}))
    with pytest.raises(ApiError) as e:
        c.recommend(5, "tpch")
    assert e.value.status == code
    assert e.value.message.startswith(attendu)
    assert detail in e.value.message


def test_erreur_de_validation_pydantic():
    detail = [{"loc": ["query", "n"], "msg": "Input should be less than or equal to 50"}]
    c, _ = _client(lambda req: httpx.Response(422, json={"detail": detail}))
    with pytest.raises(ApiError, match="n : Input should be less than or equal to 50"):
        c.slow_queries("tpch", 99)


def test_delai_depasse_cote_interface():
    def lent(req):
        raise httpx.ReadTimeout("trop long", request=req)

    c, _ = _client(lent)
    with pytest.raises(ApiError, match="pas de réponse de l'API après 180 s") as e:
        c.recommend(1, "tpch")
    assert e.value.status is None


def test_api_injoignable():
    def ko(req):
        raise httpx.ConnectError("refused", request=req)

    c, _ = _client(ko)
    with pytest.raises(ApiError, match="API injoignable à http://api.test"):
        c.slow_queries("tpch")


def test_url_de_l_api_par_variable(monkeypatch):
    monkeypatch.setenv("API_URL", "http://api:8000/")
    assert ApiClient().base_url == "http://api:8000"


def test_interface_sans_acces_a_la_base():
    """Aucun module de src/ui n'importe psycopg, l'agent connecté ou l'API : seule l'API est
    appelée (par HTTP) ; src.agent.explain ne contient que des gabarits de texte."""
    interdits = {"psycopg", "src.api", "src.agent.graph", "src.agent.tools",
                 "src.agent.diagnose", "src.agent.recommend", "sqlalchemy"}  # fmt: skip
    for f in UI.glob("*.py"):
        texte = f.read_text(encoding="utf-8")
        assert "DB_URL" not in texte and "DB_ADMIN_URL" not in texte, f.name
        for node in ast.walk(ast.parse(texte)):
            if isinstance(node, ast.Import):
                noms = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                noms = [node.module or ""]
            else:
                continue
            for n in noms:
                assert not any(n == i or n.startswith(i + ".") for i in interdits), (f.name, n)


def test_health_detail_message_lisible_pour_la_barre_d_etat():
    c, _ = _client(lambda req: httpx.Response(200, json={"status": "ok"}))
    assert c.health_detail() == (True, "") and c.health() is True
    c, _ = _client(lambda req: httpx.Response(200, json={"status": "degrade"}))
    assert c.health_detail() == (False, "/health a répondu « degrade » au lieu de « ok »")

    def ko(req):
        raise httpx.ConnectError("refused", request=req)

    c, _ = _client(ko)
    ok, message = c.health_detail()
    assert ok is False and message.startswith("API injoignable à http://api.test")
    assert c.health() is False
