"""T12 : mise en forme des réponses de l'API pour les écrans (fonctions pures, testées sans
Streamlit). Les libellés des causes et des caractéristiques viennent des gabarits de T10
(src/agent/explain.py, module sans accès à la base)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import yaml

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


# ---------------------------------------------------------------- T20 : finition de l'interface
# Couleurs du diaporama. Une couleur ne porte jamais seule un sens : chaque fond coloré
# double un texte (statut, « Atteint » / « Manqué », effectif écrit dans la cellule).
MARINE = "#0E2A47"
BLEU = "#1F4E79"
FOND = "#F5F7FA"

# Les 5 nœuds du graphe LangGraph de T10 (src/agent/graph.py), dans l'ordre d'exécution.
ETAPES_AGENT = (
    "Obtenir le plan (EXPLAIN ANALYZE, repli sur EXPLAIN seul si délai dépassé)",
    "Diagnostiquer la cause (M1, ou M1-est sans exécution)",
    "Classer les index candidats (M2)",
    "Vérifier les 3 meilleurs avec HypoPG (index hypothétiques)",
    "Rédiger l'explication en français (gabarits)",
)
SAISIE_LIBRE = "Saisie libre"


def cause_confiance(cause: str | None, confiance: float | None, libelle: str = "") -> str:
    """Cause en texte clair pour le tableau de E1 : « jointure inadaptée (93 %) »."""
    if cause is None:
        return f"non calculée : {libelle}" if libelle else "non calculée"
    return cause_fr(cause) + (f" ({pct(confiance)})" if confiance is not None else "")


def tableau_e1(reqs: list[dict]) -> pd.DataFrame:
    """Tableau de E1 (valeurs numériques, triables ; format fixé par column_config)."""
    return pd.DataFrame(
        {
            "Rang": list(range(1, len(reqs) + 1)),
            "Requête": [
                (f"{r['query_name']} · " if r.get("query_name") else "")
                + " ".join(r["query"].split())[:80]
                for r in reqs
            ],
            "Part du temps": [(r.get("part_temps_total") or 0) * 100 for r in reqs],
            "Cause estimée (M1-est)": [
                cause_confiance(r.get("cause_estimee"), r.get("confiance"), r.get("libelle", ""))
                for r in reqs
            ],
            "Appels": [r["calls"] for r in reqs],
            "Moyen (ms)": [r["mean_exec_time"] for r in reqs],
            "Total (s)": [r["total_exec_time"] / 1000 for r in reqs],
        }
    )


def nom_requete(r: dict) -> str:
    nom = r.get("query_name") or f"queryid {r['queryid']}"
    return f"{nom} · {' '.join(r['query'].split())[:60]}"


# (fond, texte) des lignes du tableau des candidats, par thème (T21 : thème sombre).
COULEURS_CANDIDATS = {
    "clair": {"propose": ("#DCEFD9", "#1E4620"), "rejete": ("#ECEFF3", "#5B6573")},
    "sombre": {"propose": ("#14532D", "#DCFCE7"), "rejete": ("#111A2E", "#B4C0D0")},
}
# (fond vide, fond plein, texte sur fond clair, texte sur fond foncé) de la matrice.
COULEURS_MATRICE = {
    # texte noir (et non marine) : seul choix à >= 4,5:1 sur toutes les teintes moyennes
    "clair": (FOND, BLEU, "#000000", "#FFFFFF"),
    "sombre": ("#111A2E", "#0E7490", "#F1F5F9", "#FFFFFF"),
}


def style_candidats(df: pd.DataFrame, theme: str = "clair"):
    """Ligne proposée sur fond vert, lignes rejetées en gris ; le statut reste écrit."""
    c = COULEURS_CANDIDATS[theme]

    def ligne(row: pd.Series) -> list[str]:
        if row["Statut"] == STATUT_PROPOSE:
            fond, texte = c["propose"]
            css = f"background-color: {fond}; color: {texte}; font-weight: 600"
        else:
            fond, texte = c["rejete"]
            css = f"background-color: {fond}; color: {texte}"
        return [css] * len(row)

    return df.style.apply(ligne, axis=1)


def bandeau_e2(res: dict) -> list[tuple[str, str]]:
    """Les 3 métriques de E2 : (libellé, valeur). Le libellé porte la précision utile."""
    diag, plan = res["diagnostic"], res["plan"]
    execute = plan.get("execute")
    titre = "Cause prédite (M1)" if execute else "Cause estimée sans exécution (M1-est)"
    if diag.get("confiance") is not None:
        titre += f" · confiance {pct(diag['confiance'])}"
    out = [(titre, cause_fr(diag.get("cause")))]

    reco = res.get("recommandation")
    if not diag.get("recherche_index"):
        out.append(("Gain HypoPG · sans recherche d'index", "sans objet"))
    else:
        gains = [v["gain_pct"] for v in (reco or {}).get("verifies", [])]
        propose = bool((reco or {}).get("proposes"))
        quoi = "index proposé" if propose else "aucun index proposé"
        valeur = f"{fr(max(gains), 1)} %" if gains else "aucun candidat"
        out.append((f"Gain HypoPG · {quoi}", valeur))

    if execute:
        out.append(("Temps mesuré (EXPLAIN ANALYZE)", duree(temps_mesure_ms(plan.get("json", [])))))
    else:
        out.append(("Temps mesuré · plan estimé seul", "non exécutée"))
    return out


def exemples_e3(root: Path = ROOT) -> list[dict]:
    """Requêtes d'exemple de E3 : charge TPC-H (data/workload/queries.jsonl) puis cas écrits
    du jeu de test (tests/eval/cases.yaml ; les cas qui renvoient à une requête TPC-H y sont
    déjà). Chaque élément : {"label", "sql", "db"}."""
    out: list[dict] = []
    p = root / "data" / "workload" / "queries.jsonl"
    if p.exists():
        for ligne in p.read_text(encoding="utf-8").splitlines():
            if ligne.strip():
                q = json.loads(ligne)
                out.append(
                    {"label": f"{q['query_name']} · {q['db']} · charge TPC-H",
                     "sql": q["sql"], "db": q["db"]}
                )  # fmt: skip
    p = root / "tests" / "eval" / "cases.yaml"
    if p.exists():
        for c in (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("cas", []):
            if c.get("sql"):
                groupe = "cas lent" if c.get("groupe") == "lent" else "cas sain"
                out.append(
                    {"label": f"{c['id']} · {c['base']} · jeu de test T14, {groupe}",
                     "sql": c["sql"], "db": c["base"]}
                )  # fmt: skip
    return out


def objectifs_l1(lignes: list[dict]) -> list[dict]:
    """Cartes de la page « Modèles » : uniquement les lignes qui ont un objectif chiffré de L1
    (colonne « Atteint » à oui ou non). Valeur au format français."""
    cartes = []
    for x in lignes:
        if x["Atteint"] not in ("oui", "non"):
            continue
        v = x["Valeur"]
        cartes.append(
            {
                "modele": x["Modèle"],
                "indicateur": x["Indicateur (gabarits mis de côté)"],
                "valeur": fr(v, 3) if isinstance(v, int | float) else str(v),
                "objectif": x["Objectif L1"].replace("0.", "0,"),
                "atteint": x["Atteint"] == "oui",
            }
        )
    return cartes


def matrice_confusion(path: Path = RESULTS / "m1_confusion.csv", methode: str = "M1"):
    """Matrice de confusion (lignes = cause réelle, colonnes = cause prédite) lue dans le CSV
    versionné, avec une colonne « Bien classés » écrite. None si le fichier manque."""
    try:
        df = pd.read_csv(path, comment="#")
    except OSError:
        return None
    df = df[df["methode"] == methode]
    if df.empty:
        return None
    ordre = [c for c in CAUSES if c in set(df["vraie"]) | set(df["predite"])]
    m = df.pivot_table(index="vraie", columns="predite", values="n", aggfunc="sum", fill_value=0)
    m = m.reindex(index=ordre, columns=ordre, fill_value=0).astype(int)
    total = m.sum(axis=1)
    bien = pd.Series([m.loc[c, c] for c in ordre], index=ordre)
    m.index = [cause_fr(c) for c in ordre]
    m.columns = [cause_fr(c) for c in ordre]
    m["Bien classés"] = [
        f"{b} / {t} ({pct(b / t) if t else '–'})" for b, t in zip(bien, total, strict=True)
    ]
    m.index.name = "cause réelle ↓ / prédite →"
    return m


def _lineaire(c: int) -> float:
    x = c / 255
    return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4


def luminance(hexa: str) -> float:
    r, g, b = (int(hexa[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lineaire(r) + 0.7152 * _lineaire(g) + 0.0722 * _lineaire(b)


def contraste(a: str, b: str) -> float:
    """Rapport de contraste WCAG entre deux couleurs #RRGGBB (de 1 à 21)."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _melange(a: str, b: str, t: float) -> str:
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb, strict=True))


def style_matrice(m: pd.DataFrame, theme: str = "clair"):
    """Fond calculé à la main (sans matplotlib) : intensité = part de la ligne, du fond vide
    au fond plein ; texte lisible sur chaque fond. L'effectif reste écrit dans chaque cellule."""
    vide, plein, texte_clair, texte_fonce = COULEURS_MATRICE[theme]
    causes = [c for c in m.columns if c != "Bien classés"]

    def ligne(row: pd.Series) -> list[str]:
        total = sum(row[c] for c in causes) or 1
        out = []
        for c in row.index:
            if c not in causes:
                out.append("font-weight: 600")
                continue
            fond = _melange(vide, plein, row[c] / total)
            # texte le plus lisible sur ce fond (contraste WCAG calculé)
            texte = max((texte_clair, texte_fonce), key=lambda x: contraste(x, fond))
            gras = "; font-weight: 700" if c == row.name else ""
            out.append(f"background-color: {fond}; color: {texte}{gras}")
        return out

    return m.style.apply(ligne, axis=1)
