"""T10 : recommandation d'index (docs/t10-combinaison.md, section 3 ; livrable 1, 1.4).

1. Plan ESTIMÉ sans index (EXPLAIN seul) : coût avant, variables de M2 (comme D2).
2. Candidats du domaine de M2 : M2 prédit le gain, les 3 premiers sont vérifiés.
3. Candidats hors domaine (GROUP BY + colonne agrégée) : toujours tous vérifiés.
4. Proposé seulement si le gain vérifié par HypoPG dépasse 20 %.
"""

from __future__ import annotations

import pandas as pd
import psycopg

from src.agent.diagnose import load_bundle
from src.agent.tools import (
    DbStats,
    list_index_candidates,
    run_explain,
    test_hypothetical_index,
    total_cost,
)
from src.candidates import Candidate
from src.index_features import check_m2_features, pair_features

TOP_M2 = 3
SEUIL_GAIN = 20.0


def _cand_dict(c: Candidate) -> dict:
    return {"table": c.table, "colonnes": list(c.columns), "position": c.position, "ddl": c.ddl}


def rank_candidates(conn: psycopg.Connection, sql: str) -> dict:
    """Coût avant, candidats classés par M2 (score décroissant, puis DDL) et hors domaine."""
    conn.execute("SELECT hypopg_reset()")  # aucun index hypothétique ne doit fausser le coût
    plan = run_explain(conn, sql, analyze=False)["plan"]
    lists = list_index_candidates(sql)
    bundle = load_bundle("m2")
    check_m2_features(bundle["features"])
    stats = DbStats(conn)
    ranked = []
    if lists["domaine_m2"]:
        rows = [pair_features(plan, sql, c.table, c.columns, stats) for c in lists["domaine_m2"]]
        scores = bundle["model"].predict(pd.DataFrame(rows)[bundle["features"]])
        ranked = sorted(
            (
                {**_cand_dict(c), "gain_predit_m2": float(s)}
                for c, s in zip(lists["domaine_m2"], scores, strict=True)
            ),
            key=lambda d: (-d["gain_predit_m2"], d["ddl"]),
        )
    return {
        "cout_avant": total_cost(plan),
        "candidats_m2": ranked,
        "candidats_hors_domaine": [
            {**_cand_dict(c), "gain_predit_m2": None} for c in lists["hors_domaine_m2"]
        ],
    }


def verify(conn: psycopg.Connection, sql: str, ranking: dict) -> dict:
    """HypoPG sur les 3 premiers de M2 et sur tous les candidats hors domaine."""
    todo = [("m2_top3", d) for d in ranking["candidats_m2"][:TOP_M2]]
    todo += [("hors_domaine", d) for d in ranking["candidats_hors_domaine"]]
    verified = []
    for origin, d in todo:
        cand = Candidate(d["table"], tuple(d["colonnes"]), d["position"])
        res = test_hypothetical_index(conn, sql, cand, ranking["cout_avant"])
        verified.append({**res, "origine": origin, "gain_predit_m2": d["gain_predit_m2"]})
    proposed = sorted(
        (v for v in verified if v["gain_pct"] > SEUIL_GAIN),
        key=lambda v: (-v["gain_pct"], v["ddl"]),
    )
    return {"verifies": verified, "proposes": proposed, "seuil_gain_pct": SEUIL_GAIN}
