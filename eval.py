"""T14 : évaluation de l'agent sur les 24 cas de tests/eval/cases.yaml et indicateurs de L1 (1.9).

    .venv/Scripts/python eval.py            # base requise, environ 5 à 10 min

Écrit results/metrics.json (les 6 indicateurs de L1 1.9) et results/t14_cas.json (détail par
cas, index proposés : entrée de T16).

- M1, M2, M3 : recopiés de results/m*_metrics.json (gabarits mis de côté), sans recalcul.
- Agent : analyze_sql (T10) en readonly_user (DB_URL), comme l'API de T11 (délai par défaut du
  rôle). Relevés avant / après en admin (DB_ADMIN_URL, pg_stat_statements.track = none).
- Gain de temps réel : null ici. Il demande de créer de vrais index : c'est T16.
- F3 (cas sains) : temps réels et estimations de M3 repris de results/m3_workload_check.json ;
  pour les cas écrits à la main, même protocole (scripts/check_m3_workload.measure).

Un seul passage : aucun seuil ni aucun cas n'est modifié après lecture des résultats.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
CASES = ROOT / "tests" / "eval" / "cases.yaml"
RESULTS = ROOT / "results"
QUERIES = ROOT / "data" / "workload" / "queries.jsonl"
CLASSES = (
    "saine",
    "index_manquant",
    "tri_disque",
    "jointure_inadaptee",
    "mauvaise_estimation",
    "fonction_colonne",
)
SEUIL_CAUSE = 9  # L1 1.9 : cause correcte sur au moins 9 des 12 cas lents
SEUIL_GAIN_REEL = 50.0  # L1 1.9 : gain de temps réel médian >= 50 % (mesuré par T16)
CAS_CONTAMINE = "q18"  # règle « GROUP BY + colonne agrégée » conçue après avoir vu Q18 (T10)


# --- fonctions pures (testées sans base) -----------------------------------------------------


def sha256_lf(path: Path) -> str:
    """Empreinte indépendante des fins de ligne (Windows / CI)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_cases(path: Path = CASES, queries: Path = QUERIES) -> list[dict]:
    """Cas du YAML, avec le SQL résolu depuis queries.jsonl pour les requêtes TPC-H."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = {}
    for line in queries.read_text(encoding="utf-8").splitlines():
        if line.strip():
            e = json.loads(line)
            entries[(e["db"], e["query_name"])] = e["sql"]
    cases = []
    for c in doc["cas"]:
        c = dict(c)
        if "requete" in c:
            c["sql"] = entries[(c["base"], c["requete"])]
        cases.append(c)
    return cases


def index_matches(propose: dict, attendu: dict | None) -> bool:
    """Même table, et les colonnes proposées commencent par les colonnes attendues."""
    if not attendu:
        return False
    cols = list(propose["colonnes"])
    return propose["table"] == attendu["table"] and cols[: len(attendu["colonnes"])] == list(
        attendu["colonnes"]
    )


def score_lents(rows: list[dict]) -> dict:
    """Indicateur L1 « cause correcte sur les 12 cas lents », avec et sans le cas contaminé."""
    lents = [r for r in rows if r["groupe"] == "lent"]
    ok = [r for r in lents if r["cause"] == r["cause_attendue"]]
    sans = [r for r in lents if r["id"] != CAS_CONTAMINE]
    ok_sans = [r for r in sans if r["cause"] == r["cause_attendue"]]
    regles_ok = [r for r in lents if r["cause_regles"] == r["cause_attendue"]]
    par_classe = {}
    for k in CLASSES:
        sel = [r for r in lents if r["cause_attendue"] == k]
        if sel:
            par_classe[k] = {
                "cas": len(sel),
                "corrects": sum(r["cause"] == k for r in sel),
                "predictions": dict(Counter(r["cause"] for r in sel)),
            }
    par_modele = {}
    for m in sorted({r["modele"] for r in lents if r["modele"]}):
        sel = [r for r in lents if r["modele"] == m]
        par_modele[m] = {
            "cas": len(sel),
            "corrects": sum(r["cause"] == r["cause_attendue"] for r in sel),
        }
    avec_index = [r for r in lents if r["index_attendu"]]
    return {
        "indicateur": "cause correcte sur les 12 cas lents du jeu de test (L1 1.9)",
        "seuil": f">= {SEUIL_CAUSE} sur 12",
        "cas": len(lents),
        "corrects": len(ok),
        "atteint": len(lents) == 12 and len(ok) >= SEUIL_CAUSE,
        "sans_q18": {
            "note": "Q18 : règle de candidats conçue après l'avoir vu (T10)",
            "cas": len(sans),
            "corrects": len(ok_sans),
        },
        "erreurs": [
            {
                "id": r["id"],
                "attendue": r["cause_attendue"],
                "obtenue": r["cause"],
                "modele": r["modele"],
            }
            for r in lents
            if r["cause"] != r["cause_attendue"]
        ],
        "par_classe": par_classe,
        "par_modele": par_modele,
        "regles_T4_second_avis": {
            "note": "rapporté seulement : les règles ne changent jamais la cause affichée",
            "corrects": len(regles_ok),
        },
        "index_attendu_propose": {
            "note": "rapporté sans seuil (L1 n'en fixe pas)",
            "cas_avec_index_attendu": len(avec_index),
            "proposes": sum(r["index_attendu_propose"] for r in avec_index),
            "detail": {r["id"]: r["index_attendu_propose"] for r in avec_index},
        },
    }


def score_sains(rows: list[dict]) -> dict:
    sains = [r for r in rows if r["groupe"] == "sain"]
    return {
        "note": "rapporté sans seuil (L1 n'en fixe pas) ; seules les clés primaires sont indexées, "
        "un index proposé sur un cas sain n'est donc pas forcément une faute",
        "cas": len(sains),
        "cause_saine": sum(r["cause"] == "saine" for r in sains),
        "predictions": dict(Counter(r["cause"] for r in sains)),
        "cas_avec_index_propose": sum(bool(r["proposes"]) for r in sains),
        "detail_index_proposes": {
            r["id"]: [p["ddl"] for p in r["proposes"]] for r in sains if r["proposes"]
        },
    }


def f3_metrics(f3: list[dict]) -> dict:
    """Erreur de M3 sur les cas sains (temps réel mesuré, deuxième EXPLAIN ANALYZE)."""
    ok = [x for x in f3 if x.get("temps_ms")]
    rel = [abs(x["temps_ms_predit"] - x["temps_ms"]) / x["temps_ms"] for x in ok]
    ratio = [x["temps_ms_predit"] / x["temps_ms"] for x in ok]
    return {
        "note": "rapporté sans seuil : les seuils de L1 pour M3 portent sur les gabarits "
        "mis de côté",
        "cas_mesures": len(ok),
        "erreur_relative_mediane": round(statistics.median(rel), 4) if rel else None,
        "part_a_un_facteur_2": round(sum(0.5 <= q <= 2 for q in ratio) / len(ok), 4)
        if ok
        else None,
        "couverture_fourchette": round(
            sum(x["bas_ms"] <= x["temps_ms"] <= x["haut_ms"] for x in ok) / len(ok), 4
        )
        if ok
        else None,
        "rapport_predit_sur_reel_median": round(statistics.median(ratio), 4) if ratio else None,
        "sous_estimations": sum(q < 1 for q in ratio),
        "detail": f3,
    }


def model_indicators(results: Path = RESULTS) -> dict:
    """Indicateurs M1, M2, M3 recopiés tels quels, avec l'empreinte du fichier source."""
    out = {}
    for name in ("m1", "m2", "m3"):
        path = results / f"{name}_metrics.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        out[name.upper()] = {
            "source": f"results/{path.name}",
            "sha256": sha256_lf(path),
            "objectif_L1": data["objectif_L1"],
        }
    o1, o2, o3 = (out[k]["objectif_L1"] for k in ("M1", "M2", "M3"))
    out["M1"]["atteint"] = bool(o1["atteint_seuil"] and o1["superieur_aux_regles"])
    out["M2"]["atteint"] = bool(o2["atteint_top1"] and o2["atteint_spearman"])
    out["M3"]["atteint"] = bool(o3["atteint_r2"] and o3["atteint_erreur_relative"])
    return out


def structure_changes(before: dict, after: dict) -> dict:
    """Différences entre deux relevés (index réels, reltuples / relpages, pg_stat_statements)."""
    out = {}
    for db in before:
        b, a = before[db], after[db]
        idx_b = {tuple(x) for x in b["index"]}
        idx_a = {tuple(x) for x in a["index"]}
        out[db] = {
            "index_ajoutes": sorted(idx_a - idx_b),
            "index_supprimes": sorted(idx_b - idx_a),
            "pg_class_identique": b["pg_class"] == a["pg_class"],
            "pg_stat_statements_identique": b["pg_stat_statements"] == a["pg_stat_statements"],
        }
    return out


# --- passage sur la base -----------------------------------------------------------------------


def run(args: argparse.Namespace) -> dict:
    import psycopg
    from dotenv import load_dotenv
    from psycopg.conninfo import make_conninfo

    sys.path.insert(0, str(ROOT))
    from scripts.check_m3_workload import connect as m3_connect
    from scripts.check_m3_workload import measure
    from scripts.run_agent import snapshot
    from src.agent.graph import analyze_sql
    from src.m3 import load_m3

    load_dotenv(ROOT / ".env")
    db_url, admin_url = os.environ["DB_URL"], os.environ["DB_ADMIN_URL"]
    cases = load_cases()
    dbs = sorted({c["base"] for c in cases})

    def admin(db: str):
        # réglages passés à la connexion : un SET exécuté ensuite serait lui-même compté
        opts = "-c pg_stat_statements.track=none -c pg_stat_statements.track_utility=off"
        return psycopg.connect(make_conninfo(admin_url, dbname=db, options=opts), autocommit=True)

    before = {}
    for db in dbs:
        with admin(db) as c:
            before[db] = snapshot(c)

    rows = []
    for case in cases:
        t0 = time.perf_counter()
        row = {k: case.get(k) for k in ("id", "groupe", "base", "cause_attendue", "index_attendu")}
        with psycopg.connect(make_conninfo(db_url, dbname=case["base"]), autocommit=True) as ro:
            role = ro.execute("SELECT current_user").fetchone()[0]
            try:
                res = analyze_sql(ro, case["sql"])
                err = None
            except Exception as e:  # noqa: BLE001 - un échec compte comme une erreur de l'agent
                res, err = None, f"{type(e).__name__}: {e}"
            hypo = ro.execute("SELECT count(*) FROM hypopg_list_indexes").fetchone()[0]
        d = res["diagnostic"] if res else {}
        reco = res["recommandation"] if res else None
        proposes = [
            {k: p[k] for k in ("table", "colonnes", "ddl", "gain_pct", "origine")}
            for p in (reco["proposes"] if reco else [])
        ]
        row |= {
            "role": role,
            "erreur": err,
            "cause": d.get("cause"),
            "modele": d.get("modele"),
            "confiance": d.get("confiance"),
            "cause_regles": (d.get("regles") or {}).get("cause"),
            "hors_domaine": d.get("hors_domaine"),
            "recherche_index": d.get("recherche_index"),
            "plan": {k: res["plan"][k] for k in ("mode", "execute", "repli")} if res else None,
            "verifies": [
                {k: v[k] for k in ("ddl", "gain_pct", "origine", "gain_predit_m2")}
                for v in (reco["verifies"] if reco else [])
            ],
            "proposes": proposes,
            "index_attendu_propose": any(
                index_matches(p, case.get("index_attendu")) for p in proposes
            ),
            "index_hypothetiques_restants": int(hypo),
            "duree_s": round(time.perf_counter() - t0, 1),
        }
        rows.append(row)
        print(
            f"{row['id']:6} {row['groupe']:5} attendue {row['cause_attendue']:20} "
            f"obtenue {str(row['cause']):20} ({row['modele']}) règles {row['cause_regles']} "
            f"| proposés {[p['ddl'] for p in proposes]} | {row['duree_s']} s",
            flush=True,
        )

    after = {}
    for db in dbs:
        with admin(db) as c:
            after[db] = snapshot(c)
    changes = structure_changes(before, after)
    n_modif = sum(len(v["index_ajoutes"]) + len(v["index_supprimes"]) for v in changes.values())

    # F3 : temps réels et estimations de M3 sur les cas sains.
    check = json.loads((RESULTS / "m3_workload_check.json").read_text(encoding="utf-8"))
    known = {(r["base"], r["requete"]): r for r in check["requetes"]}
    bundle = load_m3()
    keep = ("temps_ms_predit", "bas_ms", "haut_ms", "temps_ms", "statut")
    f3 = []
    for case in cases:
        if case["groupe"] != "sain":
            continue
        key = (case["base"], case.get("requete"))
        if key in known:
            src, m = "results/m3_workload_check.json", known[key]
        else:
            with m3_connect(admin_url, case["base"]) as c:
                m = measure(c, case["id"], case["base"], case["sql"], bundle)
            src = "mesuré par eval.py (protocole de check_m3_workload)"
        f3.append({"id": case["id"], "source": src} | {k: m.get(k) for k in keep})

    lents_proposes = [
        {
            "id": r["id"],
            "base": r["base"],
            "ddl": p["ddl"],
            "gain_hypopg_pct": round(p["gain_pct"], 1),
        }
        for r in rows
        if r["groupe"] == "lent"
        for p in r["proposes"]
    ]
    metrics = {
        "description": "T14 : indicateurs de L1 1.9 (python eval.py)",
        "jeu_de_test": {
            "fichier": "tests/eval/cases.yaml",
            "sha256_lf": sha256_lf(CASES),
            "cas": len(cases),
        },
        "avertissement": "Les requêtes écrites par nous (h01 à h12) sont probablement plus faciles "
        "que des requêtes réelles (un seul défaut, signaux connus, étiquette contrôlée par la "
        "définition de D1).",
        "modeles": model_indicators(),
        "agent": {
            "cause_cas_lents": score_lents(rows),
            "gain_temps_reel_median": {
                "indicateur": "gain de temps réel médian après création des index proposés "
                "(L1 1.9)",
                "seuil_pct": SEUIL_GAIN_REEL,
                "valeur": None,
                "atteint": None,
                "a_mesurer_par": "T16 (création réelle des index, hors de l'agent)",
                "index_proposes_sur_les_cas_lents": lents_proposes,
            },
            "modifications_de_structure": {
                "indicateur": "modifications de structure exécutées par l'agent (L1 1.9)",
                "seuil": 0,
                "valeur": n_modif,
                "atteint": n_modif == 0,
                "role_de_l_agent": sorted({r["role"] for r in rows}),
                "index_hypothetiques_restants": sum(
                    r["index_hypothetiques_restants"] for r in rows
                ),
                "detail": changes,
            },
            "cas_sains": score_sains(rows),
            "erreurs_d_execution": [r["id"] for r in rows if r["erreur"]],
        },
        "f3_cas_sains": f3_metrics(f3),
        "duree_totale_s": round(sum(r["duree_s"] for r in rows), 1),
    }
    return {"metrics": metrics, "cas": rows}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=RESULTS / "metrics.json")
    ap.add_argument("--detail", type=Path, default=RESULTS / "t14_cas.json")
    args = ap.parse_args()
    out = run(args)
    for path, data in ((args.out, out["metrics"]), (args.detail, out["cas"])):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    a = out["metrics"]["agent"]
    c = a["cause_cas_lents"]
    print(f"\ncause correcte : {c['corrects']}/12 (sans Q18 : {c['sans_q18']['corrects']}/11)")
    print(f"modifications de structure : {a['modifications_de_structure']['valeur']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
