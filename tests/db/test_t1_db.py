"""Critères de fin de la tâche T1 : base PostgreSQL 16 + pg_stat_statements + HypoPG
et rôle readonly_user réellement en lecture seule.

Lancement : docker compose up -d db, puis python -m pytest -m db -v
Sans base joignable, les tests sont ignorés (skip), sauf si REQUIRE_DB=1 (pour la CI).
"""

import json
import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import errors
from psycopg.conninfo import conninfo_to_dict, make_conninfo

load_dotenv()

pytestmark = pytest.mark.db

DB_URL = os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")
DB_ADMIN_URL = os.getenv("DB_ADMIN_URL", "postgresql://postgres@localhost:5432/tpch")
SF01_DB = os.getenv("TPCH_SF01_DB", "tpch_sf01")
MAIN_DB = conninfo_to_dict(DB_ADMIN_URL).get("dbname", "tpch")

SCHEMA = "t1_check"


def _connect(url: str, **kwargs) -> psycopg.Connection:
    return psycopg.connect(url, autocommit=True, connect_timeout=3, **kwargs)


def _base_joignable() -> bool:
    try:
        with _connect(DB_ADMIN_URL):
            return True
    except psycopg.OperationalError:
        return False


if not _base_joignable():
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("Base PostgreSQL injoignable alors que REQUIRE_DB=1", pytrace=False)
    pytest.skip(
        "Base PostgreSQL injoignable : lancer docker compose up -d db", allow_module_level=True
    )


@pytest.fixture(scope="module")
def admin():
    with _connect(DB_ADMIN_URL) as conn:
        yield conn


@pytest.fixture(scope="module")
def ro():
    with _connect(DB_URL) as conn:
        yield conn


@pytest.fixture(scope="module")
def table_de_test(admin):
    """Petite table créée par l'administrateur, supprimée à la fin des tests."""
    admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
    admin.execute(f"CREATE SCHEMA {SCHEMA}")
    admin.execute(f"CREATE TABLE {SCHEMA}.t (a int, b text)")
    admin.execute(
        f"INSERT INTO {SCHEMA}.t SELECT g, md5(g::text) FROM generate_series(1, 100000) g"
    )
    admin.execute(f"ANALYZE {SCHEMA}.t")
    yield f"{SCHEMA}.t"
    admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")


# --- Extensions -------------------------------------------------------------------------


@pytest.mark.parametrize("dbname", [MAIN_DB, SF01_DB])
def test_extensions_installees(dbname):
    with _connect(make_conninfo(DB_ADMIN_URL, dbname=dbname)) as conn:
        noms = {r[0] for r in conn.execute("SELECT extname FROM pg_extension")}
    assert {"pg_stat_statements", "hypopg"} <= noms


def test_pg_stat_statements_precharge(admin):
    valeur = admin.execute("SHOW shared_preload_libraries").fetchone()[0]
    assert "pg_stat_statements" in valeur


# --- Ce que readonly_user doit pouvoir faire ---------------------------------------------


def test_session_en_lecture_seule_par_defaut(ro):
    assert ro.execute("SHOW default_transaction_read_only").fetchone()[0] == "on"
    assert ro.execute("SHOW statement_timeout").fetchone()[0] == "2min"


def test_readonly_lit_le_texte_des_requetes_des_autres_roles(admin, ro):
    admin.execute("SELECT count(*) AS t1_marqueur FROM pg_class")
    lignes = ro.execute(
        """
        SELECT s.query
        FROM pg_stat_statements s
        JOIN pg_roles r ON r.oid = s.userid
        WHERE r.rolname = %s
          AND s.query LIKE %s
        """,
        (conninfo_to_dict(DB_ADMIN_URL).get("user", "postgres"), "%t1_marqueur%"),
    ).fetchall()
    assert lignes, "la requête de l'administrateur n'apparaît pas dans pg_stat_statements"
    assert all("insufficient privilege" not in q for (q,) in lignes)


def test_readonly_lit_les_tables(ro, table_de_test):
    assert ro.execute(f"SELECT count(*) FROM {table_de_test}").fetchone()[0] == 100000


def test_explain_analyze_json(ro, table_de_test):
    (plan,) = ro.execute(
        f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM {table_de_test} WHERE a = 42"
    ).fetchone()
    plan = plan if isinstance(plan, list) else json.loads(plan)
    assert plan[0]["Plan"]["Node Type"] == "Seq Scan"
    assert "Execution Time" in plan[0]


def _plan_estime(conn: psycopg.Connection, requete: str) -> dict:
    """Nœud racine du plan EXPLAIN (sans ANALYZE : seul mode où HypoPG agit)."""
    return conn.execute(f"EXPLAIN (FORMAT JSON) {requete}").fetchone()[0][0]["Plan"]


def test_hypopg_fonctionne_en_lecture_seule(ro, table_de_test):
    requete = f"SELECT * FROM {table_de_test} WHERE a = 42"
    try:
        avant = _plan_estime(ro, requete)
        ro.execute(
            "SELECT * FROM hypopg_create_index(%s)", (f"CREATE INDEX ON {table_de_test} (a)",)
        )
        apres = _plan_estime(ro, requete)
        assert avant["Node Type"] == "Seq Scan"
        assert apres["Node Type"] in {"Index Scan", "Index Only Scan", "Bitmap Heap Scan"}
        assert apres["Total Cost"] < avant["Total Cost"]
    finally:
        ro.execute("SELECT hypopg_reset()")


# --- Ce que readonly_user ne doit jamais pouvoir faire -----------------------------------


def test_creation_bloquee_par_la_transaction_en_lecture_seule(ro):
    with pytest.raises(errors.ReadOnlySqlTransaction):
        ro.execute("CREATE TABLE public.interdit (x int)")


def test_creation_de_table_refusee_meme_hors_lecture_seule():
    """Même si l'utilisateur désactive le garde-fou de session, les droits l'arrêtent."""
    with _connect(DB_URL) as conn:
        conn.execute("SET default_transaction_read_only = off")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE public.interdit (x int)")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("CREATE TEMP TABLE interdit (x int)")


def test_index_reel_refuse(table_de_test):
    with _connect(DB_URL) as conn:
        conn.execute("SET default_transaction_read_only = off")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute(f"CREATE INDEX ON {table_de_test} (a)")


def test_ecriture_refusee(table_de_test):
    with _connect(DB_URL) as conn:
        conn.execute("SET default_transaction_read_only = off")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute(f"DELETE FROM {table_de_test}")


def test_reinitialisation_des_statistiques_refusee(ro):
    with pytest.raises(errors.InsufficientPrivilege):
        ro.execute("SELECT pg_stat_statements_reset()")
