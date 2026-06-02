"""Adaptadores de los tres proveedores soportados en v1.

El naming respeta EXACTAMENTE el contrato `EXTERNAL_CONNECTORS` mockeado en Pilot Desk
(REPO_MAP §3, líneas 303-305):
  - OpenAI  → "Codex de OpenAI",  login `codex`,  run `codex exec`
  - Anthropic → "Claude Code",    login `claude`, run `claude -p`
  - Gemini  → "Gemini CLI",       login `gemini`, run `gemini --prompt`

Las capacidades por defecto son aproximadas (texto/tools/json), coherentes con el corte
MUST-v1 de CRITERIA §C1 (texto/tools/JSON ejecutables por CLI). La visión queda como
excepción gateada salvo que la cuenta del CLI la soporte.
"""

from __future__ import annotations

from .base import ProviderAdapter


# Las sondas de sesión (auth-sensitive, NUNCA `--version`) son comandos de ESTADO DE LOGIN
# por proveedor. Modo de fallo SEGURO: si el subcomando no existe en una versión del CLI,
# sale con código != 0 → el adaptador devuelve `authenticated=None` (desconocido, NO usable),
# nunca un falso positivo. La red de seguridad final es la ejecución real del job, que
# reporta `not_authenticated` y dispara fallback sin pérdida silenciosa (runner.run()).


class OpenAICodexAdapter(ProviderAdapter):
    provider = "openai"
    display_name = "Codex de OpenAI"
    login_command = "codex"
    run_command = ["codex", "exec"]
    default_capabilities = ["text", "tools", "json"]

    def _auth_probe_command(self) -> list[str]:
        # `codex login status`: sale 0 + cuenta cuando hay sesión; no-cero / "Not logged in" si no.
        return ["codex", "login", "status"]

    def _zero_means_authenticated(self) -> bool:
        return True


class AnthropicClaudeAdapter(ProviderAdapter):
    provider = "anthropic"
    display_name = "Claude Code"
    login_command = "claude"
    run_command = ["claude", "-p"]
    default_capabilities = ["text", "tools", "json"]

    def build_command(self, prompt: str) -> list[str]:
        # Claude Code: modo print con salida de texto plano (mismo patrón que el seed
        # ai_cli_service.py que generaliza el runner).
        return ["claude", "-p", prompt, "--output-format", "text"]

    def _auth_probe_command(self) -> list[str]:
        # Estado de autenticación de Claude Code (sin invocar al modelo → sin costo).
        return ["claude", "auth", "status"]

    def _zero_means_authenticated(self) -> bool:
        return True


class GeminiCLIAdapter(ProviderAdapter):
    provider = "gemini"
    display_name = "Gemini CLI"
    login_command = "gemini"
    run_command = ["gemini", "--prompt"]
    default_capabilities = ["text", "tools", "json"]

    def _auth_probe_command(self) -> list[str]:
        # Estado de cuenta de Gemini CLI (sin prompt al modelo → sin costo).
        return ["gemini", "auth", "status"]

    def _zero_means_authenticated(self) -> bool:
        return True
