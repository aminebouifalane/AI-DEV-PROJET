"""T5 : les 30 gabarits de requêtes du jeu D1 et les défauts compatibles avec chacun.

Chaque gabarit décrit :
- sa requête (constantes tirées au hasard avec une graine fixe, injectées par str.format) ;
- les index « sains » qui le rendent rapide (créés dans une transaction annulée) ;
- les classes compatibles et, pour chaque défaut, ce qui change :
    index_manquant      : index de im_drop non créés, balayage séquentiel attendu sur im_target ;
    fonction_colonne    : requête fc_sql (fonction sur la colonne filtrée, index présent) ;
    tri_disque          : work_mem réduit, requête td_sql si elle diffère ;
    jointure_inadaptee  : boucles imbriquées forcées (hash, merge, memoize, index et bitmap
                          désactivés), index de ji_drop non créés ;
    mauvaise_estimation : requête me_sql si elle diffère (prédicats corrélés, clients
                          « chauds » de orders_skew) et faux n_distinct sur les colonnes de
                          me_columns, suivi d'un ANALYZE (dans la transaction annulée) ;
- test=True pour les 6 gabarits mis de côté (jamais vus à l'entraînement, GroupKFold).

Les constantes respectent TPC-H : les clients dont la clé est multiple de 3 n'ont aucune commande.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

S, IM, TD, JI, ME, FC = (
    "saine",
    "index_manquant",
    "tri_disque",
    "jointure_inadaptee",
    "mauvaise_estimation",
    "fonction_colonne",
)
CLASSES = (S, IM, TD, JI, ME, FC)

SCALES = {0.1: {"cust": 15_000, "part": 20_000, "supp": 1_000},
          1: {"cust": 150_000, "part": 200_000, "supp": 10_000}}  # fmt: skip

SEGMENTS = ["AUTOMOBILE", "BUILDING", "FURNITURE", "HOUSEHOLD", "MACHINERY"]
SHIPMODES = ["REG AIR", "AIR", "RAIL", "SHIP", "TRUCK", "MAIL", "FOB"]
CONTAINERS = [
    f"{a} {b}"
    for a in ["SM", "LG", "MED", "JUMBO", "WRAP"]
    for b in ["CASE", "BOX", "BAG", "JAR", "PKG", "PACK", "CAN", "DRUM"]
]
TYPE_1 = ["STANDARD", "SMALL", "MEDIUM", "LARGE", "ECONOMY", "PROMO"]
TYPES = [
    f"{a} {b} {c}"
    for a in TYPE_1
    for b in ["ANODIZED", "BURNISHED", "PLATED", "POLISHED", "BRUSHED"]
    for c in ["TIN", "NICKEL", "BRASS", "STEEL", "COPPER"]
]

Params = Callable[[random.Random, float, str], dict]


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    sql: str
    params: Params
    indexes: tuple[str, ...]
    classes: frozenset[str]
    im_drop: tuple[str, ...] = ()
    im_target: str | None = None
    ji_drop: tuple[str, ...] = ()
    fc_sql: str | None = None
    fc_target: str | None = None
    td_sql: str | None = None
    me_sql: str | None = None
    me_columns: tuple[tuple[str, str], ...] = ()
    test: bool = False

    def sql_for(self, label: str) -> str:
        if label == FC:
            return self.fc_sql or self.sql
        if label == TD:
            return self.td_sql or self.sql
        if label == ME:
            return self.me_sql or self.sql
        return self.sql

    def indexes_for(self, label: str) -> tuple[str, ...]:
        skip = {IM: self.im_drop, JI: self.ji_drop}.get(label, ())
        return tuple(i for i in self.indexes if i not in skip)

    def render(self, label: str, rng: random.Random, scale: float) -> str:
        return " ".join(self.sql_for(label).format(**self.params(rng, scale, label)).split())


# --- tirages ------------------------------------------------------------------------------


def _date(rng: random.Random, lo: str = "1993-01-01", hi: str = "1997-12-31") -> str:
    a, b = date.fromisoformat(lo), date.fromisoformat(hi)
    return (a + timedelta(days=rng.randint(0, (b - a).days))).isoformat()


def _month(rng: random.Random, lo: str = "1993-01-01", hi: str = "1997-10-01") -> str:
    return _date(rng, lo, hi)[:8] + "01"


def _custkey(rng: random.Random, scale: float, lo: int = 1) -> int:
    """Client qui a des commandes dans orders (clé non multiple de 3)."""
    while True:
        k = rng.randint(lo, SCALES[scale]["cust"])
        if k % 3:
            return k


def _cold_custkey(rng: random.Random, scale: float) -> int:
    """Client ordinaire de orders_skew (hors du 1 % de clients « chauds »)."""
    return _custkey(rng, scale, lo=SCALES[scale]["cust"] // 100 + 1)


def _hot_custkey(rng: random.Random, scale: float) -> int:
    return rng.randint(1, SCALES[scale]["cust"] // 100)


def _brand(rng: random.Random) -> str:
    return f"Brand#{rng.randint(1, 5)}{rng.randint(1, 5)}"


def _part(rng, scale):
    return rng.randint(1, SCALES[scale]["part"])


def _supp(rng, scale):
    return rng.randint(1, SCALES[scale]["supp"])


# --- les 30 gabarits ------------------------------------------------------------------------

ALL_BUT_JI_TD = frozenset({S, IM, ME, FC})

TEMPLATES: list[Template] = [
    Template(
        "t01",
        "lignes d'une pièce",
        "select l_orderkey, l_linenumber, l_quantity, l_extendedprice from lineitem "
        "where l_partkey = {partkey}",
        lambda r, s, lab: {"partkey": _part(r, s)},
        ("lineitem (l_partkey)",),
        ALL_BUT_JI_TD,
        im_drop=("lineitem (l_partkey)",),
        im_target="lineitem",
        fc_sql="select l_orderkey, l_linenumber, l_quantity, l_extendedprice from lineitem "
        "where coalesce(l_partkey, 0) = {partkey}",
        fc_target="lineitem",
        me_columns=(("lineitem", "l_partkey"),),
    ),
    Template(
        "t02",
        "lignes d'un fournisseur triées par date",
        "select l_orderkey, l_partkey, l_shipdate, l_quantity from lineitem "
        "where l_suppkey = {suppkey} order by l_shipdate",
        lambda r, s, lab: {"suppkey": _supp(r, s)},
        ("lineitem (l_suppkey)",),
        ALL_BUT_JI_TD,
        im_drop=("lineitem (l_suppkey)",),
        im_target="lineitem",
        fc_sql="select l_orderkey, l_partkey, l_shipdate, l_quantity from lineitem "
        "where coalesce(l_suppkey, 0) = {suppkey} order by l_shipdate",
        fc_target="lineitem",
        me_columns=(("lineitem", "l_suppkey"),),
    ),
    Template(
        "t03",
        "expéditions de quelques jours par drapeaux",
        "select l_returnflag, l_linestatus, sum(l_quantity) as qte, count(*) as n from lineitem "
        "where l_shipdate between date '{d}' and date '{d}' + {k} "
        "group by l_returnflag, l_linestatus",
        lambda r, s, lab: {"d": _date(r), "k": r.randint(1, 7)},
        ("lineitem (l_shipdate)",),
        ALL_BUT_JI_TD,
        im_drop=("lineitem (l_shipdate)",),
        im_target="lineitem",
        fc_sql="select l_returnflag, l_linestatus, sum(l_quantity) as qte, count(*) as n "
        "from lineitem where date_trunc('day', l_shipdate) between date '{d}' "
        "and date '{d}' + {k} group by l_returnflag, l_linestatus",
        fc_target="lineitem",
        me_sql="select l_returnflag, l_linestatus, sum(l_quantity) as qte, count(*) as n "
        "from lineitem where l_shipdate between date '{d}' and date '{d}' + {k} "
        "and l_receiptdate between date '{d}' and date '{d}' + {k} "
        "group by l_returnflag, l_linestatus",
    ),
    Template(
        "t04",
        "lignes de quelques mois triées par prix",
        "select l_orderkey, l_partkey, l_extendedprice from lineitem "
        "where l_shipdate >= date '{d}' and l_shipdate < date '{d}' + interval '{m} month' "
        "order by l_extendedprice desc",
        lambda r, s, lab: {"d": _month(r), "m": r.randint(1, 6 if lab == TD else 3)},
        ("lineitem (l_shipdate)",),
        frozenset({S, TD}),
    ),
    Template(
        "t05",
        "lignes reçues en retard, triées par retard",
        "select l_orderkey, l_linenumber, l_receiptdate - l_commitdate as retard from lineitem "
        "where l_receiptdate between date '{d}' and date '{d}' + {k} "
        "and l_receiptdate > l_commitdate order by retard desc, l_orderkey",
        lambda r, s, lab: {"d": _date(r), "k": r.randint(30, 90) if lab == TD else r.randint(1, 7)},
        ("lineitem (l_receiptdate)",),
        frozenset({S, IM, TD, ME, FC}),
        im_drop=("lineitem (l_receiptdate)",),
        im_target="lineitem",
        fc_sql="select l_orderkey, l_linenumber, l_receiptdate - l_commitdate as retard "
        "from lineitem where date_trunc('day', l_receiptdate) between date '{d}' "
        "and date '{d}' + {k} and l_receiptdate > l_commitdate order by retard desc, l_orderkey",
        fc_target="lineitem",
        me_sql="select l_orderkey, l_linenumber, l_receiptdate - l_commitdate as retard "
        "from lineitem where l_receiptdate between date '{d}' and date '{d}' + {k} "
        "and l_shipdate between date '{d}' and date '{d}' + {k} "
        "and l_receiptdate > l_commitdate order by retard desc, l_orderkey",
        test=True,
    ),
    Template(
        "t06",
        "commandes d'un client",
        "select o_orderkey, o_orderdate, o_totalprice from orders "
        "where o_custkey = {custkey} order by o_orderdate",
        lambda r, s, lab: {"custkey": _custkey(r, s)},
        ("orders (o_custkey)",),
        ALL_BUT_JI_TD,
        im_drop=("orders (o_custkey)",),
        im_target="orders",
        fc_sql="select o_orderkey, o_orderdate, o_totalprice from orders "
        "where coalesce(o_custkey, 0) = {custkey} order by o_orderdate",
        fc_target="orders",
        me_columns=(("orders", "o_custkey"),),
    ),
    Template(
        "t07",
        "commandes d'une période triées par montant",
        "select o_orderkey, o_custkey, o_totalprice from orders "
        "where o_orderdate between date '{d}' and date '{d}' + {k} order by o_totalprice desc",
        lambda r, s, lab: {
            "d": _date(r),
            "k": {IM: r.randint(7, 30), FC: r.randint(7, 30), TD: r.randint(60, 120)}.get(
                lab, r.randint(7, 90)
            ),
        },
        ("orders (o_orderdate)",),
        frozenset({S, IM, TD, FC}),
        im_drop=("orders (o_orderdate)",),
        im_target="orders",
        fc_sql="select o_orderkey, o_custkey, o_totalprice from orders "
        "where date_trunc('day', o_orderdate) between date '{d}' and date '{d}' + {k} "
        "order by o_totalprice desc",
        fc_target="orders",
    ),
    Template(
        "t08",
        "commandes d'un statut sur un mois, par priorité",
        "select o_orderpriority, count(*) as n from orders where o_orderstatus = '{st}' "
        "and o_orderdate >= date '{d}' and o_orderdate < date '{d}' + interval '1 month' "
        "group by o_orderpriority order by o_orderpriority",
        lambda r, s, lab: _t08_params(r, lab),
        ("orders (o_orderdate)",),
        ALL_BUT_JI_TD,
        im_drop=("orders (o_orderdate)",),
        im_target="orders",
        fc_sql="select o_orderpriority, count(*) as n from orders where o_orderstatus = '{st}' "
        "and date_trunc('month', o_orderdate) = date '{m}' "
        "group by o_orderpriority order by o_orderpriority",
        fc_target="orders",
    ),
    Template(
        "t09",
        "clients d'un segment et d'une nation triés par solde",
        "select c_custkey, c_name, c_acctbal from customer "
        "where c_mktsegment = '{seg}' and c_nationkey = {nat} order by c_acctbal desc",
        lambda r, s, lab: {"seg": r.choice(SEGMENTS), "nat": r.randint(0, 24)},
        ("customer (c_nationkey, c_mktsegment)",),
        ALL_BUT_JI_TD,
        im_drop=("customer (c_nationkey, c_mktsegment)",),
        im_target="customer",
        fc_sql="select c_custkey, c_name, c_acctbal from customer "
        "where lower(c_mktsegment) = lower('{seg}') and coalesce(c_nationkey, 0) = {nat} "
        "order by c_acctbal desc",
        fc_target="customer",
        me_columns=(("customer", "c_nationkey"), ("customer", "c_mktsegment")),
    ),
    Template(
        "t10",
        "clients d'une tranche de solde",
        "select c_custkey, c_name, c_acctbal from customer "
        "where c_acctbal between {a} and {a} + {w} order by c_acctbal",
        lambda r, s, lab: {"a": f"{r.uniform(-999, 9900):.2f}", "w": r.randint(5, 50)},
        ("customer (c_acctbal)",),
        frozenset({S, IM, FC}),
        im_drop=("customer (c_acctbal)",),
        im_target="customer",
        fc_sql="select c_custkey, c_name, c_acctbal from customer "
        "where coalesce(c_acctbal, 0) between {a} and {a} + {w} order by c_acctbal",
        fc_target="customer",
    ),
    Template(
        "t11",
        "pièces d'une marque et d'une taille",
        "select p_partkey, p_name, p_retailprice from part "
        "where p_brand = '{brand}' and p_size = {size}",
        lambda r, s, lab: {"brand": _brand(r), "size": r.randint(1, 50)},
        ("part (p_brand, p_size)",),
        ALL_BUT_JI_TD,
        im_drop=("part (p_brand, p_size)",),
        im_target="part",
        fc_sql="select p_partkey, p_name, p_retailprice from part "
        "where lower(p_brand) = lower('{brand}') and p_size = {size}",
        fc_target="part",
        me_columns=(("part", "p_brand"), ("part", "p_size")),
        test=True,
    ),
    Template(
        "t12",
        "pièces d'un type triées par prix",
        "select p_partkey, p_name, p_retailprice from part "
        "where p_type = '{ptype}' order by p_retailprice",
        lambda r, s, lab: {"ptype": r.choice(TYPES)},
        ("part (p_type)",),
        frozenset({S, IM, FC}),
        im_drop=("part (p_type)",),
        im_target="part",
        fc_sql="select p_partkey, p_name, p_retailprice from part "
        "where upper(p_type) = '{ptype}' order by p_retailprice",
        fc_target="part",
    ),
    Template(
        "t13",
        "fournitures d'un fournisseur triées par coût",
        "select ps_partkey, ps_availqty, ps_supplycost from partsupp "
        "where ps_suppkey = {suppkey} order by ps_supplycost",
        lambda r, s, lab: {"suppkey": _supp(r, s)},
        ("partsupp (ps_suppkey)",),
        # Pas d'index_manquant : sans cet index, PostgreSQL parcourt la clé primaire
        # (ps_partkey, ps_suppkey) au lieu d'un balayage séquentiel (pilote du 2 décembre).
        frozenset({S, ME, FC}),
        fc_sql="select ps_partkey, ps_availqty, ps_supplycost from partsupp "
        "where coalesce(ps_suppkey, 0) = {suppkey} order by ps_supplycost",
        fc_target="partsupp",
        me_columns=(("partsupp", "ps_suppkey"),),
    ),
    Template(
        "t14",
        "commandes (orders_skew) d'un client",
        "select o_orderkey, o_orderdate, o_totalprice from orders_skew "
        "where o_custkey = {custkey} order by o_orderdate",
        lambda r, s, lab: {"custkey": _hot_custkey(r, s) if lab == ME else _cold_custkey(r, s)},
        ("orders_skew (o_custkey)",),
        ALL_BUT_JI_TD,
        im_drop=("orders_skew (o_custkey)",),
        im_target="orders_skew",
        fc_sql="select o_orderkey, o_orderdate, o_totalprice from orders_skew "
        "where coalesce(o_custkey, 0) = {custkey} order by o_orderdate",
        fc_target="orders_skew",
        me_columns=(("orders_skew", "o_custkey"),),
        test=True,
    ),
    Template(
        "t15",
        "commandes (orders_skew) d'une tranche de clients, par priorité",
        "select o_orderpriority, count(*) as n, sum(o_totalprice) as montant from orders_skew "
        "where o_custkey between {c} and {c} + {w} "
        "group by o_orderpriority order by o_orderpriority",
        lambda r, s, lab: {"c": _cold_custkey(r, s), "w": r.randint(20, 100)},
        ("orders_skew (o_custkey)",),
        frozenset({S, IM, ME}),
        im_drop=("orders_skew (o_custkey)",),
        im_target="orders_skew",
        me_columns=(("orders_skew", "o_custkey"),),
    ),
    Template(
        "t16",
        "montant des commandes d'un client",
        "select o.o_orderkey, o.o_orderdate, sum(l.l_extendedprice * (1 - l.l_discount)) "
        "as montant from orders o join lineitem l on l.l_orderkey = o.o_orderkey "
        "where o.o_custkey = {custkey} group by o.o_orderkey, o.o_orderdate",
        lambda r, s, lab: {"custkey": _custkey(r, s)},
        ("orders (o_custkey)",),
        ALL_BUT_JI_TD,
        im_drop=("orders (o_custkey)",),
        im_target="orders",
        fc_sql="select o.o_orderkey, o.o_orderdate, "
        "sum(l.l_extendedprice * (1 - l.l_discount)) as montant from orders o "
        "join lineitem l on l.l_orderkey = o.o_orderkey "
        "where coalesce(o.o_custkey, 0) = {custkey} group by o.o_orderkey, o.o_orderdate",
        fc_target="orders",
        me_columns=(("orders", "o_custkey"),),
    ),
    Template(
        "t17",
        "revenu par commande d'un segment (proche de Q3, sans LIMIT)",
        "select l.l_orderkey, sum(l.l_extendedprice * (1 - l.l_discount)) as revenu, "
        "o.o_orderdate, o.o_shippriority from customer c, orders o, lineitem l "
        "where c.c_mktsegment = '{seg}' and c.c_custkey = o.o_custkey "
        "and l.l_orderkey = o.o_orderkey and o.o_orderdate < date '{d}' "
        "and l.l_shipdate > date '{d}' "
        "group by l.l_orderkey, o.o_orderdate, o.o_shippriority order by revenu desc",
        lambda r, s, lab: {"seg": r.choice(SEGMENTS), "d": _date(r, "1995-03-01", "1995-03-31")},
        ("orders (o_orderdate)", "lineitem (l_shipdate)"),
        # Pas de « saine » : comme Q3, la requête est mal estimée même sans défaut (pilote).
        frozenset({TD}),
    ),
    Template(
        "t18",
        "lignes des fournisseurs d'une nation sur quelques jours",
        "select s.s_name, l.l_orderkey, l.l_quantity from supplier s "
        "join lineitem l on l.l_suppkey = s.s_suppkey where s.s_nationkey = {nat} "
        "and l.l_shipdate between date '{d}' and date '{d}' + {k}",
        lambda r, s, lab: {
            "nat": r.randint(0, 24),
            "d": _date(r),
            "k": r.randint(1, 3) if lab == JI else r.randint(1, 7),
        },
        ("supplier (s_nationkey)", "lineitem (l_suppkey)", "lineitem (l_shipdate)"),
        frozenset({S, IM, JI, ME}),
        im_drop=("lineitem (l_suppkey)", "lineitem (l_shipdate)"),
        im_target="lineitem",
        ji_drop=("lineitem (l_suppkey)",),
        me_sql="select s.s_name, l.l_orderkey, l.l_quantity from supplier s "
        "join lineitem l on l.l_suppkey = s.s_suppkey where s.s_nationkey = {nat} "
        "and l.l_shipdate between date '{d}' and date '{d}' + {k} "
        "and l.l_receiptdate between date '{d}' and date '{d}' + {k}",
    ),
    Template(
        "t19",
        "commandes des clients d'une nation sur quelques semaines",
        "select c.c_name, o.o_orderkey, o.o_totalprice from customer c "
        "join orders o on o.o_custkey = c.c_custkey where c.c_nationkey = {nat} "
        "and o.o_orderdate between date '{d}' and date '{d}' + {k}",
        lambda r, s, lab: {
            "nat": r.randint(0, 24),
            "seg": r.choice(SEGMENTS),
            "d": _date(r),
            "k": r.randint(7, 28),
        },
        ("customer (c_nationkey)", "orders (o_custkey)", "orders (o_orderdate)"),
        frozenset({S, IM, JI, ME, FC}),
        im_drop=("orders (o_custkey)", "orders (o_orderdate)"),
        im_target="orders",
        ji_drop=("orders (o_custkey)",),
        fc_sql="select c.c_name, o.o_orderkey, o.o_totalprice from customer c "
        "join orders o on o.o_custkey = c.c_custkey where coalesce(c.c_nationkey, 0) = {nat} "
        "and o.o_orderdate between date '{d}' and date '{d}' + {k}",
        fc_target="customer",
        me_sql="select c.c_name, o.o_orderkey, o.o_totalprice from customer c "
        "join orders o on o.o_custkey = c.c_custkey where c.c_nationkey = {nat} "
        "and c.c_mktsegment = '{seg}' "
        "and o.o_orderdate between date '{d}' and date '{d}' + {k}",
        me_columns=(("customer", "c_nationkey"), ("customer", "c_mktsegment")),
        test=True,
    ),
    Template(
        "t20",
        "lignes des pièces d'une marque et d'un conteneur",
        "select p.p_partkey, l.l_orderkey, l.l_quantity from part p "
        "join lineitem l on l.l_partkey = p.p_partkey where p.p_brand = '{brand}' "
        "and p.p_container = '{cont}' and l.l_shipdate between date '{d}' and date '{d}' + {k}",
        lambda r, s, lab: {
            "brand": _brand(r),
            "cont": r.choice(CONTAINERS),
            "d": _date(r),
            "k": r.randint(7, 30),
        },
        ("part (p_brand, p_container)", "lineitem (l_partkey)", "lineitem (l_shipdate)"),
        frozenset({S, IM, JI, ME}),
        im_drop=("lineitem (l_partkey)", "lineitem (l_shipdate)"),
        im_target="lineitem",
        ji_drop=("lineitem (l_partkey)",),
        me_columns=(("part", "p_brand"), ("part", "p_container")),
    ),
    Template(
        "t21",
        "retours par client sur un trimestre (proche de Q10, sans LIMIT)",
        "select c.c_custkey, c.c_name, sum(l.l_extendedprice * (1 - l.l_discount)) as revenu, "
        "c.c_acctbal, n.n_name from customer c, orders o, lineitem l, nation n "
        "where c.c_custkey = o.o_custkey and l.l_orderkey = o.o_orderkey "
        "and o.o_orderdate >= date '{d}' and o.o_orderdate < date '{d}' + interval '3 month' "
        "and l.l_returnflag = 'R' and c.c_nationkey = n.n_nationkey "
        "group by c.c_custkey, c.c_name, c.c_acctbal, n.n_name order by revenu desc",
        lambda r, s, lab: {"d": _date(r, "1993-01-01", "1994-12-31")},
        ("orders (o_orderdate)",),
        frozenset({S, TD, ME}),
        me_columns=(("lineitem", "l_returnflag"),),
        test=True,
    ),
    Template(
        "t22",
        "modes d'expédition et priorité (proche de Q12)",
        "select l.l_shipmode, sum(case when o.o_orderpriority in ('1-URGENT', '2-HIGH') "
        "then 1 else 0 end) as haute, count(*) as n from orders o "
        "join lineitem l on l.l_orderkey = o.o_orderkey "
        "where l.l_shipmode in ('{m1}', '{m2}') and l.l_commitdate < l.l_receiptdate "
        "and l.l_shipdate < l.l_commitdate "
        "and l.l_receiptdate between date '{d}' and date '{d}' + {k} "
        "group by l.l_shipmode order by l.l_shipmode",
        lambda r, s, lab: dict(
            zip(("m1", "m2"), r.sample(SHIPMODES, 2), strict=True),
            d=_date(r),
            k=r.randint(7, 30) if lab in (IM, FC) else r.randint(7, 365),
        ),
        ("lineitem (l_receiptdate)",),
        ALL_BUT_JI_TD,
        im_drop=("lineitem (l_receiptdate)",),
        im_target="lineitem",
        fc_sql="select l.l_shipmode, sum(case when o.o_orderpriority in ('1-URGENT', '2-HIGH') "
        "then 1 else 0 end) as haute, count(*) as n from orders o "
        "join lineitem l on l.l_orderkey = o.o_orderkey "
        "where l.l_shipmode in ('{m1}', '{m2}') and l.l_commitdate < l.l_receiptdate "
        "and l.l_shipdate < l.l_commitdate "
        "and date_trunc('day', l.l_receiptdate) between date '{d}' and date '{d}' + {k} "
        "group by l.l_shipmode order by l.l_shipmode",
        fc_target="lineitem",
        me_columns=(("lineitem", "l_shipmode"),),
    ),
    Template(
        "t23",
        "part des promotions sur quelques jours (proche de Q14)",
        "select 100.00 * sum(case when p.p_type like 'PROMO%' "
        "then l.l_extendedprice * (1 - l.l_discount) else 0 end) "
        "/ sum(l.l_extendedprice * (1 - l.l_discount)) as promo "
        "from lineitem l join part p on l.l_partkey = p.p_partkey "
        "where l.l_shipdate >= date '{d}' and l.l_shipdate < date '{d}' + {k}",
        lambda r, s, lab: {"d": _date(r), "k": r.randint(3, 30)},
        ("lineitem (l_shipdate)",),
        frozenset({S, IM, FC}),
        im_drop=("lineitem (l_shipdate)",),
        im_target="lineitem",
        fc_sql="select 100.00 * sum(case when p.p_type like 'PROMO%' "
        "then l.l_extendedprice * (1 - l.l_discount) else 0 end) "
        "/ sum(l.l_extendedprice * (1 - l.l_discount)) as promo "
        "from lineitem l join part p on l.l_partkey = p.p_partkey "
        "where date_trunc('day', l.l_shipdate) >= date '{d}' "
        "and date_trunc('day', l.l_shipdate) < date '{d}' + {k}",
        fc_target="lineitem",
        test=True,
    ),
    Template(
        "t24",
        "lignes des fournitures d'un fournisseur",
        "select ps.ps_partkey, l.l_orderkey, l.l_quantity from partsupp ps "
        "join lineitem l on l.l_partkey = ps.ps_partkey and l.l_suppkey = ps.ps_suppkey "
        "where ps.ps_suppkey = {suppkey} "
        "and l.l_shipdate between date '{d}' and date '{d}' + {k}",
        lambda r, s, lab: {"suppkey": _supp(r, s), "d": _date(r), "k": r.randint(30, 90)},
        ("partsupp (ps_suppkey)", "lineitem (l_partkey, l_suppkey)", "lineitem (l_shipdate)"),
        frozenset({S, IM, JI, ME}),
        im_drop=("lineitem (l_partkey, l_suppkey)", "lineitem (l_shipdate)"),
        im_target="lineitem",
        ji_drop=("lineitem (l_partkey, l_suppkey)",),
        me_columns=(("partsupp", "ps_suppkey"),),
    ),
    Template(
        "t25",
        "lignes des commandes d'une période triées par prix",
        "select o.o_orderkey, o.o_orderdate, l.l_extendedprice from orders o "
        "join lineitem l on l.l_orderkey = o.o_orderkey "
        "where o.o_orderdate between date '{d}' and date '{d}' + {k} "
        "order by l.l_extendedprice desc",
        lambda r, s, lab: {"d": _date(r), "k": r.randint(7, 60 if lab == TD else 30)},
        ("orders (o_orderdate)",),
        frozenset({S, TD}),
    ),
    Template(
        "t26",
        "fournitures des fournisseurs d'une nation",
        "select s.s_name, ps.ps_partkey, ps.ps_availqty from supplier s "
        "join partsupp ps on ps.ps_suppkey = s.s_suppkey "
        "where s.s_nationkey = {nat} and ps.ps_availqty < {q}",
        lambda r, s, lab: {"nat": r.randint(0, 24), "q": r.randint(100, 1000)},
        ("supplier (s_nationkey)", "partsupp (ps_suppkey)"),
        frozenset({S, IM, JI, ME}),
        im_drop=("partsupp (ps_suppkey)",),
        im_target="partsupp",
        ji_drop=("partsupp (ps_suppkey)",),
        me_columns=(("supplier", "s_nationkey"), ("partsupp", "ps_suppkey")),
    ),
    Template(
        "t27",
        "commandes (orders_skew) des clients d'un segment et d'une nation",
        "select c.c_name, o.o_orderkey, o.o_totalprice from customer c "
        "join orders_skew o on o.o_custkey = c.c_custkey "
        "where c.c_mktsegment = '{seg}' and c.c_nationkey = {nat} "
        "and o.o_orderdate between date '{d}' and date '{d}' + {k}",
        lambda r, s, lab: {
            "seg": r.choice(SEGMENTS),
            "nat": r.randint(0, 24),
            "d": _date(r),
            "k": r.randint(30, 180),
        },
        ("customer (c_nationkey, c_mktsegment)", "orders_skew (o_custkey)"),
        frozenset({S, IM, JI, ME}),
        im_drop=("orders_skew (o_custkey)",),
        im_target="orders_skew",
        ji_drop=("orders_skew (o_custkey)",),
        me_columns=(("customer", "c_nationkey"), ("customer", "c_mktsegment")),
    ),
    Template(
        "t28",
        "fournisseurs des pièces d'un type, triés par coût (proche de Q2)",
        "select p.p_partkey, p.p_mfgr, s.s_name, ps.ps_supplycost from part p "
        "join partsupp ps on ps.ps_partkey = p.p_partkey "
        "join supplier s on s.s_suppkey = ps.ps_suppkey "
        "where p.p_type = '{ptype}' and p.p_size between {sz} and {sz} + {w} "
        "order by ps.ps_supplycost, p.p_partkey",
        lambda r, s, lab: {
            "ptype": r.choice(TYPES),
            "prefix": r.choice(TYPE_1),
            "sz": r.randint(1, 40),
            "w": r.randint(5, 10),
        },
        ("part (p_type)",),
        frozenset({S, IM, TD}),
        im_drop=("part (p_type)",),
        im_target="part",
        td_sql="select p.p_partkey, p.p_mfgr, s.s_name, ps.ps_supplycost from part p "
        "join partsupp ps on ps.ps_partkey = p.p_partkey "
        "join supplier s on s.s_suppkey = ps.ps_suppkey "
        "where p.p_type like '{prefix}%' order by ps.ps_supplycost, p.p_partkey",
    ),
    Template(
        "t29",
        "rang des lignes par fournisseur sur quelques mois",
        "select l_orderkey, l_suppkey, l_extendedprice, rank() over "
        "(partition by l_suppkey order by l_extendedprice desc) as rang from lineitem "
        "where l_shipdate >= date '{d}' and l_shipdate < date '{d}' + interval '{m} month'",
        lambda r, s, lab: {"d": _month(r), "m": r.randint(1, 3) if lab == TD else 1},
        ("lineitem (l_shipdate)",),
        frozenset({S, TD}),
    ),
    Template(
        "t30",
        "valeur des stocks triée",
        "select ps_partkey, ps_suppkey, ps_supplycost * ps_availqty as valeur from partsupp "
        "where ps_availqty < {q} order by valeur desc",
        lambda r, s, lab: {"q": r.randint(1000, 9000) if lab == TD else r.randint(3000, 9000)},
        (),
        frozenset({S, TD}),
    ),
]


def _t08_params(r: random.Random, label: str) -> dict:
    """Statut et date corrélés : 'F' avant mi-1995, 'O' après. ME : combinaison contraire."""
    early, late = ("1993-01-01", "1995-04-01"), ("1995-08-01", "1998-06-01")
    st = r.choice(["F", "O"])
    consistent = early if st == "F" else late
    contrary = late if st == "F" else early
    lo, hi = contrary if label == ME else consistent
    d = _date(r, lo, hi)
    return {"st": st, "d": d, "m": d[:8] + "01"}


BY_ID = {t.id: t for t in TEMPLATES}
TEST_TEMPLATES = [t.id for t in TEMPLATES if t.test]
