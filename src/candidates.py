"""Index candidats d'une requête SQL (T8, réutilisé par l'agent en T10).

À partir du texte SQL seul (sqlglot, dialecte postgres, sans base de données) :
- chaque colonne est rattachée à sa table réelle (alias et sous-requêtes résolus par
  `qualify` et les portées de sqlglot ; `orders_skew` est distinguée de `orders`) ;
- on garde les colonnes des clauses WHERE, JOIN ... ON et ORDER BY (y compris celui d'une
  fenêtre) ; une égalité entre colonnes de deux tables dans le WHERE est une jointure ;
- candidats : un index par colonne et, pour chaque paire de colonnes de la même table, un index
  composé dans les deux ordres (la colonne de tête change le gain) ;
- écartés : les index dont les colonnes forment un préfixe de la clé primaire (déjà indexée
  en tête, livrable 2, 2.2) et les tables nation (25 lignes) et region (5 lignes).

Une colonne enveloppée dans une fonction (`coalesce(l_partkey, 0) = ...`) reste candidate :
l'index sur la colonne brute ne sert pas, ce que HypoPG mesure (gain nul) et que M2 doit apprendre.

T10 : `aggregate_candidates` ajoute une famille HORS du domaine de D2 et de M2 (index couvrant
« clé de GROUP BY + colonne agrégée »). `candidates()` est inchangée : D2 reste reproductible.
L'agent vérifie toujours ces candidats par HypoPG (docs/t10-combinaison.md, section 3).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

_ORDERS = ("o_orderkey", "o_custkey", "o_orderstatus", "o_totalprice", "o_orderdate",
           "o_orderpriority", "o_clerk", "o_shippriority", "o_comment")  # fmt: skip
TPCH_COLUMNS: dict[str, tuple[str, ...]] = {
    "region": ("r_regionkey", "r_name", "r_comment"),
    "nation": ("n_nationkey", "n_name", "n_regionkey", "n_comment"),
    "part": ("p_partkey", "p_name", "p_mfgr", "p_brand", "p_type", "p_size", "p_container",
             "p_retailprice", "p_comment"),
    "supplier": ("s_suppkey", "s_name", "s_address", "s_nationkey", "s_phone", "s_acctbal",
                 "s_comment"),
    "partsupp": ("ps_partkey", "ps_suppkey", "ps_availqty", "ps_supplycost", "ps_comment"),
    "customer": ("c_custkey", "c_name", "c_address", "c_nationkey", "c_phone", "c_acctbal",
                 "c_mktsegment", "c_comment"),
    "orders": _ORDERS,
    "orders_skew": _ORDERS,
    "lineitem": ("l_orderkey", "l_partkey", "l_suppkey", "l_linenumber", "l_quantity",
                 "l_extendedprice", "l_discount", "l_tax", "l_returnflag", "l_linestatus",
                 "l_shipdate", "l_commitdate", "l_receiptdate", "l_shipinstruct", "l_shipmode",
                 "l_comment"),
}  # fmt: skip

PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "region": ("r_regionkey",),
    "nation": ("n_nationkey",),
    "part": ("p_partkey",),
    "supplier": ("s_suppkey",),
    "partsupp": ("ps_partkey", "ps_suppkey"),
    "customer": ("c_custkey",),
    "orders": ("o_orderkey",),
    "orders_skew": ("o_orderkey",),
    "lineitem": ("l_orderkey", "l_linenumber"),
}

SMALL_TABLES = frozenset({"nation", "region"})
CLAUSES = ("where", "join", "order_by")  # ordre de priorité pour column_position

_SCHEMA = {t: {c: "text" for c in cols} for t, cols in TPCH_COLUMNS.items()}


@dataclass(frozen=True)
class Candidate:
    table: str
    columns: tuple[str, ...]
    position: str  # clause de la 1re colonne : where, join, order_by (group_by : famille T10)

    @property
    def ddl(self) -> str:
        return f"CREATE INDEX ON {self.table} ({', '.join(self.columns)})"


def covered_by_pk(table: str, columns: tuple[str, ...]) -> bool:
    """Vrai si les colonnes forment un préfixe de la clé primaire (index déjà présent)."""
    pk = PRIMARY_KEYS.get(table, ())
    return pk[: len(columns)] == tuple(columns)


def _clause(column: exp.Column) -> str | None:
    node = column.find_ancestor(exp.Where, exp.Join, exp.Order, exp.Group, exp.Having, exp.Select)
    if isinstance(node, exp.Where):
        return "where"
    if isinstance(node, exp.Join):
        return "join"
    if isinstance(node, exp.Order):
        return "order_by"
    return None


def _source_table(column: exp.Column, scope) -> str | None:
    """Table réelle d'une colonne ; une colonne sans préfixe (ORDER BY sur une colonne du
    SELECT, que qualify laisse telle quelle) est rattachée à l'unique table qui la contient."""
    if column.table:
        source = scope.sources.get(column.table)
        if isinstance(source, exp.Table) and source.name in TPCH_COLUMNS:
            return source.name
        return None
    owners = {
        s.name
        for s in scope.sources.values()
        if isinstance(s, exp.Table) and column.name in TPCH_COLUMNS.get(s.name, ())
    }
    return owners.pop() if len(owners) == 1 else None


def _qualified(sql: str) -> exp.Expression:
    return qualify(
        sqlglot.parse_one(sql, read="postgres"),
        schema=_SCHEMA,
        dialect="postgres",
        validate_qualify_columns=False,
        quote_identifiers=False,
    )


def extract_columns(sql: str) -> dict[tuple[str, str], set[str]]:
    """{(table, colonne): {clauses}} pour les colonnes des WHERE, JOIN et ORDER BY."""
    tree = _qualified(sql)
    found: dict[tuple[str, str], set[str]] = {}
    for scope in traverse_scope(tree):
        for column in scope.columns:
            clause = _clause(column)
            table = _source_table(column, scope)
            if clause is None or table is None or column.name not in TPCH_COLUMNS[table]:
                continue
            if clause == "where" and isinstance(column.parent, exp.EQ):
                a, b = column.parent.this, column.parent.expression
                if isinstance(a, exp.Column) and isinstance(b, exp.Column):
                    ta, tb = _source_table(a, scope), _source_table(b, scope)
                    if ta and tb and (a.table != b.table):
                        clause = "join"
            found.setdefault((table, column.name), set()).add(clause)
        # ORDER BY sur un alias du SELECT : absent de scope.columns. Un alias d'une simple
        # colonne est résolu ; un alias d'expression (ex. « retard ») n'est pas indexable.
        order = scope.expression.args.get("order")
        if order is None:
            continue
        aliases = {
            a.alias: a.this for a in scope.expression.expressions if isinstance(a, exp.Alias)
        }
        for column in order.find_all(exp.Column):
            if column.table:
                continue  # déjà vue dans scope.columns
            target = aliases.get(column.name, column)
            if not isinstance(target, exp.Column):
                continue
            table = _source_table(target, scope)
            if table and target.name in TPCH_COLUMNS[table]:
                found.setdefault((table, target.name), set()).add("order_by")
    return found


def candidates(sql: str) -> list[Candidate]:
    """Index candidats (simples et composés de 2), sans doublon de clé primaire."""
    by_table: dict[str, dict[str, str]] = {}
    for (table, col), clauses in extract_columns(sql).items():
        if table in SMALL_TABLES:
            continue
        by_table.setdefault(table, {})[col] = next(c for c in CLAUSES if c in clauses)
    result = []
    for table in sorted(by_table):
        cols = by_table[table]
        names = sorted(cols)
        combos = [(c,) for c in names] + list(permutations(names, 2))
        for combo in combos:
            if not covered_by_pk(table, combo):
                result.append(Candidate(table, combo, cols[combo[0]]))
    return result


AGGREGATES = (exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Count)


def _real_columns(node: exp.Expression, scope) -> set[tuple[str, str]]:
    out = set()
    for column in node.find_all(exp.Column):
        table = _source_table(column, scope)
        if table and column.name in TPCH_COLUMNS[table]:
            out.add((table, column.name))
    return out


def aggregate_candidates(sql: str) -> list[Candidate]:
    """T10 : index couvrants (clé de GROUP BY, colonne agrégée) d'une même table et d'une même
    portée. Hors du domaine de M2 (absents de D2). Mêmes exclusions que candidates() ; les
    doublons d'un candidat de candidates() sont écartés."""
    standard = {(c.table, c.columns) for c in candidates(sql)}
    seen: set[tuple[str, tuple[str, ...]]] = set()
    result = []
    for scope in traverse_scope(_qualified(sql)):
        select = scope.expression
        group = select.args.get("group")
        if group is None:
            continue
        keys = _real_columns(group, scope)
        aggregated: set[tuple[str, str]] = set()
        for agg in select.find_all(*AGGREGATES):
            if agg.find_ancestor(exp.Select) is select:  # pas ceux d'une sous-requête
                aggregated |= _real_columns(agg, scope)
        for table, key in sorted(keys):
            if table in SMALL_TABLES:
                continue
            for agg_table, col in sorted(aggregated):
                combo = (key, col)
                if agg_table != table or col == key or covered_by_pk(table, combo):
                    continue
                if (table, combo) in standard or (table, combo) in seen:
                    continue
                seen.add((table, combo))
                result.append(Candidate(table, combo, "group_by"))
    return result
