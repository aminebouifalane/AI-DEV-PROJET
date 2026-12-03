"""T8 : génère le jeu D2 (paires requête / index candidat, gain HypoPG) et le confirme sur des
index réels.

Requête lente : plan de D1 dont l'étiquette n'est pas « saine » (défaut vérifié dans le plan
par le contrôle d'étiquette de T5). C'est la règle de l'agent : F2 n'est appelée que si M1
trouve une cause.

Sessions de service (options de connexion, aucune instruction SET enregistrée) :
pg_stat_statements.track = none, track_utility = off, statement_timeout = 60 s. Les autres
réglages (work_mem...) restent ceux du serveur, comme pour l'agent. La base est mesurée telle
qu'elle est : clés primaires seules, vraies statistiques.

Phase « hypopg » (DB_ADMIN_URL, aucune écriture) : pour chaque requête lente,
  EXPLAIN (VERBOSE, FORMAT JSON) -> cost_before et query_id (« Query Identifier ») ;
  pour chaque candidat (src/candidates.py) : hypopg_create_index, EXPLAIN (FORMAT JSON)
  -> cost_after, puis hypopg_reset() (dans un finally) ;
  gain_pct = (cost_before - cost_after) / cost_before * 100.

Phase « confirm » (DB_ADMIN_URL) : sur un échantillon stratifié autour du seuil, non
représentatif de D2 (par facteur d'échelle x table : 60 % de cas à gain HypoPG > 20 %, le reste
à 0 < gain < 20 % ; gains nuls exclus), dans une transaction toujours annulée :
  1 EXPLAIN ANALYZE de chauffe puis médiane de 3, sans index ;
  CREATE INDEX d2_confirm_NN ; EXPLAIN (coût réel) ; chauffe puis médiane de 3 EXPLAIN ANALYZE ;
  ROLLBACK : l'index disparaît, même si le script ou la connexion s'interrompt.
  En plus : DROP INDEX IF EXISTS dans un finally, et balayage des index d2_confirm_% au début
  et à la fin. Un cas dont la mesure de départ dépasse MAX_BEFORE_MS est remplacé.

Avant et après chaque phase, les deux bases sont relevées (index secondaires, pg_stats,
options de colonnes, pg_stat_statements) : le script échoue si quelque chose a changé ou si
un index autre qu'une clé primaire existe.

Sorties (data/d2/ par défaut, non versionné) :
  index_gains.csv        format de L2 (pair_id ... gain_pct)
  pairs_log.csv          une ligne par candidat (index hypothétique utilisé ?, durée)
  queries_log.csv        une ligne par requête (statut, nombre de candidats, durée)
  confirmations.csv      les cas confirmés et leurs mesures
  d2_confirmation.json   synthèse (écarts médians) ; copiée dans results/ au passage complet
  data/sample/training/index_gains_sample.csv : 100 paires (passage complet seulement)

Usage :
  python scripts/generate_d2.py --pilot            # 1 requête par (gabarit, échelle), 4 cas
  python scripts/generate_d2.py                    # passage complet puis 50 confirmations
  python scripts/generate_d2.py --phase confirm    # confirmations seules (index_gains existant)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.generate_d1 import compare, snapshot  # noqa: E402
from src.candidates import Candidate, candidates  # noqa: E402
from src.features import iter_nodes, root_of  # noqa: E402

SEED = 11
STATEMENT_TIMEOUT_S = 60
SESSION_OPTIONS = (
    "-c pg_stat_statements.track=none -c pg_stat_statements.track_utility=off "
    f"-c statement_timeout={STATEMENT_TIMEOUT_S}s"
)
GAIN_THRESHOLD = 20.0  # seuil de F2 : un index n'est proposé que si le gain vérifié le dépasse
HIGH_SHARE = 0.6  # part des confirmations prises parmi les gains HypoPG > 20 %
MAX_BEFORE_MS = 10_000  # cas remplacé si sa requête dure plus longtemps sans index
RUNS = 3  # mesures EXPLAIN ANALYZE gardées (médiane), après une exécution de chauffe
CONFIRM_PREFIX = "d2_confirm_"

GAIN_FIELDS = ["pair_id", "plan_id", "query_id", "template_id", "table", "columns", "n_distinct",
               "null_frac", "table_rows", "node_cost_share", "column_position", "cost_before",
               "cost_after", "gain_pct"]  # fmt: skip
PAIR_LOG_FIELDS = ["pair_id", "scale", "hypo_used", "elapsed_ms"]
QUERY_LOG_FIELDS = ["plan_id", "scale", "label", "status", "reason", "n_candidates", "elapsed_s"]
CONFIRM_FIELDS = ["case", "pair_id", "plan_id", "scale", "template_id", "table", "columns",
                  "stratum", "status", "reason", "cost_before", "cost_after_hypo", "gain_hypo",
                  "cost_after_real", "gain_real_cost", "time_before_ms", "time_after_ms",
                  "gain_real_time", "real_used", "elapsed_s"]  # fmt: skip

# Confirmations par (facteur d'échelle, table) ; « orders » regroupe orders et orders_skew.
CONFIRM_PLAN = {"lineitem": 7, "orders": 5, "part": 4, "partsupp": 4, "customer": 3,
                "supplier": 2}  # fmt: skip
PILOT_CONFIRM_PLAN = {"lineitem": 1, "orders": 1}


def connect(admin_url: str, dbname: str) -> psycopg.Connection:
    conn = psycopg.connect(
        make_conninfo(admin_url, dbname=dbname, options=SESSION_OPTIONS), autocommit=True
    )
    conn.prepare_threshold = None
    return conn


def gain_pct(cost_before: float, cost_after: float) -> float:
    return (cost_before - cost_after) / cost_before * 100


def scale_key(value) -> float:
    return 0.1 if float(value) == 0.1 else 1.0


# --- caractéristiques -----------------------------------------------------------------------


class Stats:
    """pg_stats et pg_class d'une base, lus une fois par table."""

    def __init__(self, conn: psycopg.Connection):
        self.conn = conn
        self.rows: dict[str, float] = {}
        self.cols: dict[tuple[str, str], tuple[float | None, float | None]] = {}

    def table_rows(self, table: str) -> float:
        if table not in self.rows:
            (n,) = self.conn.execute(
                "SELECT reltuples FROM pg_class WHERE oid = %s::regclass", (table,)
            ).fetchone()
            self.rows[table] = float(n)
        return self.rows[table]

    def column(self, table: str, col: str) -> tuple[float | None, float | None]:
        """(n_distinct en nombre de valeurs, null_frac) ; n_distinct < 0 est une proportion."""
        if (table, col) not in self.cols:
            row = self.conn.execute(
                "SELECT n_distinct, null_frac FROM pg_stats WHERE schemaname = 'public' "
                "AND tablename = %s AND attname = %s",
                (table, col),
            ).fetchone()
            if row is None:
                self.cols[(table, col)] = (None, None)
            else:
                nd, nf = float(row[0]), float(row[1])
                if nd < 0:
                    nd = -nd * self.table_rows(table)
                self.cols[(table, col)] = (round(nd), nf)
        return self.cols[(table, col)]


def node_cost_share(plan, table: str) -> float:
    """Part du coût total portée par les balayages de `table` (plan estimé, plafonnée à 1)."""
    _, root = root_of(plan)
    total = float(root["Total Cost"]) or 1.0
    scans = sum(
        float(n["Total Cost"]) for n, _ in iter_nodes(root) if n.get("Relation Name") == table
    )
    return round(min(scans / total, 1.0), 4)


def uses_index(plan, prefix: str) -> bool:
    _, root = root_of(plan)
    return any(str(n.get("Index Name", "")).startswith(prefix) for n, _ in iter_nodes(root))


def pair_id(plan_id: str, cand: Candidate) -> str:
    return f"{plan_id}__{cand.table}__{'_'.join(cand.columns)}"


# --- phase HypoPG ---------------------------------------------------------------------------


def measure_query(conn, stats: Stats, row: dict) -> tuple[list[dict], list[dict]]:
    """Mesure tous les candidats d'une requête. Renvoie (lignes D2, lignes du journal)."""
    sql = row["sql"]
    (plan,) = conn.execute(f"EXPLAIN (VERBOSE, FORMAT JSON) {sql}").fetchone()
    top, root = root_of(plan)
    cost_before = float(root["Total Cost"])
    query_id = top.get("Query Identifier", "")
    gains, logs = [], []
    for cand in candidates(sql):
        start = time.perf_counter()
        try:
            (oid, _) = conn.execute("SELECT * FROM hypopg_create_index(%s)", (cand.ddl,)).fetchone()
            (after,) = conn.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchone()
        finally:
            conn.execute("SELECT hypopg_reset()")
        cost_after = float(root_of(after)[1]["Total Cost"])
        nd, nf = stats.column(cand.table, cand.columns[0])
        pid = pair_id(row["plan_id"], cand)
        gains.append({
            "pair_id": pid, "plan_id": row["plan_id"], "query_id": query_id,
            "template_id": row["template_id"], "table": cand.table,
            "columns": ",".join(cand.columns), "n_distinct": nd, "null_frac": nf,
            "table_rows": round(stats.table_rows(cand.table)),
            "node_cost_share": node_cost_share(plan, cand.table),
            "column_position": cand.position, "cost_before": round(cost_before, 2),
            "cost_after": round(cost_after, 2),
            "gain_pct": round(gain_pct(cost_before, cost_after), 3),
        })  # fmt: skip
        logs.append({
            "pair_id": pid, "scale": row["scale"], "hypo_used": uses_index(after, f"<{oid}>"),
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 2),
        })  # fmt: skip
    (left,) = conn.execute("SELECT count(*) FROM hypopg_list_indexes").fetchone()
    if left:
        raise RuntimeError(f"{left} index hypothétique(s) restant(s) après {row['plan_id']}")
    return gains, logs


def select_queries(meta: list[dict], pilot: bool) -> list[dict]:
    slow = [r for r in meta if r["label"] != "saine"]
    if not pilot:
        return slow
    rng = random.Random(SEED)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in slow:
        groups[(scale_key(r["scale"]), r["template_id"])].append(r)
    return [rng.choice(groups[k]) for k in sorted(groups)]


def run_hypopg(admin_url, dbs, queries, out: Path) -> None:
    gains_path = out / "index_gains.csv"
    done = set()
    if gains_path.exists():
        with (out / "queries_log.csv").open(encoding="utf-8", newline="") as f:
            done = {r["plan_id"] for r in csv.DictReader(f) if r["status"] == "ok"}
    todo = [q for q in queries if q["plan_id"] not in done]
    print(f"Phase HypoPG : {len(todo)} requêtes à mesurer ({len(done)} déjà faites)", flush=True)
    files = [_open_csv(out / name, fields) for name, fields in (
        ("index_gains.csv", GAIN_FIELDS), ("pairs_log.csv", PAIR_LOG_FIELDS),
        ("queries_log.csv", QUERY_LOG_FIELDS))]  # fmt: skip
    (gf, gw), (pf, pw), (qf, qw) = files
    t0 = time.perf_counter()
    try:
        for scale in (0.1, 1.0):
            batch = [q for q in todo if scale_key(q["scale"]) == scale]
            if not batch:
                continue
            with connect(admin_url, dbs[scale]) as conn:
                stats = Stats(conn)
                for i, q in enumerate(batch, 1):
                    start = time.perf_counter()
                    status, reason, n = "ok", "", 0
                    try:
                        gains, logs = measure_query(conn, stats, q)
                        gw.writerows(gains)
                        pw.writerows(logs)
                        n = len(gains)
                    except psycopg.Error as e:
                        status, reason = "erreur", str(e).splitlines()[0][:120]
                    qw.writerow({
                        "plan_id": q["plan_id"], "scale": q["scale"], "label": q["label"],
                        "status": status, "reason": reason, "n_candidates": n,
                        "elapsed_s": round(time.perf_counter() - start, 3),
                    })  # fmt: skip
                    for f, _ in files:
                        f.flush()
                    if i % 200 == 0 or i == len(batch):
                        print(f"  sf {scale} : {i}/{len(batch)} requêtes "
                              f"({time.perf_counter() - t0:.0f} s)", flush=True)  # fmt: skip
    finally:
        for f, _ in files:
            f.close()


# --- phase de confirmation ------------------------------------------------------------------


def _median_time(conn, sql: str) -> float:
    times = []
    for _ in range(RUNS):
        (p,) = conn.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}").fetchone()
        times.append(float(p[0]["Execution Time"]))
    return statistics.median(times)


def sweep_confirm_indexes(admin_url, dbs) -> list[str]:
    """Supprime tout index d2_confirm_% resté d'une exécution interrompue."""
    dropped = []
    for dbname in dbs.values():
        with connect(admin_url, dbname) as conn:
            names = conn.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                "AND indexname LIKE %s",
                (CONFIRM_PREFIX.replace("_", r"\_") + "%",),
            ).fetchall()
            for (name,) in names:
                conn.execute(f"DROP INDEX IF EXISTS {name}")
                dropped.append(f"{dbname}.{name}")
    return dropped


def confirm_case(conn, case_no: int, pair: dict, sql: str) -> dict:
    name = f"{CONFIRM_PREFIX}{case_no:02d}"
    cols = pair["columns"].replace(",", ", ")
    result: dict = {}
    try:
        with conn.transaction(force_rollback=True):
            (warm,) = conn.execute(f"EXPLAIN (ANALYZE, FORMAT JSON) {sql}").fetchone()
            if float(warm[0]["Execution Time"]) > MAX_BEFORE_MS:
                return {"status": "remplacé", "reason": f"> {MAX_BEFORE_MS} ms sans index"}
            t_before = _median_time(conn, sql)
            conn.execute(f"CREATE INDEX {name} ON {pair['table']} ({cols})")
            (est,) = conn.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchone()
            conn.execute(f"EXPLAIN (ANALYZE, FORMAT JSON) {sql}")  # chauffe avec l'index
            t_after = _median_time(conn, sql)
            cost_before = float(pair["cost_before"])
            cost_real = float(root_of(est)[1]["Total Cost"])
            result = {
                "status": "ok", "reason": "", "cost_after_real": round(cost_real, 2),
                "gain_real_cost": round(gain_pct(cost_before, cost_real), 3),
                "time_before_ms": round(t_before, 3), "time_after_ms": round(t_after, 3),
                "gain_real_time": round((t_before - t_after) / t_before * 100, 3),
                "real_used": uses_index(est, name),
            }  # fmt: skip
    except psycopg.errors.QueryCanceled:
        return {"status": "remplacé", "reason": f"> {STATEMENT_TIMEOUT_S} s"}
    finally:
        conn.execute(f"DROP INDEX IF EXISTS {name}")  # sans effet après le ROLLBACK
    return result


def confirm_queue(
    gains: list[dict], meta: dict, plan: dict[str, int], rng
) -> tuple[list[tuple], list[str]]:
    """File de cas par strate (échelle, table, haut/bas), variée en gabarits.

    Si la strate haute d'une table n'a pas assez de requêtes (supplier : aucune paire au-dessus
    de 20 %), le manque est reporté sur sa strate basse ; les reports sont renvoyés.
    """
    pools: dict[tuple, list[dict]] = defaultdict(list)
    for g in gains:
        table = "orders" if g["table"] == "orders_skew" else g["table"]
        if table not in plan:
            continue
        gain = float(g["gain_pct"])
        if gain > GAIN_THRESHOLD:
            high = True
        elif 0 < gain < GAIN_THRESHOLD:
            high = False  # strate basse : l'index hypothétique change le plan, sous le seuil
        else:
            continue  # gain nul ou négatif : accord trivial, rien à apprendre sur l'écart
        pools[(scale_key(meta[g["plan_id"]]["scale"]), table, high)].append(g)
    queue, transfers = [], []
    for scale in (0.1, 1.0):
        for table, n in plan.items():
            n_high = round(n * HIGH_SHARE) if n > 1 else 1
            available = len({g["plan_id"] for g in pools[(scale, table, True)]})
            if available < n_high:
                transfers.append(
                    f"sf {scale} {table} : {n_high - available} cas reporté(s) de la strate "
                    f"haute (seulement {available} requête(s) à gain > {GAIN_THRESHOLD:.0f} %) "
                    "vers la strate basse"
                )
                n_high = available
            for high, k in ((True, n_high), (False, n - n_high)):
                pool = pools[(scale, table, high)]
                rng.shuffle(pool)
                # tour à tour par gabarit, pour couvrir le plus de gabarits possible
                by_t: dict[str, list[dict]] = defaultdict(list)
                for g in pool:
                    by_t[g["template_id"]].append(g)
                templates = sorted(by_t)
                rng.shuffle(templates)
                ordered = []
                while any(by_t.values()):
                    ordered += [by_t[t].pop() for t in templates if by_t[t]]
                queue.append(((scale, table, "haut" if high else "bas"), k, ordered))
    return queue, transfers


def run_confirm(admin_url, dbs, out: Path, meta_rows: list[dict], plan: dict[str, int]) -> dict:
    with (out / "index_gains.csv").open(encoding="utf-8", newline="") as f:
        gains = list(csv.DictReader(f))
    meta = {r["plan_id"]: r for r in meta_rows}
    rng = random.Random(SEED)
    queue, transfers = confirm_queue(gains, meta, plan, rng)
    for t in transfers:
        print("Report :", t)
    dropped = sweep_confirm_indexes(admin_url, dbs)
    if dropped:
        print("Index de confirmation restés d'une exécution précédente, supprimés :", dropped)
    path = out / "confirmations.csv"
    if path.exists():
        path.unlink()  # les confirmations sont refaites en entier (graine fixe)
    f, w = _open_csv(path, CONFIRM_FIELDS)
    rows, case_no, t0 = [], 0, time.perf_counter()
    try:
        for (scale, table, stratum), k, pool in queue:
            kept, used_plans = 0, set()
            with connect(admin_url, dbs[scale]) as conn:
                for pair in pool:
                    if kept >= k:
                        break
                    if pair["plan_id"] in used_plans:
                        continue
                    used_plans.add(pair["plan_id"])
                    case_no += 1
                    start = time.perf_counter()
                    res = confirm_case(conn, case_no, pair, meta[pair["plan_id"]]["sql"])
                    row = {
                        "case": case_no, "pair_id": pair["pair_id"], "plan_id": pair["plan_id"],
                        "scale": scale, "template_id": pair["template_id"],
                        "table": pair["table"], "columns": pair["columns"], "stratum": stratum,
                        "cost_before": pair["cost_before"],
                        "cost_after_hypo": pair["cost_after"], "gain_hypo": pair["gain_pct"],
                        "elapsed_s": round(time.perf_counter() - start, 2), **res,
                    }  # fmt: skip
                    w.writerow(row)
                    f.flush()
                    rows.append(row)
                    kept += res["status"] == "ok"
                    print(f"  cas {case_no:02d} sf {scale} {pair['table']}({pair['columns']}) "
                          f"{stratum} : {res['status']} {res.get('reason', '')} "
                          f"({time.perf_counter() - t0:.0f} s)", flush=True)  # fmt: skip
            if kept < k:
                print(f"  ATTENTION : strate sf {scale} {table} {stratum} : {kept}/{k} cas")
    finally:
        f.close()
        left = sweep_confirm_indexes(admin_url, dbs)
        if left:
            print("ERREUR : index de confirmation trouvés et supprimés en fin de phase :", left)
    summary = summarize_confirm([r for r in rows if r["status"] == "ok"], rows)
    summary["reports_de_strate"] = transfers
    return summary


def _describe(values: list[float]) -> dict:
    if not values:
        return {}
    q = statistics.quantiles(values, n=4) if len(values) > 1 else [values[0]] * 3
    return {"median": round(statistics.median(values), 2), "q1": round(q[0], 2),
            "q3": round(q[2], 2), "max": round(max(values), 2)}  # fmt: skip


def summarize_confirm(ok: list[dict], all_rows: list[dict]) -> dict:
    def compare_to(rows, key):
        pairs = [(float(r["gain_hypo"]), float(r[key])) for r in rows]
        agree = [(h > GAIN_THRESHOLD) == (x > GAIN_THRESHOLD) for h, x in pairs]
        return (
            _describe([abs(h - x) for h, x in pairs]),
            round(sum(agree) / len(agree), 3) if agree else None,
        )

    def block(rows):
        cost_gap, cost_agree = compare_to(rows, "gain_real_cost")
        time_gap, time_agree = compare_to(rows, "gain_real_time")
        return {
            "n": len(rows),
            "ecart_abs_hypo_vs_cout_reel_points": cost_gap,
            "ecart_abs_hypo_vs_temps_reel_points": time_gap,
            "accord_decision_20pct_cout_reel": cost_agree,
            "accord_decision_20pct_temps_reel": time_agree,
            "index_reel_utilise": sum(bool(r["real_used"]) for r in rows),
        }

    return {
        "definition": {
            "gain_hypo": "(cost_before - cost_after_hypo) / cost_before * 100 (HypoPG, EXPLAIN)",
            "gain_real_cost": "même formule, coût EXPLAIN avec l'index réellement créé",
            "gain_real_time": f"(t_avant - t_après) / t_avant * 100, médiane de {RUNS} "
            "EXPLAIN ANALYZE après une exécution de chauffe",
            "ecart": "valeur absolue de la différence, en points de pourcentage",
        },  # fmt: skip
        "echantillon": (
            f"Stratifié autour du seuil de {GAIN_THRESHOLD:.0f} %, NON représentatif de D2 : "
            f"par (facteur d'échelle, table), {HIGH_SHARE:.0%} des cas tirés parmi les paires à "
            f"gain HypoPG > {GAIN_THRESHOLD:.0f} % et le reste parmi 0 < gain < "
            f"{GAIN_THRESHOLD:.0f} % ; les paires à gain nul ou négatif (majoritaires dans D2) "
            "sont exclues. Les écarts et taux d'accord valent pour cette zone, pas pour D2."
        ),
        "tous": block(ok),
        "sf_0.1": block([r for r in ok if r["scale"] == 0.1]),
        "sf_1": block([r for r in ok if r["scale"] == 1.0]),
        "par_table": dict(Counter(r["table"] for r in ok)),
        "par_strate": dict(Counter(r["stratum"] for r in ok)),
        "gabarits": len({r["template_id"] for r in ok}),
        "remplaces": sum(r["status"] != "ok" for r in all_rows),
    }


# --- contrôle de l'état de la base ----------------------------------------------------------


def index_report(admin_url, dbs) -> dict:
    report = {}
    for dbname in dbs.values():
        with connect(admin_url, dbname) as conn:
            secondary = conn.execute(
                """
                SELECT tablename, indexname FROM pg_indexes i
                WHERE schemaname = 'public' AND NOT EXISTS (
                    SELECT 1 FROM pg_constraint k WHERE k.conname = i.indexname
                    AND k.contype = 'p')
                ORDER BY 1, 2
                """
            ).fetchall()
            (total,) = conn.execute(
                "SELECT count(*) FROM pg_indexes WHERE schemaname = 'public'"
            ).fetchone()
            (hypo,) = conn.execute("SELECT count(*) FROM hypopg_list_indexes").fetchone()
            report[dbname] = {"secondary": secondary, "total": total, "hypopg": hypo}
    return report


def _open_csv(path: Path, fields: list[str]):
    new = not path.exists()
    f = path.open("a", encoding="utf-8", newline="")
    w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
    if new:
        w.writeheader()
    return f, w


def write_sample(out: Path, n: int = 100) -> Path:
    with (out / "index_gains.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    sample = random.Random(SEED).sample(rows, min(n, len(rows)))
    path = ROOT / "data" / "sample" / "training" / "index_gains_sample.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=GAIN_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(sample, key=lambda r: r["pair_id"]))
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pilot", action="store_true", help="1 requête par (gabarit, échelle)")
    parser.add_argument("--out", type=Path, help="dossier de sortie (défaut : data/d2)")
    parser.add_argument("--phase", choices=["all", "hypopg", "confirm"], default="all")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    load_dotenv(ROOT / ".env")
    admin_url = os.getenv("DB_ADMIN_URL")
    if not admin_url:
        print("ERREUR : DB_ADMIN_URL absent (copier .env.example en .env)", file=sys.stderr)
        return 1
    dbs = {0.1: os.getenv("TPCH_SF01_DB", "tpch_sf01"),
           1.0: conninfo_to_dict(admin_url).get("dbname") or "tpch"}  # fmt: skip
    out = (args.out or ROOT / "data" / "d2" / ("pilot" if args.pilot else "")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with (ROOT / "data" / "d1" / "plans_meta.csv").open(encoding="utf-8", newline="") as f:
        meta = list(csv.DictReader(f))

    before = snapshot(admin_url, dbs)
    t0 = time.perf_counter()
    summary = None
    if args.phase in ("all", "hypopg"):
        run_hypopg(admin_url, dbs, select_queries(meta, args.pilot), out)
        print(f"Phase HypoPG terminée : {time.perf_counter() - t0:.0f} s", flush=True)
    if args.phase in ("all", "confirm"):
        t1 = time.perf_counter()
        plan = PILOT_CONFIRM_PLAN if args.pilot else CONFIRM_PLAN
        summary = run_confirm(admin_url, dbs, out, meta, plan)
        summary["duree_s"] = round(time.perf_counter() - t1)
        (out / "d2_confirmation.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if not args.pilot:
            results = ROOT / "results"
            results.mkdir(exist_ok=True)
            (results / "d2_confirmation.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    if not args.pilot and args.phase in ("all", "hypopg"):
        print("Échantillon :", write_sample(out).relative_to(ROOT))

    problems = compare(before, snapshot(admin_url, dbs))
    report = index_report(admin_url, dbs)
    print(f"Durée totale : {time.perf_counter() - t0:.0f} s")
    for dbname, r in report.items():
        print(f"  {dbname} : {r['total']} index, dont {len(r['secondary'])} hors clé primaire "
              f"{r['secondary']} ; index hypothétiques : {r['hypopg']}")  # fmt: skip
    if problems or any(r["secondary"] for r in report.values()):
        print("ERREUR : la base a changé :", *problems, sep="\n  ")
        return 1
    print("Base inchangée : clés primaires seules, pg_stats et pg_stat_statements identiques.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
