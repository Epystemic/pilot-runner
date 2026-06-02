"""Transporte runner ↔ control plane (Decisión #5: HTTP long-poll SALIENTE).

El runner SIEMPRE abre la conexión hacia Pilot (N3); nunca se exponen puertos del
cliente. Dos implementaciones del mismo contrato:

  · HttpTransport     — producción: urllib (stdlib, cero dependencias) contra N3.
  · InProcessTransport — pruebas/local: llama directo al control plane en memoria,
    reusando EXACTAMENTE el contrato de F03 (sin levantar servidor).

Mapeo de endpoints (ver api/endpoints/runner_endpoints.py):
  pair          → POST /runner/pair                 (público por código)
  heartbeat     → POST /runner/heartbeat            (Bearer rnr_*)
  next_job      → GET  /runner/jobs/next?wait=       (Bearer rnr_*; 204 = sin job)
  submit_result → POST /runner/jobs/{id}/result     (Bearer rnr_*)
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional, Protocol
from urllib.parse import urlsplit

from .errors import (
    RunnerError, NETWORK_ERROR, INVALID_RESPONSE, AUTH_REJECTED, NOT_PAIRED,
    CONFIG_ERROR,
)

# Hosts de loopback donde se permite `http://` (dev/local: el tráfico no sale del equipo).
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


class Transport(Protocol):
    def pair(self, code: str, *, name: Optional[str], provider: Optional[str],
             capabilities: Optional[list[str]], runner_version: Optional[str]) -> dict: ...

    def heartbeat(self, token: str, *, capabilities: Optional[list[str]],
                  runner_version: Optional[str]) -> dict: ...

    def next_job(self, token: str, *, wait: int) -> Optional[dict]: ...

    def submit_result(self, token: str, job_id: str, *, success: bool,
                      result: Optional[dict], error: Optional[str]) -> dict: ...


# ════════════════════════════════════════════════════════════════════════════
# HTTP (producción) — solo HTTPS saliente
# ════════════════════════════════════════════════════════════════════════════
class HttpTransport:
    def __init__(self, endpoint: str, *, default_timeout: int = 35) -> None:
        # F07 (CRITERIA B6 — cifrado en tránsito): el runner SOLO habla con Pilot por HTTPS.
        # `http://` plano se rechaza salvo loopback explícito (dev/local, el tráfico no sale del
        # equipo). Esto evita que un endpoint mal configurado mande el token de runner y los
        # prompts/respuestas del cliente en claro por la red.
        parts = urlsplit(endpoint)
        scheme = (parts.scheme or "").lower()
        host = (parts.hostname or "").lower()
        is_loopback = host in _LOOPBACK_HOSTS
        if scheme == "https":
            pass  # OK
        elif scheme == "http" and is_loopback:
            pass  # OK solo en loopback (dev/local)
        else:
            raise RunnerError(
                CONFIG_ERROR,
                "El endpoint del control plane debe usar HTTPS (cifrado en tránsito).",
                detail=f"endpoint no permitido: scheme={scheme or '<none>'} host={host or '<none>'} "
                       f"(http:// solo se acepta en loopback: {sorted(_LOOPBACK_HOSTS)})",
            )
        self.endpoint = endpoint.rstrip("/")
        self.default_timeout = default_timeout

    def _request(self, method: str, path: str, *, token: Optional[str] = None,
                 body: Optional[dict] = None, timeout: Optional[int] = None) -> tuple[int, Optional[dict]]:
        url = f"{self.endpoint}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.default_timeout) as resp:
                status = resp.getcode()
                raw = resp.read()
                if status == 204 or not raw:
                    return status, None
                return status, json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read()
            payload = None
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else None
            except Exception:
                payload = None
            return e.code, payload
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise RunnerError(NETWORK_ERROR, "No se pudo contactar al control plane",
                              detail=str(e), retriable=True)

    @staticmethod
    def _check(status: int, payload: Optional[dict]) -> dict:
        if status in (401, 403):
            code = (payload or {}).get("error", AUTH_REJECTED)
            raise RunnerError(AUTH_REJECTED, "El control plane rechazó el token de runner",
                              detail=str(code))
        if status >= 400:
            raise RunnerError(INVALID_RESPONSE,
                              f"Respuesta {status} del control plane",
                              detail=json.dumps(payload) if payload else None)
        if payload is None:
            raise RunnerError(INVALID_RESPONSE, "Respuesta vacía inesperada")
        return payload

    def pair(self, code, *, name, provider, capabilities, runner_version):
        status, payload = self._request("POST", "/runner/pair", body={
            "code": code, "name": name, "provider": provider,
            "capabilities": capabilities, "runner_version": runner_version})
        return self._check(status, payload)

    def heartbeat(self, token, *, capabilities, runner_version):
        status, payload = self._request("POST", "/runner/heartbeat", token=token, body={
            "capabilities": capabilities, "runner_version": runner_version})
        return self._check(status, payload)

    def next_job(self, token, *, wait):
        # El timeout HTTP debe superar el wait del long-poll.
        status, payload = self._request("GET", f"/runner/jobs/next?wait={int(wait)}",
                                        token=token, timeout=wait + 10)
        if status == 204:
            return None
        return self._check(status, payload)

    def submit_result(self, token, job_id, *, success, result, error):
        status, payload = self._request("POST", f"/runner/jobs/{job_id}/result", token=token, body={
            "success": success, "result": result, "error": error})
        return self._check(status, payload)


# ════════════════════════════════════════════════════════════════════════════
# In-process (pruebas/local) — reusa el control plane real en memoria
# ════════════════════════════════════════════════════════════════════════════
class InProcessTransport:
    """Habla con el control plane importándolo directo (sin red). Útil para tests y
    para `pilot-runner --local`. Traduce cp.RunnerError → RunnerError del runner."""

    def __init__(self) -> None:
        from managers import runner_control_plane as cp  # import perezoso (solo en N3)
        self._cp = cp

    def _wrap(self, fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except self._cp.RunnerError as e:
            if e.http_status in (401, 403):
                raise RunnerError(AUTH_REJECTED, e.message, detail=e.code)
            raise RunnerError(INVALID_RESPONSE, e.message, detail=e.code)

    def pair(self, code, *, name, provider, capabilities, runner_version):
        return self._wrap(self._cp.pair, code, name=name, provider=provider,
                          capabilities=capabilities, runner_version=runner_version)

    def heartbeat(self, token, *, capabilities, runner_version):
        if not token:
            raise RunnerError(NOT_PAIRED, "El runner no está emparejado")
        return self._wrap(self._cp.heartbeat, token, capabilities=capabilities,
                          runner_version=runner_version)

    def next_job(self, token, *, wait):
        if not token:
            raise RunnerError(NOT_PAIRED, "El runner no está emparejado")
        return self._wrap(self._cp.claim_next_job, token)

    def submit_result(self, token, job_id, *, success, result, error):
        if not token:
            raise RunnerError(NOT_PAIRED, "El runner no está emparejado")
        return self._wrap(self._cp.submit_result, token, job_id,
                          success=success, result=result, error=error)
