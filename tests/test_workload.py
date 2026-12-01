"""Critères de fin de la tâche T3 sur les fichiers produits (sans base de données).

- 22 requêtes TPC-H + 2 requêtes orders_skew, analysables par sqlglot (dialecte PostgreSQL) ;
- data/workload/queries.jsonl : un exemplaire par requête et par base, queryid entier ;
- export réel de pg_stat_statements (pas de données inventées) ;
- 3 plans EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) réels dans data/sample/plans/.
"""

import csv
import json
from pathlib import Path

import pytest
import sqlglot

ROOT = Path(__file__).resolve().parents[1]
QUERY_DIR = ROOT / "scripts" / "sql" / "queries"
QUERIES_JSONL = ROOT / "data" / "workload" / "queries.jsonl"
SAMPLE = ROOT / "data" / "sample"

NAMES = [f"q{i:02d}" for i in range(1, 23)] + ["s01", "s02"]


def _entries() -> list[dict]:
    with QUERIES_JSONL.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_fichiers_de_requetes_presents():
    assert sorted(p.stem for p in QUERY_DIR.glob("*.sql")) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_requete_analysable_par_sqlglot(name):
    sql = (QUERY_DIR / f"{name}.sql").read_text(encoding="utf-8")
    expressions = sqlglot.parse(sql, read="postgres")
    assert len([e for e in expressions if e is not None]) == 1


def test_queries_jsonl_complet():
    entries = _entries()
    assert {e["db"] for e in entries} == {"tpch", "tpch_sf01"}
    for db in ("tpch", "tpch_sf01"):
        assert sorted(e["query_name"] for e in entries if e["db"] == db) == NAMES
    for e in entries:
        assert set(e) == {"query_name", "db", "sql", "queryid", "status"}
        assert isinstance(e["queryid"], int) and e["queryid"] != 0
        assert e["status"] in {"ok", "timeout"}
        assert "$1" not in e["sql"], "l'exemplaire doit contenir de vraies valeurs"


def test_la_plupart_des_requetes_terminent():
    ok = [e for e in _entries() if e["status"] == "ok"]
    assert len(ok) >= 40, "trop de requêtes ont dépassé le délai"


def test_export_pg_stat_statements_reel():
    path = SAMPLE / "pg_stat_statements_sample.csv"
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert 20 <= len(rows) <= 100
    ids = {int(e["queryid"]) for e in _entries()}
    assert sum(int(r["queryid"]) in ids for r in rows) >= 20
    assert all(int(r["calls"]) >= 1 and float(r["total_exec_time_ms"]) > 0 for r in rows)
    assert not any(
        r["query"].lstrip().upper().startswith("EXPLAIN") for r in rows
    ), "texte de requête pollué par EXPLAIN"
    assert "1839201" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["q03", "q09", "q18"])
def test_plan_reel(name):
    plan = json.loads((SAMPLE / "plans" / f"{name}_explain.json").read_text(encoding="utf-8"))
    assert plan[0]["Execution Time"] > 0
    assert "Shared Hit Blocks" in plan[0]["Plan"]
    assert "Actual Rows" in plan[0]["Plan"]


def test_requetes_copiees_dans_l_echantillon():
    for name in NAMES:
        original = (QUERY_DIR / f"{name}.sql").read_bytes()
        assert (SAMPLE / "queries" / f"{name}.sql").read_bytes() == original
