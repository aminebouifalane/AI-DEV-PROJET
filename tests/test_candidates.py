"""T8 : extraction des index candidats (src/candidates.py), sans base de données."""

from src.candidates import (
    Candidate,
    aggregate_candidates,
    candidates,
    covered_by_pk,
    extract_columns,
)


def _cols(sql):
    return {(t, c): sorted(v) for (t, c), v in extract_columns(sql).items()}


def test_where_et_order_by_non_prefixe():
    sql = (
        "select l_orderkey, l_partkey, l_shipdate from lineitem "
        "where l_suppkey = 351 order by l_shipdate"
    )
    assert _cols(sql) == {
        ("lineitem", "l_suppkey"): ["where"],
        ("lineitem", "l_shipdate"): ["order_by"],
    }


def test_alias_d_expression_ignore_dans_order_by():
    sql = (
        "select l_orderkey, l_receiptdate - l_commitdate as retard from lineitem "
        "where l_receiptdate > l_commitdate order by retard desc"
    )
    assert set(_cols(sql)) == {("lineitem", "l_receiptdate"), ("lineitem", "l_commitdate")}


def test_jointure_explicite_et_implicite():
    explicit = (
        "select o.o_orderkey from orders o join lineitem l on l.l_orderkey = o.o_orderkey "
        "where o.o_custkey = 10"
    )
    implicit = (
        "select o.o_orderkey from orders o, lineitem l where l.l_orderkey = o.o_orderkey "
        "and o.o_custkey = 10"
    )
    for sql in (explicit, implicit):
        cols = _cols(sql)
        assert cols[("lineitem", "l_orderkey")] == ["join"]
        assert cols[("orders", "o_custkey")] == ["where"]


def test_orders_skew_distinguee_de_orders():
    sql = (
        "select c.c_name from customer c join orders_skew o on o.o_custkey = c.c_custkey "
        "where o.o_orderdate > date '1995-01-01'"
    )
    tables = {t for t, _ in extract_columns(sql)}
    assert tables == {"customer", "orders_skew"}


def test_fonction_sur_colonne_reste_candidate():
    sql = "select l_orderkey from lineitem where coalesce(l_partkey, 0) = 7157"
    assert candidates(sql) == [Candidate("lineitem", ("l_partkey",), "where")]


def test_prefixe_de_cle_primaire_ecarte():
    assert covered_by_pk("lineitem", ("l_orderkey",))
    assert covered_by_pk("lineitem", ("l_orderkey", "l_linenumber"))
    assert covered_by_pk("partsupp", ("ps_partkey",))
    assert not covered_by_pk("lineitem", ("l_orderkey", "l_quantity"))
    assert not covered_by_pk("partsupp", ("ps_suppkey",))
    sql = (
        "select o.o_orderkey from orders o join lineitem l on l.l_orderkey = o.o_orderkey "
        "where o.o_custkey = 10"
    )
    ddl = {c.ddl for c in candidates(sql)}
    assert ddl == {
        "CREATE INDEX ON orders (o_custkey)",
        "CREATE INDEX ON orders (o_custkey, o_orderkey)",
        "CREATE INDEX ON orders (o_orderkey, o_custkey)",
    }


def test_composes_dans_les_deux_ordres_et_petites_tables_ecartees():
    sql = (
        "select c.c_name from customer c, nation n where c.c_nationkey = n.n_nationkey "
        "and c.c_mktsegment = 'BUILDING'"
    )
    got = {(c.table, c.columns, c.position) for c in candidates(sql)}
    assert got == {
        ("customer", ("c_mktsegment",), "where"),
        ("customer", ("c_nationkey",), "join"),
        ("customer", ("c_mktsegment", "c_nationkey"), "where"),
        ("customer", ("c_nationkey", "c_mktsegment"), "join"),
    }


# --- T10 : famille « clé de GROUP BY + colonne agrégée » (hors du domaine de M2) -------------

Q18 = (
    "select c_name, c_custkey, o_orderkey, o_orderdate, o_totalprice, sum(l_quantity) "
    "from customer, orders, lineitem where o_orderkey in (select l_orderkey from lineitem "
    "group by l_orderkey having sum(l_quantity) > 300) and c_custkey = o_custkey "
    "and o_orderkey = l_orderkey group by c_name, c_custkey, o_orderkey, o_orderdate, "
    "o_totalprice order by o_totalprice desc, o_orderdate limit 100"
)


def test_q18_famille_agregat_et_d2_inchange():
    assert [(c.table, c.columns, c.position) for c in aggregate_candidates(Q18)] == [
        ("lineitem", ("l_orderkey", "l_quantity"), "group_by")
    ]
    # candidates() (D2) ne change pas : il ne produit toujours aucun candidat sur lineitem.
    assert all(c.table == "orders" for c in candidates(Q18)) and len(candidates(Q18)) == 15


def test_agregat_meme_table_meme_portee_seulement():
    sql = (
        "select o_custkey, sum(o_totalprice) from orders "
        "where o_orderkey in (select l_orderkey from lineitem group by l_orderkey "
        "having max(l_tax) > 0) group by o_custkey"
    )
    got = {(c.table, c.columns) for c in aggregate_candidates(sql)}
    assert got == {("orders", ("o_custkey", "o_totalprice")), ("lineitem", ("l_orderkey", "l_tax"))}


def test_agregat_exclusions():
    # Préfixe de clé primaire, petite table, doublon d'un candidat de candidates().
    assert (
        aggregate_candidates(
            "select l_orderkey, count(l_linenumber) from lineitem group by l_orderkey"
        )
        == []
    )
    assert (
        aggregate_candidates(
            "select n_regionkey, count(n_nationkey) from nation group by n_regionkey"
        )
        == []
    )
    sql = "select l_suppkey, sum(l_tax) from lineitem where l_tax > 0 group by l_suppkey"
    standard = {(c.table, c.columns) for c in candidates(sql)}
    assert ("lineitem", ("l_suppkey", "l_tax")) not in standard
    assert [c.columns for c in aggregate_candidates(sql)] == [("l_suppkey", "l_tax")]
    sql2 = (
        "select l_suppkey, sum(l_tax) from lineitem where l_suppkey > 0 and l_tax > 0 "
        "group by l_suppkey"
    )
    assert aggregate_candidates(sql2) == []  # (l_suppkey, l_tax) déjà produit par candidates()
