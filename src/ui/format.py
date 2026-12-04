"""T12 : mise en forme des réponses de l'API pour les écrans (fonctions pures, testées sans
Streamlit). Les libellés des causes et des caractéristiques viennent des gabarits de T10
(src/agent/explain.py, module sans accès à la base)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from src.agent.explain import CAUSES, LIBELLES, fr, pct

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results"

# Couleurs Streamlit (syntaxe :couleur-background[texte]) : une par classe.
COULEURS = {
    "index_manquant": "red",
    "tri_disque": "orange",
    "jointure_inadaptee": "violet",
    "mauvaise_estimation": "blue",
    "fonction_colonne": "green",
    "saine": "gray",
}
STATUT_PROPOSE = "Proposé"
STATUT_REJETE = "Rejeté (< 20 %)"
HORS_DOMAINE_M2 = "— (hors domaine de M2)"


def md(texte: str) -> str:
    """Échappe les caractères Markdown (noms de colonnes avec _, *, etc.)."""
    for c in "\\`*_[]<>#|$~":
        texte = texte.replace(c, "\\" + c)
    return texte


def sql_extrait(sql: str, n: int = 70) -> str:
    """Extrait SQL sur une ligne, en span de code Markdown. Dans un span de code, les barres
    obliques ne sont pas des échappements (elles s'afficheraient) : on n'échappe donc rien et
    on retire seulement les accents graves, qui fermeraient le span."""
    extrait = " ".join(sql.split())[:n].replace("`", "'")
    return f"`{extrait}`" if extrait else ""


def motif_non_fiable(avertissement: str | None) -> str:
    """Motif court de « estimation non fiable » : sans le préfixe de l'API qui répète
    « estimation non fiable » ni les références internes (« PR #52 »)."""
    texte = (avertissement or "").strip()
    if "non fiable :" in texte:
        texte = texte.split("non fiable :", 1)[1].strip()
    texte = re.sub(r",?\s*PR #\d+", "", texte).strip()
    if not texte:
        return "requête hors du domaine appris par M3."
    texte = texte[0].upper() + texte[1:]
    return texte if texte.endswith(".") else texte + "."


def cause_fr(cause: str | None) -> str:
    return CAUSES.get(cause, cause) if cause else "inconnue"


def etiquette(cause: str | None, confiance: float | None) -> str:
    """Étiquette colorée « cause (confiance) » pour st.markdown."""
    if cause is None:
        return ":gray-background[cause non calculée]"
    conf = f" ({pct(confiance)})" if confiance is not None else ""
    return f":{COULEURS.get(cause, 'gray')}-background[{cause_fr(cause)}{conf}]"


def duree(ms: float | None) -> str:
    """Durée lisible au format français : 850 ms, 4,2 s, 2 min 05 s."""
    if ms is None:
        return "?"
    if ms < 1000:
        return f"{fr(ms, 0 if ms >= 10 else 2)} ms"
    s = ms / 1000
    if s < 120:
        return f"{fr(s, 1)} s"
    return f"{int(s // 60)} min {int(s % 60):02d} s"


def decisive(d: dict) -> str:
    var, val = d["variable"], d["valeur"]
    if var.endswith(("_share", "_ratio")):
        valeur = pct(val)
    else:
        valeur = fr(val, 0 if float(val).is_integer() else 2)
    return f"{LIBELLES.get(var, var)} = {valeur}"


# ---------------------------------------------------------------- plan en arbre


def _racine(plan: list | dict) -> dict:
    return plan[0]["Plan"] if isinstance(plan, list) else plan["Plan"]


def lignes_plan(plan: list | dict) -> list[dict]:
    """Nœuds du plan en ordre d'affichage : profondeur, texte, coût propre ; le nœud au coût
    propre maximal (coût du nœud moins celui de ses enfants) porte max=True."""
    out: list[dict] = []

    def walk(node: dict, depth: int) -> None:
        kids = node.get("Plans", [])
        own = node["Total Cost"] - sum(k["Total Cost"] for k in kids)
        rel = node.get("Relation Name")
        texte = node["Node Type"] + (f" sur {rel}" if rel else "")
        if node.get("Parent Relationship") == "SubPlan":
            texte += " (SubPlan)"
        lignes = f"lignes estimées {fr(node['Plan Rows'])}"
        if "Actual Rows" in node:
            reelles = node["Actual Rows"] * node.get("Actual Loops", 1)
            lignes += f" / réelles {fr(reelles)}"
        out.append(
            {
                "profondeur": depth,
                "texte": texte,
                "details": f"{lignes}, coût {fr(node['Total Cost'])}",
                "cout_propre": own,
                "max": False,
            }
        )
        for k in kids:
            walk(k, depth + 1)

    walk(_racine(plan), 0)
    if out:
        max(out, key=lambda x: x["cout_propre"])["max"] = True
    return out


def plan_markdown(plan: list | dict) -> str:
    """Arbre indenté pour st.markdown ; nœud le plus coûteux en rouge."""
    rendu = []
    for n in lignes_plan(plan):
        retrait = " " * 2 * n["profondeur"] + ("↳ " if n["profondeur"] else "")
        texte = f"**{md(n['texte'])}** · {md(n['details'])}"
        if n["max"]:
            texte = f":red[{texte} · nœud le plus coûteux]"
        rendu.append(retrait + texte)
    return "  \n".join(rendu)


def temps_mesure_ms(plan: list | dict) -> float | None:
    if isinstance(plan, list) and plan:
        return plan[0].get("Execution Time")
    return plan.get("Execution Time") if isinstance(plan, dict) else None


# ---------------------------------------------------------------- E2 : candidats


def tableau_candidats(reco: dict | None) -> list[dict]:
    """Index vérifiés par HypoPG, avec le statut de L3 (proposé si gain vérifié > 20 %).
    Nombres au format français (texte : 672 597 ; 34,8)."""
    if not reco:
        return []
    proposes = {p["ddl"] for p in reco.get("proposes", [])}
    rows = []
    for v in reco.get("verifies", []):
        m2 = v.get("gain_predit_m2")
        rows.append(
            {
                "Index": v["ddl"],
                "Gain prédit M2 (%)": fr(m2, 1) if m2 is not None else HORS_DOMAINE_M2,
                "Gain vérifié HypoPG (%)": fr(v["gain_pct"], 1),
                "Coût avant": fr(v["cout_avant"]),
                "Coût après": fr(v["cout_apres"]),
                "Statut": STATUT_PROPOSE if v["ddl"] in proposes else STATUT_REJETE,
                "Origine": "hors domaine de M2" if v.get("origine") == "hors_domaine"
                else "3 meilleurs de M2",
            }
        )  # fmt: skip
    return rows


# ---------------------------------------------------------------- page Modèles


def _lire(nom: str, dossier: Path) -> dict | None:
    p = dossier / f"{nom}_metrics.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _date(nom: str, dossier: Path) -> str:
    p = dossier / f"{nom}_metrics.json"
    try:
        return datetime.fromtimestamp(p.stat().st_mtime, UTC).strftime("%d/%m/%Y")
    except OSError:
        return "?"


def _eff(m: dict, cle: str) -> str:
    e = m.get("effectifs", {})
    return f"{e.get('entrainement', {}).get(cle)} / {e.get('mis_de_cote', {}).get(cle)}"


def metriques_modeles(dossier: Path = RESULTS) -> tuple[list[dict], list[str]]:
    """Lignes du tableau de la page « Modèles » (sur les 6 gabarits mis de côté) et fichiers
    absents. Les valeurs sont lues telles quelles dans results/m*_metrics.json."""
    lignes: list[dict] = []
    absents: list[str] = []

    def ligne(modele, indicateur, valeur, seuil, atteint, source, eff):
        lignes.append(
            {
                "Modèle": modele,
                "Indicateur (gabarits mis de côté)": indicateur,
                "Valeur": valeur,
                "Objectif L1": seuil,
                "Atteint": {True: "oui", False: "non", None: "–"}[atteint],
                "Exemples (entraînement / mis de côté)": eff,
                "Fichier (date)": f"{source} ({_date(source.split('_')[0], dossier)})",
            }
        )

    m1 = _lire("m1", dossier)
    if m1 is None:
        absents.append("m1_metrics.json")
    else:
        o = m1.get("objectif_L1", {})
        eff = _eff(m1, "plans")
        src = "m1_metrics.json"
        ligne("M1", "F1 macro", o.get("m1"), f"≥ {o.get('seuil')}", o.get("atteint_seuil"),
              src, eff)  # fmt: skip
        ligne("M1-est", "F1 macro", o.get("m1_est"), "aucun", None, src, eff)
        ligne("Règles (T4)", "F1 macro", o.get("regles"), "référence", None, src, eff)
    m2 = _lire("m2", dossier)
    if m2 is None:
        absents.append("m2_metrics.json")
    else:
        o = m2.get("objectif_L1", {})
        eff = _eff(m2, "paires")
        src = "m2_metrics.json"
        ligne("M2", "meilleur index retrouvé (top-1)", o.get("m2_top1"), "≥ 0.7",
              o.get("atteint_top1"), src, eff)  # fmt: skip
        ligne("M2", "Spearman global", o.get("m2_spearman_global"), "≥ 0.7",
              o.get("atteint_spearman"), src, eff)  # fmt: skip
    m3 = _lire("m3", dossier)
    if m3 is None:
        absents.append("m3_metrics.json")
    else:
        o = m3.get("objectif_L1", {})
        eff = _eff(m3, "plans")
        src = "m3_metrics.json"
        ligne("M3", "R² sur log10(temps)", o.get("m3_r2"), "≥ 0.7", o.get("atteint_r2"), src, eff)
        ligne("M3", "erreur relative médiane", o.get("m3_erreur_relative_mediane"), "≤ 0.5",
              o.get("atteint_erreur_relative"), src, eff)  # fmt: skip
    return lignes, absents
