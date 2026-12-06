"""T21 : identité visuelle de l'interface (thème, logo, barre d'état, chemin de l'agent, journal,
jauges). Fonctions pures qui renvoient du texte ou du HTML/SVG en ligne : aucun appel à
Streamlit, aucune ressource externe (ni CDN, ni police téléchargée), testées sans navigateur.

Tout ce qui est affiché vient des réponses de l'API passées en argument ; une valeur absente
s'affiche « — », jamais « None ».

Deux thèmes, choisis par la variable d'environnement UI_THEME : « sombre » (défaut) et
« clair » (thème T20, pour un vidéoprojecteur pâle). Les animations sont coupées si le
système demande moins de mouvement (prefers-reduced-motion) : l'état final reste affiché.
"""

from __future__ import annotations

import os
from pathlib import Path

LOGO = Path(__file__).resolve().parent / "assets" / "logo.svg"
NOM = "Agent PostgreSQL"
SOUS_TITRE = "Diagnostic et index, sans LLM"

SOMBRE, CLAIR = "sombre", "clair"

# Une seule couleur d'accent (cyan) ; vert, orange et rouge sont réservés aux états.
PALETTES = {
    SOMBRE: {
        "fond": "#070D1A",
        "carte": "#111A2E",
        "bordure": "#26344D",
        "texte": "#F1F5F9",
        "texte2": "#B4C0D0",
        "accent": "#22D3EE",
        "bon": "#4ADE80",
        "attention": "#FB923C",
        "probleme": "#F87171",
        "eteint": "#475569",
    },
    # Thème T20 (diaporama) : marine sur fond clair.
    CLAIR: {
        "fond": "#F5F7FA",
        "carte": "#FFFFFF",
        "bordure": "#C9D3E0",
        "texte": "#0E2A47",
        "texte2": "#4A5A70",
        "accent": "#1F4E79",
        "bon": "#1E7B34",
        "attention": "#B45309",
        "probleme": "#B91C1C",
        "eteint": "#94A3B8",
    },
}


def theme_actif(valeur: str | None = None) -> str:
    """Thème demandé par UI_THEME ; tout ce qui n'est pas « clair » donne le thème sombre."""
    v = (valeur if valeur is not None else os.getenv("UI_THEME", "")).strip().lower()
    return CLAIR if v == CLAIR else SOMBRE


# ---------------------------------------------------------------- contraste (WCAG 2.x)


def _lineaire(c: int) -> float:
    s = c / 255
    return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4


def luminance(hexa: str) -> float:
    r, g, b = (int(hexa[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lineaire(r) + 0.7152 * _lineaire(g) + 0.0722 * _lineaire(b)


def contraste(a: str, b: str) -> float:
    """Rapport de contraste WCAG entre deux couleurs #RRGGBB (de 1 à 21)."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# ---------------------------------------------------------------- CSS (un seul bloc)

# Règles du thème clair de T20, reprises telles quelles.
_CSS_T20 = """
h1, h2, h3 {{ color: {texte}; }}
.t20-entete {{ background: {texte}; color: #FFFFFF; }}
.t20-badge {{ border: 1px solid #FFFFFF; }}
.t20-ro {{ background: {accent}; color: #FFFFFF; }}
.t20-ok {{ background: #DCEFD9; color: #1E4620; }}
.t20-ko {{ background: #F8D7DA; color: #721C24; }}
"""

_CSS_SOMBRE = """
.stApp {{ background: {fond}; }}
[data-testid="stSidebar"] {{ background: {carte}; border-right: 1px solid {bordure}; }}
h1 {{ color: {texte}; font-weight: 800 !important; letter-spacing: -.01em; }}
h2, h3, h4 {{ color: {texte}; }}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{ color: {texte2}; }}
[data-testid="stMetricLabel"] p {{ color: {texte2}; }}
[data-testid="stMetricValue"] {{ color: {texte}; }}
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] p {{
  color: {fond} !important; font-weight: 700; }}
.t20-entete {{ background: {carte}; color: {texte}; border: 1px solid {bordure}; }}
.t20-badge {{ border: 1px solid {bordure}; background: {fond}; color: {texte}; }}
.t20-ro {{ color: {texte}; }}
.t20-ok {{ color: {bon}; border-color: {bon}; }}
.t20-ko {{ color: {probleme}; border-color: {probleme}; }}
"""

# Commun aux deux thèmes (couleurs par variables CSS).
_CSS_COMMUN = """
html {{ font-size: 18px !important; }}
:root {{ --ag-fond: {fond}; --ag-carte: {carte}; --ag-bordure: {bordure}; --ag-texte: {texte};
  --ag-texte2: {texte2}; --ag-accent: {accent}; --ag-bon: {bon}; --ag-attention: {attention};
  --ag-probleme: {probleme}; --ag-eteint: {eteint}; }}
.block-container {{ padding-top: 1.5rem; max-width: 100%; }}
h1 {{ font-size: 2.3rem !important; }}
[data-testid="stVerticalBlockBorderWrapper"], [data-testid="stAlert"] > div,
[data-testid="stExpander"] details, [data-testid="stDataFrame"] {{ border-radius: 12px; }}
[data-testid="stMetricValue"] {{ font-size: 1.8rem; }}
[data-testid="stMetricLabel"] p {{ font-size: .95rem; }}
.stTabs [data-baseweb="tab"] p {{ font-size: 1.05rem; font-weight: 600; }}
.t20-entete {{ display: flex; align-items: center; gap: .75rem; flex-wrap: wrap;
  padding: .6rem 1rem; border-radius: 12px; margin-bottom: 1rem; }}
.t20-entete .titre {{ font-weight: 700; font-size: 1.15rem; margin-right: auto; }}
.t20-badge {{ display: inline-block; padding: .15rem .6rem; border-radius: 1rem;
  font-weight: 600; font-size: .9rem; }}
.ag-carte {{ background: var(--ag-carte); border: 1px solid var(--ag-bordure);
  border-radius: 12px; padding: 1rem 1.2rem; color: var(--ag-texte); }}
.ag-secondaire {{ color: var(--ag-texte2); }}
.ag-logo {{ flex: none; display: block; }}
.ag-logo .oeil {{ transform-box: fill-box; transform-origin: center;
  animation: ag-cligne 4s infinite; }}
.ag-logo.ag-analyse .antenne {{ transform-box: fill-box; transform-origin: center;
  animation: ag-pulse 1s ease-in-out infinite; }}
@keyframes ag-cligne {{ 0%, 92%, 100% {{ transform: scaleY(1); }}
  96% {{ transform: scaleY(.1); }} }}
@keyframes ag-pulse {{ 0%, 100% {{ opacity: 1; transform: scale(1); }}
  50% {{ opacity: .35; transform: scale(1.5); }} }}
.ag-marque {{ display: flex; align-items: center; gap: .7rem; }}
.ag-marque .nom {{ font-weight: 800; font-size: 1.2rem; line-height: 1.2; }}
.ag-marque .sous-titre {{ color: var(--ag-texte2); font-size: .85rem; line-height: 1.2; }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation: none !important; transition: none !important; }}
}}
"""


def css(theme: str = SOMBRE) -> str:
    """Le bloc <style> unique de l'interface, pour st.markdown(..., unsafe_allow_html=True)."""
    p = PALETTES[theme]
    propre = _CSS_T20 if theme == CLAIR else _CSS_SOMBRE
    corps = (_CSS_COMMUN + propre).format(**p)
    return "<style>" + corps + "</style>"


# ---------------------------------------------------------------- logo de l'agent


def logo(taille: int = 48, analyse: bool = False) -> str:
    """SVG du logo (src/ui/assets/logo.svg) en ligne, sur une seule ligne (st.markdown).
    Les yeux clignent toujours ; l'antenne ne pulse que si l'agent analyse."""
    svg = " ".join(LOGO.read_text(encoding="utf-8").split())
    classes = "ag-logo ag-analyse" if analyse else "ag-logo"
    svg = svg.replace('width="48" height="48"', f'width="{taille}" height="{taille}"', 1)
    return svg.replace("<svg ", f'<svg class="{classes}" role="img" aria-label="{NOM}" ', 1)


def marque(taille: int = 48, analyse: bool = False) -> str:
    """Logo, nom et sous-titre de l'agent."""
    return (
        f'<div class="ag-marque">{logo(taille, analyse)}<div><div class="nom">{NOM}</div>'
        f'<div class="sous-titre">{SOUS_TITRE}</div></div></div>'
    )
