"""T10 : outils de l'agent (livrable 1, 1.5 ; livrable 3, 3.2). Chacun fait une seule chose.

Tous s'utilisent avec la connexion de l'agent (DB_URL, readonly_user, autocommit) :
- get_slow_queries        top de pg_stat_statements (sans les EXPLAIN de l'agent) ;
- get_schema              colonnes, index existants et nombre de lignes d'une table ;
- run_explain             plan JSON : EXPLAIN (ANALYZE, BUFFERS) dans une transaction annulée,
                          ou EXPLAIN seul (GENERIC_PLAN si la requête a des $1) ;
- extract_features        caractéristiques du plan (src/features.py, code de l'entraînement) ;
- list_index_candidates   candidats du domaine de M2 et hors domaine (src/candidates.py) ;
- test_hypothetical_index index hypothétique HypoPG, EXPLAIN, gain, puis hypopg_reset() (finally).

Aucun outil n'écrit dans la base : les droits de readonly_user l'interdisent de toute façon.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import psycopg

from src.candidates import Candidate, aggregate_candidates, candidates
from src.features import extract_features as _extract_features
from src.features import iter_nodes, plan_root

ROOT = Path(__file__).resolve().parents[2]
QUERIES_JSONL = ROOT / "data" / "workload" / "queries.jsonl"
PARAM = re.compile(r"\$\d+")

TOP_SQL = """
SELECT s.queryid, s.query, s.calls, s.total_exec_time, s.mean_exec_time,
       s.total_exec_time / NULLIF(sum(s.total_exec_time) OVER (), 0) AS part_temps_total
FROM pg_stat_statements s
JOIN pg_database d ON d.oid = s.dbid
WHERE d.datname = current_database()
  AND s.toplevel
  AND s.calls > 0
  AND s.query !~* '^\\s*explain'
  AND s.query NOT ILIKE '%%pg_stat_statements%%'
  AND s.query NOT ILIKE '%%hypopg%%'
ORDER BY s.total_exec_time DESC
LIMIT %s
"""


def get_slow_queries(conn: psycopg.Connection, n: int = 10) -> list[dict]:
    """Requêtes les plus coûteuses : temps total, moyen, appels, part du temps total."""
    cur = conn.execute(TOP_SQL, (n,))
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def get_schema(conn: psycopg.Connection, table: str) -> dict:
    """Colonnes, définitions des index existants et nombre de lignes estimé (reltuples)."""
    cols = [
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
    ]
    indexes = [
        r[0]
        for r in conn.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' AND tablename = %s "
            "ORDER BY indexname",
            (table,),
        ).fetchall()
    ]
    row = conn.execute(
        "SELECT reltuples FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relname = %s",
        (table,),
    ).fetchone()
    return {"table": table, "colonnes": cols, "index": indexes, "lignes": row and float(row[0])}


def load_examples(dbname: str, path: Path = QUERIES_JSONL) -> dict[int, dict]:
    """queryid -> exemplaire avec vraies valeurs (queries.jsonl) pour cette base (L1, 1.8)."""
    if not path.is_file():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            if entry["db"] == dbname:
                out[int(entry["queryid"])] = entry
    return out


def _explain(conn: psycopg.Connection, sql: str, options: str, timeout_ms: int | None) -> list:
    # Transaction annulée dans tous les cas : rien de ce que fait EXPLAIN ANALYZE n'est conservé.
    with conn.transaction(force_rollback=True):
        if timeout_ms is not None:
            conn.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
        (plan,) = conn.execute(f"EXPLAIN ({options}) {sql}").fetchone()
    return json.loads(plan) if isinstance(plan, str) else plan


def run_explain(
    conn: psycopg.Connection, sql: str, analyze: bool, timeout_ms: int | None = None
) -> dict:
    """Plan JSON. Si analyze et que la requête n'a pas de paramètre $n : EXPLAIN ANALYZE ; en
    cas de délai dépassé, repli sur le plan estimé (la réponse le signale)."""
    repli = None
    if analyze and PARAM.search(sql):
        analyze, repli = False, "requête normalisée ($1…) : plan générique, sans exécution"
    if analyze:
        try:
            plan = _explain(conn, sql, "ANALYZE, BUFFERS, FORMAT JSON", timeout_ms)
            return {"plan": plan, "execute": True, "mode": "EXPLAIN ANALYZE", "repli": None}
        except psycopg.errors.QueryCanceled:
            repli = "délai dépassé : plan estimé sans exécution"
    options = "GENERIC_PLAN, FORMAT JSON" if PARAM.search(sql) else "FORMAT JSON"
    plan = _explain(conn, sql, options, timeout_ms)
    mode = "EXPLAIN (GENERIC_PLAN)" if "GENERIC" in options else "EXPLAIN"
    return {"plan": plan, "execute": False, "mode": mode, "repli": repli}


def extract_features(plan: list | dict) -> dict[str, float]:
    """est_* toujours, act_* seulement si le plan a été exécuté (src/features.py)."""
    return _extract_features(plan)


def list_index_candidates(sql: str) -> dict[str, list[Candidate]]:
    """Candidats classés par M2 (domaine de D2) et candidats hors domaine, toujours vérifiés."""
    return {"domaine_m2": candidates(sql), "hors_domaine_m2": aggregate_candidates(sql)}


class DbStats:
    """reltuples et pg_stats, lus à chaque analyse (jamais gardés d'un appel à l'autre : une
    création réelle d'index change reltuples). Même calcul que scripts/generate_d2.Stats."""

    def __init__(self, conn: psycopg.Connection):
        self.conn = conn
        self.rows: dict[str, float] = {}
        self.cols: dict[tuple[str, str], tuple[float | None, float | None]] = {}

    def table_rows(self, table: str) -> float:
        if table not in self.rows:
            (n,) = self.conn.execute(
                "SELECT reltuples FROM pg_class WHERE oid = %s::regclass", (table,)
            ).fetchone()
            self.rows[table] = float(n)
        return self.rows[table]

    def column(self, table: str, col: str) -> tuple[float | None, float | None]:
        if (table, col) not in self.cols:
            row = self.conn.execute(
                "SELECT n_distinct, null_frac FROM pg_stats WHERE schemaname = 'public' "
                "AND tablename = %s AND attname = %s",
                (table, col),
            ).fetchone()
            if row is None:
                self.cols[(table, col)] = (None, None)
            else:
                nd, nf = float(row[0]), float(row[1])
                if nd < 0:
                    nd = -nd * self.table_rows(table)
                self.cols[(table, col)] = (round(nd), nf)
        return self.cols[(table, col)]


def total_cost(plan: list | dict) -> float:
    return float(plan_root(plan)["Total Cost"])


def test_hypothetical_index(
    conn: psycopg.Connection, sql: str, cand: Candidate, cost_before: float
) -> dict:
    """Gain de coût estimé d'un index hypothétique. hypopg_reset() est toujours appelé."""
    try:
        (_, name) = conn.execute(
            "SELECT indexrelid, indexname FROM hypopg_create_index(%s)", (cand.ddl,)
        ).fetchone()
        plan = _explain(conn, sql, "FORMAT JSON", None)
    finally:
        conn.execute("SELECT hypopg_reset()")
    after = total_cost(plan)
    used = any(n.get("Index Name") == name for n, _ in iter_nodes(plan_root(plan)))
    return {
        "table": cand.table,
        "colonnes": list(cand.columns),
        "ddl": cand.ddl + ";",
        "cout_avant": cost_before,
        "cout_apres": after,
        "gain_pct": (cost_before - after) / cost_before * 100 if cost_before else 0.0,
        "index_utilise": used,
    }


# pytest collecterait test_hypothetical_index comme un test s'il était importé dans un test.
test_hypothetical_index.__test__ = False  # type: ignore[attr-defined]
