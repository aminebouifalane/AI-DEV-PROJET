"""T21 : fonctions pures de l'identité visuelle (src/ui/visuels.py), sans Streamlit ni API."""

import copy
import json
import re
import tomllib
from pathlib import Path

import pandas as pd
import pytest

from src.ui.format import (
    COULEURS_CANDIDATS,
    COULEURS_MATRICE,
    _melange,
    matrice_confusion,
    style_candidats,
    style_matrice,
    tableau_candidats,
)
from src.ui.visuels import (
    ANALYSE,
    API_KO,
    API_OK,
    CIRCONFERENCE,
    CLAIR,
    EN_VEILLE,
    LECTURE_SEULE,
    LOGO,
    NOM,
    NOMS_ETAPES,
    PALETTES,
    SOMBRE,
    SOUS_TITRE,
    SOUS_TITRE_SUR_MARINE,
    TERMINE,
    barre_cout_html,
    barre_etat,
    carte_m3_html,
    chemin_html,
    contraste,
    couleur_jauge,
    css,
    etapes_agent,
    jauge_html,
    journal,
    journal_html,
    logo,
    marque,
    nombre,
    temps,
    texte,
    theme_actif,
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
    assert "prefers-reduced-motion" in bloc and "12px" in bloc
    assert PALETTES[theme]["accent"] in bloc


def test_config_toml_sombre_avec_accent_cyan():
    conf = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text("utf-8"))["theme"]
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
    assert ".ag-logo .oeil" in bloc and "ag-cligne 4s infinite" in bloc


def test_marque_nom_et_sous_titre():
    m = marque()
    assert NOM == "Agent PostgreSQL" and SOUS_TITRE == "Diagnostic et index, sans LLM"
    assert NOM in m and SOUS_TITRE in m and "<svg" in m


# ---------------------------------------------------------------- barre d'état


def test_texte_jamais_none():
    assert texte(None) == "—" and texte("  ") == "—" and texte(0) == "0"
    assert texte("<b>") == "&lt;b&gt;"


def test_barre_etat_api_joignable_et_etat_de_l_agent():
    b = barre_etat("tpch", True, "", EN_VEILLE, None)
    assert 'class="t20-entete"' in b and API_OK in b and LECTURE_SEULE in b and "Base : tpch" in b
    assert "Agent : <strong>En veille</strong>" in b
    assert "Dernière mise à jour : <strong>—</strong>" in b
    assert "ag-analyse" not in b  # antenne au repos


def test_barre_etat_analyse_antenne_et_heure():
    b = barre_etat("tpch", True, "", ANALYSE, "14:32:05")
    assert "ag-logo ag-analyse" in b and "J'analyse…" in b and "14:32:05" in b
    assert TERMINE in barre_etat("tpch", True, "", TERMINE, "14:33:00")


def test_barre_etat_api_injoignable_avec_message():
    b = barre_etat("tpch", False, "API injoignable à http://127.0.0.1:8000 : lancer <uvicorn>",
                   EN_VEILLE, None)  # fmt: skip
    assert API_KO in b and "t20-ko" in b and "ag-erreur" in b
    assert "lancer &lt;uvicorn&gt;" in b  # message échappé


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
        "EXPLAIN ANALYZE · temps mesuré 32,9 s",
        "jointure inadaptée (98 %) · M1",
        "15 candidats classés · 1 hors domaine",
        "4 index testés · meilleur gain 43,9 %",
        f"{len(T10_Q18['explication'])} phrases en français",
    ]


def test_etapes_sans_recherche_d_index_restent_grises():
    r = reponse_q18()
    r |= {"candidats": None, "recommandation": None}
    r["plan"] |= {"mode": "EXPLAIN", "execute": False}
    resultats = [e["resultat"] for e in etapes_agent(r)]
    assert resultats[0] == "EXPLAIN seul · requête non exécutée"
    assert resultats[2] is None and resultats[3] is None
    html = chemin_html(etapes_agent(r))
    assert html.count('class="ag-etape ag-on"') == 3 and html.count('class="ag-etape ag-off"') == 2
    assert "None" not in html and "—" in html


def test_chemin_s_allume_une_etape_apres_l_autre():
    html = chemin_html(etapes_agent(reponse_q18()))
    delais = re.findall(r'class="ag-etape [^"]+" style="animation-delay: ([\d.]+)s"', html)
    assert [float(d) for d in delais] == [0.0, 0.45, 0.9, 1.35, 1.8]
    assert html.count('class="ag-lien') == 4 and chr(10) not in html
    assert "@keyframes ag-allume" in css() and "both" in css()  # état final sans animation


def test_reponse_vide_tout_gris():
    html = chemin_html(etapes_agent({}))
    assert html.count("ag-off") == 5 + 4 and "None" not in html


# ---------------------------------------------------------------- E2 : journal de l'agent


def test_journal_q18_phrases_remplies_par_les_vraies_valeurs():
    assert journal(reponse_q18(), n_lentes=10) == [
        "J'ai trouvé 10 requêtes lentes.",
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
    assert not any(p.startswith("J'ai trouvé") for p in phrases)  # n inconnu : pas de phrase


def test_journal_sans_execution_ni_recherche_d_index():
    r = reponse_q18()
    r |= {"candidats": None, "recommandation": None}
    r["plan"] |= {"mode": "EXPLAIN", "execute": False}
    r["diagnostic"] |= {"cause": "tri_disque", "confiance": 0.5, "regles": None,
                        "recherche_index": False}  # fmt: skip
    assert journal(r, n_lentes=1) == [
        "J'ai trouvé 1 requête lente.",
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


def test_journal_html_fondu_une_phrase_apres_l_autre():
    html = journal_html(["Une.", "Deux <b>.", "Trois."])
    assert "Ce que fait l'agent" in html and "Deux &lt;b&gt;." in html
    assert re.findall(r"animation-delay: ([\d.]+)s", html) == ["0.0", "0.6", "1.2"]
    assert "@keyframes ag-fondu" in css()
    assert journal_html(journal({})).count("<li") == 0


# ---------------------------------------------------------------- visuels de résultat


def test_format_francais_et_jamais_none():
    assert nombre(672_596.82) == "672 597" and nombre(43.866, 1) == "43,9"
    assert nombre(1234567.5, 2) == "1 234 567,50"
    assert nombre(None) == "—" and temps(None) == "—"
    assert temps(32_865.3) == "32,9 s" and temps(447) == "447 ms"


@pytest.mark.parametrize(
    ("p", "attendu"),
    [(1.0, "bon"), (0.8, "bon"), (0.7999, "attention"), (0.5, "attention"),
     (0.4999, "probleme"), (0.0, "probleme"), (None, None)],
)  # fmt: skip
def test_couleur_jauge_seuils(p, attendu):
    assert couleur_jauge(p) == attendu


def test_jauge_arc_proportionnel_et_niveau_ecrit():
    html = jauge_html(0.98, "Confiance de M1")
    off = float(re.search(r'stroke-dashoffset="([\d.]+)"', html).group(1))
    assert off == pytest.approx(CIRCONFERENCE * 0.02, abs=0.01)
    assert "98 %" in html and 'class="arc bon"' in html and "Confiance élevée" in html
    assert "Confiance faible" in jauge_html(0.3, "x") and "Confiance moyenne" in jauge_html(
        0.6, "x"
    )
    vide = jauge_html(None, "x")
    assert "None" not in vide and "—" in vide and 'class="arc' not in vide
    assert chr(10) not in html


def test_barre_cout_q18():
    best = max(T10_Q18["recommandation"]["verifies"], key=lambda v: v["gain_pct"])
    html = barre_cout_html(best["cout_avant"], best["cout_apres"], best["gain_pct"], "Index")
    assert "− 43,9 %" in html and "672 597" in html and "377 554" in html
    largeurs = re.findall(r"width: ([\d.]+)%", html)
    assert largeurs == ["100.0", f"{377_554.2 / 672_596.82 * 100:.1f}"]
    assert "@keyframes ag-remplit" in css()


def test_barre_cout_sans_gain_ni_valeurs():
    assert "0,0 %" in barre_cout_html(10.0, 10.0, 0.0, "x")
    html = barre_cout_html(None, None, None, "x")
    assert "None" not in html and html.count("—") == 3


def test_carte_m3_fiable_et_non_fiable():
    est = {"temps_ms": 1_201.0, "bas_ms": 447.0, "haut_ms": 3_246.0, "fiable": True}
    html = carte_m3_html(est)
    assert "Temps prévu par M3" in html and "environ 1,2 s" in html
    assert "447 ms à 3,2 s" in html and "Estimation fiable" in html and "non-fiable" not in html
    html = carte_m3_html(est | {"fiable": False, "bas_ms": None})
    assert "Estimation non fiable" in html and "non-fiable" in html and "— à 3,2 s" in html
    assert "None" not in carte_m3_html({})


def test_pourcentage_jamais_coupe_en_fin_de_ligne():
    assert texte("confiance 98 %") == "confiance 98 %"
    assert "98 %" in chemin_html(etapes_agent(reponse_q18()))


# ---------------------------------------------------------------- tableaux au thème sombre


@pytest.mark.parametrize("theme", ["clair", "sombre"])
def test_lignes_du_tableau_des_candidats_lisibles(theme):
    fond, texte_ = COULEURS_CANDIDATS[theme]["propose"]
    assert contraste(texte_, fond) >= 7.0  # ligne proposée : texte principal
    fond, texte_ = COULEURS_CANDIDATS[theme]["rejete"]
    assert contraste(texte_, fond) >= 4.5  # lignes rejetées : texte secondaire (gris)


def test_tableau_des_candidats_couleurs_du_theme_sombre():
    df = pd.DataFrame(tableau_candidats(T10_Q18["recommandation"]))
    ctx = style_candidats(df, SOMBRE)._compute().ctx
    fond_propose, fond_rejete = (COULEURS_CANDIDATS[SOMBRE][k][0] for k in ("propose", "rejete"))
    vertes = {r for (r, _), css in ctx.items() if ("background-color", fond_propose) in css}
    grises = {r for (r, _), css in ctx.items() if ("background-color", fond_rejete) in css}
    assert len(vertes) == 1 and len(grises) == 3
    assert "#DCEFD9" not in style_candidats(df, SOMBRE).to_html()  # plus de fond clair


@pytest.mark.parametrize("theme", ["clair", "sombre"])
def test_matrice_lisible_du_fond_vide_au_fond_plein(theme):
    vide, plein, texte_clair, texte_fonce = COULEURS_MATRICE[theme]
    assert contraste(texte_clair, vide) >= 7.0  # cellule à 0 %
    assert contraste(texte_fonce, plein) >= 4.5  # cellule à 100 %
    for i in range(101):  # toutes les teintes : le meilleur des deux textes reste lisible
        fond = _melange(vide, plein, i / 100)
        assert max(contraste(texte_clair, fond), contraste(texte_fonce, fond)) >= 4.5


def test_matrice_sombre_sans_teinte_claire():
    html = style_matrice(matrice_confusion(), SOMBRE).to_html()
    assert "#F5F7FA" not in html and COULEURS_MATRICE[SOMBRE][1] in html


def test_theme_clair_sous_titre_lisible_sur_l_en_tete_marine():
    p = PALETTES[CLAIR]
    assert contraste(SOUS_TITRE_SUR_MARINE, p["texte"]) >= 4.5  # en-tête marine = couleur texte
    assert f".t20-entete .ag-marque .sous-titre {{ color: {SOUS_TITRE_SUR_MARINE}; }}" in css(CLAIR)
