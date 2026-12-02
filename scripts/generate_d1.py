"""T5 : génère le jeu D1 (plans PostgreSQL étiquetés par le défaut introduit).

Pour chaque case (gabarit, facteur d'échelle, classe), une session dédiée :
  - réglages passés au démarrage de la connexion (options -c, aucune instruction SET qui
    serait elle-même enregistrée) : pg_stat_statements.track = none, track_utility = off,
    statement_timeout = 60 s par requête, work_mem = 64MB ;
  - BEGIN ; création des index « sains » du gabarit (sauf ceux que le défaut retire) ;
    défaut appliqué (SET LOCAL ; pour mauvaise_estimation, faux n_distinct puis ANALYZE) ;
  - pour chaque tirage de constantes : EXPLAIN (FORMAT JSON) puis
    EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ; le plan obtenu est contrôlé : il est gardé
    seulement si son défaut y est visible (et, pour « saine », si aucun défaut n'apparaît) ;
  - ROLLBACK : index et statistiques reviennent à l'état initial.
Avant et après le passage, le script relève les index secondaires, pg_stats et
pg_stat_statements des deux bases, et échoue s'ils ont changé.

Sorties (data/d1/ par défaut, non versionné) :
  plans/<plan_id>.json        plan EXPLAIN ANALYZE
  plans_est/<plan_id>.json    plan estimé (EXPLAIN seul)
  plans_meta.csv              plan_id, template_id, scale, label, exec_time_ms, sql,
                              plan_estime_path
  generation_log.csv          chaque tentative (ok, rejet, délai > 60 s, erreur)

Le script reprend là où il s'est arrêté : les cases déjà complètes sont sautées.

Usage :
  python scripts/generate_d1.py --pilot            # 1 plan par case, dans data/d1/pilot/
  python scripts/generate_d1.py --pilot --labels jointure_inadaptee --out data/d1/pilot2
  python scripts/generate_d1.py                    # génération complète (≈ 550 par classe)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.d1_templates import CLASSES, FC, IM, JI, ME, TD, TEMPLATES, S  # noqa: E402
from src.features import FUNC_IN_FILTER, iter_nodes, root_of  # noqa: E402

SEED = 11
META_FIELDS = ["plan_id", "template_id", "scale", "label", "exec_time_ms", "sql",
               "plan_estime_path"]  # fmt: skip
LOG_FIELDS = ["scale", "template_id", "label", "attempt", "status", "reason", "exec_time_ms",
              "elapsed_s"]  # fmt: skip
STATEMENT_TIMEOUT_S = 60
BASE_WORK_MEM = "64MB"
SESSION_OPTIONS = (
    "-c pg_stat_statements.track=none -c pg_stat_statements.track_utility=off "
    f"-c statement_timeout={STATEMENT_TIMEOUT_S}s -c work_mem={BASE_WORK_MEM}"
)
TD_WORK_MEM = "64kB"

# Seuils des contrôles d'étiquette.
EST_ERROR_MIN = 10.0  # écart estimé / réel (facteur) pour « mauvaise_estimation »
EST_ERROR_ROWS = 100  # écart ignoré si estimé et réel restent tous deux sous ce nombre de lignes
BAD_NL_ROWS = 100_000  # lignes produites par le côté interne d'une boucle non paramétrée


# --- contrôle des étiquettes ----------------------------------------------------------------


def _nodes(plan) -> list[dict]:
    _, root = root_of(plan)
    return [n for n, _ in iter_nodes(root)]


def disk_sort(nodes: list[dict]) -> bool:
    return any(
        n.get("Sort Space Type") == "Disk" or "external" in str(n.get("Sort Method", ""))
        for n in nodes
    )


def bad_nested_loop(nodes: list[dict]) -> bool:
    """Boucle imbriquée non paramétrée (condition en « Join Filter ») qui relit beaucoup."""
    for n in nodes:
        if n["Node Type"] != "Nested Loop" or "Join Filter" not in n:
            continue
        inner = [c for c in n.get("Plans", []) if c.get("Parent Relationship") == "Inner"]
        if inner and inner[0].get("Actual Rows", 0) * inner[0].get("Actual Loops", 0) >= (
            BAD_NL_ROWS
        ):
            return True
    return False


def max_est_error(nodes: list[dict]) -> float:
    worst = 1.0
    for n in nodes:
        if not n.get("Actual Loops"):
            continue  # nœud jamais exécuté
        est, act = float(n.get("Plan Rows", 0)), float(n.get("Actual Rows", 0))
        if max(est, act) < EST_ERROR_ROWS:
            continue
        worst = max(worst, max(est, act) / max(min(est, act), 1.0))
    return worst


def seq_scan_on(nodes: list[dict], table: str, func: bool = False) -> bool:
    for n in nodes:
        if n["Node Type"] != "Seq Scan" or n.get("Relation Name") != table:
            continue
        if "Filter" not in n:
            continue
        if not func or FUNC_IN_FILTER.search(n["Filter"]):
            return True
    return False


def check_label(label: str, plan, template) -> tuple[bool, str]:
    """Le défaut de la classe est-il visible dans le plan obtenu ? Renvoie (gardé, raison)."""
    nodes = _nodes(plan)
    disk, nl, err = disk_sort(nodes), bad_nested_loop(nodes), max_est_error(nodes)
    if label == S:
        if disk or nl or err >= EST_ERROR_MIN:
            return False, f"défaut présent (tri disque={disk}, boucle={nl}, écart=x{err:.0f})"
        return True, "aucun défaut"
    if label == TD:
        return (True, "tri sur disque") if disk else (False, "pas de tri sur disque")
    if label == JI:
        return (True, "boucle imbriquée") if nl else (False, "pas de boucle imbriquée coûteuse")
    if label == ME:
        if disk or nl:
            return False, "autre défaut présent"
        if err >= EST_ERROR_MIN:
            return True, f"écart x{err:.0f}"
        return False, f"écart x{err:.1f} < {EST_ERROR_MIN:.0f}"
    if label == IM:
        if disk or nl:
            return False, "autre défaut présent"
        if seq_scan_on(nodes, template.im_target):
            return True, f"balayage séquentiel filtré de {template.im_target}"
        return False, f"pas de balayage séquentiel filtré de {template.im_target}"
    if label == FC:
        if disk or nl:
            return False, "autre défaut présent"
        if seq_scan_on(nodes, template.fc_target, func=True):
            return True, f"fonction dans le filtre du balayage de {template.fc_target}"
        return False, f"pas de fonction dans un balayage séquentiel de {template.fc_target}"
    raise ValueError(label)


# --- état de la base (avant / après) --------------------------------------------------------


def connect(admin_url: str, dbname: str) -> psycopg.Connection:
    """Session de service : rien de ce qu'elle exécute n'entre dans pg_stat_statements."""
    conn = psycopg.connect(
        make_conninfo(admin_url, dbname=dbname, options=SESSION_OPTIONS), autocommit=True
    )
    conn.prepare_threshold = None
    return conn


def snapshot(admin_url: str, dbs: dict[float, str]) -> dict:
    state = {}
    for dbname in dbs.values():
        with connect(admin_url, dbname) as c:
            state[f"{dbname}:options_colonnes"] = c.execute(
                """
                SELECT attrelid::regclass::text, attname, attoptions, attstattarget
                FROM pg_attribute a JOIN pg_class r ON r.oid = a.attrelid
                WHERE r.relnamespace = 'public'::regnamespace AND a.attnum > 0
                  AND (a.attstattarget <> -1 OR a.attoptions::text LIKE '%n_distinct%')
                ORDER BY 1, 2
                """
            ).fetchall()
            state[f"{dbname}:index"] = c.execute(
                """
                SELECT tablename, indexname FROM pg_indexes i
                WHERE schemaname = 'public' AND NOT EXISTS (
                    SELECT 1 FROM pg_constraint k WHERE k.conname = i.indexname AND contype = 'p')
                ORDER BY 1, 2
                """
            ).fetchall()
            state[f"{dbname}:pg_stats"] = c.execute(
                "SELECT tablename, count(*) FROM pg_stats WHERE schemaname = 'public' "
                "GROUP BY 1 ORDER BY 1"
            ).fetchall()
            state[f"{dbname}:pg_stat_statements"] = sorted(
                c.execute(
                    "SELECT queryid, dbid, toplevel, calls FROM pg_stat_statements "
                    "WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())"
                ).fetchall()
            )
    return state


def compare(before: dict, after: dict) -> list[str]:
    problems = []
    for key in before:
        if before[key] != after[key]:
            extra = sorted(set(map(tuple, after[key])) - set(map(tuple, before[key])))[:5]
            problems.append(f"{key} a changé (exemples d'éléments nouveaux : {extra})")
    for key, value in after.items():
        if key.endswith(":index") and value:
            problems.append(f"{key} : index secondaires présents {value}")
    return problems


# --- génération -----------------------------------------------------------------------------


JI_DISABLED = ("enable_hashjoin", "enable_mergejoin", "enable_memoize", "enable_indexscan",
               "enable_bitmapscan")  # fmt: skip


def falsify_statistics(conn: psycopg.Connection, columns) -> None:
    """Faux n_distinct (contraire de la réalité) puis ANALYZE, dans la transaction en cours.

    Colonne à beaucoup de valeurs (n_distinct réel > 1 000 ou proportionnel) : n_distinct = 2,
    l'optimiseur croit qu'une égalité ramène la moitié de la table. Colonne à peu de valeurs :
    n_distinct = -1 (toutes distinctes) : il croit qu'elle ramène une seule ligne.
    SET STATISTICS 1 réduit la liste des valeurs fréquentes, qui sinon corrigerait l'estimation.
    """
    by_table: dict[str, list[str]] = defaultdict(list)
    for table, col in columns:
        (real,) = conn.execute(
            "SELECT n_distinct FROM pg_stats WHERE schemaname = 'public' "
            "AND tablename = %s AND attname = %s",
            (table, col),
        ).fetchone()
        fake = 2 if real < 0 or real > 1000 else -1
        conn.execute(f"ALTER TABLE {table} ALTER COLUMN {col} SET STATISTICS 1")
        conn.execute(f"ALTER TABLE {table} ALTER COLUMN {col} SET (n_distinct = {fake})")
        by_table[table].append(col)
    for table, cols in by_table.items():
        conn.execute(f"ANALYZE {table} ({', '.join(cols)})")


def plan_id(tid: str, scale: float, label: str, i: int) -> str:
    return f"{tid}_sf{'01' if scale == 0.1 else '1'}_{label}_{i:03d}"


MAX_REDRAWS = 50  # tirages successifs pour trouver une requête jamais utilisée


class State:
    """Plans déjà gardés : identifiants, textes SQL (unicité) et nombre par case."""

    def __init__(self, rows: list[dict]):
        self.done = {r["plan_id"] for r in rows}
        self.used_sql = {r["sql"] for r in rows}
        self.cells = Counter((float(r["scale"]), r["template_id"], r["label"]) for r in rows)

    def per_label(self) -> Counter:
        result = Counter()
        for (_, _, label), n in self.cells.items():
            result[label] += n
        return result


def run_cell(conn, template, scale, label, target, max_attempts, out, state, meta_w, log_w,
             seed_suffix=""):  # fmt: skip
    """Ajoute des plans à la case jusqu'à `target` plans gardés au total.

    Aucune requête n'est utilisée deux fois dans D1 : un tirage dont le texte SQL a déjà été
    gardé (ou déjà essayé dans cette case) est refait, jusqu'à MAX_REDRAWS fois.
    """
    rng = random.Random(f"{SEED}-{template.id}-{scale}-{label}{seed_suffix}")
    kept = state.cells[(float(scale), template.id, label)]
    if kept >= target:
        return
    tried: set[str] = set()
    with conn.transaction(force_rollback=True):
        for idx in template.indexes_for(label):
            conn.execute(f"CREATE INDEX ON {idx}")
        if label == TD:
            conn.execute(f"SET LOCAL work_mem = '{TD_WORK_MEM}'")
        if label == JI:
            for setting in JI_DISABLED:
                conn.execute(f"SET LOCAL {setting} = off")
        if label == ME:
            falsify_statistics(conn, template.me_columns)
        attempt = 0
        while kept < target and attempt < max_attempts:
            attempt += 1
            for _ in range(MAX_REDRAWS):
                sql = template.render(label, rng, scale)
                if sql not in state.used_sql and sql not in tried:
                    break
            pid = plan_id(template.id, scale, label, kept)
            start = time.perf_counter()
            status, reason, exec_ms = "rejet", "", ""
            if sql in state.used_sql or sql in tried:
                log_w.writerow({
                    "scale": scale, "template_id": template.id, "label": label,
                    "attempt": attempt, "status": "doublon",
                    "reason": f"aucune requête nouvelle en {MAX_REDRAWS} tirages",
                    "exec_time_ms": "", "elapsed_s": 0.0,
                })  # fmt: skip
                break  # espace des constantes épuisé pour cette case
            tried.add(sql)
            try:
                with conn.transaction():
                    (est,) = conn.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchone()
                    (act,) = conn.execute(
                        f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}"
                    ).fetchone()
                exec_ms = round(act[0]["Execution Time"], 3)
                ok, reason = check_label(label, act, template)
                if ok:
                    status = "ok"
                    (out / "plans" / f"{pid}.json").write_text(json.dumps(act), encoding="utf-8")
                    est_path = out / "plans_est" / f"{pid}.json"
                    est_path.write_text(json.dumps(est), encoding="utf-8")
                    meta_w.writerow({
                        "plan_id": pid, "template_id": template.id, "scale": scale,
                        "label": label, "exec_time_ms": exec_ms, "sql": sql,
                        "plan_estime_path": est_path.relative_to(ROOT).as_posix(),
                    })  # fmt: skip
                    kept += 1
                    state.done.add(pid)
                    state.used_sql.add(sql)
                    state.cells[(float(scale), template.id, label)] += 1
            except psycopg.errors.QueryCanceled:
                status, reason = "délai", f"> {STATEMENT_TIMEOUT_S} s"
            except psycopg.Error as e:
                status, reason = "erreur", str(e).splitlines()[0][:120]
            log_w.writerow({
                "scale": scale, "template_id": template.id, "label": label, "attempt": attempt,
                "status": status, "reason": reason, "exec_time_ms": exec_ms,
                "elapsed_s": round(time.perf_counter() - start, 3),
            })  # fmt: skip


def targets(pilot: bool, per_class: int, scales: list[float]) -> dict[str, tuple[int, int]]:
    """Plans visés par case et nombre maximal de tentatives, par classe."""
    if pilot:
        return {label: (1, 4) for label in CLASSES}
    cells = Counter(label for t in TEMPLATES for label in t.classes)
    result = {}
    for label in CLASSES:
        n = math.ceil(per_class / (cells[label] * len(scales)))
        result[label] = (n, 3 * n)
    return result


def complement(admin_url, dbs, templates, labels, per_class, round_no, out, state, meta, log, t0):
    """Comble le manque de chaque classe sous `per_class` avec les cases qui ont déjà produit.

    Graine distincte du premier passage (sinon les mêmes requêtes seraient tirées) ; l'unicité
    des requêtes et le contrôle des étiquettes restent les mêmes.
    """
    by_id = {t.id: t for t in templates}
    counts = state.per_label()
    for label in labels:
        deficit = per_class - counts[label]
        cells = sorted(
            (scale, tid)
            for (scale, tid, lab), n in state.cells.items()
            if lab == label and n > 0 and tid in by_id
        )
        if deficit <= 0 or not cells:
            continue
        extra = math.ceil(deficit / len(cells))
        print(f"== complément {round_no} : {label}, manque {deficit}, +{extra} sur "
              f"{len(cells)} cases ({time.perf_counter() - t0:.0f} s)", flush=True)  # fmt: skip
        for scale, tid in cells:
            scale = 0.1 if scale == 0.1 else 1
            target = state.cells[(float(scale), tid, label)] + extra
            with connect(admin_url, dbs[scale]) as conn:
                run_cell(conn, by_id[tid], scale, label, target, 3 * extra, out, state,
                         meta[1], log[1], seed_suffix=f"-complement{round_no}")  # fmt: skip
            meta[0].flush()
            log[0].flush()


def _open_csv(path: Path, fields: list[str]):
    new = not path.exists()
    f = path.open("a", encoding="utf-8", newline="")
    w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
    if new:
        w.writeheader()
    return f, w


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pilot", action="store_true", help="1 plan par case (data/d1/pilot)")
    parser.add_argument("--out", type=Path, help="dossier de sortie (défaut : data/d1)")
    parser.add_argument("--per-class", type=int, default=550, help="plans visés par classe")
    parser.add_argument("--scales", default="0.1,1", help="facteurs d'échelle, ex. 0.1,1")
    parser.add_argument("--templates", default="", help="gabarits à traiter, ex. t01,t05")
    parser.add_argument("--labels", default="", help="classes à traiter, ex. tri_disque")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    load_dotenv(ROOT / ".env")
    admin_url = os.getenv("DB_ADMIN_URL")
    if not admin_url:
        print("ERREUR : DB_ADMIN_URL absent (copier .env.example en .env)", file=sys.stderr)
        return 1
    dbs = {0.1: os.getenv("TPCH_SF01_DB", "tpch_sf01"),
           1: conninfo_to_dict(admin_url).get("dbname") or "tpch"}  # fmt: skip
    scales = [float(s) if s == "0.1" else int(s) for s in args.scales.split(",")]
    wanted = set(filter(None, args.templates.split(",")))
    templates = [t for t in TEMPLATES if not wanted or t.id in wanted]
    labels = [c for c in CLASSES if not args.labels or c in args.labels.split(",")]

    out = (args.out or ROOT / "data" / "d1" / ("pilot" if args.pilot else "")).resolve()
    (out / "plans").mkdir(parents=True, exist_ok=True)
    (out / "plans_est").mkdir(parents=True, exist_ok=True)
    meta_path = out / "plans_meta.csv"
    rows = []
    if meta_path.exists():
        with meta_path.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    state = State(rows)
    goal = targets(args.pilot, args.per_class, scales)

    before = snapshot(admin_url, dbs)
    meta_f, meta_w = _open_csv(meta_path, META_FIELDS)
    log_f, log_w = _open_csv(out / "generation_log.csv", LOG_FIELDS)
    t0 = time.perf_counter()
    try:
        for scale in scales:
            for template in templates:
                for label in labels:
                    if label not in template.classes:
                        continue
                    with connect(admin_url, dbs[scale]) as conn:
                        n, max_attempts = goal[label]
                        run_cell(conn, template, scale, label, n, max_attempts, out, state,
                                 meta_w, log_w)  # fmt: skip
                    meta_f.flush()
                    log_f.flush()
                print(f"  sf {scale} {template.id} : {time.perf_counter() - t0:7.0f} s",
                      flush=True)  # fmt: skip
        if not args.pilot:
            for round_no in (1, 2):
                complement(admin_url, dbs, templates, labels, args.per_class, round_no, out,
                           state, (meta_f, meta_w), (log_f, log_w), t0)  # fmt: skip
    finally:
        meta_f.close()
        log_f.close()

    problems = compare(before, snapshot(admin_url, dbs))
    print(f"Durée : {time.perf_counter() - t0:.0f} s")
    if problems:
        print("ERREUR : la base a changé pendant la génération :", *problems, sep="\n  ")
        return 1
    print("Base inchangée : aucun index secondaire, pg_stats et pg_stat_statements identiques.")
    summarize(out / "generation_log.csv")
    return 0


def summarize(log_path: Path) -> None:
    with log_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    kept = Counter((r["label"], r["scale"]) for r in rows if r["status"] == "ok")
    tries = Counter(r["label"] for r in rows)
    rejected = Counter(r["label"] for r in rows if r["status"] != "ok")
    late = Counter(r["label"] for r in rows if r["status"] == "délai")
    elapsed = defaultdict(list)
    for r in rows:
        elapsed[r["label"]].append(float(r["elapsed_s"]))
    print(
        "\nclasse                 sf0.1   sf1  tentatives  rejets  dont délai  s/tentative  s/plan"
    )
    for label in CLASSES:
        if not tries[label]:
            continue
        n_kept = kept[(label, "0.1")] + kept[(label, "1")]
        total = sum(elapsed[label])
        print(f"{label:22} {kept[(label, '0.1')]:5} {kept[(label, '1')]:5} {tries[label]:11} "
              f"{rejected[label] / tries[label]:7.0%} {late[label]:11} "
              f"{total / tries[label]:12.2f} {total / max(n_kept, 1):7.2f}")  # fmt: skip
    by_scale = defaultdict(list)
    for r in rows:
        by_scale[r["scale"]].append(float(r["elapsed_s"]))
    for scale, values in sorted(by_scale.items()):
        print(
            f"sf {scale} : {len(values)} tentatives, {sum(values):.0f} s au total, "
            f"médiane {sorted(values)[len(values) // 2]:.2f} s, max {max(values):.1f} s"
        )


if __name__ == "__main__":
    sys.exit(main())
