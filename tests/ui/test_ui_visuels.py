"""T21 : fonctions pures de l'identité visuelle (src/ui/visuels.py), sans Streamlit ni API."""

import tomllib
from pathlib import Path

import pytest

from src.ui.visuels import (
    ANALYSE,
    API_KO,
    API_OK,
    CLAIR,
    EN_VEILLE,
    LECTURE_SEULE,
    LOGO,
    NOM,
    PALETTES,
    SOMBRE,
    SOUS_TITRE,
    TERMINE,
    barre_etat,
    contraste,
    css,
    logo,
    marque,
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
