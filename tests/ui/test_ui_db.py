"""T12 : parcours 3.4 sur l'interface, contre la vraie API (T11, en processus) et la vraie base.

L'interface (AppTest) appelle l'API par son client HTTP ; seul le transport change : l'API
tourne dans le processus du test (fastapi.testclient), connectée avec DB_URL (readonly_user).
- E1 → « Analyser » Q18 → E2 (index lineitem (l_orderkey, l_quantity) proposé) → script → E1 ;
- E3 : Q17 à SF 0,1 → estimation affichée, marquée « non fiable » (SubPlan) ;
- base intacte avant / après (relevé admin, track = none, comme tests/api/test_api_db.py).

Lancement : REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest tests/ui/test_ui_db.py -v  (≈ 30 s)
"""

import os

import psycopg
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from streamlit.testing.v1 import AppTest

import src.api.main as api
from scripts.run_agent import snapshot
from src.agent.tools import load_examples
from src.ui.client import ApiClient

load_dotenv()

pytestmark = [pytest.mark.db, pytest.mark.tpch]

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")
APP = os.path.join(os.path.dirname(__file__), "..", "..", "src", "ui", "app.py")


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
    url = make_conninfo(ADMIN_URL, dbname=db, options="-c pg_stat_statements.track=none")
    with psycopg.connect(url, autocommit=True) as conn:
        return snapshot(conn)


def _exemple(db: str, name: str) -> tuple[int, str]:
    return next((q, e["sql"]) for q, e in load_examples(db).items() if e["query_name"] == name)


@pytest.fixture(scope="module")
def ui_client():
    os.environ["DB_URL"] = DB_URL
    with TestClient(api.app) as http:
        c = ApiClient("http://testserver")
        c._http = http  # même client HTTP, API servie dans le processus du test
        yield c


def test_parcours_34_et_e3_sur_la_vraie_api(ui_client):
    avant = {db: _snap(db) for db in ("tpch", "tpch_sf01")}
    q18, _ = _exemple("tpch", "q18")
    _, q17 = _exemple("tpch_sf01", "q17")

    at = AppTest.from_file(APP, default_timeout=180)
    at.session_state["client"] = ui_client
    at.run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    assert at.title[0].value == "Requêtes lentes"
    barre = next(m.value for m in at.markdown if 'class="ag-barre"' in m.value)
    assert "tpch</strong>" in barre and "Lecture seule (readonly_user)" in barre
    assert "API joignable" in barre and "Relevé du " in barre

    at.selectbox(key="e1_choix").set_value(q18).run()  # = clic sur la ligne de Q18
    next(b for b in at.button if b.label == "Analyser").click().run()
    assert not at.error, [e.value for e in at.error]
    assert at.title[0].value == "Analyse de q18"
    assert any("de coût estimé, vérifié par HypoPG" in m.value for m in at.markdown)
    script = next(c.value for c in at.code if c.value.startswith("CREATE INDEX"))
    assert script == "CREATE INDEX ON lineitem (l_orderkey, l_quantity);"
    next(b for b in at.button if b.label == "← Requêtes lentes").click().run()
    assert at.title[0].value == "Requêtes lentes"

    at.sidebar.radio(key="page").set_value("Estimation").run()
    at.text_area(key="e3_sql").input(q17)
    at.selectbox(key="e3_db").select("tpch_sf01")
    next(b for b in at.button if b.label == "Estimer").click().run()
    assert not at.error, [e.value for e in at.error]
    assert any("Temps prévu par M3" in m.value and "environ " in m.value for m in at.markdown)
    assert any("**Estimation non fiable**" in w.value for w in at.warning)

    for db in ("tpch", "tpch_sf01"):
        assert _snap(db) == avant[db], f"base {db} modifiée"
