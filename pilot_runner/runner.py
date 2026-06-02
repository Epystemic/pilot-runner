"""Motor del Pilot Runner: empareja, late, reclama jobs y los ejecuta con el CLI local.

Generaliza el patrón semilla `services/ai_cli_service.py` (CLI local → texto/JSON, sin
lanzar hacia arriba) al modelo cliente-saliente del modo `external_runner`.

Robustez (CRITERIA B3 + Decisión #5):
  - El loop NUNCA crashea por un error de red o de CLI: clasifica, reintenta o reporta
    fallo del job (el control plane aplica fallback). "El runner se desconecta sin romper
    Pilot" → es el control plane quien expira/reencola el job (F03).
  - Un job que el CLI no puede ejecutar (no autenticado, rate limit, etc.) se reporta como
    fallo con error legible → fallback en el resolver, sin pérdida silenciosa.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from .adapters import ProviderAdapter, get_adapter
from .config import RunnerConfig
from .errors import RunnerError, NETWORK_ERROR, NOT_PAIRED, AUTH_REJECTED
from .transport import Transport, HttpTransport

logger = logging.getLogger("pilot_runner")


class PilotRunner:
    def __init__(self, config: RunnerConfig, *, adapter: Optional[ProviderAdapter] = None,
                 transport: Optional[Transport] = None,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self.adapter = adapter or get_adapter(config.provider)
        self.transport = transport or HttpTransport(config.endpoint)
        self._sleep = sleep
        self._clock = clock

    # ── Emparejamiento ───────────────────────────────────────────────────────
    def _advertised_capabilities(self):
        """Capacidades que el runner puede REALMENTE ejecutar ahora mismo.

        Corre una detección PROFUNDA (instalado + sesión local confirmada) y solo si el
        CLI es `usable` publica sus capacidades. Si la sesión no se puede confirmar →
        publica `[]`: el control plane NO le ruteará jobs (filtra por capacidades) y el
        usuario ve un estado honesto (conectado pero sin capacidades hasta iniciar sesión),
        en vez de un runner "capaz" que fallaría cada job. Devuelve (caps, detection)."""
        det = self.adapter.detect(deep=True)
        if det.usable:
            return list(det.capabilities), det
        logger.warning(
            "CLI %s no usable (installed=%s authenticated=%s error=%s): se publican 0 "
            "capacidades hasta confirmar sesión local.",
            det.display_name, det.installed, det.authenticated, det.error_code)
        return [], det

    def pair(self, code: str) -> dict:
        """Canjea el código PILOT-XXXX-XXXX por un token de runner y lo guarda LOCAL.
        Reporta al control plane el proveedor y SOLO las capacidades que el CLI puede
        ejecutar de verdad (sesión local confirmada); si no hay sesión → 0 capacidades."""
        caps, det = self._advertised_capabilities()
        res = self.transport.pair(
            code, name=self.config.name, provider=self.adapter.provider,
            capabilities=caps, runner_version=self.config.runner_version)
        self.config.token = res["runner_token"]
        self.config.runner_id = res["runner_id"]
        self.config.institution_id = res.get("institution_id")
        self.config.provider = self.adapter.provider
        self.config.capabilities = list(caps)
        self.config.save()
        logger.info("Runner emparejado (runner_id=%s, usable=%s, capacidades=%s)",
                    self.config.runner_id, det.usable, caps)
        # Devolvemos SIN el token (no se loguea ni se reimprime el secreto).
        return {"runner_id": res["runner_id"], "institution_id": res.get("institution_id"),
                "provider": self.adapter.provider, "capabilities": caps,
                "usable": det.usable, "detection": det.to_dict()}

    def heartbeat(self) -> dict:
        self._require_paired()
        caps, _ = self._advertised_capabilities()
        return self.transport.heartbeat(
            self.config.token, capabilities=caps,
            runner_version=self.config.runner_version)

    # ── Ciclo de jobs ──────────────────────────────────────────────────────────
    def poll_once(self, *, wait: Optional[int] = None) -> dict:
        """Reclama y ejecuta a lo sumo un job. Devuelve un resumen del ciclo.
        Nunca lanza por error de ejecución del CLI: lo reporta como fallo del job."""
        self._require_paired()
        wait = self.config.poll_wait if wait is None else wait
        job = self.transport.next_job(self.config.token, wait=wait)
        if not job:
            return {"action": "idle"}
        job_id = job["job_id"]
        prompt = self._extract_prompt(job.get("payload") or {})
        try:
            output = self.adapter.run(prompt, timeout=self.config.job_timeout)
        except RunnerError as e:
            # El CLI falló (no autenticado / rate limit / error): reportamos fallo →
            # el control plane reintenta o cae a fallback. Sin pérdida silenciosa.
            logger.warning("Job %s falló al ejecutar: %s", job_id, e)
            self.transport.submit_result(self.config.token, job_id, success=False,
                                         result=None, error=str(e))
            return {"action": "failed", "job_id": job_id, "error_code": e.code}
        res = self.transport.submit_result(
            self.config.token, job_id, success=True,
            result={"text": output, "provider": self.adapter.provider}, error=None)
        return {"action": "done", "job_id": job_id, "status": res.get("status")}

    def run_forever(self, *, stop: Optional[threading.Event] = None,
                    max_cycles: Optional[int] = None,
                    backoff_base: float = 1.0, backoff_max: float = 30.0) -> dict:
        """Loop principal: latido periódico + long-poll + ejecución. Resiliente a la red.
        `stop` permite apagado ordenado; `max_cycles` acota el loop en pruebas;
        `backoff_base=0` desactiva la espera entre reintentos (pruebas deterministas)."""
        self._require_paired()
        stop = stop or threading.Event()
        last_hb = 0.0
        backoff = backoff_base
        cycles = 0
        summary = {"done": 0, "failed": 0, "idle": 0, "errors": 0}
        logger.info("Pilot Runner iniciado (provider=%s, endpoint=%s)",
                    self.config.provider, self.config.endpoint)
        while not stop.is_set():
            if max_cycles is not None and cycles >= max_cycles:
                break
            cycles += 1
            now = self._clock()
            try:
                if now - last_hb >= self.config.heartbeat_interval:
                    self.heartbeat()
                    last_hb = now
                r = self.poll_once()
                summary[r["action"]] = summary.get(r["action"], 0) + 1
                backoff = 1.0  # se recuperó: resetear backoff
            except RunnerError as e:
                summary["errors"] += 1
                if e.code == AUTH_REJECTED:
                    # Token revocado/inválido: detener el loop (requiere re-emparejar).
                    logger.error("Token rechazado por el control plane; deteniendo: %s", e)
                    break
                # Red u otro error retriable: backoff exponencial acotado, sin crashear.
                logger.warning("Ciclo con error (%s); reintentando en %.0fs", e.code, backoff)
                if backoff > 0 and stop.wait(backoff):
                    break
                backoff = min(backoff * 2, backoff_max) if backoff > 0 else 0.0
        logger.info("Pilot Runner detenido. Resumen: %s", summary)
        return summary

    # ── Estado local ─────────────────────────────────────────────────────────
    def local_status(self, *, deep: bool = False) -> dict:
        det = self.adapter.detect(deep=deep)
        return {
            "paired": self.config.paired,
            "runner_id": self.config.runner_id,
            "institution_id": self.config.institution_id,
            "endpoint": self.config.endpoint,
            "provider": self.config.provider,
            "detection": det.to_dict(),
        }

    # ── Internos ───────────────────────────────────────────────────────────────
    def _require_paired(self) -> None:
        if not self.config.paired:
            raise RunnerError(NOT_PAIRED,
                              "El runner no está emparejado. Corré: pilot-runner pair PILOT-XXXX-XXXX")

    @staticmethod
    def _extract_prompt(payload: dict) -> str:
        """Saca el texto a ejecutar del payload del job. Tolera varias formas comunes."""
        for key in ("prompt", "text", "input", "message"):
            v = payload.get(key)
            if isinstance(v, str) and v.strip():
                return v
        # Fallback: serializa el payload (el CLI decide qué hacer con él).
        import json
        return json.dumps(payload, ensure_ascii=False)
