"""T12 : client HTTP de l'API (T11). Seul module de l'interface qui sort du processus.

Aucune connexion à la base : l'interface ne connaît que API_URL (défaut http://127.0.0.1:8000).
Délais d'attente : /recommend peut durer jusqu'à 120 s (délai du rôle readonly_user, puis repli
sur le plan estimé), d'où 180 s pour cette route ; 60 s pour les autres.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

TIMEOUT_RECOMMEND_S = 180.0
TIMEOUT_S = 60.0
CONNECT_S = 5.0

CODES = {
    404: "introuvable",
    422: "entrée refusée",
    503: "service indisponible",
    504: "délai dépassé côté API",
}


def api_url() -> str:
    return os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")


class ApiError(Exception):
    """Erreur lisible par l'utilisateur : code HTTP (None si l'API n'a pas répondu) et message."""

    def __init__(self, status: int | None, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return resp.text[:300] or resp.reason_phrase
    if isinstance(detail, list):  # erreurs de validation de FastAPI (Pydantic)
        return " ; ".join(
            f"{'.'.join(str(x) for x in d.get('loc', [])[1:])} : {d.get('msg')}".lstrip(" :")
            for d in detail
        )
    return str(detail)


class ApiClient:
    def __init__(self, base_url: str | None = None, transport: httpx.BaseTransport | None = None):
        self.base_url = (base_url or api_url()).rstrip("/")
        self._http = httpx.Client(base_url=self.base_url, transport=transport)

    def _call(self, method: str, path: str, timeout: float, **kwargs) -> Any:
        try:
            resp = self._http.request(
                method, path, timeout=httpx.Timeout(timeout, connect=CONNECT_S), **kwargs
            )
        except httpx.TimeoutException as exc:
            raise ApiError(None, f"pas de réponse de l'API après {timeout:.0f} s ({path})") from exc
        except httpx.TransportError as exc:
            raise ApiError(
                None,
                f"API injoignable à {self.base_url} : lancer "
                "« uvicorn src.api.main:app » ou vérifier API_URL",
            ) from exc
        if resp.status_code >= 400:
            quoi = CODES.get(resp.status_code, "erreur")
            raise ApiError(resp.status_code, f"{quoi} ({resp.status_code}) : {_detail(resp)}")
        return resp.json()

    def slow_queries(self, db: str, n: int = 10, refresh: bool = False) -> dict:
        params = {"db": db, "n": n, "refresh": str(refresh).lower()}
        return self._call("GET", "/slow-queries", TIMEOUT_S, params=params)

    def analyze(self, queryid: int, db: str) -> dict:
        return self._call("GET", f"/analyze/{queryid}", TIMEOUT_S, params={"db": db})

    def recommend(self, queryid: int, db: str) -> dict:
        return self._call("GET", f"/recommend/{queryid}", TIMEOUT_RECOMMEND_S, params={"db": db})

    def estimate(self, sql: str, db: str) -> dict:
        return self._call("POST", "/estimate", TIMEOUT_S, json={"sql": sql, "db": db})

    def health(self) -> bool:
        """État de l'API pour l'en-tête (route /health de T11) : True si elle répond « ok »."""
        return self.health_detail()[0]

    def health_detail(self) -> tuple[bool, str]:
        """(True, "") si /health répond « ok », sinon (False, message lisible) pour la
        barre d'état (T21)."""
        try:
            rep = self._call("GET", "/health", CONNECT_S)
        except ApiError as exc:
            return False, exc.message
        statut = rep.get("status") if isinstance(rep, dict) else None
        if statut == "ok":
            return True, ""
        return False, f"/health a répondu « {statut} » au lieu de « ok »"
