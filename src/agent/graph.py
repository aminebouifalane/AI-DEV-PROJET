"""T10 : graphe d'états de l'agent (livrable 3, 3.5), LangGraph sans LLM.

    obtenir_plan → diagnostiquer ─┬─ (cause corrigible par un index, ou règles « index_manquant »)
                                  │   → classer_candidats (M2) → verifier_hypopg → rediger
                                  └─ (sinon) → rediger (recommandation textuelle)

Utilisation (connexion DB_URL, readonly_user, autocommit) :
    analyze_sql(conn, sql)                 # EXPLAIN ANALYZE puis M1, ou plan estimé puis M1-est
    analyze_queryid(conn, queryid)         # exemplaire de queries.jsonl, sinon texte normalisé
    slow_queries(conn)                     # tableau E1, cause estimée sans exécution (M1-est)
"""

from __future__ import annotations

from typing import TypedDict

import psycopg
from langgraph.graph import END, StateGraph

from src.agent.diagnose import diagnose, load_bundle
from src.agent.explain import explication
from src.agent.recommend import rank_candidates, verify
from src.agent.tools import extract_features, get_slow_queries, load_examples, run_explain


class AgentState(TypedDict, total=False):
    sql: str
    analyze: bool
    timeout_ms: int | None
    explain: dict
    features: dict
    diagnostic: dict
    classement: dict
    recommandation: dict | None
    explication: list[str]


def route(state: AgentState) -> str:
    """Branche de 3.5 (L3) : recherche d'index seulement si le diagnostic la déclenche."""
    return "classer_candidats" if state["diagnostic"]["recherche_index"] else "rediger"


def build_graph(conn: psycopg.Connection):
    def plan(state: AgentState) -> AgentState:
        ex = run_explain(conn, state["sql"], state.get("analyze", True), state.get("timeout_ms"))
        return {"explain": ex, "features": extract_features(ex["plan"])}

    def diagnostic(state: AgentState) -> AgentState:
        return {"diagnostic": diagnose(state["features"], state["explain"]["execute"])}

    def candidats(state: AgentState) -> AgentState:
        return {"classement": rank_candidates(conn, state["sql"])}

    def verification(state: AgentState) -> AgentState:
        return {"recommandation": verify(conn, state["sql"], state["classement"])}

    def rapport(state: AgentState) -> AgentState:
        reco = state.get("recommandation")
        lines = explication(
            state["diagnostic"], state["features"], state["explain"]["execute"], reco
        )
        return {"explication": lines}

    g = StateGraph(AgentState)
    # Noms de nœuds = verbes : LangGraph refuse un nœud qui porte le nom d'une clé de l'état.
    for name, fn in (("obtenir_plan", plan), ("diagnostiquer", diagnostic),
                     ("classer_candidats", candidats), ("verifier_hypopg", verification),
                     ("rediger", rapport)):  # fmt: skip
        g.add_node(name, fn)
    g.set_entry_point("obtenir_plan")
    g.add_edge("obtenir_plan", "diagnostiquer")
    g.add_conditional_edges(
        "diagnostiquer", route, {n: n for n in ("classer_candidats", "rediger")}
    )
    g.add_edge("classer_candidats", "verifier_hypopg")
    g.add_edge("verifier_hypopg", "rediger")
    g.add_edge("rediger", END)
    return g.compile()


def analyze_sql(
    conn: psycopg.Connection, sql: str, analyze: bool = True, timeout_ms: int | None = None
) -> dict:
    """Réponse JSON de l'agent pour une requête (route /analyze et /recommend de T11)."""
    state = build_graph(conn).invoke({"sql": sql, "analyze": analyze, "timeout_ms": timeout_ms})
    ex = state["explain"]
    classement = state.get("classement")
    reco = state.get("recommandation")
    return {
        "sql": sql,
        "plan": {k: ex[k] for k in ("mode", "execute", "repli")} | {"json": ex["plan"]},
        "caracteristiques": state["features"],
        "diagnostic": state["diagnostic"],
        "candidats": classement,
        "recommandation": reco,
        "explication": state["explication"],
        "script": [p["ddl"] for p in reco["proposes"]] if reco else [],
    }


def _current_db(conn: psycopg.Connection) -> str:
    return conn.execute("SELECT current_database()").fetchone()[0]


def analyze_queryid(conn: psycopg.Connection, queryid: int, timeout_ms: int | None = None) -> dict:
    """Exemplaire de queries.jsonl (EXPLAIN ANALYZE, M1) ; à défaut, texte normalisé de
    pg_stat_statements (plan générique, M1-est) : livrable 1, 1.8, point 1."""
    example = load_examples(_current_db(conn)).get(int(queryid))
    if example:
        out = analyze_sql(conn, example["sql"], analyze=True, timeout_ms=timeout_ms)
        out["source"] = f"exemplaire {example['query_name']} de queries.jsonl"
    else:
        row = conn.execute(
            "SELECT query FROM pg_stat_statements WHERE queryid = %s LIMIT 1", (queryid,)
        ).fetchone()
        if row is None:
            raise KeyError(f"queryid {queryid} absent de pg_stat_statements")
        out = analyze_sql(conn, row[0], analyze=False, timeout_ms=timeout_ms)
        out["source"] = "texte normalisé de pg_stat_statements"
    out["queryid"] = int(queryid)
    return out


def slow_queries(conn: psycopg.Connection, n: int = 10) -> list[dict]:
    """Tableau E1 : top n, avec la cause estimée sans exécution (M1-est sur EXPLAIN seul)."""
    examples = load_examples(_current_db(conn))
    load_bundle("m1_est")
    rows = []
    for q in get_slow_queries(conn, n):
        example = examples.get(int(q["queryid"]))
        sql = example["sql"] if example else q["query"]
        try:
            ex = run_explain(conn, sql, analyze=False)
            diag = diagnose(extract_features(ex["plan"]), executed=False)
            cause = {"cause_estimee": diag["cause"], "confiance": diag["confiance"],
                     "libelle": "cause estimée sans exécution"}  # fmt: skip
        except psycopg.Error as exc:
            cause = {"cause_estimee": None, "confiance": None,
                     "libelle": f"EXPLAIN impossible : {str(exc).splitlines()[0]}"}  # fmt: skip
        rows.append({**q, "query_name": example["query_name"] if example else None, **cause})
    return rows
