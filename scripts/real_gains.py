"""T16 : gain de temps réel des index proposés par l'agent sur le jeu de test de T14.

Hors de l'agent, session admin (DB_ADMIN_URL), pg_stat_statements.track = none et
track_utility = off passés à la connexion. La définition de l'indicateur est figée dans
results/real_gains.json (clé « definition », commitée avant la première mesure) ; ce script
la relit sans la modifier.

Pour chaque cas ayant au moins une proposition (results/t14_cas.json) :
  chauffe, t_avant = médiane de 3 EXPLAIN ANALYZE (Execution Time) ;
  puis, un index à la fois : CREATE INDEX t16_NN (durée), contrôle d'usage dans le plan,
  chauffe, t_après = médiane de 3, DROP INDEX dans un finally.
Avant et après : seules les clés primaires sont indexées ; relevé reltuples / relpages
(issue #51 : CREATE INDEX les met à jour sur place, DROP INDEX ne les rétablit pas).

Sorties : results/real_gains.csv, results/real_gains.json (résultats), et le champ
agent.gain_temps_reel_median de results/metrics.json.

    .venv/Scripts/python scripts/real_gains.py              # mesure (≈ 10 min, base requise)
    .venv/Scripts/python scripts/real_gains.py --metrics    # recopie seule dans metrics.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
T14 = RESULTS / "t14_cas.json"
OUT_JSON = RESULTS / "real_gains.json"
OUT_CSV = RESULTS / "real_gains.csv"
METRICS = RESULTS / "metrics.json"

PREFIX = "t16_"
RUNS = 3
STATEMENT_TIMEOUT_S = 120
SEUIL_L1 = 50.0
SEUIL_VRAI_GAIN = 20.0
CAS_SAINS = ("q05s1", "q14s1", "q19s1")
CSV_FIELDS = ["cas", "groupe", "base", "rang", "principal", "index", "gain_hypopg_pct",
              "temps_avant_ms", "temps_apres_ms", "gain_reel_pct", "index_utilise",
              "creation_s", "statut"]  # fmt: skip


def gain_pct(before: float, after: float) -> float:
    return (before - after) / before * 100


def measure_list(t14: list[dict]) -> list[dict]:
    """Cas à mesurer : lents avec proposition, et les 3 cas sains de T14 avec proposition."""
    cases = []
    for c in t14:
        if not c.get("proposes"):
            continue
        if c["groupe"] != "lent" and c["id"] not in CAS_SAINS:
            continue
        props = sorted(c["proposes"], key=lambda p: -p["gain_pct"])  # ordre de l'agent
        cases.append({"id": c["id"], "groupe": c["groupe"], "base": c["base"], "proposes": props})
    return cases


def summarize(rows: list[dict]) -> dict:
    """Médianes de la définition figée ; seules les lignes au statut ok comptent."""
    ok = [r for r in rows if r["statut"] == "ok"]
    lents = [r for r in ok if r["groupe"] == "lent"]
    principal = [r for r in lents if r["principal"]]
    sains = [r for r in ok if r["groupe"] != "lent"]
    med = statistics.median(r["gain_reel_pct"] for r in principal) if principal else None

    def lignes(rs):
        return [{k: r[k] for k in ("cas", "index", "gain_hypopg_pct", "gain_reel_pct")} for r in rs]

    return {
        "indicateur_principal": {
            "cas": len(principal),
            "valeur_pct": None if med is None else round(med, 1),
            "objectif_pct": SEUIL_L1,
            "atteint": None if med is None else med >= SEUIL_L1,
            "detail": lignes(principal),
        },
        "complement_index_lents": {
            "index": len(lents),
            "valeur_pct": round(statistics.median(r["gain_reel_pct"] for r in lents), 1)
            if lents
            else None,
        },
        "complement_cas_sains": {
            "index": len(sains),
            "vrais_gains": sum(r["gain_reel_pct"] > SEUIL_VRAI_GAIN for r in sains),
            "seuil_pct": SEUIL_VRAI_GAIN,
            "detail": lignes(sains),
        },
        "non_mesures": [r["cas"] + " " + r["index"] for r in rows if r["statut"] != "ok"],
    }


def reltuples_diff(before: dict, after: dict) -> list[dict]:
    """Écarts de pg_class (reltuples, relpages) par base et par table, entre deux relevés."""
    out = []
    for db in before:
        b = {r[0]: (r[1], r[2]) for r in before[db]["pg_class"]}
        a = {r[0]: (r[1], r[2]) for r in after[db]["pg_class"]}
        for rel in sorted(set(b) & set(a)):
            if b[rel] != a[rel]:
                out.append({"base": db, "relation": rel, "reltuples_avant": b[rel][0],
                            "reltuples_apres": a[rel][0], "relpages_avant": b[rel][1],
                            "relpages_apres": a[rel][1]})  # fmt: skip
    return out


def update_metrics(metrics: dict, summary: dict, source_sha: str) -> dict:
    p = summary["indicateur_principal"]
    g = metrics["agent"]["gain_temps_reel_median"]
    g.pop("a_mesurer_par", None)
    g.update({
        "valeur": p["valeur_pct"],
        "atteint": p["atteint"],
        "definition": "médiane sur les 4 cas lents avec proposition, premier index de l'agent",
        "cas": p["cas"],
        "complement_8_index_pct": summary["complement_index_lents"]["valeur_pct"],
        "mesure_par": "T16 (scripts/real_gains.py, création réelle hors de l'agent)",
        "source": "results/real_gains.json",
        "sha256": source_sha,
    })  # fmt: skip
    return metrics


def write_outputs(doc: dict, rows: list[dict]) -> None:
    with OUT_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    OUT_JSON.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def refresh_metrics() -> None:
    sys.path.insert(0, str(ROOT))
    from eval import sha256_lf

    doc = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    metrics = json.loads(METRICS.read_text(encoding="utf-8"))
    update_metrics(metrics, doc["resultats"], sha256_lf(OUT_JSON))
    METRICS.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --- mesure (base requise) ----------------------------------------------------------------


def _median_time(conn, sql: str) -> float:
    times = []
    for _ in range(RUNS):
        (p,) = conn.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}").fetchone()
        times.append(float(p[0]["Execution Time"]))
    return statistics.median(times)


def non_pk_indexes(conn) -> list[str]:
    rows = conn.execute(
        "SELECT ci.relname FROM pg_index i JOIN pg_class ci ON ci.oid = i.indexrelid "
        "JOIN pg_namespace n ON n.oid = ci.relnamespace "
        "WHERE n.nspname = 'public' AND NOT i.indisprimary ORDER BY 1"
    ).fetchall()
    return [r[0] for r in rows]


def measure(case: dict, sql: str, conn, counter: list[int]) -> list[dict]:
    from scripts.generate_d2 import uses_index

    conn.execute(f"EXPLAIN (ANALYZE, FORMAT JSON) {sql}")  # chauffe
    t_before = _median_time(conn, sql)
    print(f"  {case['id']} : avant {t_before:.1f} ms", flush=True)
    rows = []
    for rank, prop in enumerate(case["proposes"], 1):
        counter[0] += 1
        name = f"{PREFIX}{counter[0]:02d}"
        row = {"cas": case["id"], "groupe": case["groupe"], "base": case["base"], "rang": rank,
               "principal": rank == 1, "index": f"{prop['table']} ({', '.join(prop['colonnes'])})",
               "gain_hypopg_pct": round(prop["gain_pct"], 1), "temps_avant_ms": round(t_before, 3),
               "temps_apres_ms": None, "gain_reel_pct": None, "index_utilise": None,
               "creation_s": None, "statut": "ok"}  # fmt: skip
        try:
            start = time.perf_counter()
            conn.execute(f"CREATE INDEX {name} ON {prop['table']} ({', '.join(prop['colonnes'])})")
            row["creation_s"] = round(time.perf_counter() - start, 2)
            (est,) = conn.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchone()
            row["index_utilise"] = uses_index(est, name)
            conn.execute(f"EXPLAIN (ANALYZE, FORMAT JSON) {sql}")  # chauffe avec l'index
            t_after = _median_time(conn, sql)
            row["temps_apres_ms"] = round(t_after, 3)
            row["gain_reel_pct"] = round(gain_pct(t_before, t_after), 1)
        except Exception as e:  # noqa: BLE001 - rapporté dans le statut, l'index est supprimé
            row["statut"] = f"{type(e).__name__}: {e}".strip()[:200]
        finally:
            conn.execute(f"DROP INDEX IF EXISTS {name}")
        print(f"    {row['index']} : création {row['creation_s']} s, après "
              f"{row['temps_apres_ms']} ms, gain {row['gain_reel_pct']} % "
              f"(HypoPG {row['gain_hypopg_pct']} %), utilisé {row['index_utilise']}, "
              f"{row['statut']}", flush=True)  # fmt: skip
        rows.append(row)
    return rows


def run() -> int:
    import psycopg
    from dotenv import load_dotenv
    from psycopg.conninfo import make_conninfo

    sys.path.insert(0, str(ROOT))
    from eval import load_cases, sha256_lf
    from scripts.run_agent import snapshot

    load_dotenv(ROOT / ".env")
    admin_url = os.environ["DB_ADMIN_URL"]
    opts = (
        "-c pg_stat_statements.track=none -c pg_stat_statements.track_utility=off "
        f"-c statement_timeout={STATEMENT_TIMEOUT_S}s"
    )

    def admin(db: str):
        return psycopg.connect(make_conninfo(admin_url, dbname=db, options=opts), autocommit=True)

    doc = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    definition = doc["definition"]  # figée, recopiée telle quelle
    sql_of = {c["id"]: c["sql"] for c in load_cases()}
    cases = measure_list(json.loads(T14.read_text(encoding="utf-8")))
    dbs = sorted({c["base"] for c in cases})

    before, pk_before = {}, {}
    for db in dbs:
        with admin(db) as c:
            for name in non_pk_indexes(c):  # reste d'une exécution interrompue
                if name.startswith(PREFIX):
                    c.execute(f"DROP INDEX IF EXISTS {name}")
            pk_before[db] = non_pk_indexes(c)
            before[db] = snapshot(c)
    if any(pk_before.values()):
        print(f"Index hors clés primaires présents avant mesure : {pk_before}", file=sys.stderr)
        return 1

    t0, rows, counter = time.perf_counter(), [], [0]
    for case in cases:
        with admin(case["base"]) as conn:
            rows += measure(case, sql_of[case["id"]], conn, counter)

    after, pk_after = {}, {}
    for db in dbs:
        with admin(db) as c:
            pk_after[db] = non_pk_indexes(c)
            after[db] = snapshot(c)

    doc = {
        "description": doc["description"],
        "definition": definition,
        "resultats": summarize(rows),
        "q20": {
            "index_attendu": "lineitem (l_partkey)",
            "propose": False,
            "raison": "absent du top 3 de M2 (supplier (s_suppkey, s_name), supplier "
            "(s_nationkey, s_name), part (p_name), tous à 0 % HypoPG) : jamais vérifié, "
            "aucune proposition ; non mesuré (hors indicateur)",
        },
        "controles": {
            "index_hors_cles_primaires_avant": pk_before,
            "index_hors_cles_primaires_apres": pk_after,
            "base_remise_a_l_etat_initial_index": not any(pk_after.values()),
            "index_avant_apres_identiques": all(
                before[db]["index"] == after[db]["index"] for db in dbs
            ),
            "pg_stat_statements_identique": all(
                before[db]["pg_stat_statements"] == after[db]["pg_stat_statements"] for db in dbs
            ),
            "issue_51_pg_class_modifie": reltuples_diff(before, after),
        },
        "source_t14": {"fichier": "results/t14_cas.json", "sha256": sha256_lf(T14)},
        "duree_mesure_s": round(time.perf_counter() - t0, 1),
    }
    write_outputs(doc, rows)
    refresh_metrics()
    print(json.dumps(doc["resultats"], ensure_ascii=False, indent=2))
    print(json.dumps(doc["controles"], ensure_ascii=False, indent=2))
    return 0 if not any(pk_after.values()) else 1


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--metrics", action="store_true", help="recopie seule dans metrics.json")
    args = ap.parse_args()
    if args.metrics:
        refresh_metrics()
        return 0
    return run()


if __name__ == "__main__":
    sys.exit(main())
