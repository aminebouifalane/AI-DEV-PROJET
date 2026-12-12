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

STATUT_PROPOSE = "Proposé"
STATUT_REJETE = "Rejeté (<\u00a020\u00a0%)"
HORS_DOMAINE_M2 = "hors domaine"
VIDE = "—"
NBSP = "\u00a0"

# Espaces à rendre insécables : milliers, avant une unité, et ponctuation haute française.
_INSECABLES = re.compile(
    r"(?<=\d) (?=\d{3}(?!\d)|(?:%|ms|s|min|Ko|Mo)(?!\w))|(?<=\d min) (?=\d)| (?=[:;!?»%])|(?<=«) "
)


def insecable(texte: str) -> str:
    """Espaces insécables là où une coupure gênerait la lecture : « 672 597 », « 98 % »."""
    return _INSECABLES.sub(NBSP, texte)


def nombre(x: float | None, dec: int = 0) -> str:
    """Nombre au format français (espace des milliers, virgule décimale) ; « — » si absent."""
    return VIDE if x is None or pd.isna(x) else insecable(fr(x, dec))


def pourcent(x: float | None, dec: int = 0) -> str:
    """Valeur déjà en pour cent : 43.87 -> « 43,9 % » (espace insécable) ; « — » si absente."""
    return VIDE if x is None or pd.isna(x) else f"{nombre(x, dec)}{NBSP}%"


def date_fr(iso: str | None) -> str:
    """Date ISO de l'API en date française lisible, à l'heure locale du poste :
    « 12/12/2026 à 20:28 ». « — » si absente, texte d'origine si ce n'est pas une date."""
    if not iso:
        return VIDE
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    return d.astimezone().strftime("%d/%m/%Y à %H:%M")


def md(texte: str) -> str:
    """Échappe les caractères Markdown (noms de colonnes avec _, *, etc.)."""
    for c in "\\`*_[]<>#|$~":
        texte = texte.replace(c, "\\" + c)
    return texte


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


def decisive(d: dict) -> tuple[str, str]:
    """Caractéristique décisive : (libellé français, valeur au format français)."""
    var, val = d["variable"], d["valeur"]
    if var.endswith(("_share", "_ratio")):
        valeur = pct(val)
    else:
        valeur = fr(val, 0 if float(val).is_integer() else 2)
    libelle = LIBELLES.get(var, var)
    return libelle[:1].upper() + libelle[1:], valeur


# ---------------------------------------------------------------- plan en arbre


def _racine(plan: list | dict) -> dict:
    return plan[0]["Plan"] if isinstance(plan, list) else plan["Plan"]


def lignes_plan(plan: list | dict) -> list[dict]:
    """Nœuds du plan en ordre d'affichage : profondeur, texte, lignes estimées et réelles
    (None si le plan n'est pas exécuté), coût total ; le nœud au coût
    propre maximal (coût du nœud moins celui de ses enfants) porte max=True."""
    out: list[dict] = []

    def walk(node: dict, depth: int) -> None:
        kids = node.get("Plans", [])
        own = node["Total Cost"] - sum(k["Total Cost"] for k in kids)
        rel = node.get("Relation Name")
        texte = node["Node Type"] + (f" sur {rel}" if rel else "")
        if node.get("Parent Relationship") == "SubPlan":
            texte += " (SubPlan)"
        reelles = None
        if "Actual Rows" in node:
            reelles = node["Actual Rows"] * node.get("Actual Loops", 1)
        out.append(
            {
                "profondeur": depth,
                "texte": texte,
                "estimees": node["Plan Rows"],
                "reelles": reelles,
                "cout": node["Total Cost"],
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


def temps_mesure_ms(plan: list | dict) -> float | None:
    if isinstance(plan, list) and plan:
        return plan[0].get("Execution Time")
    return plan.get("Execution Time") if isinstance(plan, dict) else None


# ---------------------------------------------------------------- E2 : candidats


def tableau_candidats(reco: dict | None) -> list[dict]:
    """Index vérifiés par HypoPG, avec le statut de L3 (proposé si gain vérifié > 20 %) ; les
    valeurs sont déjà au format français. Index proposé en premier, puis gain décroissant."""
    if not reco:
        return []
    proposes = {p["ddl"] for p in reco.get("proposes", [])}
    verifies = sorted(
        reco.get("verifies", []), key=lambda v: (v["ddl"] not in proposes, -v["gain_pct"])
    )
    rows = []
    for v in verifies:
        m2 = v.get("gain_predit_m2")
        rows.append(
            {
                "Statut": STATUT_PROPOSE if v["ddl"] in proposes else STATUT_REJETE,
                "Index": v["ddl"],
                "Gain prédit (M2)": pourcent(m2, 1) if m2 is not None else HORS_DOMAINE_M2,
                "Gain vérifié (HypoPG)": pourcent(v["gain_pct"], 1),
                "Coût avant": nombre(v["cout_avant"]),
                "Coût après": nombre(v["cout_apres"]),
            }
        )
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
        return VIDE


def _eff(m: dict, cle: str) -> str:
    e = m.get("effectifs", {})
    return " / ".join(nombre(e.get(p, {}).get(cle)) for p in ("entrainement", "mis_de_cote"))


def metriques_modeles(dossier: Path = RESULTS) -> tuple[list[dict], list[str]]:
    """Lignes du tableau de la page « Modèles » (sur les 6 gabarits mis de côté) et fichiers
    absents. Les valeurs sont lues telles quelles dans results/m*_metrics.json."""
    lignes: list[dict] = []
    absents: list[str] = []

    def ligne(modele, indicateur, valeur, seuil, atteint, source, eff):
        lignes.append(
            {
                "Modèle": modele,
                "Indicateur": indicateur,
                "Valeur": valeur,
                "Objectif": seuil.replace(".", ","),
                "Atteint": {True: "oui", False: "non", None: VIDE}[atteint],
                "Entraînement / test": eff,
                "Fichier": source,
                "Date du fichier": _date(source.split("_")[0], dossier),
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
        ligne("M1-est", "F1 macro", o.get("m1_est"), VIDE, None, src, eff)
        ligne("Règles (sans modèle)", "F1 macro", o.get("regles"), VIDE, None, src, eff)
    m2 = _lire("m2", dossier)
    if m2 is None:
        absents.append("m2_metrics.json")
    else:
        o = m2.get("objectif_L1", {})
        eff = _eff(m2, "paires")
        src = "m2_metrics.json"
        ligne("M2", "Meilleur index retrouvé (top-1)", o.get("m2_top1"), "≥ 0.7",
              o.get("atteint_top1"), src, eff)  # fmt: skip
        ligne("M2", "Corrélation de Spearman", o.get("m2_spearman_global"), "≥ 0.7",
              o.get("atteint_spearman"), src, eff)  # fmt: skip
    m3 = _lire("m3", dossier)
    if m3 is None:
        absents.append("m3_metrics.json")
    else:
        o = m3.get("objectif_L1", {})
        eff = _eff(m3, "plans")
        src = "m3_metrics.json"
        ligne("M3", "R² sur log10(temps)", o.get("m3_r2"), "≥ 0.7", o.get("atteint_r2"), src, eff)
        ligne("M3", "Erreur relative médiane", o.get("m3_erreur_relative_mediane"), "≤ 0.5",
              o.get("atteint_erreur_relative"), src, eff)  # fmt: skip
    return lignes, absents


# ---------------------------------------------------------------- E1

# Nombre de requêtes demandées à l'API pour E1 : son maximum, pour compter toutes les requêtes
# suivies et non les 10 premières.
N_REQUETES = 50
SAISIE_LIBRE = "Saisie libre"


def nom_court(r: dict) -> str:
    return r.get("query_name") or str(r["queryid"])


def tableau_e1(reqs: list[dict]) -> pd.DataFrame:
    """Tableau de E1 : valeurs numériques (triables), mises en forme par style_e1."""
    return pd.DataFrame(
        {
            "#": range(1, len(reqs) + 1),
            "Requête": [nom_court(r) for r in reqs],
            "Part du temps": [(r.get("part_temps_total") or 0) * 100 for r in reqs],
            "Moyen (ms)": [r["mean_exec_time"] for r in reqs],
            "Total (s)": [r["total_exec_time"] / 1000 for r in reqs],
            "Appels": [r["calls"] for r in reqs],
            "Cause estimée": [
                cause_fr(r["cause_estimee"]) if r.get("cause_estimee") else "non calculée"
                for r in reqs
            ],
            "Confiance": pd.Series(
                [None if r.get("confiance") is None else r["confiance"] * 100 for r in reqs],
                dtype="float64",
            ),
            "SQL": [" ".join(r["query"].split())[:200] for r in reqs],
        }
    )


def style_e1(df: pd.DataFrame):
    """Nombres au format français ; les colonnes restent numériques, donc triables et alignées
    à droite par st.dataframe (les formats de column_config ne connaissent pas la virgule)."""
    return df.style.format(
        {
            "Part du temps": lambda x: pourcent(x, 1),
            "Moyen (ms)": lambda x: nombre(x, 1),
            "Total (s)": lambda x: nombre(x, 1),
            "Appels": nombre,
            "Confiance": pourcent,
        }
    )


def resume_e1(reqs: list[dict]) -> list[tuple[str, str, str]]:
    """Cartes de E1 : (libellé, valeur, précision). Une cause non calculée n'est comptée ni
    comme saine ni comme à examiner : elle est signalée à part."""
    n = len(reqs)
    causes = [r.get("cause_estimee") for r in reqs]
    inconnues = causes.count(None)
    a_examiner = n - inconnues - causes.count("saine")
    note = "cause estimée autre que « requête saine »"
    if inconnues:
        note += f", {inconnues} non calculée" + ("s" if inconnues > 1 else "")
    lourde = max(reqs, key=lambda r: r.get("part_temps_total") or 0)
    return [
        ("Requêtes suivies", nombre(n),
         f"les {n} plus coûteuses" if n >= N_REQUETES else "dans pg_stat_statements"),
        ("À examiner", nombre(a_examiner), note),
        ("Temps total", duree(sum(r["total_exec_time"] for r in reqs)),
         "cumulé sur les requêtes suivies"),
        ("Part de la plus lourde", pourcent((lourde.get("part_temps_total") or 0) * 100, 1),
         nom_court(lourde)),
    ]  # fmt: skip


def nom_requete(r: dict) -> str:
    return f"{nom_court(r)} · {' '.join(r['query'].split())[:90]}"


# (fond, texte) des lignes du tableau des candidats, par thème (T21 : thème sombre).
COULEURS_CANDIDATS = {
    "clair": {"propose": ("#DCEFD9", "#1E4620"), "rejete": ("#ECEFF3", "#5B6573")},
    "sombre": {"propose": ("#14291F", "#D6F5E5"), "rejete": ("#161B22", "#9AA5B4")},
}
# (fond vide, fond plein, texte sur fond clair, texte sur fond foncé) de la matrice.
COULEURS_MATRICE = {
    # texte noir (et non marine) : seul choix à >= 4,5:1 sur toutes les teintes moyennes
    "clair": ("#F5F7FA", "#1F4E79", "#000000", "#FFFFFF"),
    # gris bleuté : le cyan est réservé aux actions
    "sombre": ("#161B22", "#4A5A70", "#E6EAF0", "#FFFFFF"),
}


def faits_e2(res: dict) -> list[tuple[str, str]]:
    """Les 3 faits à côté du verdict de E2 : cause, confiance, temps mesuré."""
    diag, plan = res["diagnostic"], res["plan"]
    execute = plan.get("execute")
    titre = "Cause prédite (M1)" if execute else "Cause estimée sans exécution (M1-est)"
    conf = diag.get("confiance")
    temps = duree(temps_mesure_ms(plan.get("json", []))) if execute else "requête non exécutée"
    return [
        (titre, cause_fr(diag.get("cause"))),
        ("Confiance", pourcent(conf * 100) if conf is not None else VIDE),
        ("Temps mesuré", temps),
    ]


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
                    {"label": f"{c['id']} · {c['base']} · jeu de test, {groupe}",
                     "sql": c["sql"], "db": c["base"]}
                )  # fmt: skip
    return out


def bilan_objectifs(lignes: list[dict]) -> str:
    """Phrase de tête de la page « Modèles » ; les objectifs manqués y sont nommés."""
    vises = [x for x in lignes if x["Atteint"] in ("oui", "non")]
    if not vises:
        return ""
    manques = [x for x in vises if x["Atteint"] == "non"]
    n = len(vises) - len(manques)
    phrase = f"{n} objectif{'s' if n > 1 else ''} atteint{'s' if n > 1 else ''} sur {len(vises)}."
    if manques:
        par_modele: dict[str, list[str]] = {}
        for x in manques:
            nom = x["Indicateur"].split(" (")[0]
            par_modele.setdefault(x["Modèle"], []).append(nom[:1].lower() + nom[1:])
        noms = " ; ".join(f"{m} ({', '.join(i)})" for m, i in par_modele.items())
        phrase += f" Manqué{'s' if len(manques) > 1 else ''} : {noms}."
    return phrase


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
        f"{b} / {t} ({pct(b / t) if t else VIDE})".replace(" ", NBSP)
        for b, t in zip(bien, total, strict=True)
    ]
    m.index.name = "Cause réelle"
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


def couleurs_matrice(part: float, theme: str = "clair") -> tuple[str, str]:
    """(fond, texte) d'une cellule : intensité = part de la ligne ; texte le plus lisible sur ce
    fond (contraste WCAG calculé). L'effectif reste écrit dans chaque cellule."""
    vide, plein, texte_clair, texte_fonce = COULEURS_MATRICE[theme]
    fond = _melange(vide, plein, part)
    return fond, max((texte_clair, texte_fonce), key=lambda x: contraste(x, fond))
