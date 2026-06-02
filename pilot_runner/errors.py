"""Errores tipados del Pilot Runner.

Categorías estables (códigos) para que el CLI y los tests distingan cada falla
sin parsear mensajes. Cubren los modos de error que B3 exige detectar: CLI no
instalado, cuenta local no autenticada, permisos insuficientes, desconexión de
red, respuesta inválida, rate limit y rechazo de autenticación del control plane.
"""

from __future__ import annotations

# ── Códigos de error (estables; los tests y la UX dependen de estos strings) ──
CLI_NOT_FOUND = "cli_not_found"            # el binario del CLI no está en el PATH
NOT_AUTHENTICATED = "not_authenticated"    # el CLI existe pero no hay cuenta local iniciada
PERMISSION_DENIED = "permission_denied"    # permisos insuficientes para ejecutar/leer
NETWORK_ERROR = "network_error"            # no se pudo hablar con el control plane
TIMEOUT = "timeout"                        # la ejecución del CLI excedió el tiempo
INVALID_RESPONSE = "invalid_response"      # el control plane devolvió algo no esperado
RATE_LIMITED = "rate_limited"              # límite de cuenta/uso del proveedor del cliente
NOT_PAIRED = "not_paired"                  # el runner no tiene token (falta `pair`)
AUTH_REJECTED = "auth_rejected"            # el control plane rechazó el token de runner
EXECUTION_FAILED = "execution_failed"      # el CLI corrió pero devolvió error
CONFIG_ERROR = "config_error"              # configuración del runner inválida (p.ej. endpoint no cifrado)


class RunnerError(Exception):
    """Error de dominio del runner. `code` es uno de los códigos de este módulo."""

    def __init__(self, code: str, message: str, *, detail: str | None = None,
                 retriable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        # retriable=True → el loop puede reintentar más tarde (típico de red).
        self.retriable = retriable

    def __str__(self) -> str:  # pragma: no cover - representación legible
        base = f"[{self.code}] {self.message}"
        return f"{base} — {self.detail}" if self.detail else base
