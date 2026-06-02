"""Fake runner determinista (CRITERIA B3/B7) — para pruebas y para F08.

No invoca ningún CLI real: siempre está "instalado y autenticado" y resuelve los
jobs con una respuesta DETERMINISTA derivada del prompt (mismo prompt → misma salida).
Permite probar el ciclo completo pair→job→result sin depender de Codex/Claude/Gemini.

Puede emular cualquier proveedor (`provider="openai"|"anthropic"|"gemini"`) para
ejercitar el ruteo por proveedor del control plane.
"""

from __future__ import annotations

import hashlib

from .base import DetectionResult, ProviderAdapter
from ..errors import RunnerError


class FakeAdapter(ProviderAdapter):
    """Adaptador determinista. `provider` configurable para emular un proveedor real."""

    display_name = "Fake Runner (pruebas)"
    login_command = "pilot-fake-cli"
    run_command = ["pilot-fake-cli", "run"]
    default_capabilities = ["text", "tools", "json"]

    def __init__(self, *, provider: str = "openai",
                 capabilities: list[str] | None = None,
                 installed: bool = True, authenticated: bool = True,
                 fail_with: RunnerError | None = None, **kw) -> None:
        super().__init__(**kw)
        self.provider = provider
        if capabilities is not None:
            self.default_capabilities = list(capabilities)
        self._installed = installed
        self._authenticated = authenticated
        self._fail_with = fail_with  # si se setea, run() lanza este error (simula fallas)

    def detect(self, *, deep: bool = False, timeout: int = 20) -> DetectionResult:
        res = DetectionResult(
            provider=self.provider, display_name=self.display_name,
            login_command=self.login_command, run_command=" ".join(self.run_command),
            installed=self._installed, version="fake-0.1.0",
            capabilities=list(self.default_capabilities),
        )
        if not self._installed:
            from ..errors import CLI_NOT_FOUND
            res.error_code = CLI_NOT_FOUND
            res.error_detail = "fake CLI marcado como no instalado"
            return res
        if deep:
            res.authenticated = self._authenticated
            if not self._authenticated:
                from ..errors import NOT_AUTHENTICATED
                res.error_code = NOT_AUTHENTICATED
                res.error_detail = "fake CLI marcado como no autenticado"
        return res

    def run(self, prompt: str, *, timeout: int = 120) -> str:
        if self._fail_with is not None:
            raise self._fail_with
        digest = hashlib.sha256((prompt or "").encode("utf-8")).hexdigest()[:12]
        return f"[fake:{self.provider}] respuesta determinista para prompt#{digest}"
