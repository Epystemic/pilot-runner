"""Contrato común de los adaptadores de proveedor (CLI local del cliente).

Un adaptador encapsula CÓMO se habla con un CLI de IA instalado en la máquina del
cliente: cómo detectarlo (instalado/versión/cuenta) y cómo ejecutarlo para resolver
un job de texto. El naming de cada CLI respeta el contrato `EXTERNAL_CONNECTORS` ya
mockeado en Pilot Desk (REPO_MAP §3): Codex de OpenAI (`codex`/`codex exec`),
Claude Code (`claude`/`claude -p`), Gemini CLI (`gemini`/`gemini --prompt`).

Testabilidad: la ejecución de subprocesos y la resolución de binarios se inyectan
(`runner`, `which`) para poder probar detección y construcción de comandos de forma
determinista, sin invocar CLIs reales.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from ..errors import (
    RunnerError,
    CLI_NOT_FOUND,
    NOT_AUTHENTICATED,
    PERMISSION_DENIED,
    TIMEOUT,
    RATE_LIMITED,
    EXECUTION_FAILED,
)


@dataclass
class CommandResult:
    """Resultado crudo de correr un comando local."""
    returncode: int
    stdout: str
    stderr: str


# Firma del ejecutor de comandos inyectable.
CommandRunner = Callable[[Sequence[str], int], CommandResult]
# Firma del resolvedor de binarios inyectable.
WhichFn = Callable[[str], Optional[str]]


def _default_runner(cmd: Sequence[str], timeout: int) -> CommandResult:
    """Ejecutor real por defecto: subprocess con timeout. Nunca cuelga."""
    try:
        proc = subprocess.run(
            list(cmd), capture_output=True, text=True, timeout=timeout,
        )
        return CommandResult(proc.returncode, proc.stdout or "", proc.stderr or "")
    except subprocess.TimeoutExpired:
        raise RunnerError(TIMEOUT, f"El comando excedió {timeout}s", retriable=True)
    except FileNotFoundError:
        raise RunnerError(CLI_NOT_FOUND, f"Binario no encontrado: {cmd[0]}")
    except PermissionError as e:
        raise RunnerError(PERMISSION_DENIED, f"Permisos insuficientes: {cmd[0]}", detail=str(e))


def _default_which(binary: str) -> Optional[str]:
    if os.path.isabs(binary):
        return binary if (os.path.exists(binary) and os.access(binary, os.X_OK)) else None
    return shutil.which(binary)


@dataclass
class DetectionResult:
    """Foto del estado de un proveedor en la máquina del cliente."""
    provider: str
    display_name: str
    login_command: str
    run_command: str
    installed: bool = False
    version: Optional[str] = None
    # authenticated: True/False si se hizo la sonda; None si no se verificó (modo rápido).
    authenticated: Optional[bool] = None
    capabilities: list[str] = field(default_factory=list)
    error_code: Optional[str] = None
    error_detail: Optional[str] = None

    @property
    def ok(self) -> bool:
        """Sin problema CONOCIDO: instalado, sin error y sin logout confirmado. Lenient
        (no exige sesión positivamente confirmada) — sirve para mostrar estado, NO para
        decidir si se publican capacidades. Para eso usar `usable`."""
        return self.installed and self.authenticated is not False and self.error_code is None

    @property
    def usable(self) -> bool:
        """Ejecutable de verdad: instalado + sesión local POSITIVAMENTE confirmada
        (`authenticated is True`) + sin error. Es el gate para publicar capacidades en
        pair/heartbeat: si la sesión no se pudo confirmar (`authenticated` None/False), el
        runner NO debe anunciarse como capaz (evita que el control plane le rutee jobs que
        no puede ejecutar y que el usuario vea un estado engañoso)."""
        return self.installed and self.authenticated is True and self.error_code is None

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "display_name": self.display_name,
            "login_command": self.login_command,
            "run_command": self.run_command,
            "installed": self.installed,
            "version": self.version,
            "authenticated": self.authenticated,
            "capabilities": list(self.capabilities),
            "ok": self.ok,
            "usable": self.usable,
            "error_code": self.error_code,
            "error_detail": self.error_detail,
        }


# Firmas en stderr/stdout que indican "no hay cuenta local iniciada".
_UNAUTH_SIGNATURES = (
    "not logged in", "please log in", "please login", "no logged-in", "unauthenticated",
    "authentication required", "run `login`", "run /login", "not authenticated", "no api key",
    "no credentials", "session expired", "logged out", "login required", "sign in",
    "iniciar sesión", "no se ha iniciado sesión", "invalid api key", "expired",
)
# Firmas que CONFIRMAN sesión local iniciada (para no depender solo del returncode).
_LOGGEDIN_SIGNATURES = (
    "logged in", "signed in", "authenticated as", "account:", "logged in as",
    "active account", "credentials found", "you are logged in", "sesión iniciada",
)
_RATE_SIGNATURES = ("rate limit", "quota", "too many requests", "429", "usage limit")


class ProviderAdapter:
    """Adaptador base. Las subclases definen el naming del CLI; la lógica de detección
    y ejecución vive aquí (común a los tres proveedores reales)."""

    provider: str = ""
    display_name: str = ""
    login_command: str = ""          # binario para iniciar sesión / detectar (ej. "codex")
    run_command: list[str] = []      # comando de ejecución (ej. ["codex", "exec"])
    default_capabilities: list[str] = ["text", "tools", "json"]

    def __init__(self, *, runner: CommandRunner | None = None,
                 which: WhichFn | None = None) -> None:
        self._run = runner or _default_runner
        self._which = which or _default_which

    # ── Detección ────────────────────────────────────────────────────────────
    def detect(self, *, deep: bool = False, timeout: int = 20) -> DetectionResult:
        """Detecta CLI instalado, versión y (si deep=True) cuenta local iniciada.

        Por defecto NO ejecuta el modelo (deep=False) para no incurrir en costo ni
        efectos: solo `which` + `--version`. La sonda de autenticación (deep=True)
        corre un comando mínimo del proveedor e interpreta su salida."""
        res = DetectionResult(
            provider=self.provider, display_name=self.display_name,
            login_command=self.login_command, run_command=" ".join(self.run_command),
            capabilities=list(self.default_capabilities),
        )
        path = self._which(self.login_command)
        if not path:
            res.installed = False
            res.error_code = CLI_NOT_FOUND
            res.error_detail = f"'{self.login_command}' no está instalado en el PATH"
            return res
        res.installed = True
        # Versión (best-effort; un CLI sin --version no es fatal).
        try:
            v = self._run([self.login_command, "--version"], 10)
            if v.returncode == 0:
                res.version = (v.stdout or v.stderr).strip().splitlines()[0][:80] or None
        except RunnerError:
            pass
        if deep:
            self._probe_auth(res, timeout=timeout)
        return res

    def _probe_auth(self, res: DetectionResult, *, timeout: int) -> None:
        """Sonda PROFUNDA de sesión local: corre un comando AUTH-SENSITIVE (de estado de
        login, NO `--version`) y clasifica la salida. Regla de oro: NUNCA declarar
        `authenticated=True` salvo confirmación positiva de sesión. Si no se puede
        confirmar → `authenticated=None` (desconocido) y, por tanto, NO usable.

        Por qué no `--version`: un binario instalado pero deslogueado responde `--version`
        con returncode 0; eso haría `authenticated=True` falsamente (bug detectado en audit).
        Una sonda de estado de login devuelve no-cero o una firma de logout cuando no hay
        cuenta iniciada, lo que permite distinguir instalado-pero-deslogueado."""
        try:
            out = self._run(self._auth_probe_command(), timeout)
        except RunnerError as e:
            res.error_code = e.code
            res.error_detail = e.detail or e.message
            # Un fallo de la sonda NO confirma sesión: a lo sumo False (si es auth), nunca True.
            res.authenticated = False if e.code == NOT_AUTHENTICATED else None
            return
        combined = f"{out.stdout}\n{out.stderr}".lower()
        if any(sig in combined for sig in _UNAUTH_SIGNATURES):
            res.authenticated = False
            res.error_code = NOT_AUTHENTICATED
            res.error_detail = "El CLI está instalado pero no hay cuenta local iniciada"
            return
        if any(sig in combined for sig in _RATE_SIGNATURES):
            # La cuenta existe pero ahora mismo no es usable de forma fiable → no confirmamos.
            res.error_code = RATE_LIMITED
            res.error_detail = "Límite de uso del proveedor alcanzado"
            res.authenticated = None
            return
        if out.returncode == 0 and (
            any(sig in combined for sig in _LOGGEDIN_SIGNATURES) or self._zero_means_authenticated()
        ):
            # La sonda de SESIÓN (no `--version`) salió OK → sesión confirmada.
            res.authenticated = True
            return
        # returncode != 0 sin firma clara, o salida ambigua: no podemos confirmar la
        # sesión → DESCONOCIDO (no usable). No marcamos error_code para no mentir
        # ("not_authenticated"); simplemente no se confirma y no se publican capacidades.
        res.authenticated = None
        res.error_detail = res.error_detail or (
            f"No se pudo confirmar la sesión local de {self.display_name} "
            f"(la sonda devolvió código {out.returncode})")

    def _auth_probe_command(self) -> list[str]:
        """Comando AUTH-SENSITIVE de estado de sesión local. Las subclases lo definen por
        proveedor. NUNCA debe ser `--version` (no prueba sesión)."""
        raise NotImplementedError(
            f"{type(self).__name__} debe definir _auth_probe_command() auth-sensitive")

    def _zero_means_authenticated(self) -> bool:
        """True si un returncode 0 de la sonda de sesión, por sí solo, confirma login
        (porque el comando de la subclase es un `login status`/`whoami` que sólo sale 0
        cuando hay cuenta iniciada). Las subclases cuya sonda NO tenga esa garantía deben
        devolver False y depender de `_LOGGEDIN_SIGNATURES`."""
        return False

    # ── Ejecución ──────────────────────────────────────────────────────────────
    def build_command(self, prompt: str) -> list[str]:
        """Construye el comando final de ejecución para un prompt de texto.
        Respeta el run_command mockeado de cada proveedor."""
        return [*self.run_command, prompt]

    def run(self, prompt: str, *, timeout: int = 120) -> str:
        """Ejecuta el CLI local con el prompt y devuelve el texto de salida.
        Lanza RunnerError tipado en caso de falla (CLI ausente / no autenticado /
        rate limit / error de ejecución)."""
        if not self._which(self.login_command):
            raise RunnerError(CLI_NOT_FOUND,
                              f"'{self.login_command}' no está instalado")
        out = self._run(self.build_command(prompt), timeout)
        combined = f"{out.stdout}\n{out.stderr}".lower()
        if out.returncode != 0:
            if any(sig in combined for sig in _UNAUTH_SIGNATURES):
                raise RunnerError(NOT_AUTHENTICATED,
                                  f"Cuenta local de {self.display_name} no iniciada",
                                  detail=out.stderr.strip()[:300])
            if any(sig in combined for sig in _RATE_SIGNATURES):
                raise RunnerError(RATE_LIMITED,
                                  f"Límite de uso de {self.display_name}",
                                  detail=out.stderr.strip()[:300], retriable=True)
            raise RunnerError(EXECUTION_FAILED,
                              f"{self.display_name} salió con código {out.returncode}",
                              detail=out.stderr.strip()[:300])
        return (out.stdout or "").strip()
