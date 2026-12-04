"""T12 : écrans Streamlit sans base ni API réelle (streamlit.testing.v1.AppTest).

L'API est simulée par FakeClient, placé dans st.session_state["client"] ; les réponses suivent
les schémas de T11 (Q18 : results/t10_q18.json, réponse réelle de l'agent en T10).
Parcours 3.4 : E1 → « Analyser » Q18 → E2 → script → retour E1 ; puis E3 (non fiable, alerte).
"""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.ui.client import ApiError
from src.ui.format import (
    HORS_DOMAINE_M2,
    STATUT_PROPOSE,
    STATUT_REJETE,
    lignes_plan,
    metriques_modeles,
    motif_non_fiable,
    sql_extrait,
    tableau_candidats,
)

ROOT = Path(__file__).resolve().parents[2]
APP = str(ROOT / "src" / "ui" / "app.py")
Q18_ID = 1234567890123
PLAN_Q18 = json.loads((ROOT / "data/sample/plans/q18_explain.json").read_text("utf-8"))
T10_Q18 = json.loads((ROOT / "results/t10_q18.json").read_text("utf-8"))

SLOW = {
    "base": "tpch",
    "rafraichi_le": "2026-12-04T10:00:00+00:00",
    "en_cache": False,
    "requetes": [
        {"queryid": 99, "query": "SELECT * FROM nation WHERE n_name = $1", "query_name": None,
         "calls": 3, "total_exec_time": 12.0, "mean_exec_time": 4.0, "part_temps_total": 0.01,
         "cause_estimee": None, "confiance": None,
         "libelle": "EXPLAIN impossible : there is no parameter $1"},
        {"queryid": Q18_ID, "query": "select c_name, count(*) from customer, orders",
         "query_name": "q18", "calls": 5, "total_exec_time": 180_000.0,
         "mean_exec_time": 36_000.0, "part_temps_total": 0.38,
         "cause_estimee": "jointure_inadaptee", "confiance": 0.93,
         "libelle": "cause estimée sans exécution"},
    ],
}  # fmt: skip


def recommend_q18(execute=True):
    r = {k: copy.deepcopy(T10_Q18[k]) for k in
         ("sql", "caracteristiques", "diagnostic", "candidats", "recommandation", "explication",
          "script")}  # fmt: skip
    r |= {"queryid": Q18_ID, "source": "exemplaire q18 de queries.jsonl"}
    r["plan"] = {"mode": "EXPLAIN ANALYZE", "execute": True, "repli": None, "json": PLAN_Q18}
    if not execute:
        r["plan"] |= {"mode": "EXPLAIN", "execute": False,
                      "repli": "délai dépassé : plan estimé sans exécution"}  # fmt: skip
        r["diagnostic"] |= {"modele": "M1-est", "libelle_modele": "cause estimée sans exécution",
                            "hors_domaine": "plan avec sous-requête (SubPlan)"}  # fmt: skip
    return r


def estimation(fiable=True, haut_ms=3_246.0, alerte=False):
    return {
        "base": "tpch_sf01", "temps_ms": 1_201.0, "bas_ms": 447.0, "haut_ms": haut_ms,
        "slow_ms": 30_000,
        "alerte_lente": {"message": "risque de lenteur : borne haute 45,0 s > 30 s",
                         "cause_probable": "index_manquant", "confiance": 0.8,
                         "modele": "M1-est"} if alerte else None,
        "fiable": fiable,
        "avertissement": None if fiable else  # texte réel de l'API (T11)
        "hors domaine appris, estimation non fiable : le plan contient une sous-requête (SubPlan), "
        "absente des plans d'entraînement de M3 (sous-estimation mesurée jusqu'à 34 fois, PR #52)",
        "cause_estimee": {"modele": "M1-est", "libelle_modele": "cause estimée sans exécution",
                          "cause": "index_manquant", "confiance": 0.8, "decisives": []},
        "resume_plan": {"mode": "EXPLAIN", "cout_total": 12345.6, "lignes_estimees": 1.0,
                        "noeud_le_plus_couteux": {"type": "Seq Scan", "relation": "lineitem",
                                                  "cout_propre": 10000.0,
                                                  "lignes_estimees": 600.0}},
        "limites": ["fourchette : quantiles 10 % et 90 % des résidus hors pli"],
        "plan_json": [],
    }  # fmt: skip


class FakeClient:
    base_url = "http://api.test"

    def __init__(self, reco=None, est=None, erreur=None):
        self.appels: list[tuple] = []
        self.reco, self.est, self.erreur = reco or recommend_q18(), est or estimation(), erreur

    def _r(self, nom, *args, **kw):
        self.appels.append((nom, *args, *kw.values()))
        if self.erreur:
            raise self.erreur

    def slow_queries(self, db, n=10, refresh=False):
        self._r("slow", db, n, refresh)
        return SLOW | {"base": db}

    def recommend(self, queryid, db):
        self._r("recommend", queryid, db)
        return self.reco

    def estimate(self, sql, db):
        self._r("estimate", sql, db)
        return self.est


def lancer(fake: FakeClient) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["client"] = fake
    return at.run()


def textes(at: AppTest) -> str:
    morceaux = [e.value for e in (*at.markdown, *at.caption, *at.info, *at.warning, *at.error,
                                  *at.success, *at.title, *at.subheader)]  # fmt: skip
    return "\n".join(str(m) for m in morceaux)


def bouton(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def test_e1_tableau_causes_et_mention_sans_execution():
    fake = FakeClient()
    at = lancer(fake)
    assert not at.exception
    assert at.title[0].value == "Requêtes lentes"
    t = textes(at)
    assert "Connecté à `tpch` – lecture seule (`readonly_user`)" in t
    assert ":violet-background[jointure inadaptée (93 %)]" in t
    assert "cause estimée sans exécution" in t
    assert "EXPLAIN impossible" in t
    # tri par part du temps total décroissante : Q18 en premier
    assert [b.key for b in at.button if b.label == "Analyser"][0] == f"analyser_{Q18_ID}"
    assert fake.appels == [("slow", "tpch", 10, False)]


def test_e1_extrait_sql_sans_barres_obliques_parasites():
    at = lancer(FakeClient())
    t = textes(at)
    assert "`select c_name, count(*) from customer, orders`" in t
    extraits = [m.value for m in at.markdown if "from customer" in m.value]
    assert extraits == ["**q18** · `select c_name, count(*) from customer, orders`"]
    assert "\\" not in extraits[0]  # barre oblique visible dans un span de code


def test_sql_extrait_span_de_code():
    assert sql_extrait("select  c_name,\n count(*)  from t") == "`select c_name, count(*) from t`"
    assert sql_extrait("select `x` from t") == "`select 'x' from t`"  # ne ferme pas le span
    assert sql_extrait("x" * 100) == "`" + "x" * 70 + "`"


def test_e1_rafraichir_et_cache_de_l_interface():
    fake = FakeClient()
    at = lancer(fake)
    at.run()  # nouveau rendu : pas de nouvel appel
    assert fake.appels == [("slow", "tpch", 10, False)]
    bouton(at, "Rafraîchir").click().run()
    assert fake.appels[-1] == ("slow", "tpch", 10, True)


def test_parcours_34_e1_analyser_e2_script_retour():
    fake = FakeClient()
    at = lancer(fake)
    at.button(key=f"analyser_{Q18_ID}").click().run()
    assert not at.exception
    assert at.title[0].value == "Diagnostic et recommandation"
    assert ("recommend", Q18_ID, "tpch") in fake.appels
    t = textes(at)
    assert "Cause prédite : :violet-background[jointure inadaptée (98 %)]" in t
    assert "temps d'exécution mesuré" in t
    assert "nœud le plus coûteux" in t
    # candidats : 3 rejetés + l'index proposé, script copiable, avertissement
    df = at.dataframe[0].value
    assert list(df["Statut"]).count(STATUT_PROPOSE) == 1
    assert list(df["Statut"]).count(STATUT_REJETE) == 3
    assert at.code[-1].value == "CREATE INDEX ON lineitem (l_orderkey, l_quantity);"
    assert "CREATE INDEX CONCURRENTLY" in t
    # E2 gardé en mémoire : un nouveau rendu ne relance pas l'agent
    at.run()
    assert sum(a[0] == "recommend" for a in fake.appels) == 1
    bouton(at, "← Retour aux requêtes lentes").click().run()
    assert at.title[0].value == "Requêtes lentes"


def test_e2_cause_estimee_sans_execution_et_hors_domaine():
    at = lancer(FakeClient(reco=recommend_q18(execute=False)))
    at.button(key=f"analyser_{Q18_ID}").click().run()
    t = textes(at)
    assert "Cause estimée sans exécution : " in t
    assert "**Cause estimée sans exécution** (M1-est)" in t
    assert "délai dépassé : plan estimé sans exécution" in t
    assert "Hors domaine : plan avec sous-requête (SubPlan)" in t
    assert "temps d'exécution mesuré" not in t


def test_e2_cause_sans_index_recommandation_textuelle():
    reco = recommend_q18()
    reco["diagnostic"] |= {"cause": "mauvaise_estimation", "recherche_index": False}
    reco |= {"recommandation": None, "script": [], "candidats": None}
    at = lancer(FakeClient(reco=reco))
    at.button(key=f"analyser_{Q18_ID}").click().run()
    assert not at.exception
    assert len(at.dataframe) == 0
    assert "ANALYZE" in at.info[-1].value
    assert "Copier le script" not in textes(at)


def test_e2_erreur_504_affichee():
    fake = FakeClient()
    at = lancer(fake)
    fake.erreur = ApiError(504, "délai dépassé côté API (504) : canceling statement")
    at.button(key=f"analyser_{Q18_ID}").click().run()
    assert not at.exception
    assert "délai dépassé côté API (504)" in at.error[0].value


def _e3(at: AppTest, sql: str) -> AppTest:
    at.sidebar.radio(key="page").set_value("Estimation").run()
    at.text_area(key="e3_sql").input(sql)
    at.selectbox(key="e3_db").select("tpch_sf01")
    return bouton(at, "Estimer").click().run()


def test_e3_estimation_non_fiable_affichee():
    fake = FakeClient(est=estimation(fiable=False))
    at = _e3(lancer(fake), "SELECT 1")
    assert not at.exception
    assert fake.appels[-1] == ("estimate", "SELECT 1", "tpch_sf01")
    t = textes(at)
    assert at.metric[0].value == "environ 1,2 s"
    assert at.metric[1].value == "447 ms à 3,2 s"
    assert "Requête non exécutée" in t and "machine d'entraînement" in t
    assert "**Cause estimée sans exécution** (M1-est)" in t


def test_e3_non_fiable_jamais_d_encadre_vert():
    """Cas Q17 : estimation non fiable, borne haute sous le seuil, mais 16,6 s mesurées.
    Aucun message rassurant : alerte « non évaluable » en orange (st.warning)."""
    at = _e3(lancer(FakeClient(est=estimation(fiable=False))), "SELECT 1")
    assert not at.exception
    assert not at.success
    assert "Pas d'alerte de lenteur" not in textes(at)
    avert = [w.value for w in at.warning]
    assert "**Alerte de lenteur non évaluable : estimation non fiable.**" in avert


def test_e3_message_non_fiable_simplifie():
    at = _e3(lancer(FakeClient(est=estimation(fiable=False))), "SELECT 1")
    message = next(w.value for w in at.warning if w.value.startswith("**Estimation non fiable**"))
    assert message == (
        "**Estimation non fiable** : Le plan contient une sous-requête (SubPlan), absente des "
        "plans d'entraînement de M3 (sous-estimation mesurée jusqu'à 34 fois)."
    )
    assert "PR #" not in textes(at)
    assert motif_non_fiable(None) == "requête hors du domaine appris par M3."


def test_e3_fiable_sans_alerte_encadre_vert():
    at = _e3(lancer(FakeClient(est=estimation(fiable=True))), "SELECT 1")
    assert "Pas d'alerte de lenteur : borne haute ≤ 30 s." in at.success[0].value
    assert "non évaluable" not in textes(at)


def test_e2_candidats_format_francais_et_hors_domaine_m2():
    reco = copy.deepcopy(T10_Q18["recommandation"])
    reco["verifies"][0] |= {"gain_predit_m2": None, "origine": "hors_domaine"}
    lignes = tableau_candidats(reco)
    assert lignes[0]["Gain prédit M2 (%)"] == HORS_DOMAINE_M2
    assert lignes[0]["Origine"] == "hors domaine de M2"
    assert lignes[0]["Coût avant"] == "672 597"
    assert lignes[1]["Gain prédit M2 (%)"] == "30,0"
    assert lignes[1]["Gain vérifié HypoPG (%)"] == "0,0"
    assert all("None" not in str(v) for ligne in lignes for v in ligne.values())
    assert tableau_candidats(T10_Q18["recommandation"])[0]["Gain prédit M2 (%)"] == "34,8"


def test_e3_alerte_lente_avec_cause_probable():
    fake = FakeClient(est=estimation(haut_ms=45_000.0, alerte=True))
    at = _e3(lancer(fake), "SELECT 1")
    assert "Estimation non fiable" not in textes(at)
    assert "risque de lenteur" in at.error[0].value
    assert "index manquant (confiance 80 %)" in at.error[0].value


def test_e3_requete_refusee_par_l_api():
    fake = FakeClient(erreur=None)
    at = lancer(fake)
    fake.erreur = ApiError(422, "entrée refusée (422) : seule une requête SELECT est acceptée")
    at = _e3(at, "DELETE FROM orders")
    assert "entrée refusée (422)" in at.error[0].value
    assert not at.metric


def test_page_modeles_lit_les_metriques_versionnees():
    at = lancer(FakeClient())
    at.sidebar.radio(key="page").set_value("Modèles").run()
    assert not at.exception
    df = at.dataframe[0].value
    m1 = json.loads((ROOT / "results/m1_metrics.json").read_text("utf-8"))["objectif_L1"]
    assert df.loc[df["Modèle"] == "M1", "Valeur"].iloc[0] == m1["m1"]
    assert set(df["Modèle"]) == {"M1", "M1-est", "Règles (T4)", "M2", "M3"}


def test_metriques_fichiers_absents(tmp_path):
    lignes, absents = metriques_modeles(tmp_path)
    assert lignes == [] and len(absents) == 3


def test_plan_noeud_le_plus_couteux_unique():
    lignes = lignes_plan(PLAN_Q18)
    assert sum(n["max"] for n in lignes) == 1
    assert "réelles" in lignes[0]["details"]


@pytest.mark.parametrize("module", ["src.ui.client", "src.ui.format"])
def test_modules_ui_n_importent_pas_psycopg(module):
    code = f"import sys, {module}; sys.exit('psycopg' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0
