"""Pilot Runner — programa abierto/auditable que el cliente instala en su equipo (F04).

Es el componente del modo **Cuenta externa** (`external_runner`): corre en una máquina
del cliente, usa el CLI de IA YA instalado y autenticado por el cliente (Codex de OpenAI,
Claude Code o Gemini CLI) y se conecta **saliente** al control plane de Pilot (N3) por
HTTPS para reclamar y ejecutar jobs.

Garantías de diseño (CRITERIA B3/B6):
  - **Pilot NO entra a la máquina del cliente:** el runner abre la conexión hacia Pilot
    (long-poll saliente). No abre puertos en la red del cliente.
  - **Pilot NO guarda credenciales del proveedor del cliente:** el runner usa la sesión
    local del CLI; solo viaja el token de runner (emparejamiento), nunca la API key/cuenta.
  - **Abierto/auditable:** sin dependencias externas (solo stdlib de Python). Cualquiera
    puede leer este paquete entero.

Comandos (naming mockeado respetado): `pilot-runner pair PILOT-XXXX-XXXX`,
`pilot-runner status`, `pilot-runner start`.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .errors import RunnerError
from .config import RunnerConfig
from .runner import PilotRunner

__all__ = ["RunnerError", "RunnerConfig", "PilotRunner", "__version__"]
