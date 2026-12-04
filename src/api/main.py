"""T11 : API FastAPI de l'agent (livrable 1, 1.7 ; livrable 3, écrans E1, E2, E3).

    GET  /slow-queries?n=10&db=tpch&refresh=false   tableau E1 (M1-est, sans exécution)
    GET  /analyze/{queryid}?db=tpch                 diagnostic F1 (M1 ou M1-est), sans HypoPG
    GET  /recommend/{queryid}?db=tpch               agent complet de T10 (M2 puis HypoPG)
    POST /estimate  {"sql": "...", "db": "tpch"}    F3 : M3 sur EXPLAIN seul, jamais exécuté

Connexion : DB_URL uniquement (readonly_user), en autocommit ; seul le nom de base change
(tpch ou tpch_sf01). L'API refuse de démarrer, puis refuse chaque requête, si le rôle connecté
n'est pas readonly_user. Les modèles sont chargés une fois au démarrage.

Codes d'erreur (corps {"detail": ...}) : 422 entrée invalide ou plan impossible (message de
PostgreSQL), 404 queryid absent de pg_stat_statements, 503 base injoignable, rôle refusé ou
modèle absent, 504 délai dépassé.

Lancement : uvicorn src.api.main:app --reload   (documentation : http://localhost:8000/docs)
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import psycopg
import sqlglot
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from psycopg.conninfo import make_conninfo
from pydantic import BaseModel, Field
from sqlglot import exp

from scripts.run_workload import SLOW_MS
from src.agent.diagnose import diagnose, load_bundle
from src.agent.explain import explication, ligne_recommandation
from src.agent.graph import analyze_queryid, slow_queries
from src.agent.tools import extract_features, load_examples, run_explain
from src.m3 import estimate as m3_estimate
from src.m3 import load_m3

load_dotenv()

ROOT = Path(__file__).resolve().parents[2]
M3_METRICS = ROOT / "results" / "m3_metrics.json"
AGENT_ROLE = "readonly_user"
Base = Literal["tpch", "tpch_sf01"]
HORS_DOMAINE_M3 = (
    "hors domaine appris, estimation non fiable : le plan contient une sous-requête (SubPlan), "
    "absente des plans d'entraînement de M3 (sous-estimation mesurée jusqu'à 34 fois, PR #52)"
)
INTERDIT = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
            exp.Command, exp.Into)  # fmt: skip

STATE: dict[str, Any] = {"modeles": {}, "erreur_modeles": None, "cache_e1": {}}


# ---------------------------------------------------------------- connexion (readonly_user)


def db_url() -> str:
    return os.getenv("DB_URL", "postgresql://readonly_user@localhost:5432/tpch")


def connect(db: str) -> psycopg.Connection:
    conn = psycopg.connect(make_conninfo(db_url(), dbname=db), autocommit=True, connect_timeout=5)
    # Rôle lu dans la session, sans requête : rien n'est enregistré dans pg_stat_statements,
    # même quand le rôle est refusé (DB_ADMIN_URL n'a pas track = none).
    role = conn.info.user
    if role != AGENT_ROLE:
        conn.close()
        raise RoleRefuse(role)
    return conn


class RoleRefuse(Exception):
    def __init__(self, role: str):
        super().__init__(f"rôle {role!r} refusé : l'API ne se connecte qu'avec {AGENT_ROLE}")


def get_conn(db: Base = "tpch") -> Iterator[psycopg.Connection]:
    conn = connect(db)
    try:
        yield conn
    finally:
        conn.close()


def modeles() -> dict:
    if STATE["erreur_modeles"]:
        raise HTTPException(503, f"modèles non chargés : {STATE['erreur_modeles']}")
    return STATE["modeles"]


Conn = Annotated[psycopg.Connection, Depends(get_conn)]
Modeles = Annotated[dict, Depends(modeles)]
QueryId = Annotated[int, PathParam(description="queryid de pg_stat_statements (entier signé)")]


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        STATE["modeles"] = {n: load_bundle(n) for n in ("m1", "m1_est", "m2")}
        STATE["modeles"]["m3"] = load_m3()
        STATE["erreur_modeles"] = None
    except (OSError, ValueError) as exc:
        STATE["erreur_modeles"] = str(exc)
    try:
        STATE["temps_max_d1_ms"] = json.loads(M3_METRICS.read_text(encoding="utf-8"))[
            "seuil_lenteur"
        ]["temps_max_d1_ms"]
    except (OSError, KeyError, ValueError):
        STATE["temps_max_d1_ms"] = None
    # Rôle contrôlé dès le démarrage : on ne lance pas l'API avec DB_ADMIN_URL par erreur.
    # Base injoignable : l'API démarre quand même, chaque route renverra 503.
    try:
        connect("tpch").close()
    except psycopg.OperationalError:
        pass
    STATE["cache_e1"] = {}
    yield


app = FastAPI(
    title="Agent d'optimisation PostgreSQL",
    description="Propose, ne modifie jamais la base (readonly_user). Aucun LLM.",
    version="1.0",
    lifespan=lifespan,
)


def fr1(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _premiere_ligne(exc: Exception) -> str:
    return (str(exc).splitlines() or [type(exc).__name__])[0]


@app.exception_handler(RoleRefuse)
async def _role(request: Request, exc: RoleRefuse):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(psycopg.errors.QueryCanceled)
async def _delai(request: Request, exc: psycopg.Error):
    detail = f"délai dépassé : {_premiere_ligne(exc)}"
    return JSONResponse(status_code=504, content={"detail": detail})


@app.exception_handler(psycopg.OperationalError)
async def _injoignable(request: Request, exc: psycopg.Error):
    return JSONResponse(
        status_code=503, content={"detail": f"base injoignable : {_premiere_ligne(exc)}"}
    )


@app.exception_handler(psycopg.Error)
async def _plan_impossible(request: Request, exc: psycopg.Error):
    return JSONResponse(
        status_code=422, content={"detail": f"plan impossible : {_premiere_ligne(exc)}"}
    )


# ---------------------------------------------------------------- schémas de réponse


class RequeteLente(BaseModel):
    queryid: int
    query: str
    query_name: str | None
    calls: int
    total_exec_time: float = Field(description="ms")
    mean_exec_time: float = Field(description="ms")
    part_temps_total: float | None
    cause_estimee: str | None
    confiance: float | None
    libelle: str


class SlowQueries(BaseModel):
    base: str
    rafraichi_le: str
    en_cache: bool
    requetes: list[RequeteLente]


class Analyse(BaseModel):
    queryid: int
    source: str
    sql: str
    plan: dict[str, Any] = Field(description="mode, execute, repli, json (plan PostgreSQL)")
    caracteristiques: dict[str, float]
    diagnostic: dict[str, Any]
    explication: list[str]


class Recommandation(Analyse):
    candidats: dict[str, Any] | None
    recommandation: dict[str, Any] | None
    script: list[str]


class EstimateIn(BaseModel):
    sql: str = Field(min_length=1, max_length=100_000, examples=["SELECT count(*) FROM orders"])
    db: Base = "tpch"


class Alerte(BaseModel):
    message: str
    cause_probable: str
    confiance: float
    modele: str = "M1-est"


class Estimation(BaseModel):
    base: str
    temps_ms: float
    bas_ms: float
    haut_ms: float
    slow_ms: int
    alerte_lente: Alerte | None
    fiable: bool
    avertissement: str | None
    cause_estimee: dict[str, Any] = Field(description="M1-est sur le plan estimé")
    resume_plan: dict[str, Any]
    limites: list[str]
    plan_json: list | dict


# ---------------------------------------------------------------- routes


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/slow-queries", response_model=SlowQueries)
def get_slow_queries(
    conn: Conn,
    _m: Modeles,
    db: Base = "tpch",
    n: Annotated[int, Query(ge=1, le=50)] = 10,
    refresh: bool = False,
):
    """Écran E1 : top n de pg_stat_statements, cause estimée sans exécution (M1-est).
    Calculé une fois puis gardé en cache (L3, E1) ; refresh=true recalcule."""
    key = (db, n)
    cache = STATE["cache_e1"]
    en_cache = key in cache and not refresh
    if not en_cache:
        rows = slow_queries(conn, n)
        cache[key] = (datetime.now(UTC).isoformat(timespec="seconds"), rows)
    date, rows = cache[key]
    return {"base": db, "rafraichi_le": date, "en_cache": en_cache, "requetes": rows}


def _exemplaire(conn: psycopg.Connection, db: str, queryid: int) -> tuple[str, bool, str]:
    """Même choix que analyze_queryid (T10) : exemplaire exécutable de queries.jsonl, sinon
    texte normalisé de pg_stat_statements (plan générique, M1-est)."""
    example = load_examples(db).get(queryid)
    if example:
        return example["sql"], True, f"exemplaire {example['query_name']} de queries.jsonl"
    row = conn.execute(
        "SELECT query FROM pg_stat_statements WHERE queryid = %s LIMIT 1", (queryid,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"queryid {queryid} absent de pg_stat_statements ({db})")
    return row[0], False, "texte normalisé de pg_stat_statements"


@app.get("/analyze/{queryid}", response_model=Analyse)
def analyze(queryid: QueryId, conn: Conn, _m: Modeles, db: Base = "tpch"):
    """F1 (écran E2, partie gauche) : plan, cause (M1 si exécuté, sinon M1-est), confiance,
    3 caractéristiques décisives, second avis des règles, explication. Sans recherche d'index."""
    sql, executable, source = _exemplaire(conn, db, queryid)
    ex = run_explain(conn, sql, analyze=executable)
    feats = extract_features(ex["plan"])
    diag = diagnose(feats, ex["execute"])
    lignes = explication(diag, feats, ex["execute"], None)
    if diag["recherche_index"]:
        attendu = ligne_recommandation(diag, None)
        lignes = [
            f"Un index peut corriger cette cause : candidats vérifiés par /recommend/{queryid}."
            if ligne == attendu
            else ligne
            for ligne in lignes
        ]
    return {
        "queryid": queryid,
        "source": source,
        "sql": sql,
        "plan": {k: ex[k] for k in ("mode", "execute", "repli")} | {"json": ex["plan"]},
        "caracteristiques": feats,
        "diagnostic": diag,
        "explication": lignes,
    }


@app.get("/recommend/{queryid}", response_model=Recommandation)
def recommend(queryid: QueryId, conn: Conn, _m: Modeles, db: Base = "tpch"):
    """F1 + F2 (écran E2) : agent complet de T10. Index proposés seulement si le gain vérifié
    par HypoPG dépasse 20 % ; hypopg_reset() après chaque candidat ; aucun index réel créé."""
    _exemplaire(conn, db, queryid)  # 404 avant de lancer l'agent
    try:
        return analyze_queryid(conn, queryid)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'\"")) from exc


def check_select(sql: str) -> None:
    """L3, E3 : une seule instruction SELECT, contrôlée par sqlglot avant tout appel à la base."""
    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.SqlglotError as exc:
        raise HTTPException(422, f"SQL illisible : {_premiere_ligne(exc)}") from exc
    if len(stmts) != 1:
        raise HTTPException(422, f"une seule instruction attendue, {len(stmts)} reçues")
    stmt = stmts[0]
    if not isinstance(stmt, exp.Query):
        raise HTTPException(422, f"seule une requête SELECT est acceptée ({stmt.key.upper()})")
    bad = stmt.find(*INTERDIT)
    if bad is not None or stmt.args.get("into") is not None:
        quoi = bad.key.upper() if bad is not None else "INTO"
        raise HTTPException(422, f"seule une requête SELECT en lecture est acceptée ({quoi})")


def _noeud_le_plus_couteux(plan: list | dict) -> dict:
    """Nœud au coût propre maximal (coût total du nœud moins celui de ses enfants)."""
    root = plan[0]["Plan"] if isinstance(plan, list) else plan["Plan"]
    best: dict = {}

    def walk(node: dict) -> None:
        nonlocal best
        kids = node.get("Plans", [])
        own = node["Total Cost"] - sum(k["Total Cost"] for k in kids)
        if not best or own > best["cout_propre"]:
            best = {
                "type": node["Node Type"],
                "relation": node.get("Relation Name"),
                "cout_propre": float(own),
                "lignes_estimees": float(node["Plan Rows"]),
            }
        for k in kids:
            walk(k)

    walk(root)
    return best


@app.post("/estimate", response_model=Estimation)
def estimate(body: EstimateIn, m: Modeles):
    """F3 (écran E3) : EXPLAIN seul (la requête n'est jamais exécutée), M3 estime le temps et sa
    fourchette ; alerte avec la cause probable (M1-est) si la borne haute dépasse SLOW_MS."""
    check_select(body.sql)
    conn = connect(body.db)
    try:
        ex = run_explain(conn, body.sql, analyze=False)
    finally:
        conn.close()
    feats = extract_features(ex["plan"])
    t = m3_estimate(ex["plan"], m["m3"])
    diag = diagnose(feats, executed=False)
    cause = {k: diag[k] for k in ("modele", "libelle_modele", "cause", "confiance", "decisives")}
    alerte = None
    if t["haut_ms"] > SLOW_MS:
        alerte = {
            "message": f"risque de lenteur : borne haute {fr1(t['haut_ms'] / 1000)} s "
            f"> {SLOW_MS / 1000:.0f} s",
            "cause_probable": diag["cause"],
            "confiance": diag["confiance"],
        }
    subplan = feats.get("est_has_subplan", 0.0) >= 1
    limites = ["fourchette : quantiles 10 % et 90 % des résidus hors pli (couverture ≈ 80 %)"]
    if STATE.get("temps_max_d1_ms"):
        limites.append(
            f"M3 n'a vu aucun temps au-delà de {fr1(STATE['temps_max_d1_ms'] / 1000)} s "
            "dans ses données d'entraînement (results/m3_metrics.json)"
        )
    return {
        "base": body.db,
        **t,
        "slow_ms": SLOW_MS,
        "alerte_lente": alerte,
        "fiable": not subplan,
        "avertissement": HORS_DOMAINE_M3 if subplan else None,
        "cause_estimee": cause,
        "resume_plan": {
            "mode": ex["mode"],
            "cout_total": feats["est_total_cost"],
            "lignes_estimees": feats["est_plan_rows"],
            "noeud_le_plus_couteux": _noeud_le_plus_couteux(ex["plan"]),
        },
        "limites": limites,
        "plan_json": ex["plan"],
    }
