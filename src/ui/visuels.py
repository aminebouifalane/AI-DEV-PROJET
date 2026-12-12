"""T21, T23 : identité visuelle de l'interface (thème, logo, ligne d'état, verdict, tableaux).
Fonctions pures qui renvoient du texte ou du HTML/SVG en ligne : aucun appel à Streamlit,
aucune ressource externe (ni CDN, ni police téléchargée), testées sans navigateur.

Tout ce qui est affiché vient des réponses de l'API passées en argument ; une valeur absente
s'affiche « — », jamais « None ».

Règles de style (T23) : l'accent cyan est réservé à l'action principale et à l'état actif ;
vert, orange et rouge sont réservés aux états, toujours doublés d'un mot ; la seule animation
est l'antenne du logo, pendant une analyse (coupée par prefers-reduced-motion).

Deux thèmes, choisis par la variable d'environnement UI_THEME : « sombre » (défaut) et
« clair » (pour un vidéoprojecteur pâle, texte plus gros).
"""

from __future__ import annotations

import html
import os
from pathlib import Path

from src.agent.explain import fr, pct
from src.ui.format import (
    COULEURS_CANDIDATS,
    NBSP,
    STATUT_PROPOSE,
    VIDE,
    cause_fr,
    couleurs_matrice,
    duree,
    insecable,
    lignes_plan,
    nombre,
    pourcent,
    temps_mesure_ms,
)

LOGO = Path(__file__).resolve().parent / "assets" / "logo.svg"
NOM = "Agent PostgreSQL"
SOUS_TITRE = "Diagnostic et index, sans LLM"

SOMBRE, CLAIR = "sombre", "clair"

# États de l'agent affichés dans la ligne d'état ; en veille, rien n'est affiché.
EN_VEILLE = "En veille"
ANALYSE = "Analyse en cours"
TERMINE = "Terminée"
INTERROMPU = "Interrompue (erreur)"
API_OK = "API joignable"
API_KO = "API injoignable"
LECTURE_SEULE = "Lecture seule (readonly_user)"

# Une seule couleur d'accent ; vert, orange et rouge sont réservés aux états.
PALETTES = {
    SOMBRE: {
        "corps": "16px",
        "fond": "#0E1116",
        "carte": "#161B22",
        "bordure": "#2A313C",
        "texte": "#E6EAF0",
        "texte2": "#9AA5B4",
        "accent": "#22D3EE",
        "bon": "#4CC38A",
        "attention": "#F0A04B",
        "probleme": "#F2726F",
    },
    # Thème de secours : marine sur fond clair.
    CLAIR: {
        "corps": "18px",
        "fond": "#F5F7FA",
        "carte": "#FFFFFF",
        "bordure": "#C9D3E0",
        "texte": "#0E2A47",
        "texte2": "#4A5A70",
        "accent": "#1F4E79",
        "bon": "#1E7B34",
        "attention": "#B45309",
        "probleme": "#B91C1C",
    },
}


def theme_actif(valeur: str | None = None) -> str:
    """Thème demandé par UI_THEME ; tout ce qui n'est pas « clair » donne le thème sombre."""
    v = (valeur if valeur is not None else os.getenv("UI_THEME", "")).strip().lower()
    return CLAIR if v == CLAIR else SOMBRE


# ---------------------------------------------------------------- CSS (un seul bloc)

_CSS = """
html {{ font-size: {corps} !important; }}
:root {{ --ag-fond: {fond}; --ag-carte: {carte}; --ag-bordure: {bordure}; --ag-texte: {texte};
  --ag-texte2: {texte2}; --ag-accent: {accent}; --ag-bon: {bon}; --ag-attention: {attention};
  --ag-probleme: {probleme}; --ag-mono: "Source Code Pro", monospace; }}

/* Habillage de Streamlit */
[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stHeaderActionElements"] {{ display: none !important; }}
.stApp {{ background: var(--ag-fond); font-variant-numeric: tabular-nums; }}
[data-testid="stMainBlockContainer"] {{ padding: 1.25rem 2rem 3rem; max-width: 90rem; }}
.stApp:has([data-testid="stSidebar"][aria-expanded="false"]) [data-testid="stMainBlockContainer"] {{
  padding-left: 4rem; }}
[data-testid="stMain"] [data-testid="stVerticalBlock"] {{ gap: .9rem; }}
h1, h2, h3 {{ color: var(--ag-texte); letter-spacing: -.005em; }}
h1 {{ font-size: 1.5rem !important; font-weight: 600 !important; padding: 0 !important; }}
h2, h3 {{ font-size: 1.05rem !important; font-weight: 600 !important;
  padding: .75rem 0 0 !important; }}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{
  color: var(--ag-texte2); }}
[data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
[data-testid="stMarkdownContainer"] > :last-child {{ margin-bottom: 0; }}
[data-testid="stMarkdownContainer"] :not(pre) > code,
[data-testid="stCaptionContainer"] code {{ color: inherit !important;
  background: none !important; padding: 0 !important; font-size: .92em !important; }}
[data-testid="stMain"] [data-testid="stWidgetLabel"] p {{ color: var(--ag-texte2); }}
[data-testid="stTextArea"] textarea {{ font-family: var(--ag-mono); font-size: .875rem;
  line-height: 1.5; }}
[data-testid="stCode"] pre, [data-testid="stExpander"] details, [data-testid="stDataFrame"],
[data-baseweb="select"] > div, [data-baseweb="textarea"], .stButton button {{
  border-radius: 6px !important; }}
[data-testid="stCode"] pre {{ background: var(--ag-carte);
  border: 1px solid var(--ag-bordure); }}
[data-testid="stVerticalBlockBorderWrapper"] {{ border-radius: 8px; }}
.stButton button {{ min-height: 2.4rem; padding: .25rem .9rem; }}
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] p {{
  color: var(--ag-fond) !important; font-weight: 600; }}
.stTabs [data-baseweb="tab"] p {{ font-size: .95rem; font-weight: 600; }}
[data-testid="stAlertContainer"] {{ background: var(--ag-carte) !important;
  border: 1px solid var(--ag-bordure); border-left: 3px solid var(--ag-texte2);
  border-radius: 6px; color: var(--ag-texte) !important; padding: .7rem .9rem; }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {{
  border-left-color: var(--ag-bon); }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {{
  border-left-color: var(--ag-attention); }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {{
  border-left-color: var(--ag-probleme); }}
.stApp:has(.ag-attente) [data-testid="stMain"] [data-stale="true"] {{ display: none; }}

/* Barre latérale : la liste des écrans est une navigation, pas un formulaire */
[data-testid="stSidebar"] {{ background: var(--ag-carte);
  border-right: 1px solid var(--ag-bordure); }}
[data-testid="stSidebar"][aria-expanded="true"] {{ width: 15rem !important;
  min-width: 15rem !important; }}
[data-testid="stSidebarUserContent"] {{ padding: 0 1rem 1rem; }}
[data-testid="stSidebarHeader"] {{ padding: .5rem; height: 2.5rem; }}
[data-testid="stSidebar"] .stRadio, [data-testid="stSidebar"] .stRadio > div {{ width: 100%; }}
[data-testid="stSidebar"] [role="radiogroup"] {{ gap: .15rem; width: 100%; }}
[data-testid="stSidebar"] [role="radiogroup"] label {{ width: 100%; margin: 0;
  padding: .4rem .7rem; border-left: 3px solid transparent; }}
[data-testid="stSidebar"] [role="radiogroup"] label > div:first-child {{ display: none; }}
[data-testid="stSidebar"] [role="radiogroup"] label p {{ color: var(--ag-texte2); }}
[data-testid="stSidebar"] [role="radiogroup"] label:hover p {{ color: var(--ag-texte); }}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {{
  background: var(--ag-fond); border-left-color: var(--ag-accent);
  border-radius: 0 6px 6px 0; }}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p {{
  color: var(--ag-texte); font-weight: 600; }}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:focus-visible) {{
  outline: 2px solid var(--ag-accent); }}

/* Éléments de l'interface */
.ag-mono {{ font-family: var(--ag-mono); font-size: .92em; }}
.ag-secondaire {{ color: var(--ag-texte2); }}
.ag-bon {{ color: var(--ag-bon); }}
.ag-attention {{ color: var(--ag-attention); }}
.ag-probleme {{ color: var(--ag-probleme); }}
.ag-logo {{ flex: none; display: block; }}
.ag-logo.ag-analyse .antenne {{ transform-box: fill-box; transform-origin: center;
  animation: ag-pulse 1s ease-in-out infinite; }}
@keyframes ag-pulse {{ 0%, 100% {{ opacity: 1; transform: scale(1); }}
  50% {{ opacity: .35; transform: scale(1.5); }} }}
.ag-marque {{ display: flex; align-items: center; gap: .6rem; margin-bottom: .6rem; }}
.ag-marque .nom {{ font-weight: 600; line-height: 1.25; }}
.ag-marque .sous-titre {{ color: var(--ag-texte2); font-size: .8rem; line-height: 1.25; }}
.ag-barre {{ display: flex; flex-wrap: wrap; gap: .25rem 1.25rem; font-size: .875rem;
  color: var(--ag-texte2); border-bottom: 1px solid var(--ag-bordure);
  padding-bottom: .6rem; }}
.ag-barre strong {{ color: var(--ag-texte); font-weight: 600; }}
.ag-barre .ag-droite {{ display: flex; gap: 1.25rem; margin-left: auto; }}
.ag-barre .ag-actif {{ color: var(--ag-accent); font-weight: 600; }}
.ag-barre .ag-detail {{ flex-basis: 100%; }}
.ag-pastille {{ display: inline-block; width: .5rem; height: .5rem; border-radius: 50%;
  margin-right: .4rem; vertical-align: .05em; background: currentColor; }}
.ag-cartes {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: .75rem; }}
.ag-carte {{ background: var(--ag-carte); border: 1px solid var(--ag-bordure);
  border-radius: 8px; padding: .65rem .9rem; color: var(--ag-texte); }}
.ag-carte .ag-libelle, .ag-carte .ag-note {{ color: var(--ag-texte2); font-size: .8125rem;
  line-height: 1.35; }}
.ag-carte .ag-valeur {{ font-size: 1.375rem; font-weight: 600; line-height: 1.4; }}
.ag-verdict .ag-gain {{ font-size: 3.5rem; font-weight: 700; line-height: 1.05;
  letter-spacing: -.02em; color: var(--ag-bon); }}
.ag-verdict .ag-conclusion {{ font-size: 1.5rem; font-weight: 600; line-height: 1.25;
  margin-bottom: .3rem; }}
.ag-ligne {{ display: grid; grid-template-columns: 3rem 1fr 6rem; align-items: center;
  gap: .6rem; margin-top: .45rem; font-size: .9rem; }}
.ag-piste {{ background: var(--ag-bordure); border-radius: 3px; height: .75rem;
  overflow: hidden; }}
.ag-rempli {{ height: 100%; background: var(--ag-texte2); }}
.ag-rempli.bon {{ background: var(--ag-bon); }}
.ag-rempli.attention {{ background: var(--ag-attention); }}
.ag-rempli.probleme {{ background: var(--ag-probleme); }}
.ag-nombre {{ text-align: right; }}
.ag-faits {{ display: grid; grid-template-columns: auto 1fr; gap: .3rem 1.25rem; margin: 0;
  line-height: 1.5; }}
.ag-faits dt, .ag-faits dd {{ margin: 0 !important; padding: 0 !important; }}
.ag-faits dt {{ color: var(--ag-texte2); font-weight: 400; }}
.ag-faits dd {{ font-weight: 600; }}
.ag-etapes {{ display: grid; grid-template-columns: repeat(5, 1fr);
  border: 1px solid var(--ag-bordure); border-radius: 8px; }}
.ag-etape {{ padding: .5rem .8rem; font-size: .8125rem; line-height: 1.4;
  border-left: 1px solid var(--ag-bordure); }}
.ag-etape:first-child {{ border-left: none; }}
.ag-etape .ag-nom, .ag-etape.ag-off {{ color: var(--ag-texte2); }}
.ag-jauge .ag-tete {{ display: flex; justify-content: space-between; margin-bottom: .35rem; }}
.ag-jauge .ag-piste {{ height: .4rem; }}
.ag-m3 .ag-grand {{ font-size: 2.25rem; font-weight: 700; line-height: 1.2; }}
.ag-tableau {{ overflow-x: auto; border: 1px solid var(--ag-bordure); border-radius: 8px; }}
.ag-tableau table {{ width: 100%; border-collapse: collapse; margin: 0 !important;
  font-size: .875rem; color: var(--ag-texte); }}
.ag-tableau th, .ag-tableau td {{ padding: .4rem .75rem; border: none !important;
  border-top: 1px solid var(--ag-bordure) !important; text-align: left; line-height: 1.4; }}
.ag-tableau thead th {{ border-top: none !important; color: var(--ag-texte2);
  background: var(--ag-carte); font-weight: 400; vertical-align: bottom;
  font-family: inherit; font-size: inherit; }}
.ag-tableau tbody th {{ font-weight: 400; }}
.ag-tableau .ag-num {{ text-align: right; white-space: nowrap; }}
.ag-tableau.ag-matrice table {{ table-layout: fixed; }}
.ag-tableau.ag-matrice thead th {{ white-space: normal; }}
.ag-tableau.ag-matrice th:first-child {{ width: 22%; }}
.ag-tableau tr.propose td {{ background: {fond_propose}; color: {texte_propose}; }}
.ag-tableau tr.rejete td {{ background: {fond_rejete}; color: {texte_rejete}; }}
.ag-tableau tr.propose td:first-child {{ color: var(--ag-bon); font-weight: 600; }}
.ag-vide {{ border: 1px dashed var(--ag-bordure); border-radius: 8px; padding: 1.5rem;
  max-width: 44rem; }}
.ag-vide .ag-titre {{ font-weight: 600; margin-bottom: .3rem; }}
.ag-vide .ag-action {{ margin-top: .6rem; }}
.ag-attente ol {{ margin: .6rem 0 0; color: var(--ag-texte2); }}
.ag-journal {{ max-width: 46rem; }}
@media (max-width: 900px) {{
  .ag-cartes {{ grid-template-columns: repeat(2, 1fr); }}
  .ag-etapes {{ grid-template-columns: 1fr; }}
  .ag-etape {{ border-left: none; }} }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation: none !important; transition: none !important; }} }}
"""


def css(theme: str = SOMBRE) -> str:
    """Le bloc <style> unique de l'interface, pour st.markdown(..., unsafe_allow_html=True)."""
    couleurs = COULEURS_CANDIDATS[theme]
    corps = _CSS.format(
        **PALETTES[theme],
        fond_propose=couleurs["propose"][0],
        texte_propose=couleurs["propose"][1],
        fond_rejete=couleurs["rejete"][0],
        texte_rejete=couleurs["rejete"][1],
    )
    # Sans ligne vide : Markdown fermerait le bloc HTML.
    return "<style>" + "\n".join(x for x in corps.splitlines() if x.strip()) + "</style>"


# ---------------------------------------------------------------- logo de l'agent


def logo(taille: int = 48, analyse: bool = False) -> str:
    """SVG du logo (src/ui/assets/logo.svg) en ligne, sur une seule ligne (st.markdown).
    Le logo est fixe ; l'antenne ne pulse que pendant une analyse."""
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


# ---------------------------------------------------------------- ligne d'état, états vides


def texte(v: object) -> str:
    """Texte affichable : « — » à la place de None ou d'une chaîne vide, HTML échappé, espaces
    insécables dans les nombres et devant « % »."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return VIDE
    return html.escape(insecable(str(v)), quote=False)


def barre_etat(db: str | None, api_ok: bool, detail: str, etat: str = EN_VEILLE,
               heure: str | None = None, releve: str | None = None) -> str:  # fmt: skip
    """Ligne d'état en haut de chaque écran : base (si l'écran en a une), lecture seule, API
    (avec le message d'erreur), date du relevé, et état de l'agent seulement s'il a travaillé.
    L'état est toujours écrit, la couleur ne fait que le doubler."""
    gauche = f'<span>Base : <strong class="ag-mono">{texte(db)}</strong></span>' if db else ""
    classe, mot = ("ag-bon", API_OK) if api_ok else ("ag-probleme", API_KO)
    gauche += (
        f"<span>{LECTURE_SEULE}</span>"
        f'<span><span class="ag-pastille {classe}"></span>'
        f"{mot}</span>"
    )
    droite = ""
    if etat == ANALYSE:
        droite += f'<span class="ag-actif">{ANALYSE}…</span>'
    elif etat != EN_VEILLE:
        quand = f" à {texte(heure)}" if heure else ""
        droite += f"<span>Dernière analyse : {texte(etat).lower()}{quand}</span>"
    if releve:
        droite += f"<span>Relevé du {texte(releve)}</span>"
    if droite:
        droite = f'<div class="ag-droite">{droite}</div>'
    if not api_ok:
        droite += f'<span class="ag-detail ag-probleme">{texte(detail)}</span>'
    return f'<div class="ag-barre">{gauche}{droite}</div>'


def vide_html(titre: str, explication: str, action: str) -> str:
    """État vide : ce qui se passe, puis quoi faire."""
    return (
        f'<div class="ag-vide"><div class="ag-titre">{texte(titre)}</div>'
        f'<div class="ag-secondaire">{texte(explication)}</div>'
        f'<div class="ag-action">{texte(action)}</div></div>'
    )


# Les 5 nœuds du graphe de l'agent (src/agent/graph.py), dans l'ordre d'exécution.
ETAPES_AGENT = (
    "Obtenir le plan (EXPLAIN ANALYZE, ou EXPLAIN seul si le délai est dépassé)",
    "Diagnostiquer la cause",
    "Classer les index candidats",
    "Vérifier les meilleurs avec HypoPG, sans créer d'index",
    "Rédiger l'explication",
)


def attente_html(nom: str, delai_s: float) -> str:
    """Bloc affiché pendant /recommend. L'API répond en une fois : les étapes sont annoncées,
    sans faire croire à un suivi en direct."""
    etapes = "".join(f"<li>{texte(e)}</li>" for e in ETAPES_AGENT)
    return (
        f'<div class="ag-carte ag-attente"><strong>Analyse de {texte(nom)} en cours…</strong>'
        '<div class="ag-secondaire">De quelques secondes à '
        f"{delai_s / 60:.0f}{NBSP}min selon la requête. "
        "Le résultat s'affiche en une fois, à la fin."
        f"</div><ol>{etapes}</ol></div>"
    )


def cartes_html(cartes: list[tuple[str, str, str]]) -> str:
    """Cartes compactes : (libellé, valeur, précision)."""
    corps = "".join(
        f'<div class="ag-carte"><div class="ag-libelle">{texte(lib)}</div>'
        f'<div class="ag-valeur">{texte(val)}</div>'
        f'<div class="ag-note">{texte(note)}</div></div>'
        for lib, val, note in cartes
    )
    return f'<div class="ag-cartes">{corps}</div>'


def faits_html(faits: list[tuple[str, str]]) -> str:
    corps = "".join(f"<dt>{texte(k)}</dt><dd>{texte(v)}</dd>" for k, v in faits)
    return f'<dl class="ag-faits">{corps}</dl>'


# ---------------------------------------------------------------- tableaux


def _cellule(contenu: str, classe: str = "", style: str = "", balise: str = "td") -> str:
    attributs = (f' class="{classe}"' if classe else "") + (f' style="{style}"' if style else "")
    return f"<{balise}{attributs}>{contenu}</{balise}>"


def _tableau(entetes: list[tuple[str, str]], lignes: list[str], classe: str = "") -> str:
    """Tableau statique ; `entetes` : (titre, classe), la classe « ag-num » aligne à droite."""
    tete = "".join(_cellule(texte(t), c, balise="th") for t, c in entetes)
    return (
        f'<div class="ag-tableau{classe}"><table><thead><tr>{tete}</tr></thead>'
        f"<tbody>{''.join(lignes)}</tbody></table></div>"
    )


def candidats_html(candidats: list[dict]) -> str:
    """Index vérifiés : proposé sur fond vert, rejetés en gris ; le statut est écrit."""
    classes = {"Statut": "", "Index": "ag-mono"}  # les autres colonnes sont des nombres
    lignes = []
    for x in candidats:
        statut = "propose" if x["Statut"] == STATUT_PROPOSE else "rejete"
        cellules = "".join(_cellule(texte(v), classes.get(c, "ag-num")) for c, v in x.items())
        lignes.append(f'<tr class="{statut}">{cellules}</tr>')
    return _tableau([(c, classes.get(c, "ag-num")) for c in candidats[0]], lignes)


def plan_html(plan: list | dict) -> str:
    """Arbre du plan : un nœud par ligne, indenté ; le plus coûteux est nommé comme tel."""
    lignes = []
    for n in lignes_plan(plan):
        nom = texte(n["texte"])
        if n["max"]:
            nom += ' <span class="ag-attention">← nœud le plus coûteux</span>'
        retrait = f"padding-left: {0.75 + 1.1 * n['profondeur']:.2f}rem"
        nombres = (nombre(n[k]) for k in ("estimees", "reelles", "cout"))
        lignes.append(
            f"<tr>{_cellule(nom, 'ag-mono', retrait)}"
            + "".join(_cellule(v, "ag-num") for v in nombres)
            + "</tr>"
        )
    titres = ("Lignes estimées", "Lignes réelles", "Coût total estimé")
    return _tableau([("Nœud", "")] + [(t, "ag-num") for t in titres], lignes)


def matrice_html(m, theme: str = SOMBRE) -> str:
    """Matrice de confusion (format.matrice_confusion) : effectif écrit, teinte = part de la
    ligne, diagonale en gras."""
    causes = [c for c in m.columns if c != "Bien classés"]
    lignes = []
    for nom, row in m.iterrows():
        total = sum(row[c] for c in causes) or 1
        cellules = _cellule(texte(nom), balise="th")
        for c in causes:
            fond, encre = couleurs_matrice(row[c] / total, theme)
            gras = "; font-weight: 700" if c == nom else ""
            cellules += _cellule(
                nombre(row[c]) if row[c] else '<span class="ag-secondaire">0</span>',
                "ag-num",
                f"background: {fond}; color: {encre}{gras}",
            )
        cellules += _cellule(texte(row["Bien classés"]), "ag-num")
        lignes.append(f"<tr>{cellules}</tr>")
    return _tableau(
        [(m.index.name, "")] + [(c, "ag-num") for c in m.columns], lignes, " ag-matrice"
    )


SANS_OBJECTIF = '<span class="ag-secondaire">sans objectif</span>'
VERDICTS = {
    "oui": '<span class="ag-bon">✓ Atteint</span>',
    "non": '<span class="ag-probleme">✕ Manqué</span>',
}


def modeles_html(metriques: list[dict]) -> str:
    """Métriques de results/m*_metrics.json : valeur, objectif, verdict écrit et coloré."""
    colonnes = [("Modèle", ""), ("Indicateur", ""), ("Valeur", "ag-num"), ("Objectif", "ag-num"),
                ("Verdict", ""), ("Entraînement / test", "ag-num"), ("Fichier", "ag-mono"),
                ("Date du fichier", "ag-num")]  # fmt: skip
    lignes = []
    for x in metriques:
        v = x["Valeur"]
        valeur = nombre(v, 3) if isinstance(v, int | float) else texte(v)
        html_par_colonne = {c: texte(x.get(c)) for c, _ in colonnes} | {
            "Valeur": f"<strong>{valeur}</strong>",
            "Verdict": VERDICTS.get(x["Atteint"], SANS_OBJECTIF),
        }
        lignes.append(
            "<tr>" + "".join(_cellule(html_par_colonne[c], k) for c, k in colonnes) + "</tr>"
        )
    return _tableau(colonnes, lignes)


# ---------------------------------------------------------------- E2 : les 5 étapes

# Nom court des 5 nœuds du graphe de T10 (src/agent/graph.py), dans l'ordre d'exécution.
NOMS_ETAPES = ("Plan", "Diagnostic", "Classement M2", "Vérification HypoPG", "Explication")


def etapes_agent(res: dict) -> list[dict]:
    """Les 5 étapes de l'agent, chacune avec son vrai résultat en une ligne, lu dans la
    réponse de /recommend. Résultat None : l'étape n'a rien produit (affichée en gris)."""
    plan = res.get("plan") or {}
    diag = res.get("diagnostic") or {}
    cands = res.get("candidats")
    reco = res.get("recommandation")
    expl = res.get("explication") or []

    r_plan = None
    if plan.get("mode"):
        if plan.get("execute"):
            r_plan = f"{plan['mode']} · {duree(temps_mesure_ms(plan.get('json', [])))}"
        else:
            r_plan = f"{plan['mode']} seul · requête non exécutée"

    r_diag = None
    if diag.get("cause"):
        conf = diag.get("confiance")
        r_diag = cause_fr(diag["cause"]) + (f" ({pct(conf)})" if conf is not None else "")
        if diag.get("modele"):
            r_diag += f" · {diag['modele']}"

    r_cands = None
    if cands is not None:
        n = len(cands.get("candidats_m2") or [])
        h = len(cands.get("candidats_hors_domaine") or [])
        r_cands = f"{n} candidat{'s' if n > 1 else ''} classé{'s' if n > 1 else ''}"
        if h:
            r_cands += f" · {h} hors domaine"

    r_hypo = None
    if reco is not None:
        verifies = reco.get("verifies") or []
        k = len(verifies)
        r_hypo = f"{k} index testé{'s' if k > 1 else ''}"
        if verifies:
            r_hypo += f" · meilleur gain {fr(max(v['gain_pct'] for v in verifies), 1)} %"

    r_expl = None
    if expl:
        r_expl = f"{len(expl)} phrase{'s' if len(expl) > 1 else ''}"

    resultats = (r_plan, r_diag, r_cands, r_hypo, r_expl)
    return [{"nom": n, "resultat": r} for n, r in zip(NOMS_ETAPES, resultats, strict=True)]


def etapes_html(etapes: list[dict]) -> str:
    """Les 5 étapes sur une ligne ; une étape sans résultat reste grise avec « — »."""
    corps = "".join(
        f'<div class="ag-etape {"ag-on" if e["resultat"] is not None else "ag-off"}">'
        f'<div class="ag-nom">{i}. {texte(e["nom"])}</div>'
        f"<div>{texte(e['resultat'])}</div></div>"
        for i, e in enumerate(etapes, 1)
    )
    return f'<div class="ag-etapes">{corps}</div>'


# ---------------------------------------------------------------- E2 : journal de l'agent


def journal(res: dict, n_suivies: int | None = None) -> list[str]:
    """Phrases du journal, toutes faites et remplies par les valeurs de la réponse de
    /recommend (et du nombre de requêtes de E1 s'il est connu). Rien n'est inventé : une
    phrase dont la valeur manque n'est pas écrite."""
    out: list[str] = []
    if n_suivies is not None:
        s = "s" if n_suivies > 1 else ""
        out.append(f"J'ai relevé {n_suivies} requête{s} dans pg_stat_statements.")
    plan = res.get("plan") or {}
    if plan.get("mode"):
        if plan.get("execute"):
            t = duree(temps_mesure_ms(plan.get("json", [])))
            out.append(f"J'ai exécuté la requête avec {plan['mode']} : elle a pris {t}.")
        else:
            out.append("Je n'ai pas exécuté la requête : plan estimé par EXPLAIN seul.")
    diag = res.get("diagnostic") or {}
    if diag.get("cause"):
        phrase = f"Cause probable : {cause_fr(diag['cause'])}"
        if diag.get("confiance") is not None:
            phrase += f" (confiance {pct(diag['confiance'])})"
        phrase += "."
        regles = (diag.get("regles") or {}).get("cause")
        if regles:
            phrase += f" Mes règles disent : {cause_fr(regles)}."
        out.append(phrase)
        if not diag.get("recherche_index"):
            out.append("Un index ne corrige pas cette cause : je n'en cherche pas.")
    reco = res.get("recommandation")
    if reco is not None:
        verifies = reco.get("verifies") or []
        if verifies:
            k = len(verifies)
            meilleur = max(v["gain_pct"] for v in verifies)
            out.append(
                f"J'ai testé {k} index imaginaire{'s' if k > 1 else ''} avec HypoPG. "
                f"Le meilleur fait gagner {fr(meilleur, 1)} %."
            )
        else:
            out.append("Je n'ai trouvé aucun index candidat à tester.")
        seuil = fr(reco.get("seuil_gain_pct", 20))
        proposes = reco.get("proposes") or []
        if proposes:
            p = max(proposes, key=lambda x: x["gain_pct"])
            out.append(
                f"Je recommande {p['ddl'].rstrip(';')} (gain vérifié {fr(p['gain_pct'], 1)} %, "
                f"au-dessus de {seuil} %)."
            )
            out.append("Je ne crée rien moi-même : le script est à appliquer par un humain.")
        else:
            out.append(f"Aucun index ne dépasse {seuil} % : je ne recommande rien.")
    return out


def journal_html(phrases: list[str]) -> str:
    """Onglet « Journal » : les phrases de l'agent, numérotées."""
    return '<ol class="ag-journal">' + "".join(f"<li>{texte(p)}</li>" for p in phrases) + "</ol>"


# ---------------------------------------------------------------- visuels de résultat

NIVEAUX = {"bon": "élevée", "attention": "moyenne", "probleme": "faible"}


def temps(ms: float | None) -> str:
    """Durée au format français ; « — » si absente (jamais « None » ni « ? »)."""
    return VIDE if ms is None else insecable(duree(ms))


def couleur_jauge(p: float | None) -> str | None:
    """État de la confiance : « bon » à 80 % ou plus, « attention » de 50 à 80 %, « probleme »
    en dessous ; None si la confiance est absente."""
    if p is None:
        return None
    if p >= 0.8:
        return "bon"
    if p >= 0.5:
        return "attention"
    return "probleme"


def jauge_html(p: float | None, libelle: str) -> str:
    """Confiance (0 à 1) : valeur, niveau en toutes lettres et barre fine."""
    etat = couleur_jauge(p)
    if etat is None:
        valeur, barre = f"{VIDE} (non calculée)", ""
    else:
        valeur = f"<strong>{pourcent(p * 100)}</strong> ({NIVEAUX[etat]})"
        largeur = max(0.0, min(100.0, p * 100))
        barre = f'<div class="ag-rempli {etat}" style="width: {largeur:.1f}%"></div>'
    return (
        f'<div class="ag-jauge"><div class="ag-tete"><span class="ag-secondaire">{texte(libelle)}'
        f'</span><span>{valeur}</span></div><div class="ag-piste">{barre}</div></div>'
    )


def barre_cout_html(avant: float | None, apres: float | None, gagne: bool = True) -> str:
    """Coût estimé avant / après l'index : deux barres à la même échelle."""
    if avant is None or apres is None or avant <= 0:
        largeur = 0.0
    else:
        largeur = max(0.0, min(100.0, apres / avant * 100))
    return _ligne_cout("Avant", "ag-rempli", 100.0 if avant else 0.0, avant) + _ligne_cout(
        "Après", "ag-rempli bon" if gagne else "ag-rempli", largeur, apres
    )


def _ligne_cout(nom: str, classe: str, largeur: float, valeur: float | None) -> str:
    return (
        f'<div class="ag-ligne"><span>{nom}</span><div class="ag-piste"><div class="{classe}" '
        f'style="width: {largeur:.1f}%"></div></div>'
        f'<span class="ag-nombre">{nombre(valeur)}</span></div>'
    )


def _sans_index(titre: str, note: str, suite: str = "") -> str:
    return (
        f'<div class="ag-verdict"><div class="ag-conclusion">{texte(titre)}</div>'
        f'<div class="ag-secondaire">{texte(note)}</div>{suite}</div>'
    )


def verdict_html(res: dict, conseil: str) -> str:
    """Le verdict de E2 : gain vérifié en grand avec le coût avant / après, ou la raison pour
    laquelle aucun index n'est proposé. `conseil` : phrase des gabarits de l'agent."""
    diag, reco = res["diagnostic"], res.get("recommandation") or {}
    if not diag.get("recherche_index"):
        if diag.get("cause") == "saine":
            return _sans_index("Rien à corriger", conseil)
        return _sans_index("Un index ne corrige pas cette cause", conseil)
    verifies = reco.get("verifies") or []
    if not verifies:
        return _sans_index(
            "Aucun index à tester", "L'agent n'a trouvé aucun index candidat pour cette requête."
        )
    proposes = reco.get("proposes") or []
    best = max(proposes or verifies, key=lambda v: v["gain_pct"])
    if not proposes:
        k = len(verifies)
        return _sans_index(
            "Aucun index à créer",
            f"Meilleur gain vérifié par HypoPG : {fr(best['gain_pct'], 1)} % sur {k} index "
            f"testé{'s' if k > 1 else ''}. Seuil : {fr(reco.get('seuil_gain_pct', 20))} %.",
            barre_cout_html(best.get("cout_avant"), best.get("cout_apres"), gagne=False),
        )
    return (
        f'<div class="ag-verdict"><div class="ag-gain">−{pourcent(best["gain_pct"], 1)}</div>'
        "<div>de coût estimé, vérifié par HypoPG</div>"
        + barre_cout_html(best.get("cout_avant"), best.get("cout_apres"))
        + "</div>"
    )


def carte_m3_html(res: dict) -> str:
    """Carte « Temps prévu par M3 » (E3) : chiffre en grand, fourchette, fiabilité écrite."""
    fiable = bool(res.get("fiable"))
    t = res.get("temps_ms")
    grand = f"environ {temps(t)}" if t is not None else VIDE
    etat = ('<span class="ag-bon">Estimation fiable</span>' if fiable
            else '<span class="ag-attention">Estimation non fiable</span>')  # fmt: skip
    return (
        f'<div class="ag-carte ag-m3{"" if fiable else " non-fiable"}">'
        '<div class="ag-libelle">Temps prévu par M3, sans exécuter la requête</div>'
        f'<div class="ag-grand">{grand}</div>'
        f"<div>Entre {temps(res.get('bas_ms'))} et {temps(res.get('haut_ms'))} "
        f'<span class="ag-secondaire">(fourchette à 80{NBSP}% environ)</span></div>{etat}</div>'
    )
