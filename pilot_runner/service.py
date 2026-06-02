"""Instalación como servicio: systemd (Linux) y LaunchAgent (macOS).

Genera el archivo de unidad/plist para que el runner arranque solo y se reinicie.
En v1 NO habilita ni arranca el servicio automáticamente: escribe el archivo e imprime
el comando exacto para activarlo (auditable; el cliente decide). Así el test puede
verificar el CONTENIDO sin mutar el sistema.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

SERVICE_LABEL = "cr.pilot.runner"   # macOS LaunchAgent label
SYSTEMD_UNIT_NAME = "pilot-runner.service"


def _python() -> str:
    return sys.executable or "python3"


def package_root() -> str:
    """Directorio que CONTIENE el paquete `pilot_runner/` (su parent).

    En una instalación real hecha por `install.sh` esto es `$PILOT_RUNNER_HOME`
    (donde quedó copiado `pilot_runner/` y también vive `runner.json`); en el repo
    de desarrollo es `N3/`. El servicio generado declara `PYTHONPATH=<package_root>`
    y `WorkingDirectory=<package_root>` para que `python -m pilot_runner` arranque
    SIN depender del cwd, del PATH ni del repo. Antes el servicio usaba `os.getcwd()`
    y no inyectaba `PYTHONPATH`, así que fuera del repo fallaba con
    `No module named pilot_runner` (P1 del audit B04).
    """
    return str(Path(__file__).resolve().parent.parent)


def systemd_unit(*, provider: str, endpoint: str, python: str | None = None,
                 working_dir: str | None = None) -> str:
    """Unidad systemd (modo usuario) para Linux."""
    py = python or _python()
    root = working_dir or package_root()
    return f"""[Unit]
Description=Pilot Runner — ejecutor de IA por cuenta externa (modelos_cli_como_alternativa)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=PILOT_RUNNER_ENDPOINT={endpoint}
Environment=PILOT_RUNNER_HOME={root}
Environment=PYTHONPATH={root}
WorkingDirectory={root}
ExecStart={py} -m pilot_runner --provider {provider} start
Restart=on-failure
RestartSec=5
# El runner solo abre conexiones SALIENTES; no necesita privilegios de red.
NoNewPrivileges=true

[Install]
WantedBy=default.target
"""


def launchagent_plist(*, provider: str, endpoint: str, python: str | None = None,
                      working_dir: str | None = None) -> str:
    """LaunchAgent (plist) para macOS."""
    py = python or _python()
    root = working_dir or package_root()
    log_dir = str(Path.home() / "Library" / "Logs")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{SERVICE_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{py}</string>
        <string>-m</string>
        <string>pilot_runner</string>
        <string>--provider</string>
        <string>{provider}</string>
        <string>start</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PILOT_RUNNER_ENDPOINT</key>
        <string>{endpoint}</string>
        <key>PILOT_RUNNER_HOME</key>
        <string>{root}</string>
        <key>PYTHONPATH</key>
        <string>{root}</string>
    </dict>
    <key>WorkingDirectory</key>
    <string>{root}</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>{log_dir}/pilot-runner.out.log</string>
    <key>StandardErrorPath</key>
    <string>{log_dir}/pilot-runner.err.log</string>
</dict>
</plist>
"""


def install_service(*, provider: str, endpoint: str, write: bool = True) -> dict:
    """Genera (y opcionalmente escribe) el archivo de servicio según el SO.
    Devuelve {path, kind, content, enable_command}. No habilita el servicio."""
    if sys.platform == "darwin":
        kind = "launchagent"
        path = Path.home() / "Library" / "LaunchAgents" / f"{SERVICE_LABEL}.plist"
        content = launchagent_plist(provider=provider, endpoint=endpoint)
        enable_cmd = f"launchctl load {path}"
    else:
        kind = "systemd"
        path = Path.home() / ".config" / "systemd" / "user" / SYSTEMD_UNIT_NAME
        content = systemd_unit(provider=provider, endpoint=endpoint)
        enable_cmd = f"systemctl --user enable --now {SYSTEMD_UNIT_NAME}"
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return {"path": str(path), "kind": kind, "content": content, "enable_command": enable_cmd}


def uninstall_instructions() -> dict:
    """Comandos para desinstalar el servicio según el SO."""
    if sys.platform == "darwin":
        path = Path.home() / "Library" / "LaunchAgents" / f"{SERVICE_LABEL}.plist"
        return {"kind": "launchagent",
                "commands": [f"launchctl unload {path}", f"rm {path}"]}
    path = Path.home() / ".config" / "systemd" / "user" / SYSTEMD_UNIT_NAME
    return {"kind": "systemd",
            "commands": [f"systemctl --user disable --now {SYSTEMD_UNIT_NAME}", f"rm {path}"]}
