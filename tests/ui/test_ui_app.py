"""T12 : écrans Streamlit sans base ni API réelle (streamlit.testing.v1.AppTest).

L'API est simulée par FakeClient, placé dans st.session_state["client"] ; les réponses suivent
les schémas de T11 (Q18 : results/t10_q18.json, réponse réelle de l'agent en T10).
Parcours 3.4 : E1 → « Analyser » Q18 → E2 → script → retour E1 ; puis E3 (non fiable, alerte).
"""

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.ui.client import ApiError
from src.ui.format import (
    ETAPES_AGENT,
    HORS_DOMAINE_M2,
    SAISIE_LIBRE,
    STATUT_PROPOSE,
    STATUT_REJETE,
    exemples_e3,
    lignes_plan,
    matrice_confusion,
    metriques_modeles,
    motif_non_fiable,
    objectifs_l1,
    sql_extrait,
    style_candidats,
    style_matrice,
    tableau_candidats,
)
from src.ui.visuels import NOMS_ETAPES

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

    def __init__(self, reco=None, est=None, erreur=None, sante=True):
        self.appels: list[tuple] = []
        self.reco, self.est, self.erreur = reco or recommend_q18(), est or estimation(), erreur
        self.sante = sante

    def health(self):
        return self.sante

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


def analyser(at: AppTest, queryid: int = Q18_ID) -> AppTest:
    """E1 : sélection de la requête (liste alimentée par le clic sur une ligne), puis
    « Analyser ». AppTest ne sait pas cliquer une ligne de st.dataframe."""
    at.selectbox(key="e1_choix").set_value(queryid).run()
    return bouton(at, "Analyser").click().run()


def script_sql(at: AppTest) -> str:
    return next(c.value for c in at.code if c.value.startswith("CREATE INDEX"))


def test_e1_tableau_causes_et_mention_sans_execution():
    fake = FakeClient()
    at = lancer(fake)
    assert not at.exception
    assert at.title[0].value == "Requêtes lentes"
    t = textes(at)
    assert "Connecté à `tpch` – lecture seule (`readonly_user`)" in t
    assert "cause estimée sans exécution" in t
    df = at.dataframe[0].value
    causes = list(df["Cause estimée (M1-est)"])
    # tri par part du temps total décroissante : Q18 en premier, cause en texte clair
    assert causes[0] == "jointure inadaptée (93 %)"
    assert causes[1].startswith("non calculée : EXPLAIN impossible")
    assert list(df["Part du temps"]) == [38.0, 1.0]
    assert at.selectbox(key="e1_choix").value == Q18_ID  # sélection par défaut : la 1re
    assert bouton(at, "Analyser").disabled is False
    assert fake.appels == [("slow", "tpch", 10, False)]


def test_e1_sql_tronque_sur_une_ligne():
    at = lancer(FakeClient())
    requetes = list(at.dataframe[0].value["Requête"])
    assert requetes[0] == "q18 · select c_name, count(*) from customer, orders"
    assert requetes[1] == "SELECT * FROM nation WHERE n_name = $1"
    assert all(len(r) <= 86 and chr(10) not in r for r in requetes)


def test_entete_badge_lecture_seule_et_etat_api():
    at = lancer(FakeClient())
    entete = next(m.value for m in at.markdown if 'class="t20-entete"' in m.value)
    assert "Lecture seule (readonly_user)" in entete and "API joignable" in entete
    at = lancer(FakeClient(sante=False))
    entete = next(m.value for m in at.markdown if 'class="t20-entete"' in m.value)
    assert "API injoignable" in entete  # l'état est écrit, pas seulement coloré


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
    at = analyser(lancer(fake))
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
    assert script_sql(at) == "CREATE INDEX ON lineitem (l_orderkey, l_quantity);"
    assert list(df.columns)[0] == "Statut"  # statut écrit en toutes lettres, en tête
    assert "CREATE INDEX CONCURRENTLY" in t
    # E2 gardé en mémoire : un nouveau rendu ne relance pas l'agent
    at.run()
    assert sum(a[0] == "recommend" for a in fake.appels) == 1
    bouton(at, "← Retour aux requêtes lentes").click().run()
    assert at.title[0].value == "Requêtes lentes"


def test_e2_cause_estimee_sans_execution_et_hors_domaine():
    at = analyser(lancer(FakeClient(reco=recommend_q18(execute=False))))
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
    at = analyser(lancer(FakeClient(reco=reco)))
    assert not at.exception
    assert len(at.dataframe) == 0
    assert "ANALYZE" in at.info[-1].value
    assert "Copier le script" not in textes(at)


def test_e2_erreur_504_affichee():
    fake = FakeClient()
    at = lancer(fake)
    fake.erreur = ApiError(504, "délai dépassé côté API (504) : canceling statement")
    at = analyser(at)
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
    carte = next(m.value for m in at.markdown if 'class="ag-carte ag-m3' in m.value)  # T21
    assert "Temps prévu par M3" in carte and "environ 1,2 s" in carte
    assert "447 ms à 3,2 s" in carte and "Estimation non fiable" in carte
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
    assert not at.metric and not any('class="ag-carte ag-m3' in m.value for m in at.markdown)


def test_page_modeles_lit_les_metriques_versionnees():
    at = lancer(FakeClient())
    at.sidebar.radio(key="page").set_value("Modèles").run()
    assert not at.exception
    df = next(d.value for d in at.dataframe if "Modèle" in d.value.columns)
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


# ---------------------------------------------------------------- T20 : finition de l'interface


def test_e2_bandeau_onglets_et_etapes_de_l_agent():
    at = analyser(lancer(FakeClient()))
    assert not at.exception
    metriques = {m.label: m.value for m in at.metric}
    assert metriques["Cause prédite (M1) · confiance 98 %"] == "jointure inadaptée"
    assert metriques["Gain HypoPG · index proposé"] == "43,9 %"
    assert any(k.startswith("Temps mesuré (EXPLAIN ANALYZE)") for k in metriques)
    assert [t.label for t in at.tabs] == ["Recommandation", "Diagnostic", "Plan"]
    statut = at.status[0]
    assert statut.label == "Analyse terminée"
    assert len(ETAPES_AGENT) == 5
    # T21 : chemin des 5 étapes, chacune avec son vrai résultat, affiché après la réponse
    chemin = next(m.value for m in at.markdown if 'class="ag-chemin"' in m.value)
    assert "Résultats de l'analyse, étape par étape" in chemin
    assert chemin.count('class="ag-etape ag-on"') == 5
    noms = re.findall(r'<span class="ag-num">(\d)</span>([^<]+)</div>', chemin)
    assert noms == [(str(i), n) for i, n in enumerate(NOMS_ETAPES, 1)]  # 5 nœuds, dans l'ordre
    nbsp = " "  # espace insécable avant « % » (T21)
    assert f"jointure inadaptée (98{nbsp}%) · M1" in chemin and f"gain 43,9{nbsp}%" in chemin


def test_e2_bandeau_sans_execution_ni_proposition():
    reco = recommend_q18(execute=False)
    reco["recommandation"]["proposes"] = []
    at = analyser(lancer(FakeClient(reco=reco)))
    metriques = {m.label: m.value for m in at.metric}
    assert metriques["Temps mesuré · plan estimé seul"] == "non exécutée"
    assert "Gain HypoPG · aucun index proposé" in metriques
    assert any(k.startswith("Cause estimée sans exécution (M1-est)") for k in metriques)


def test_e2_erreur_statut_en_erreur():
    fake = FakeClient()
    at = lancer(fake)
    fake.erreur = ApiError(503, "service indisponible (503) : base injoignable")
    at = analyser(at)
    assert at.status[0].label == "Analyse interrompue (erreur)"
    assert not any('class="ag-chemin"' in m.value for m in at.markdown)  # T21
    entete = next(m.value for m in at.markdown if 'class="t20-entete"' in m.value)
    assert "Interrompu (erreur)" in entete  # T21 : état de l'agent dans la barre d'état
    assert "service indisponible (503)" in at.error[0].value


def test_style_candidats_vert_et_gris_avec_statut_ecrit():
    df = __import__("pandas").DataFrame(tableau_candidats(T10_Q18["recommandation"]))
    ctx = style_candidats(df)._compute().ctx  # styles par cellule (ligne, colonne)
    vertes = {r for (r, _), css in ctx.items() if ("background-color", "#DCEFD9") in css}
    grises = {r for (r, _), css in ctx.items() if ("background-color", "#ECEFF3") in css}
    assert vertes == {i for i, s in enumerate(df["Statut"]) if s == STATUT_PROPOSE}
    assert grises == {i for i, s in enumerate(df["Statut"]) if s == STATUT_REJETE}
    assert len(vertes) == 1 and len(grises) == 3  # le statut reste écrit dans la colonne


def test_e3_exemples_de_la_charge_et_du_jeu_de_test():
    ex = exemples_e3()
    labels = [e["label"] for e in ex]
    assert "q17 · tpch_sf01 · charge TPC-H" in labels
    assert "h01 · tpch · jeu de test T14, cas lent" in labels
    assert not any(e["label"].startswith("q18 · tpch · jeu") for e in ex)  # pas de doublon
    assert all(e["sql"].strip() and e["db"] in ("tpch", "tpch_sf01") for e in ex)


def test_e3_choisir_un_exemple_remplit_la_requete_et_la_base():
    fake = FakeClient(est=estimation(fiable=False))
    at = lancer(fake)
    at.sidebar.radio(key="page").set_value("Estimation").run()
    assert at.selectbox(key="e3_exemple").value == SAISIE_LIBRE
    at.selectbox(key="e3_exemple").select("q17 · tpch_sf01 · charge TPC-H").run()
    assert "l_partkey = p_partkey" in at.text_area(key="e3_sql").value
    assert at.selectbox(key="e3_db").value == "tpch_sf01"
    bouton(at, "Estimer").click().run()
    assert fake.appels[-1][0] == "estimate" and fake.appels[-1][2] == "tpch_sf01"
    assert any("[Estimation non fiable]" in m.value for m in at.markdown)  # badge écrit


def test_e3_badge_fiable():
    at = _e3(lancer(FakeClient(est=estimation(fiable=True))), "SELECT 1")
    assert any("[Estimation fiable]" in m.value for m in at.markdown)


def test_page_modeles_cartes_atteint_manque_et_matrice():
    at = lancer(FakeClient())
    at.sidebar.radio(key="page").set_value("Modèles").run()
    assert not at.exception
    cartes = objectifs_l1(metriques_modeles()[0])
    t = textes(at)
    # une carte par objectif chiffré de L1, verdict écrit en toutes lettres
    assert t.count("✔ Atteint") == sum(c["atteint"] for c in cartes)
    assert t.count("✘ Manqué") == sum(not c["atteint"] for c in cartes)
    m2 = json.loads((ROOT / "results/m2_metrics.json").read_text("utf-8"))["objectif_L1"]
    top1 = next(c for c in cartes if "top-1" in c["indicateur"])
    assert top1["atteint"] is m2["atteint_top1"]
    m = next(d.value for d in at.dataframe if "Bien classés" in d.value.columns)
    assert m.loc["index manquant", "index manquant"] == 96


def test_matrice_confusion_lue_dans_le_csv():
    m = matrice_confusion()
    assert m.shape == (6, 7)
    assert m.loc["tri sur disque", "tri sur disque"] == 136
    assert m.loc["index manquant", "Bien classés"] == "96 / 120 (80 %)"
    html = style_matrice(m).to_html()
    assert "#1F4E79" in html  # diagonale pleine (136 / 136) : bleu du diaporama


def test_interface_sans_matplotlib():
    """Aucune nouvelle dépendance : l'interface (styles compris) fonctionne sans matplotlib,
    absent de requirements.txt (Styler.background_gradient l'exigerait)."""
    code = "\n".join(
        [
            "import sys; sys.modules['matplotlib'] = None",
            "from streamlit.testing.v1 import AppTest",
            "from src.ui.format import matrice_confusion, style_matrice, style_candidats",
            "import pandas as pd",
            "style_matrice(matrice_confusion()).to_html()",
            "style_candidats(pd.DataFrame({'Statut': ['Proposé']})).to_html()",
            f"at = AppTest.from_file({APP!r}, default_timeout=60).run()",
            "at.sidebar.radio(key='page').set_value('Modèles').run()",
            "assert not at.exception, at.exception",
            "assert 'matplotlib' not in [m for m in sys.modules if sys.modules[m] is not None]",
        ]
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]


def test_e3_en_tete_affiche_la_base_de_la_requete():
    """T21 : E3 porte sur la base choisie dans l'écran, pas sur celle de la barre latérale."""
    at = lancer(FakeClient())
    at.sidebar.radio(key="page").set_value("Estimation").run()
    at.selectbox(key="e3_db").select("tpch_sf01").run()
    entete = next(m.value for m in at.markdown if 'class="t20-entete"' in m.value)
    assert "Base : tpch_sf01" in entete and at.sidebar.selectbox(key="db").value == "tpch"
    at.sidebar.radio(key="page").set_value("Requêtes lentes").run()
    entete = next(m.value for m in at.markdown if 'class="t20-entete"' in m.value)
    assert "Base : tpch<" in entete or "Base : tpch</span>" in entete
