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
    HORS_DOMAINE_M2,
    N_REQUETES,
    NBSP,
    SAISIE_LIBRE,
    STATUT_PROPOSE,
    STATUT_REJETE,
    bilan_objectifs,
    date_fr,
    exemples_e3,
    insecable,
    lignes_plan,
    matrice_confusion,
    metriques_modeles,
    motif_non_fiable,
    resume_e1,
    style_e1,
    tableau_candidats,
    tableau_e1,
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

    def __init__(self, reco=None, est=None, erreur=None, sante=True, slow=None):
        self.appels: list[tuple] = []
        self.reco, self.est, self.erreur = reco or recommend_q18(), est or estimation(), erreur
        self.sante = sante
        self.slow = slow or SLOW

    def health(self):
        return self.sante

    def _r(self, nom, *args, **kw):
        self.appels.append((nom, *args, *kw.values()))
        if self.erreur:
            raise self.erreur

    def slow_queries(self, db, n=10, refresh=False):
        self._r("slow", db, n, refresh)
        return self.slow | {"base": db}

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


def bloc(at: AppTest, classe: str) -> str:
    """Premier bloc HTML de l'interface qui porte cette classe CSS."""
    return next(m.value for m in at.markdown if f'class="{classe}"' in m.value)


def script_sql(at: AppTest) -> str:
    return next(c.value for c in at.code if c.value.startswith("CREATE INDEX"))


def test_e1_tableau_causes_et_etat_unique():
    fake = FakeClient()
    at = lancer(fake)
    assert not at.exception
    assert at.title[0].value == "Requêtes lentes"
    assert "Connecté à" not in textes(at)  # la ligne d'état le dit déjà
    df = at.dataframe[0].value
    # tri par part du temps total décroissante : Q18 en premier, cause en texte clair
    assert list(df["Requête"]) == ["q18", "99"]  # sans nom : le queryid
    assert list(df["Cause estimée"]) == ["jointure inadaptée", "non calculée"]
    assert list(df["Part du temps"]) == [38.0, 1.0]  # colonnes numériques, donc triables
    assert at.selectbox(key="e1_choix").value == Q18_ID  # sélection par défaut : la 1re
    assert bouton(at, "Analyser").disabled is False
    assert fake.appels == [("slow", "tpch", 50, False)]


def test_e1_cartes():
    at = lancer(FakeClient())
    cartes = resume_e1(SLOW["requetes"])
    assert cartes == [
        ("Requêtes suivies", "2", "dans pg_stat_statements"),
        ("À examiner", "1", "cause estimée autre que « requête saine », 1 non calculée"),
        ("Temps total", "3 min 00 s", "cumulé sur les requêtes suivies"),
        ("Part de la plus lourde", f"38,0{NBSP}%", "q18"),
    ]
    html = bloc(at, "ag-cartes")
    assert html.count('class="ag-carte"') == 4 and "Requêtes suivies" in html


def test_e1_cartes_requete_saine_et_liste_tronquee():
    r = SLOW["requetes"][1]
    reqs = [r | {"cause_estimee": "saine"}] * N_REQUETES
    cartes = {lib: (val, note) for lib, val, note in resume_e1(reqs)}
    assert cartes["À examiner"][0] == "0"
    # au maximum de l'API, la carte ne prétend pas avoir tout compté
    assert cartes["Requêtes suivies"] == ("50", "les 50 plus coûteuses")


def test_e1_nombres_au_format_francais():
    html = style_e1(tableau_e1(SLOW["requetes"][::-1])).to_html()
    for attendu in (f"38,0{NBSP}%", f"36{NBSP}000,0", "180,0", f"93{NBSP}%", "—"):
        assert f">{attendu}</td>" in html
    assert "nan" not in html


def test_e1_apercu_sql_de_la_requete_choisie():
    at = lancer(FakeClient())
    assert at.code[0].value == SLOW["requetes"][1]["query"] and at.code[0].language == "sql"
    at.selectbox(key="e1_choix").set_value(99).run()
    assert at.code[0].value == SLOW["requetes"][0]["query"]
    assert "Cause non calculée : EXPLAIN impossible" in textes(at)


def test_e1_vide_dit_quoi_faire():
    at = lancer(FakeClient(slow=SLOW | {"requetes": []}))
    assert not at.exception and not at.dataframe
    vide = bloc(at, "ag-vide")
    assert "Aucune requête enregistrée sur tpch" in vide and "Rafraîchir" in vide
    assert not re.search(r"\bT\d+\b", vide)


def test_e1_api_en_erreur_dit_quoi_faire():
    at = lancer(FakeClient(erreur=ApiError(503, "base injoignable")))
    assert not at.exception and at.error[0].value == "base injoignable"
    assert "Rafraîchir" in bloc(at, "ag-vide")
    # API arrêtée : la ligne d'état porte déjà le message, pas de second encadré
    at = lancer(FakeClient(erreur=ApiError(None, "API injoignable"), sante=False))
    assert not at.error and "Rafraîchir" in bloc(at, "ag-vide")


def test_aucune_reference_aux_taches_internes():
    at = lancer(FakeClient())
    ecrans = [textes(at)]
    for page in ("Estimation", "Modèles"):
        ecrans.append(textes(at.sidebar.radio(key="page").set_value(page).run()))
    at.sidebar.radio(key="page").set_value("Requêtes lentes").run()
    ecrans.append(textes(analyser(at)))
    for ecran in ecrans:
        visible = re.sub(r"<style>.*?</style>", "", ecran, flags=re.S)
        assert not re.search(r"\bT\d+\b|PR #|\bL[1-4]\b", visible)
    assert not any(re.search(r"\bT\d+\b", e["label"]) for e in exemples_e3())


def test_date_et_nombres_lisibles():
    assert re.fullmatch(r"\d\d/12/2026 à \d\d:28", date_fr("2026-12-12T20:28:53+00:00"))
    assert date_fr(None) == "—" and date_fr("hier") == "hier"
    assert insecable("672 597 lignes, 43,9 % : 2 min 05 s") == (
        f"672{NBSP}597 lignes, 43,9{NBSP}%{NBSP}: 2{NBSP}min{NBSP}05{NBSP}s"
    )


def test_ligne_d_etat_lecture_seule_api_et_releve():
    entete = bloc(lancer(FakeClient()), "ag-barre")
    assert "Lecture seule (readonly_user)" in entete and "API joignable" in entete
    assert "Relevé du 04/12/2026 à " in entete and "2026-12-04T" not in entete
    assert "analyse" not in entete.lower()  # aucune analyse lancée : pas d'état de l'agent
    entete = bloc(lancer(FakeClient(sante=False)), "ag-barre")
    assert "API injoignable" in entete  # l'état est écrit, pas seulement coloré


def test_champs_retrouves_au_retour_sur_un_ecran():
    at = lancer(FakeClient())
    at.sidebar.selectbox(key="db").select("tpch_sf01").run()
    at.sidebar.radio(key="page").set_value("Estimation").run()
    at.text_area(key="e3_sql").input("SELECT 1").run()
    at.sidebar.radio(key="page").set_value("Requêtes lentes").run()
    assert at.sidebar.selectbox(key="db").value == "tpch_sf01"
    at.sidebar.radio(key="page").set_value("Estimation").run()
    assert at.text_area(key="e3_sql").value == "SELECT 1"


def test_e1_rafraichir_et_cache_de_l_interface():
    fake = FakeClient()
    at = lancer(fake)
    at.run()  # nouveau rendu : pas de nouvel appel
    assert fake.appels == [("slow", "tpch", 50, False)]
    bouton(at, "Rafraîchir").click().run()
    assert fake.appels[-1] == ("slow", "tpch", 50, True)


def test_parcours_34_e1_analyser_e2_script_retour():
    fake = FakeClient()
    at = analyser(lancer(fake))
    assert not at.exception
    assert at.title[0].value == "Analyse de q18"
    assert ("recommend", Q18_ID, "tpch") in fake.appels
    t = textes(at)
    assert "Cause prédite : jointure inadaptée" in t
    assert "nœud le plus coûteux" in t
    # candidats : l'index proposé en tête puis 3 rejetés, script copiable, avertissement
    candidats = next(m.value for m in at.markdown if "Gain vérifié (HypoPG)" in m.value)
    assert candidats.count('<tr class="propose">') == 1
    assert candidats.count('<tr class="rejete">') == 3
    assert candidats.index(STATUT_PROPOSE) < candidats.index(STATUT_REJETE.replace("<", "&lt;"))
    assert script_sql(at) == "CREATE INDEX ON lineitem (l_orderkey, l_quantity);"
    assert "CREATE INDEX CONCURRENTLY" in t
    # E2 gardé en mémoire : un nouveau rendu ne relance pas l'agent
    at.run()
    assert sum(a[0] == "recommend" for a in fake.appels) == 1
    bouton(at, "← Requêtes lentes").click().run()
    assert at.title[0].value == "Requêtes lentes"


def test_e2_cause_estimee_sans_execution_et_hors_domaine():
    at = analyser(lancer(FakeClient(reco=recommend_q18(execute=False))))
    t = textes(at)
    assert "Cause estimée sans exécution : " in t
    assert "**Cause estimée sans exécution** (M1-est)" in t
    assert "délai dépassé : plan estimé sans exécution" in t
    assert "Hors domaine : plan avec sous-requête (SubPlan)" in t
    assert "requête non exécutée" in bloc(at, "ag-faits")


def test_e2_cause_sans_index_recommandation_textuelle():
    reco = recommend_q18()
    reco["diagnostic"] |= {"cause": "mauvaise_estimation", "recherche_index": False}
    reco |= {"recommandation": None, "script": [], "candidats": None}
    at = analyser(lancer(FakeClient(reco=reco)))
    assert not at.exception
    assert "Un index ne corrige pas cette cause" in bloc(at, "ag-verdict")
    assert "ANALYZE" in at.info[-1].value
    assert not any(c.value.startswith("CREATE INDEX") for c in at.code)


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
    assert "Temps prévu par M3" in carte and f"environ 1,2{NBSP}s" in carte
    assert "Entre 447 ms et 3,2 s" in carte.replace(NBSP, " ")
    assert "Estimation non fiable" in carte
    assert "Requête non exécutée" in t and "machine d'entraînement" in t
    assert "Cause estimée sans exécution : index manquant" in t


def test_e3_non_fiable_jamais_d_encadre_vert():
    """Cas Q17 : estimation non fiable, borne haute sous le seuil, mais 16,6 s mesurées.
    Aucun message rassurant : alerte « non évaluable » en orange (st.warning)."""
    at = _e3(lancer(FakeClient(est=estimation(fiable=False))), "SELECT 1")
    assert not at.exception
    assert not at.success
    assert "Pas d'alerte de lenteur" not in textes(at)
    avert = [w.value for w in at.warning]
    assert any("Alerte de lenteur non évaluable : estimation non fiable." in a for a in avert)


def test_e3_message_non_fiable_simplifie():
    at = _e3(lancer(FakeClient(est=estimation(fiable=False))), "SELECT 1")
    message = next(w.value for w in at.warning if w.value.startswith("**Estimation non fiable**"))
    assert message.split("\n\n")[0] == (
        "**Estimation non fiable** : Le plan contient une sous-requête (SubPlan), absente des "
        "plans d'entraînement de M3 (sous-estimation mesurée jusqu'à 34 fois)."
    )
    assert "PR #" not in textes(at)
    assert motif_non_fiable(None) == "requête hors du domaine appris par M3."


def test_e3_fiable_sans_alerte_encadre_vert():
    at = _e3(lancer(FakeClient(est=estimation(fiable=True))), "SELECT 1")
    assert "Pas d'alerte de lenteur" in at.success[0].value
    assert f"sous 30{NBSP}s." in at.success[0].value
    assert "non évaluable" not in textes(at)


def test_e2_candidats_format_francais_et_hors_domaine_m2():
    reco = copy.deepcopy(T10_Q18["recommandation"])
    reco["verifies"][0] |= {"gain_predit_m2": None, "origine": "hors_domaine"}
    lignes = tableau_candidats(reco)
    assert lignes[0]["Statut"] == STATUT_PROPOSE
    assert lignes[0]["Gain vérifié (HypoPG)"] == f"43,9{NBSP}%"
    assert lignes[0]["Coût avant"] == f"672{NBSP}597"
    assert lignes[1]["Gain prédit (M2)"] == HORS_DOMAINE_M2
    assert lignes[2]["Gain prédit (M2)"] == f"30,0{NBSP}%"
    assert lignes[2]["Gain vérifié (HypoPG)"] == f"0,0{NBSP}%"
    assert all("None" not in str(v) for ligne in lignes for v in ligne.values())


def test_e3_alerte_lente_avec_cause_probable():
    fake = FakeClient(est=estimation(haut_ms=45_000.0, alerte=True))
    at = _e3(lancer(fake), "SELECT 1")
    assert "Estimation non fiable" not in textes(at)
    assert "Risque de lenteur" in at.error[0].value
    assert f"index manquant (confiance 80{NBSP}%)" in at.error[0].value


def test_e3_vide_puis_resultat_signale_comme_perime():
    at = lancer(FakeClient())
    at.sidebar.radio(key="page").set_value("Estimation").run()
    assert "Aucune estimation pour l'instant" in bloc(at, "ag-vide")
    bouton(at, "Estimer").click().run()
    assert "Saisir une requête SELECT" in at.warning[0].value
    at = _e3(at, "SELECT 1")
    assert not at.info
    at.text_area(key="e3_sql").input("SELECT 2").run()
    assert "cliquer sur « Estimer » pour mettre à jour" in at.info[0].value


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
    m1 = json.loads((ROOT / "results/m1_metrics.json").read_text("utf-8"))["objectif_L1"]
    tableau = next(m.value for m in at.markdown if "Entraînement / test" in m.value)
    assert f"<strong>{m1['m1']:.3f}</strong>".replace(".", ",") in tableau
    modeles = {x["Modèle"] for x in metriques_modeles()[0]}
    assert modeles == {"M1", "M1-est", "Règles (sans modèle)", "M2", "M3"}


def test_metriques_fichiers_absents(tmp_path):
    lignes, absents = metriques_modeles(tmp_path)
    assert lignes == [] and len(absents) == 3


def test_plan_noeud_le_plus_couteux_unique():
    lignes = lignes_plan(PLAN_Q18)
    assert sum(n["max"] for n in lignes) == 1
    assert lignes[0]["reelles"] is not None and lignes[0]["cout"] > 0


@pytest.mark.parametrize("module", ["src.ui.client", "src.ui.format"])
def test_modules_ui_n_importent_pas_psycopg(module):
    code = f"import sys, {module}; sys.exit('psycopg' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0


# ---------------------------------------------------------------- T20 : finition de l'interface


def test_e2_verdict_faits_onglets_et_etapes_de_l_agent():
    at = analyser(lancer(FakeClient()))
    assert not at.exception
    assert f"−43,9{NBSP}%" in bloc(at, "ag-verdict")
    faits = bloc(at, "ag-faits")
    assert "<dt>Cause prédite (M1)</dt><dd>jointure inadaptée</dd>" in faits
    assert f"<dt>Confiance</dt><dd>98{NBSP}%</dd>" in faits and "Temps mesuré" in faits
    assert [t.label for t in at.tabs] == ["Recommandation", "Diagnostic", "Plan", "Journal"]
    assert not any('ag-attente"' in m.value for m in at.markdown)  # retiré après la réponse
    assert "J'ai relevé 2 requêtes" in bloc(at, "ag-journal")
    # les 5 étapes, chacune avec son vrai résultat
    etapes = bloc(at, "ag-etapes")
    assert etapes.count('class="ag-etape ag-on"') == 5
    noms = re.findall(r'class="ag-nom">(\d)\. ([^<]+)</div>', etapes)
    assert noms == [(str(i), n) for i, n in enumerate(NOMS_ETAPES, 1)]  # dans l'ordre
    assert f"jointure inadaptée (98{NBSP}%) · M1" in etapes and f"gain 43,9{NBSP}%" in etapes
    assert "Dernière analyse : terminée à " in bloc(at, "ag-barre")


def test_e2_verdict_sans_execution_ni_proposition():
    reco = recommend_q18(execute=False)
    reco["recommandation"]["proposes"] = []
    reco["script"] = []
    at = analyser(lancer(FakeClient(reco=reco)))
    verdict = bloc(at, "ag-verdict")
    assert "Aucun index à créer" in verdict and "ag-rempli bon" not in verdict
    faits = bloc(at, "ag-faits")
    assert "Cause estimée sans exécution (M1-est)" in faits and "requête non exécutée" in faits


def test_e2_erreur_puis_relance():
    fake = FakeClient()
    at = lancer(fake)
    fake.erreur = ApiError(503, "service indisponible (503) : base injoignable")
    at = analyser(at)
    assert "service indisponible (503)" in at.error[0].value
    assert not any('class="ag-etapes"' in m.value for m in at.markdown)
    assert "Dernière analyse : interrompue (erreur)" in bloc(at, "ag-barre")
    fake.erreur = None
    bouton(at, "Relancer l'analyse").click().run()
    assert not at.error and "43,9" in bloc(at, "ag-verdict")


def test_e3_exemples_de_la_charge_et_du_jeu_de_test():
    ex = exemples_e3()
    labels = [e["label"] for e in ex]
    assert "q17 · tpch_sf01 · charge TPC-H" in labels
    assert "h01 · tpch · jeu de test, cas lent" in labels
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
    assert any(">Estimation non fiable<" in m.value for m in at.markdown)  # état écrit


def test_e3_badge_fiable():
    at = _e3(lancer(FakeClient(est=estimation(fiable=True))), "SELECT 1")
    assert any(">Estimation fiable<" in m.value for m in at.markdown)


def test_page_modeles_atteint_manque_et_matrice():
    at = lancer(FakeClient())
    at.sidebar.radio(key="page").set_value("Modèles").run()
    assert not at.exception
    vises = [x for x in metriques_modeles()[0] if x["Atteint"] in ("oui", "non")]
    t = textes(at)
    # une ligne par objectif chiffré, verdict écrit en toutes lettres
    assert t.count("✓ Atteint") == sum(x["Atteint"] == "oui" for x in vises)
    assert t.count("✕ Manqué") == sum(x["Atteint"] == "non" for x in vises)
    m2 = json.loads((ROOT / "results/m2_metrics.json").read_text("utf-8"))["objectif_L1"]
    top1 = next(x for x in vises if "top-1" in x["Indicateur"])
    assert (top1["Atteint"] == "oui") is m2["atteint_top1"]
    assert top1["Objectif"] == "≥ 0,7"
    assert bilan_objectifs(vises) in t and "Manqués : M2 (" in t  # nommés dès la 1re ligne
    assert "ag-matrice" in t


def test_matrice_confusion_lue_dans_le_csv():
    m = matrice_confusion()
    assert m.shape == (6, 7)
    assert m.loc["tri sur disque", "tri sur disque"] == 136
    assert m.loc["index manquant", "Bien classés"] == "96 / 120 (80 %)".replace(" ", NBSP)


def test_interface_sans_matplotlib():
    """Aucune nouvelle dépendance : l'interface (styles compris) fonctionne sans matplotlib,
    absent de requirements.txt (Styler.background_gradient l'exigerait)."""
    code = "\n".join(
        [
            "import sys; sys.modules['matplotlib'] = None",
            "from streamlit.testing.v1 import AppTest",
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
    assert ">tpch_sf01</strong>" in bloc(at, "ag-barre")
    at.sidebar.radio(key="page").set_value("Modèles").run()
    assert "Base" not in bloc(at, "ag-barre")  # cette page ne dépend d'aucune base
    at.sidebar.radio(key="page").set_value("Requêtes lentes").run()
    assert ">tpch</strong>" in bloc(at, "ag-barre")
