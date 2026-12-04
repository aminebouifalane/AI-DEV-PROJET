"""T10 : outils et nœuds de l'agent, sans base de données (connexion simulée, plans d'échantillon).

Les tests avec la base (Q18 de bout en bout, aucune modification) sont dans
tests/db/test_t10_agent.py.
"""

import json
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
import pytest

from src.agent import graph as graph_mod
from src.agent import recommend as reco_mod
from src.agent.diagnose import (
    INDEX_CAUSES,
    decisive_features,
    diagnose,
    load_bundle,
    needs_index_search,
)
from src.agent.explain import MAX_LIGNES, explication, fr
from src.agent.tools import run_explain, test_hypothetical_index
from src.candidates import Candidate
from src.features import est_features, extract_features
from src.rules import CLASSES

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "data" / "sample" / "plans"


def _plan(name: str) -> list:
    return json.loads((PLANS / f"{name}_explain.json").read_text(encoding="utf-8"))


# --- connexion simulée ----------------------------------------------------------------------


class _Cur:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConn:
    """Enregistre les requêtes ; EXPLAIN renvoie `plan` ; options pour simuler des erreurs."""

    def __init__(self, plan, cancel_analyze=False, fail_explain_after_hypo=False):
        self.plan, self.sql = plan, []
        self.cancel_analyze = cancel_analyze
        self.fail_explain_after_hypo = fail_explain_after_hypo
        self.hypo = 0

    @contextmanager
    def transaction(self, force_rollback=False):
        assert force_rollback, "tout EXPLAIN doit tourner dans une transaction annulée"
        yield

    def execute(self, sql, params=None):
        self.sql.append(sql)
        if sql.startswith("EXPLAIN (ANALYZE") and self.cancel_analyze:
            raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")
        if "hypopg_create_index" in sql:
            self.hypo += 1
            return _Cur((1, "<1>btree_lineitem_l_orderkey_l_quantity"))
        if "hypopg_reset" in sql:
            self.hypo = 0
            return _Cur(None)
        if sql.startswith("EXPLAIN"):
            if self.fail_explain_after_hypo and self.hypo:
                raise psycopg.errors.UndefinedColumn("column does not exist")
            return _Cur((self.plan,))
        return _Cur(None)


# --- run_explain ----------------------------------------------------------------------------


def test_run_explain_analyze_dans_une_transaction_annulee():
    conn = FakeConn(_plan("q18"))
    out = run_explain(conn, "select 1", analyze=True)
    assert out["execute"] and out["mode"] == "EXPLAIN ANALYZE" and out["repli"] is None
    assert conn.sql[-1].startswith("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)")


def test_run_explain_repli_si_delai_depasse():
    conn = FakeConn(_plan("q18"), cancel_analyze=True)
    out = run_explain(conn, "select 1", analyze=True, timeout_ms=10)
    assert not out["execute"] and out["mode"] == "EXPLAIN" and "délai" in out["repli"]
    assert any(s.startswith("SET LOCAL statement_timeout = 10") for s in conn.sql)


def test_run_explain_requete_normalisee_plan_generique():
    conn = FakeConn(_plan("q18"))
    out = run_explain(conn, "select * from orders where o_orderkey = $1", analyze=True)
    assert not out["execute"] and out["mode"] == "EXPLAIN (GENERIC_PLAN)"
    assert not any("ANALYZE" in s for s in conn.sql)


# --- test_hypothetical_index ----------------------------------------------------------------


def test_index_hypothetique_gain_et_reset():
    conn = FakeConn(_plan("q18"))
    cand = Candidate("lineitem", ("l_orderkey", "l_quantity"), "group_by")
    before = 2 * float(_plan("q18")[0]["Plan"]["Total Cost"])
    res = test_hypothetical_index(conn, "select 1", cand, before)
    assert res["gain_pct"] == pytest.approx(50.0)
    assert res["ddl"] == "CREATE INDEX ON lineitem (l_orderkey, l_quantity);"
    assert "hypopg_reset" in conn.sql[-1] and conn.hypo == 0


def test_index_hypothetique_reset_meme_si_explain_echoue():
    conn = FakeConn(_plan("q18"), fail_explain_after_hypo=True)
    cand = Candidate("lineitem", ("l_orderkey", "l_quantity"), "group_by")
    with pytest.raises(psycopg.errors.UndefinedColumn):
        test_hypothetical_index(conn, "select 1", cand, 100.0)
    assert "hypopg_reset" in conn.sql[-1] and conn.hypo == 0


# --- diagnostic -----------------------------------------------------------------------------


def test_diagnostic_m1_sur_plan_execute():
    d = diagnose(extract_features(_plan("q09")), executed=True)
    assert d["modele"] == "M1" and d["cause"] in CLASSES
    assert 0 < d["confiance"] <= 1
    assert sum(d["probabilites"].values()) == pytest.approx(1.0)
    assert d["confiance"] == max(d["probabilites"].values())
    assert d["regles"]["cause"] in CLASSES


def test_diagnostic_m1_est_sans_valeur_mesuree():
    plan = _plan("q09")
    d = diagnose(est_features(plan), executed=False)
    assert d["modele"] == "M1-est" and d["libelle_modele"] == "cause estimée sans exécution"
    assert all(x["variable"].startswith("est_") for x in d["decisives"])


@pytest.mark.parametrize("name", ["m1", "m1_est"])
def test_decisives_positives_triees_et_classe_predite(name):
    bundle = load_bundle(name)
    x = pd.DataFrame([extract_features(_plan("q03"))])[bundle["features"]].astype(float)
    k = int(np.argmax(bundle["model"].predict_proba(x)[0]))
    dec = decisive_features(bundle, x, k)
    contribs = [d["contribution"] for d in dec]
    assert 1 <= len(dec) <= 3
    assert all(c > 0 for c in contribs) and contribs == sorted(contribs, reverse=True)
    # Les contributions de la classe k (variables + biais) redonnent son score brut.
    nf = len(bundle["features"])
    raw = np.asarray(bundle["model"].predict(x, pred_contrib=True)).reshape(-1, nf + 1)[k]
    margin = bundle["model"].predict(x, raw_score=True)[0][k]
    assert raw.sum() == pytest.approx(margin, abs=1e-6)
    top = sorted(raw[:nf], reverse=True)[: len(dec)]
    assert contribs == pytest.approx(top)


def test_declenchement_recherche_index():
    for cause in CLASSES:
        assert needs_index_search(cause, "saine") == (cause in INDEX_CAUSES)
        assert needs_index_search(cause, "index_manquant")
    assert INDEX_CAUSES == {"index_manquant", "tri_disque", "jointure_inadaptee"}


def test_signal_hors_domaine_si_subplan():
    f = extract_features(_plan("q09"))
    assert diagnose(f, executed=True)["hors_domaine"] is None
    assert "SubPlan" in diagnose(f | {"est_has_subplan": 1.0}, executed=True)["hors_domaine"]


# --- vérification HypoPG des candidats ------------------------------------------------------


def _cand(table, cols, score, position="where"):
    ddl = f"CREATE INDEX ON {table} ({', '.join(cols)})"
    return {"table": table, "colonnes": list(cols), "position": position, "ddl": ddl,
            "gain_predit_m2": score}  # fmt: skip


def test_verifie_top3_m2_et_tous_les_hors_domaine(monkeypatch):
    gains = {"a": 5.0, "b": 25.0, "c": 0.0, "d": 90.0, "g1": 43.9, "g2": 10.0}
    tested = []

    def fake(conn, sql, cand, before):
        tested.append(cand.columns[0])
        g = gains[cand.columns[0]]
        return {"table": cand.table, "colonnes": list(cand.columns), "ddl": cand.ddl + ";",
                "cout_avant": before, "cout_apres": before * (1 - g / 100), "gain_pct": g,
                "index_utilise": g > 0}  # fmt: skip

    monkeypatch.setattr(reco_mod, "test_hypothetical_index", fake)
    ranking = {
        "cout_avant": 1000.0,
        "candidats_m2": [
            _cand("t", ("a",), 30),
            _cand("t", ("b",), 20),
            _cand("t", ("c",), 10),
            _cand("t", ("d",), 5),
        ],  # fmt: skip
        "candidats_hors_domaine": [
            _cand("t", ("g1", "x"), None, "group_by"),
            _cand("t", ("g2", "x"), None, "group_by"),
        ],  # fmt: skip
    }
    out = reco_mod.verify(None, "select 1", ranking)
    assert tested == ["a", "b", "c", "g1", "g2"]  # « d » (4e de M2) n'est pas vérifié
    assert [p["colonnes"][0] for p in out["proposes"]] == ["g1", "b"]  # > 20 %, gain décroissant
    assert {v["origine"] for v in out["verifies"]} == {"m2_top3", "hors_domaine"}


# --- gabarits d'explication -----------------------------------------------------------------


def _diag(cause="jointure_inadaptee", recherche=True, regle="saine", hors=None):
    return {"modele": "M1", "cause": cause, "confiance": 0.981, "hors_domaine": hors,
            "decisives": [{"variable": "est_n_seq_scan", "valeur": 2.0, "contribution": 12.6}],
            "regles": {"cause": regle, "justification": "aucun signal"},
            "recherche_index": recherche}  # fmt: skip


def test_format_francais():
    assert fr(672597) == "672 597" and fr(43.94, 1) == "43,9"


def test_explication_avec_index_propose():
    f = extract_features(_plan("q18"))
    best = {"ddl": "CREATE INDEX ON lineitem (l_orderkey, l_quantity);", "gain_pct": 43.9,
            "cout_avant": 672597.0, "cout_apres": 377554.0}  # fmt: skip
    reco = {"seuil_gain_pct": 20.0, "verifies": [{}], "proposes": [best]}
    lines = explication(_diag(), f, True, reco)
    assert 3 <= len(lines) <= MAX_LIGNES
    assert "jointure inadaptée" in lines[0] and "98 %" in lines[0]
    assert "CREATE INDEX ON lineitem (l_orderkey, l_quantity);" in lines[3]
    assert "43,9 %" in lines[3] and "672 597" in lines[3]
    assert lines[4].startswith("Second avis (règles)")


def test_explication_sans_proposition_et_conseils():
    f = extract_features(_plan("q18"))
    reco = {"seuil_gain_pct": 20.0, "verifies": [{}, {}, {}], "proposes": []}
    assert "aucune proposition" in explication(_diag(), f, True, reco)[3]
    lines = explication(_diag("mauvaise_estimation", recherche=False), f, True, None)
    assert "ANALYZE" in lines[3]


def test_explication_plan_non_execute_ne_cite_aucune_mesure():
    f = est_features(_plan("q18"))
    lines = explication(_diag("index_manquant", regle="index_manquant"), f, False, None)
    assert "estimée sans exécution" in lines[0] and "coût estimé" in lines[1]


def test_explication_hors_domaine_prioritaire():
    f = extract_features(_plan("q18"))
    lines = explication(_diag(hors="plan avec SubPlan"), f, True, None)
    assert lines[-1].startswith("Attention") and len(lines) <= MAX_LIGNES


# --- graphe ---------------------------------------------------------------------------------


def _wire(monkeypatch, recherche: bool):
    calls = []
    plan = _plan("q18")
    monkeypatch.setattr(graph_mod, "run_explain",
                        lambda conn, sql, analyze, timeout: {"plan": plan, "execute": True,
                                                             "mode": "EXPLAIN ANALYZE",
                                                             "repli": None})  # fmt: skip
    monkeypatch.setattr(graph_mod, "diagnose", lambda f, executed: _diag(recherche=recherche))

    def rank(conn, sql):
        calls.append("rank")
        return {"cout_avant": 1.0, "candidats_m2": [], "candidats_hors_domaine": []}

    def verify(conn, sql, ranking):
        calls.append("verify")
        return {"verifies": [], "proposes": [], "seuil_gain_pct": 20.0}

    monkeypatch.setattr(graph_mod, "rank_candidates", rank)
    monkeypatch.setattr(graph_mod, "verify", verify)
    return calls


def test_graphe_branche_index(monkeypatch):
    calls = _wire(monkeypatch, recherche=True)
    out = graph_mod.analyze_sql(None, "select 1")
    assert calls == ["rank", "verify"] and out["recommandation"]["proposes"] == []
    assert 3 <= len(out["explication"]) <= MAX_LIGNES and out["script"] == []


def test_graphe_branche_sans_index(monkeypatch):
    calls = _wire(monkeypatch, recherche=False)
    out = graph_mod.analyze_sql(None, "select 1")
    assert calls == [] and out["recommandation"] is None and out["candidats"] is None
