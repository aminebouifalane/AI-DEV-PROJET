"""T21 : fonctions pures de l'identité visuelle (src/ui/visuels.py), sans Streamlit ni API."""

import copy
import json
import re
import tomllib
from pathlib import Path

import pytest

from src.ui.format import (
    COULEURS_CANDIDATS,
    COULEURS_MATRICE,
    NBSP,
    _melange,
    contraste,
    matrice_confusion,
    tableau_candidats,
)
from src.ui.visuels import (
    ANALYSE,
    API_KO,
    API_OK,
    CLAIR,
    EN_VEILLE,
    LECTURE_SEULE,
    LOGO,
    NOM,
    NOMS_ETAPES,
    PALETTES,
    SOMBRE,
    SOUS_TITRE,
    TERMINE,
    attente_html,
    barre_cout_html,
    barre_etat,
    candidats_html,
    carte_m3_html,
    couleur_jauge,
    css,
    etapes_agent,
    etapes_html,
    jauge_html,
    journal,
    journal_html,
    logo,
    marque,
    matrice_html,
    nombre,
    plan_html,
    temps,
    texte,
    theme_actif,
    verdict_html,
)

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- thème et contraste


def test_contraste_valeurs_de_reference():
    assert contraste("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert contraste("#FFFFFF", "#FFFFFF") == pytest.approx(1.0)
    assert contraste("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)  # valeur WCAG connue


@pytest.mark.parametrize("theme", [SOMBRE, CLAIR])
def test_contraste_lisible_au_videoprojecteur(theme):
    p = PALETTES[theme]
    for fond in (p["carte"], p["fond"]):
        assert contraste(p["texte"], fond) >= 7.0  # texte principal : AAA
        assert contraste(p["texte2"], fond) >= 4.5  # texte secondaire : AA
        assert contraste(p["accent"], fond) >= 4.5  # l'accent sert aussi de texte


@pytest.mark.parametrize("theme", [SOMBRE, CLAIR])
def test_couleurs_d_etat_lisibles_sur_les_cartes(theme):
    p = PALETTES[theme]
    for etat in ("bon", "attention", "probleme"):
        assert contraste(p[etat], p["carte"]) >= 4.5


def test_theme_choisi_par_variable(monkeypatch):
    monkeypatch.delenv("UI_THEME", raising=False)
    assert theme_actif() == SOMBRE
    monkeypatch.setenv("UI_THEME", "Clair")
    assert theme_actif() == CLAIR
    assert theme_actif("n'importe quoi") == SOMBRE


@pytest.mark.parametrize("theme", [SOMBRE, CLAIR])
def test_css_un_seul_bloc_sans_ressource_externe(theme):
    bloc = css(theme)
    assert bloc.startswith("<style>") and bloc.endswith("</style>") and bloc.count("<style>") == 1
    assert "http" not in bloc and "@import" not in bloc and "url(" not in bloc
    assert "prefers-reduced-motion" in bloc and "\n\n" not in bloc
    assert f"font-size: {'18px' if theme == CLAIR else '16px'} !important" in bloc
    # barre du haut de Streamlit retirée dans les deux thèmes
    assert '[data-testid="stHeader"]' in bloc and "display: none !important" in bloc
    assert PALETTES[theme]["accent"] in bloc


def test_config_toml_sombre_avec_accent_cyan_sans_menu():
    conf = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text("utf-8"))
    assert conf["client"]["toolbarMode"] == "minimal"  # ni Deploy ni menu
    conf = conf["theme"]
    p = PALETTES[SOMBRE]
    assert conf["base"] == "dark" and conf["primaryColor"].upper() == p["accent"]
    assert conf["backgroundColor"] == p["fond"] and conf["textColor"] == p["texte"]


# ---------------------------------------------------------------- logo


def test_logo_en_ligne_sur_une_ligne_avec_yeux_et_antenne():
    svg = logo()
    assert LOGO.exists() and chr(10) not in svg and svg.startswith("<svg ")
    assert svg.count('class="oeil"') == 2 and 'class="antenne"' in svg
    assert 'class="ag-logo"' in svg and "ag-analyse" not in svg  # antenne au repos
    assert 'width="32" height="32"' in logo(32)


def test_antenne_pulse_seulement_pendant_l_analyse():
    assert 'class="ag-logo ag-analyse"' in logo(analyse=True)
    bloc = css()
    assert ".ag-logo.ag-analyse .antenne" in bloc and "ag-pulse" in bloc
    assert re.findall(r"@keyframes (\S+)", bloc) == ["ag-pulse"]  # seule animation


def test_marque_nom_et_sous_titre():
    m = marque()
    assert NOM == "Agent PostgreSQL" and SOUS_TITRE == "Diagnostic et index, sans LLM"
    assert NOM in m and SOUS_TITRE in m and "<svg" in m


# ---------------------------------------------------------------- barre d'état


def test_texte_jamais_none():
    assert texte(None) == "—" and texte("  ") == "—" and texte(0) == "0"
    assert texte("<b>") == "&lt;b&gt;"


def test_barre_etat_sans_analyse():
    b = barre_etat("tpch", True, "", EN_VEILLE, None, "12/12/2026 à 20:28")
    assert 'class="ag-barre"' in b and API_OK in b and LECTURE_SEULE in b
    assert ">tpch</strong>" in b and "Relevé du 12/12/2026 à 20:28" in b
    assert "analyse" not in b.lower()  # rien n'a été lancé : rien à annoncer


def test_barre_etat_pendant_et_apres_l_analyse():
    b = barre_etat("tpch", True, "", ANALYSE, "14:32")
    assert "ag-actif" in b and "Analyse en cours…" in b and "14:32" not in b
    b = barre_etat("tpch", True, "", TERMINE, "14:33")
    assert "Dernière analyse : terminée à 14:33" in b and "ag-actif" not in b


def test_barre_etat_api_injoignable_avec_message():
    b = barre_etat("tpch", False, "API injoignable : lancer <uvicorn>")
    assert API_KO in b and "ag-probleme" in b
    assert "lancer &lt;uvicorn&gt;" in b  # message échappé


def test_attente_annonce_5_etapes_sans_faux_suivi():
    html = attente_html("q18", 180)
    assert "Analyse de q18 en cours" in html and html.count("<li>") == 5
    assert f"3{NBSP}min" in html and "en une fois" in html


# ---------------------------------------------------------------- E2 : chemin des 5 étapes

T10_Q18 = json.loads((ROOT / "results" / "t10_q18.json").read_text("utf-8"))


def reponse_q18() -> dict:
    """Réponse réelle de l'agent sur Q18 (T10), avec un plan exécuté de 32,9 s."""
    r = copy.deepcopy(T10_Q18)
    r["plan"] = r["plan"] | {"json": [{"Plan": {}, "Execution Time": 32_865.3}]}
    return r


def test_etapes_agent_resultats_reels_q18():
    etapes = etapes_agent(reponse_q18())
    assert [e["nom"] for e in etapes] == list(NOMS_ETAPES)
    assert [e["resultat"] for e in etapes] == [
        "EXPLAIN ANALYZE · 32,9 s",
        "jointure inadaptée (98 %) · M1",
        "15 candidats classés · 1 hors domaine",
        "4 index testés · meilleur gain 43,9 %",
        f"{len(T10_Q18['explication'])} phrases",
    ]


def test_etapes_sans_recherche_d_index_restent_grises():
    r = reponse_q18()
    r |= {"candidats": None, "recommandation": None}
    r["plan"] |= {"mode": "EXPLAIN", "execute": False}
    resultats = [e["resultat"] for e in etapes_agent(r)]
    assert resultats[0] == "EXPLAIN seul · requête non exécutée"
    assert resultats[2] is None and resultats[3] is None
    html = etapes_html(etapes_agent(r))
    assert html.count('class="ag-etape ag-on"') == 3 and html.count('class="ag-etape ag-off"') == 2
    assert "None" not in html and "—" in html


def test_reponse_vide_tout_gris():
    html = etapes_html(etapes_agent({}))
    assert html.count("ag-off") == 5 and "None" not in html


# ---------------------------------------------------------------- E2 : journal de l'agent


def test_journal_q18_phrases_remplies_par_les_vraies_valeurs():
    assert journal(reponse_q18(), n_suivies=10) == [
        "J'ai relevé 10 requêtes dans pg_stat_statements.",
        "J'ai exécuté la requête avec EXPLAIN ANALYZE : elle a pris 32,9 s.",
        "Cause probable : jointure inadaptée (confiance 98 %). Mes règles disent : requête saine.",
        "J'ai testé 4 index imaginaires avec HypoPG. Le meilleur fait gagner 43,9 %.",
        "Je recommande CREATE INDEX ON lineitem (l_orderkey, l_quantity) "
        "(gain vérifié 43,9 %, au-dessus de 20 %).",
        "Je ne crée rien moi-même : le script est à appliquer par un humain.",
    ]


def test_journal_aucun_index_au_dessus_du_seuil():
    r = reponse_q18()
    r["recommandation"]["proposes"] = []
    phrases = journal(r)
    assert phrases[-1] == "Aucun index ne dépasse 20 % : je ne recommande rien."
    assert not any(p.startswith("J'ai relevé") for p in phrases)  # n inconnu : pas de phrase


def test_journal_sans_execution_ni_recherche_d_index():
    r = reponse_q18()
    r |= {"candidats": None, "recommandation": None}
    r["plan"] |= {"mode": "EXPLAIN", "execute": False}
    r["diagnostic"] |= {"cause": "tri_disque", "confiance": 0.5, "regles": None,
                        "recherche_index": False}  # fmt: skip
    assert journal(r, n_suivies=1) == [
        "J'ai relevé 1 requête dans pg_stat_statements.",
        "Je n'ai pas exécuté la requête : plan estimé par EXPLAIN seul.",
        "Cause probable : tri sur disque (confiance 50 %).",
        "Un index ne corrige pas cette cause : je n'en cherche pas.",
    ]


def test_journal_un_seul_index_et_aucun_candidat():
    r = reponse_q18()
    r["recommandation"]["verifies"] = r["recommandation"]["verifies"][:1]
    r["recommandation"]["proposes"] = []
    assert "J'ai testé 1 index imaginaire avec HypoPG. Le meilleur fait gagner 0,0 %." in journal(r)
    r["recommandation"]["verifies"] = []
    assert "Je n'ai trouvé aucun index candidat à tester." in journal(r)


def test_journal_html_echappe():
    html = journal_html(["Une.", "Deux <b>.", "Trois."])
    assert html.count("<li>") == 3 and "Deux &lt;b&gt;." in html
    assert journal_html(journal({})).count("<li") == 0


# ---------------------------------------------------------------- visuels de résultat


def test_format_francais_et_jamais_none():
    assert nombre(672_596.82) == f"672{NBSP}597" and nombre(43.866, 1) == "43,9"
    assert nombre(1234567.5, 2) == f"1{NBSP}234{NBSP}567,50"
    assert nombre(None) == "—" and temps(None) == "—"
    assert temps(32_865.3) == f"32,9{NBSP}s" and temps(447) == f"447{NBSP}ms"


@pytest.mark.parametrize(
    ("p", "attendu"),
    [(1.0, "bon"), (0.8, "bon"), (0.7999, "attention"), (0.5, "attention"),
     (0.4999, "probleme"), (0.0, "probleme"), (None, None)],
)  # fmt: skip
def test_couleur_jauge_seuils(p, attendu):
    assert couleur_jauge(p) == attendu


def test_jauge_proportionnelle_et_niveau_ecrit():
    html = jauge_html(0.98, "Confiance de M1")
    assert "width: 98.0%" in html and f"98{NBSP}%" in html
    assert "ag-rempli bon" in html and "(élevée)" in html
    assert "(faible)" in jauge_html(0.3, "x") and "(moyenne)" in jauge_html(0.6, "x")
    vide = jauge_html(None, "x")
    assert "None" not in vide and "—" in vide and "ag-rempli" not in vide


def test_verdict_q18():
    html = verdict_html(reponse_q18(), "")
    assert f"−43,9{NBSP}%" in html and f"672{NBSP}597" in html and f"377{NBSP}554" in html
    largeurs = re.findall(r"width: ([\d.]+)%", html)
    assert largeurs == ["100.0", f"{377_554.2 / 672_596.82 * 100:.1f}"]


def test_verdict_dit_pourquoi_il_n_y_a_pas_d_index():
    r = reponse_q18()
    r["recommandation"]["proposes"] = []
    html = verdict_html(r, "")
    assert "Aucun index à créer" in html and f"Seuil{NBSP}: 20{NBSP}%" in html
    r["recommandation"]["verifies"] = []
    assert "Aucun index à tester" in verdict_html(r, "")
    r["diagnostic"] |= {"recherche_index": False, "cause": "tri_disque"}
    html = verdict_html(r, "Le conseil.")
    assert "Un index ne corrige pas cette cause" in html and "Le conseil." in html
    r["diagnostic"]["cause"] = "saine"
    assert "Rien à corriger" in verdict_html(r, "")


def test_barre_cout_sans_valeurs():
    html = barre_cout_html(None, None)
    assert "None" not in html and html.count("—") == 2


def test_carte_m3_fiable_et_non_fiable():
    est = {"temps_ms": 1_201.0, "bas_ms": 447.0, "haut_ms": 3_246.0, "fiable": True}
    html = carte_m3_html(est)
    assert "Temps prévu par M3" in html and f"environ 1,2{NBSP}s" in html
    assert (
        f"Entre 447{NBSP}ms et 3,2{NBSP}s" in html
        and "Estimation fiable" in html
        and "non-fiable" not in html
    )
    html = carte_m3_html(est | {"fiable": False, "bas_ms": None})
    assert (
        "Estimation non fiable" in html
        and "non-fiable" in html
        and f"Entre — et 3,2{NBSP}s" in html
    )
    assert "None" not in carte_m3_html({})


def test_pourcentage_jamais_coupe_en_fin_de_ligne():
    assert texte("confiance 98 %") == f"confiance 98{NBSP}%"
    assert f"98{NBSP}%" in etapes_html(etapes_agent(reponse_q18()))


# ---------------------------------------------------------------- tableaux


@pytest.mark.parametrize("theme", ["clair", "sombre"])
def test_lignes_du_tableau_des_candidats_lisibles(theme):
    fond, texte_ = COULEURS_CANDIDATS[theme]["propose"]
    assert contraste(texte_, fond) >= 7.0  # ligne proposée : texte principal
    fond, texte_ = COULEURS_CANDIDATS[theme]["rejete"]
    assert contraste(texte_, fond) >= 4.5  # lignes rejetées : texte secondaire (gris)


def test_tableau_des_candidats_nombres_a_droite_statut_ecrit():
    html = candidats_html(tableau_candidats(T10_Q18["recommandation"]))
    assert html.count('<tr class="propose">') == 1 and html.count('<tr class="rejete">') == 3
    assert "Proposé" in html and html.count("Rejeté") == 3
    for ligne in re.findall(r"<tr class.*?</tr>", html):
        assert ligne.count('class="ag-num"') == 4  # gains et coûts alignés à droite
    for theme in (SOMBRE, CLAIR):
        assert COULEURS_CANDIDATS[theme]["propose"][0] in css(theme)
    assert "font-variant-numeric: tabular-nums" in css()


def test_plan_en_tableau():
    plan = json.loads((ROOT / "data/sample/plans/q18_explain.json").read_text("utf-8"))
    html = plan_html(plan)
    assert html.count("nœud le plus coûteux") == 1 and "Lignes réelles" in html
    assert "padding-left: 1.85rem" in html  # enfants indentés
    noeud = {"Node Type": "Seq Scan", "Plan Rows": 10, "Total Cost": 5.0}
    assert "—" in plan_html([{"Plan": noeud}])  # sans exécution : pas de lignes réelles


@pytest.mark.parametrize("theme", ["clair", "sombre"])
def test_matrice_lisible_du_fond_vide_au_fond_plein(theme):
    vide, plein, texte_clair, texte_fonce = COULEURS_MATRICE[theme]
    assert contraste(texte_clair, vide) >= 7.0  # cellule à 0 %
    assert contraste(texte_fonce, plein) >= 4.5  # cellule à 100 %
    for i in range(101):  # toutes les teintes : le meilleur des deux textes reste lisible
        fond = _melange(vide, plein, i / 100)
        assert max(contraste(texte_clair, fond), contraste(texte_fonce, fond)) >= 4.5


def test_matrice_html_diagonale_et_teintes_du_theme():
    for theme in (SOMBRE, CLAIR):
        html = matrice_html(matrice_confusion(), theme)
        assert COULEURS_MATRICE[theme][1] in html  # une cause classée à 100 %
        assert html.count("font-weight: 700") == 6  # diagonale en gras
    assert PALETTES[SOMBRE]["accent"] not in matrice_html(matrice_confusion(), SOMBRE)
