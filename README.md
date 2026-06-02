# Pilot Runner

Programa **abierto y auditable** que corre en un equipo del cliente y ejecuta IA usando el
CLI que el cliente ya tiene instalado y autenticado (**Codex de OpenAI**, **Claude Code** o
**Gemini CLI**). Es el componente del modo **Cuenta externa** (`external_runner`) del
proyecto `modelos_cli_como_alternativa` (Frente 4 / F04).

## Garantías de seguridad

- **Pilot no entra a tu máquina.** El runner abre conexiones **salientes** (HTTPS) hacia
  el control plane de Pilot (long-poll). No se abren puertos en tu red.
- **Pilot no guarda tus credenciales.** El runner usa la sesión local de tu CLI. A Pilot
  solo viaja el **token de runner** que obtenés al emparejar (revocable, atado a tu
  organización). El token vive solo en `~/.pilot-runner/runner.json` (permisos `0600`).
- **Sin dependencias externas.** 100% biblioteca estándar de Python: leíble y auditable de
  punta a punta.

## Instalación

```bash
curl -fsSL https://pilot.cr/runner/install.sh | bash   # (publicación = compuerta externa)
```

O directo con el paquete:

```bash
python3 -m pilot_runner --help
```

## Uso

```bash
# 1) Iniciá sesión en tu CLI de IA (una vez), por fuera del runner:
codex        # Codex de OpenAI
claude       # Claude Code
gemini       # Gemini CLI

# 2) Emparejá el runner con tu organización (código desde la pestaña "Cuenta externa"):
pilot-runner --provider openai pair PILOT-XXXX-XXXX

# 3) Verificá estado y detección:
pilot-runner status --deep

# 4) Arrancá el runner:
pilot-runner start

# (opcional) Instalalo como servicio (systemd en Linux, LaunchAgent en macOS):
pilot-runner install-service
```

## Adaptadores (naming respetado)

| Proveedor | Producto      | login    | ejecución        | capacidades v1   |
|-----------|---------------|----------|------------------|------------------|
| openai    | Codex de OpenAI | `codex`  | `codex exec`     | text, tools, json |
| anthropic | Claude Code   | `claude` | `claude -p`      | text, tools, json |
| gemini    | Gemini CLI    | `gemini` | `gemini --prompt`| text, tools, json |

## Fake runner (pruebas)

`--provider fake` usa un adaptador determinista (sin CLI real) que resuelve los jobs con
una respuesta reproducible. Se usa en la suite de pruebas y en F08:

```bash
pilot-runner --provider fake --local start --max-cycles 1
```

## Qué pasa si el runner se apaga

No pasa nada en Pilot. Cada job es una fila durable en el control plane con dos timeouts
(visibility + pending-wait): si el runner no responde, el job se reencola o expira y el
resolver aplica el **fallback** elegido (Pilot / BYOK / pausa / error). **Cero pérdida
silenciosa** — requisito crítico de Community Manager.

## Pruebas

```bash
cd N3 && .venv/bin/python -m tests.test_pilot_runner
```
