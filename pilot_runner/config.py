"""Configuración local del runner — vive SOLO en la máquina del cliente.

El token de runner se guarda únicamente acá (archivo 0600 bajo el home del runner).
Pilot nunca recibe credenciales del proveedor del cliente; solo el token de runner
(que el propio runner obtuvo al emparejar) viaja en las llamadas salientes.

Ubicación del estado: `$PILOT_RUNNER_HOME` o `~/.pilot-runner/`. No se hardcodea una
ruta del sistema; se respeta el home del usuario que corre el runner.
"""

from __future__ import annotations

import json
import os
import warnings
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Optional

DEFAULT_ENDPOINT = "https://n3.nabu.me"
CONFIG_FILENAME = "runner.json"


def runner_home() -> Path:
    """Directorio de estado del runner (creado con permisos restrictivos)."""
    env = os.getenv("PILOT_RUNNER_HOME")
    base = Path(env).expanduser() if env else (Path.home() / ".pilot-runner")
    return base


def default_endpoint() -> str:
    return (os.getenv("PILOT_RUNNER_ENDPOINT") or DEFAULT_ENDPOINT).rstrip("/")


@dataclass
class RunnerConfig:
    """Estado persistente del runner. `token` es el ÚNICO secreto, y solo local."""
    endpoint: str = field(default_factory=default_endpoint)
    provider: str = "openai"
    name: Optional[str] = None
    token: Optional[str] = None
    runner_id: Optional[str] = None
    institution_id: Optional[str] = None
    capabilities: list[str] = field(default_factory=lambda: ["text", "tools", "json"])
    runner_version: str = "0.1.0"
    # Parámetros del loop (Decisión #5: long-poll saliente).
    poll_wait: int = 25            # segundos de long-poll por ciclo
    heartbeat_interval: int = 30   # cada cuánto reenviar latido
    job_timeout: int = 120         # tope de ejecución del CLI por job

    @property
    def paired(self) -> bool:
        return bool(self.token and self.runner_id)

    # ── Persistencia ───────────────────────────────────────────────────────────
    @classmethod
    def path(cls) -> Path:
        return runner_home() / CONFIG_FILENAME

    @classmethod
    def load(cls) -> "RunnerConfig":
        p = cls.path()
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        known = {f for f in cls().__dict__.keys()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self) -> Path:
        home = runner_home()
        home.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(home, 0o700)
        except OSError as e:
            # F10 (P3): no fallar silencioso. En FS sin permisos POSIX (algunos Windows/redes) el
            # token podría quedar más accesible de lo deseado; avisar para que el operador lo sepa.
            warnings.warn(
                f"pilot-runner: no se pudo aplicar 0700 a {home} ({e}); "
                f"el directorio del runner podría no estar protegido."
            )
        p = self.path()
        # Escritura atómica + permisos 0600 (el token nunca debe quedar world-readable).
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError as e:
            warnings.warn(
                f"pilot-runner: no se pudo aplicar 0600 a {tmp} ({e}); "
                f"el token del runner podría quedar legible por otros usuarios."
            )
        os.replace(tmp, p)
        try:
            os.chmod(p, 0o600)
        except OSError as e:
            warnings.warn(
                f"pilot-runner: no se pudo aplicar 0600 a {p} ({e}); "
                f"el token del runner podría quedar legible por otros usuarios."
            )
        return p

    def redacted(self) -> dict:
        """Vista del config SIN el token (para imprimir/loguear sin filtrar secretos)."""
        d = asdict(self)
        if d.get("token"):
            d["token"] = "rnr_***"
        return d
