"""Registro de adaptadores de proveedor."""

from __future__ import annotations

from .base import ProviderAdapter, DetectionResult, CommandResult
from .providers import OpenAICodexAdapter, AnthropicClaudeAdapter, GeminiCLIAdapter
from .fake import FakeAdapter

# Proveedores reales soportados en v1.
ADAPTERS: dict[str, type[ProviderAdapter]] = {
    "openai": OpenAICodexAdapter,
    "anthropic": AnthropicClaudeAdapter,
    "gemini": GeminiCLIAdapter,
}

PROVIDERS = tuple(ADAPTERS.keys())


def get_adapter(provider: str, **kw) -> ProviderAdapter:
    """Instancia el adaptador del proveedor. `provider='fake'` → FakeAdapter."""
    key = (provider or "").strip().lower()
    if key == "fake":
        return FakeAdapter(**kw)
    cls = ADAPTERS.get(key)
    if cls is None:
        raise ValueError(f"Proveedor no soportado: {provider!r}. Use uno de {PROVIDERS} o 'fake'.")
    return cls(**kw)


def detect_all(*, deep: bool = False, **kw) -> list[DetectionResult]:
    """Detecta los tres proveedores reales (para `pilot-runner status`/`detect`)."""
    return [ADAPTERS[p](**kw).detect(deep=deep) for p in PROVIDERS]


__all__ = [
    "ProviderAdapter", "DetectionResult", "CommandResult", "FakeAdapter",
    "OpenAICodexAdapter", "AnthropicClaudeAdapter", "GeminiCLIAdapter",
    "ADAPTERS", "PROVIDERS", "get_adapter", "detect_all",
]
