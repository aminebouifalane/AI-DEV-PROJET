"""Critères de fin de la tâche T2 sur data/sample/ (sans base de données).

Vérifie que l'échantillon produit par scripts/make_sample.sh est réel et complet :
8 tables, 100 lignes (5 pour region, 25 pour nation), en-têtes conformes au schéma,
schéma avec clés primaires et sans index secondaire, taille totale < 3 Mo.
"""

import csv
from pathlib import Path

import pytest

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample"

COLUMNS = {
    "region": ["r_regionkey", "r_name", "r_comment"],
    "nation": ["n_nationkey", "n_name", "n_regionkey", "n_comment"],
    "part": [
        "p_partkey", "p_name", "p_mfgr", "p_brand", "p_type",
        "p_size", "p_container", "p_retailprice", "p_comment",
    ],
    "supplier": [
        "s_suppkey", "s_name", "s_address", "s_nationkey", "s_phone", "s_acctbal", "s_comment",
    ],
    "partsupp": ["ps_partkey", "ps_suppkey", "ps_availqty", "ps_supplycost", "ps_comment"],
    "customer": [
        "c_custkey", "c_name", "c_address", "c_nationkey",
        "c_phone", "c_acctbal", "c_mktsegment", "c_comment",
    ],
    "orders": [
        "o_orderkey", "o_custkey", "o_orderstatus", "o_totalprice", "o_orderdate",
        "o_orderpriority", "o_clerk", "o_shippriority", "o_comment",
    ],
    "lineitem": [
        "l_orderkey", "l_partkey", "l_suppkey", "l_linenumber", "l_quantity",
        "l_extendedprice", "l_discount", "l_tax", "l_returnflag", "l_linestatus",
        "l_shipdate", "l_commitdate", "l_receiptdate", "l_shipinstruct", "l_shipmode",
        "l_comment",
    ],
}  # fmt: skip

EXPECTED_ROWS = {t: 100 for t in COLUMNS} | {"region": 5, "nation": 25}


def _read(table: str) -> tuple[list[str], list[list[str]]]:
    with (SAMPLE / "tables" / f"{table}_100.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


@pytest.mark.parametrize("table", COLUMNS)
def test_table_echantillon(table):
    header, rows = _read(table)
    assert header == COLUMNS[table]
    assert len(rows) == EXPECTED_ROWS[table]
    assert all(len(r) == len(header) for r in rows)
    assert all(v != "" for r in rows for v in r), "valeur vide dans l'échantillon"


def test_lignes_triees_par_cle():
    _, rows = _read("lineitem")
    keys = [(int(r[0]), int(r[3])) for r in rows]
    assert keys == sorted(keys)
    assert len(set(keys)) == len(keys)


def test_schema_cles_primaires_sans_index():
    schema = (SAMPLE / "schema.sql").read_text(encoding="utf-8")
    assert schema.count("CREATE TABLE public.") == 8
    assert schema.count("PRIMARY KEY") == 8
    assert "CREATE INDEX" not in schema


def test_pas_de_bom_ni_donnees_inventees():
    for path in SAMPLE.rglob("*"):
        if path.is_file():
            assert not path.read_bytes().startswith(b"\xef\xbb\xbf"), f"BOM dans {path.name}"
    assert not (SAMPLE / "pg_stat_statements_sample.csv").exists() or (
        "1839201" not in (SAMPLE / "pg_stat_statements_sample.csv").read_text(encoding="utf-8")
    ), "ancien export pg_stat_statements inventé encore présent"


def test_taille_totale_inferieure_a_3_mo():
    total = sum(p.stat().st_size for p in SAMPLE.rglob("*") if p.is_file())
    assert total < 3 * 1024 * 1024
