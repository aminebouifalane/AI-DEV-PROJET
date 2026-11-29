"""Critère de fin de T2 (partie échantillon) : data/sample/ contient le schéma réel et
100 lignes de chaque table, et reste sous 3 Mo. Ne demande pas la base."""

import csv
from pathlib import Path

import pytest

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample"

# Table -> (nombre de lignes de données attendu, première colonne)
TABLES = {
    "region": (5, "r_regionkey"),
    "nation": (25, "n_nationkey"),
    "part": (100, "p_partkey"),
    "supplier": (100, "s_suppkey"),
    "partsupp": (100, "ps_partkey"),
    "customer": (100, "c_custkey"),
    "orders": (100, "o_orderkey"),
    "lineitem": (100, "l_orderkey"),
}


def test_schema_present_avec_les_cles():
    schema = (SAMPLE / "schema.sql").read_text(encoding="utf-8")
    for table in TABLES:
        assert f"CREATE TABLE public.{table} " in schema
    assert schema.count("PRIMARY KEY") == 8


@pytest.mark.parametrize("table", TABLES)
def test_csv_de_chaque_table(table):
    attendu, premiere_colonne = TABLES[table]
    with open(SAMPLE / "tables" / f"{table}_100.csv", encoding="utf-8", newline="") as f:
        lignes = list(csv.reader(f))
    assert lignes[0][0] == premiere_colonne
    assert len(lignes) - 1 == attendu


def test_echantillon_sous_3_mo():
    taille = sum(f.stat().st_size for f in SAMPLE.rglob("*") if f.is_file())
    assert taille < 3 * 1024 * 1024
