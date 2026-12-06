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

import html
import math
import os
from pathlib import Path

from src.agent.explain import fr, pct
from src.ui.format import cause_fr, duree, temps_mesure_ms

LOGO = Path(__file__).resolve().parent / "assets" / "logo.svg"
NOM = "Agent PostgreSQL"
SOUS_TITRE = "Diagnostic et index, sans LLM"

SOMBRE, CLAIR = "sombre", "clair"

# États de l'agent affichés dans la barre d'état.
EN_VEILLE = "En veille"
ANALYSE = "J'analyse…"
TERMINE = "Terminé"
INTERROMPU = "Interrompu (erreur)"
API_OK = "API joignable"
API_KO = "API injoignable"
LECTURE_SEULE = "Lecture seule (readonly_user)"
VIDE = "—"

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
.block-container {{ padding-top: 4rem; max-width: 100%; }}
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
.ag-pastille {{ display: inline-block; width: .7rem; height: .7rem; border-radius: 50%;
  margin-right: .35rem; vertical-align: middle; background: currentColor;
  animation: ag-respire 2.4s ease-in-out infinite; }}
@keyframes ag-respire {{ 0%, 100% {{ box-shadow: 0 0 0 0 currentColor; opacity: 1; }}
  50% {{ box-shadow: 0 0 0 .3rem transparent; opacity: .7; }} }}
.ag-etat {{ display: flex; flex-wrap: wrap; gap: .4rem 1.4rem; margin: -.4rem 0 1rem .2rem;
  color: var(--ag-texte2); font-size: .95rem; }}
.ag-etat strong {{ color: var(--ag-texte); }}
.ag-etat .ag-analyse-txt {{ color: var(--ag-accent); }}
.ag-etat .ag-erreur {{ color: var(--ag-probleme); font-weight: 600; }}
.ag-chemin {{ display: flex; align-items: stretch; gap: 0; margin: .4rem 0 1.2rem; }}
.ag-etape {{ flex: 1 1 0; min-width: 0; background: var(--ag-carte);
  border: 1px solid var(--ag-bordure); border-radius: 12px; padding: .7rem .8rem;
  animation: ag-allume .5s ease-out both; }}
.ag-etape.ag-on {{ border-color: var(--ag-accent); }}
.ag-etape .ag-tete {{ display: flex; align-items: center; gap: .5rem; font-weight: 700; }}
.ag-etape .ag-num {{ flex: none; width: 1.7rem; height: 1.7rem; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center; font-size: .9rem;
  background: var(--ag-accent); color: var(--ag-fond); }}
.ag-etape .ag-res {{ margin-top: .35rem; font-size: .9rem; line-height: 1.35;
  color: var(--ag-texte); overflow-wrap: anywhere; }}
.ag-etape.ag-off {{ border-style: dashed; }}
.ag-etape.ag-off .ag-num {{ background: var(--ag-eteint); color: var(--ag-texte); }}
.ag-etape.ag-off .ag-tete, .ag-etape.ag-off .ag-res {{ color: var(--ag-texte2); }}
.ag-lien {{ flex: 0 0 1.4rem; align-self: center; height: 3px; background: var(--ag-accent);
  animation: ag-allume .5s ease-out both; }}
.ag-lien.ag-off {{ background: var(--ag-eteint); }}
@keyframes ag-allume {{ from {{ opacity: .15; filter: grayscale(1); }}
  to {{ opacity: 1; filter: none; }} }}
.ag-sous-titre {{ color: var(--ag-texte2); font-size: .95rem; margin-top: .2rem; }}
@media (max-width: 900px) {{ .ag-chemin {{ flex-direction: column; gap: .5rem; }}
  .ag-lien {{ display: none; }} }}
.ag-journal {{ background: var(--ag-carte); border: 1px solid var(--ag-bordure);
  border-radius: 12px; padding: .9rem 1.1rem; }}
.ag-journal h4 {{ margin: 0 0 .5rem; font-size: 1.05rem; color: var(--ag-accent); }}
.ag-journal ol {{ list-style: none; margin: 0; padding: 0; }}
.ag-journal li {{ position: relative; padding: .45rem 0 .45rem 1.3rem; margin: 0;
  border-top: 1px solid var(--ag-bordure); line-height: 1.4; color: var(--ag-texte);
  animation: ag-fondu .6s ease-out both; }}
.ag-journal li:first-child {{ border-top: none; }}
.ag-journal li::before {{ content: ""; position: absolute; left: .1rem; top: .95rem;
  width: .5rem; height: .5rem; border-radius: 50%; background: var(--ag-accent); }}
@keyframes ag-fondu {{ from {{ opacity: 0; transform: translateY(.3rem); }}
  to {{ opacity: 1; transform: none; }} }}
.ag-jauge {{ display: flex; align-items: center; gap: 1rem; }}
.ag-jauge svg {{ flex: none; }}
.ag-jauge .fond {{ stroke: var(--ag-bordure); }}
.ag-jauge .arc {{ animation: ag-jauge 1.2s ease-out both; }}
.ag-jauge .arc.bon {{ stroke: var(--ag-bon); }}
.ag-jauge .arc.attention {{ stroke: var(--ag-attention); }}
.ag-jauge .arc.probleme {{ stroke: var(--ag-probleme); }}
.ag-jauge .valeur {{ fill: var(--ag-texte); font-size: 22px; font-weight: 800; }}
.ag-jauge .libelle {{ font-weight: 700; }}
.ag-jauge .niveau.bon {{ color: var(--ag-bon); }}
.ag-jauge .niveau.attention {{ color: var(--ag-attention); }}
.ag-jauge .niveau.probleme {{ color: var(--ag-probleme); }}
@keyframes ag-jauge {{ from {{ stroke-dashoffset: {circonference}; }} }}
.ag-cout .ag-gain {{ font-size: 2.6rem; font-weight: 800; color: var(--ag-bon); line-height: 1.1; }}
.ag-cout .ag-gain.nul {{ color: var(--ag-texte2); }}
.ag-cout .ag-ligne {{ display: grid; grid-template-columns: 4.5rem 1fr 7rem; align-items: center;
  gap: .6rem; margin-top: .5rem; }}
.ag-cout .ag-piste {{ background: var(--ag-fond); border: 1px solid var(--ag-bordure);
  border-radius: 6px; height: 1.1rem; overflow: hidden; }}
.ag-cout .ag-rempli {{ height: 100%; border-radius: 5px; background: var(--ag-texte2);
  animation: ag-remplit 1s ease-out both; }}
.ag-cout .ag-rempli.apres {{ background: var(--ag-accent); animation-delay: .3s; }}
.ag-cout .ag-nombre {{ text-align: right; font-variant-numeric: tabular-nums; }}
@keyframes ag-remplit {{ from {{ width: 0; }} }}
.ag-m3 .ag-grand {{ font-size: 3rem; font-weight: 800; line-height: 1.1; color: var(--ag-accent); }}
.ag-m3.non-fiable {{ border-color: var(--ag-attention); }}
.ag-m3.non-fiable .ag-grand {{ color: var(--ag-attention); }}
.ag-m3 .ag-etiquette {{ font-weight: 700; color: var(--ag-texte2); }}
.ag-m3 .ag-badge-etat {{ display: inline-block; margin-top: .5rem; padding: .1rem .6rem;
  border-radius: 1rem; border: 1px solid currentColor; font-weight: 700; font-size: .9rem; }}
.ag-m3 .ag-badge-etat.bon {{ color: var(--ag-bon); }}
.ag-m3 .ag-badge-etat.attention {{ color: var(--ag-attention); }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation: none !important; transition: none !important; }}
}}
"""


def css(theme: str = SOMBRE) -> str:
    """Le bloc <style> unique de l'interface, pour st.markdown(..., unsafe_allow_html=True)."""
    p = PALETTES[theme]
    propre = _CSS_T20 if theme == CLAIR else _CSS_SOMBRE
    corps = (_CSS_COMMUN + propre).format(**p, circonference=f"{CIRCONFERENCE:.2f}")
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


# ---------------------------------------------------------------- barre d'état


def texte(v: object) -> str:
    """Texte affichable : « — » à la place de None ou d'une chaîne vide, HTML échappé."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return VIDE
    # Espace insécable avant « % » : jamais « 98 » en fin de ligne et « % » à la suivante.
    return html.escape(str(v), quote=False).replace(" %", " %")


def barre_etat(db: str, api_ok: bool, detail: str, etat: str, heure: str | None) -> str:
    """En-tête de chaque écran : logo et nom, lecture seule, base, pastille de l'API (verte si
    /health répond « ok », rouge sinon, avec le message), état de l'agent et heure de la
    dernière réponse reçue de l'API. L'état est toujours écrit, la couleur ne fait que le
    doubler."""
    analyse = etat == ANALYSE
    if api_ok:
        api = f'<span class="t20-badge t20-ok"><span class="ag-pastille"></span>{API_OK}</span>'
    else:
        api = f'<span class="t20-badge t20-ko"><span class="ag-pastille"></span>{API_KO}</span>'
    haut = (
        f'<div class="t20-entete"><span class="titre">{marque(44, analyse)}</span>'
        f'<span class="t20-badge t20-ro">🔒 {LECTURE_SEULE}</span>'
        f'<span class="t20-badge t20-ro">Base : {texte(db)}</span>{api}</div>'
    )
    classe = ' class="ag-analyse-txt"' if analyse else ""
    bas = (
        f'<div class="ag-etat"><span>Agent : <strong{classe}>{texte(etat)}</strong></span>'
        f"<span>Dernière mise à jour : <strong>{texte(heure)}</strong></span>"
    )
    if not api_ok:
        bas += f'<span class="ag-erreur">{texte(detail)}</span>'
    return haut + bas + "</div>"


# ---------------------------------------------------------------- E2 : chemin des 5 étapes

# Nom court des 5 nœuds du graphe de T10 (src/agent/graph.py), dans l'ordre d'exécution.
NOMS_ETAPES = ("Plan", "Diagnostic", "Classement M2", "Vérification HypoPG", "Explication")
TITRE_CHEMIN = "Résultats de l'analyse, étape par étape"
DELAI_ETAPE_S = 0.45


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
            r_plan = f"{plan['mode']} · temps mesuré {duree(temps_mesure_ms(plan.get('json', [])))}"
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
        r_expl = f"{len(expl)} phrase{'s' if len(expl) > 1 else ''} en français"

    resultats = (r_plan, r_diag, r_cands, r_hypo, r_expl)
    return [{"nom": n, "resultat": r} for n, r in zip(NOMS_ETAPES, resultats, strict=True)]


def chemin_html(etapes: list[dict]) -> str:
    """Chemin horizontal de pastilles reliées ; les étapes s'allument une par une (délai
    CSS) ; une étape sans résultat reste grise avec « — »."""
    morceaux = []
    for i, e in enumerate(etapes):
        on = e["resultat"] is not None
        etat = "ag-on" if on else "ag-off"
        delai = f"animation-delay: {i * DELAI_ETAPE_S:.2f}s"
        if i:
            morceaux.append(f'<div class="ag-lien {etat}" style="{delai}"></div>')
        morceaux.append(
            f'<div class="ag-etape {etat}" style="{delai}">'
            f'<div class="ag-tete"><span class="ag-num">{i + 1}</span>{texte(e["nom"])}</div>'
            f'<div class="ag-res">{texte(e["resultat"])}</div></div>'
        )
    return '<div class="ag-chemin">' + "".join(morceaux) + "</div>"


# ---------------------------------------------------------------- E2 : journal de l'agent

TITRE_JOURNAL = "Ce que fait l'agent"
DELAI_PHRASE_S = 0.6


def journal(res: dict, n_lentes: int | None = None) -> list[str]:
    """Phrases du journal, toutes faites et remplies par les valeurs de la réponse de
    /recommend (et du nombre de requêtes de E1 s'il est connu). Rien n'est inventé : une
    phrase dont la valeur manque n'est pas écrite."""
    out: list[str] = []
    if n_lentes is not None:
        s = "s" if n_lentes > 1 else ""
        out.append(f"J'ai trouvé {n_lentes} requête{s} lente{s}.")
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
    """Colonne « Ce que fait l'agent » : les phrases apparaissent l'une après l'autre."""
    items = "".join(
        f'<li style="animation-delay: {i * DELAI_PHRASE_S:.1f}s">{texte(p)}</li>'
        for i, p in enumerate(phrases)
    )
    return f'<div class="ag-journal"><h4>{TITRE_JOURNAL}</h4><ol>{items}</ol></div>'


# ---------------------------------------------------------------- visuels de résultat

RAYON_JAUGE = 40
CIRCONFERENCE = 2 * math.pi * RAYON_JAUGE
NIVEAUX = {"bon": "élevée", "attention": "moyenne", "probleme": "faible"}


def nombre(x: float | None, dec: int = 0) -> str:
    """Nombre au format français (espace des milliers, virgule décimale) ; « — » si absent."""
    return VIDE if x is None else fr(x, dec)


def temps(ms: float | None) -> str:
    """Durée au format français ; « — » si absente (jamais « None » ni « ? »)."""
    return VIDE if ms is None else duree(ms)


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
    """Jauge circulaire SVG de la confiance (0 à 1), avec le niveau écrit en toutes lettres."""
    etat = couleur_jauge(p)
    r, c = RAYON_JAUGE, CIRCONFERENCE
    reste = c * (1 - max(0.0, min(1.0, p))) if p is not None else c
    arc = (
        f'<circle class="arc {etat}" cx="50" cy="50" r="{r}" fill="none" stroke-width="10" '
        f'stroke-linecap="round" stroke-dasharray="{c:.2f}" stroke-dashoffset="{reste:.2f}" '
        'transform="rotate(-90 50 50)"/>'
        if etat
        else ""
    )
    valeur = pct(p) if p is not None else VIDE
    svg = (
        f'<svg viewBox="0 0 100 100" width="110" height="110" role="img" '
        f'aria-label="{texte(libelle)} : {valeur}">'
        f'<circle class="fond" cx="50" cy="50" r="{r}" fill="none" stroke-width="10"/>{arc}'
        f'<text class="valeur" x="50" y="50" text-anchor="middle" dominant-baseline="central">'
        f"{valeur}</text></svg>"
    )
    niveau = (
        f'<div class="niveau {etat}">Confiance {NIVEAUX[etat]}</div>' if etat else
        '<div class="ag-secondaire">Confiance non calculée</div>'
    )  # fmt: skip
    return (
        f'<div class="ag-jauge">{svg}<div><div class="libelle">{texte(libelle)}</div>'
        f"{niveau}</div></div>"
    )


def barre_cout_html(avant: float | None, apres: float | None, gain_pct: float | None,
                    titre: str) -> str:  # fmt: skip
    """Coût estimé avant / après l'index (barres qui se remplissent) et gain en grand."""
    if avant is None or apres is None or avant <= 0:
        largeur = 0.0
    else:
        largeur = max(0.0, min(100.0, apres / avant * 100))
    if gain_pct is None:
        gain = VIDE
    else:
        gain = ("− " if gain_pct > 0 else "") + f"{nombre(gain_pct, 1)} %"
    classe_gain = "ag-gain" if gain_pct else "ag-gain nul"
    plein = 100.0 if avant else 0.0
    return (
        f'<div class="ag-carte ag-cout"><div class="ag-secondaire">{texte(titre)}</div>'
        f'<div class="{classe_gain}">{gain}</div>'
        '<div class="ag-secondaire">de coût estimé par l\'optimiseur (HypoPG)</div>'
        + _ligne_cout("Avant", "ag-rempli", plein, avant)
        + _ligne_cout("Après", "ag-rempli apres", largeur, apres)
        + "</div>"
    )


def _ligne_cout(nom: str, classe: str, largeur: float, valeur: float | None) -> str:
    return (
        f'<div class="ag-ligne"><span>{nom}</span><div class="ag-piste"><div class="{classe}" '
        f'style="width: {largeur:.1f}%"></div></div>'
        f'<span class="ag-nombre">{nombre(valeur)}</span></div>'
    )


def carte_m3_html(res: dict) -> str:
    """Carte « Temps prévu par M3 » (E3) : chiffre en grand, fourchette, fiabilité écrite."""
    fiable = bool(res.get("fiable"))
    t = res.get("temps_ms")
    grand = f"environ {temps(t)}" if t is not None else VIDE
    badge = ('<span class="ag-badge-etat bon">Estimation fiable</span>' if fiable
             else '<span class="ag-badge-etat attention">Estimation non fiable</span>')  # fmt: skip
    classe = "ag-carte ag-m3" + ("" if fiable else " non-fiable")
    return (
        f'<div class="{classe}"><div class="ag-etiquette">Temps prévu par M3</div>'
        f'<div class="ag-grand">{grand}</div>'
        f'<div class="ag-secondaire">Fourchette (≈ 80 %) : {temps(res.get("bas_ms"))} à '
        f'{temps(res.get("haut_ms"))} · sans exécuter la requête</div>{badge}</div>'
    )
