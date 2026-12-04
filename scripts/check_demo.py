"""T17 : vérification avant la démonstration (docs/demo.md).

Contrôles, tous lancés même si l'un échoue :
  1. conteneur de la base (agent_db_postgres) à l'état healthy ;
  2. aucun autre conteneur Docker en marche (mémoire de la VM, PR #56) : le script affiche la
     commande d'arrêt mais n'arrête jamais rien lui-même ;
  3. .env : DB_URL en readonly_user sur 127.0.0.1 (PR #54 : localhost coûte ≈ 2 s par connexion) ;
  4. ports 8000 (API) et 8501 (interface) libres : la démo lance uvicorn et Streamlit hors Docker ;
  5. tpch et tpch_sf01 : seules les clés primaires sont indexées ;
  6. pg_stat_statements de tpch non vide (sinon E1 est vide : arrêt brutal) et Q18 dans le top 10
     de E1, calculé par la requête même de l'agent (TOP_SQL, qui exclut les EXPLAIN).

Les relevés 5 et 6 se font en admin (DB_ADMIN_URL), avec pg_stat_statements.track = none et
track_utility = off passés dans les options de connexion, jamais par un SET (issue #45) : ce
script ne laisse aucune trace dans le classement lu par l'agent. Il ne lance aucun test.

    .venv/Scripts/python scripts/check_demo.py      # code de sortie 0 si tout est prêt
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
QUERIES = ROOT / "data" / "workload" / "queries.jsonl"

DB_CONTAINER = "agent_db_postgres"
PORTS = {8000: "API (uvicorn)", 8501: "interface (Streamlit)"}
BASES = ("tpch", "tpch_sf01")
ADMIN_OPTIONS = "-c pg_stat_statements.track=none -c pg_stat_statements.track_utility=off"


@dataclass
class Check:
    nom: str
    ok: bool
    detail: str


def check_health(status: str) -> Check:
    status = status.strip()
    return Check("Base Docker", status == "healthy", f"{DB_CONTAINER} : {status or 'absent'}")


def other_containers(names: list[str], allowed: str = DB_CONTAINER) -> list[str]:
    return sorted(n.strip() for n in names if n.strip() and n.strip() != allowed)


def check_containers(names: list[str]) -> Check:
    autres = other_containers(names)
    if not autres:
        return Check("Autres conteneurs", True, f"seul {DB_CONTAINER} tourne")
    return Check(
        "Autres conteneurs",
        False,
        f"{', '.join(autres)} en marche. À arrêter vous-même : docker stop {' '.join(autres)}",
    )


def check_db_url(url: str | None) -> Check:
    if not url:
        return Check(".env", False, "DB_URL absent de .env")
    parts = urlsplit(url)
    if parts.username != "readonly_user":
        return Check(".env", False, f"DB_URL utilise le rôle {parts.username!r}, pas readonly_user")
    if parts.hostname != "127.0.0.1":
        return Check(".env", False, f"DB_URL pointe vers {parts.hostname!r} : mettre 127.0.0.1")
    return Check(".env", True, "DB_URL : readonly_user sur 127.0.0.1")


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((host, port)) != 0


def check_ports(free: dict[int, bool]) -> Check:
    pris = [f"{p} ({PORTS.get(p, '?')})" for p, ok in sorted(free.items()) if not ok]
    if pris:
        return Check("Ports", False, f"déjà occupés : {', '.join(pris)}")
    return Check("Ports", True, ", ".join(str(p) for p in sorted(free)) + " libres")


def check_pk_only(extra: dict[str, list[str]]) -> Check:
    bad = {db: idx for db, idx in extra.items() if idx}
    if bad:
        return Check("Index", False, f"index hors clés primaires : {bad}")
    return Check("Index", True, "seules les clés primaires dans " + " et ".join(extra))


def q18_queryid(path: Path = QUERIES, db: str = "tpch") -> int | None:
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("query_name") == "q18" and row.get("db") == db:
            return row.get("queryid")
    return None


def q18_rank(top: list[tuple[int, float]], qid: int | None) -> tuple[int, float] | None:
    """Rang (à partir de 1) et part du temps total de Q18 dans le top de E1."""
    for i, (q, part) in enumerate(top, start=1):
        if q == qid:
            return i, part
    return None


def check_pgss(entries: int, rank: tuple[int, float] | None) -> Check:
    if entries == 0:
        nom = "pg_stat_statements"
        return Check(nom, False, "vide : relancer scripts/run_workload.py (≈ 20 min)")
    if rank is None:
        return Check("pg_stat_statements", False, f"{entries} entrées, Q18 hors du top 10 de E1")
    pos, part = rank
    pct = f"{part * 100:.1f}".replace(".", ",")
    return Check(
        "pg_stat_statements",
        True,
        f"{entries} entrées dans tpch ; Q18 au rang {pos} de E1 ({pct} % du temps total)",
    )


def _docker(*args: str) -> str:
    try:
        out = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout if out.returncode == 0 else ""


def db_checks(admin_url: str) -> list[Check]:
    import psycopg
    from psycopg.conninfo import make_conninfo

    from scripts.real_gains import non_pk_indexes
    from src.agent.tools import TOP_SQL

    def admin(db: str):
        info = make_conninfo(admin_url, dbname=db, options=ADMIN_OPTIONS, connect_timeout=5)
        return psycopg.connect(info, autocommit=True)

    extra = {}
    try:
        for db in BASES:
            with admin(db) as conn:
                extra[db] = non_pk_indexes(conn)
        with admin("tpch") as conn:
            entries = conn.execute(
                "SELECT count(*) FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid "
                "WHERE d.datname = current_database()"
            ).fetchone()[0]
            cur = conn.execute(TOP_SQL, (10,))
            cols = [c.name for c in cur.description]
            top = [(r[cols.index("queryid")], r[cols.index("part_temps_total")] or 0.0)
                   for r in cur.fetchall()]  # fmt: skip
    except psycopg.Error as exc:
        return [Check("Base", False, f"connexion admin impossible : {exc}".splitlines()[0])]
    return [check_pk_only(extra), check_pgss(entries, q18_rank(top, q18_queryid()))]


def run() -> int:
    from dotenv import dotenv_values

    sys.stdout.reconfigure(encoding="utf-8")
    sys.path.insert(0, str(ROOT))
    env = dotenv_values(ROOT / ".env")  # le fichier lui-même, pas l'environnement du shell

    checks = [
        check_health(_docker("inspect", "-f", "{{.State.Health.Status}}", DB_CONTAINER)),
        check_containers(_docker("ps", "--format", "{{.Names}}").splitlines()),
        check_db_url(env.get("DB_URL")),
        check_ports({p: port_free(p) for p in PORTS}),
    ]
    if env.get("DB_ADMIN_URL"):
        checks += db_checks(env["DB_ADMIN_URL"])
    else:
        checks.append(Check("Base", False, "DB_ADMIN_URL absent de .env"))

    for c in checks:
        print(f"{'OK ' if c.ok else 'KO '} {c.nom:<20} {c.detail}")
    ko = sum(not c.ok for c in checks)
    print("Prêt pour la démo." if not ko else f"{ko} contrôle(s) à corriger avant la démo.")
    return 1 if ko else 0


if __name__ == "__main__":
    raise SystemExit(run())
