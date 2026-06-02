"""CLI `pilot-runner` — naming mockeado respetado (REPO_MAP §3).

Comandos:
  pilot-runner pair PILOT-XXXX-XXXX   → empareja contra el control plane y guarda el token
  pilot-runner status                 → estado local + detección de CLIs + estado remoto
  pilot-runner start                  → arranca el loop (latido + long-poll + ejecución)
  pilot-runner detect                 → detección de los CLIs de IA instalados
  pilot-runner install-service        → genera systemd/LaunchAgent
  pilot-runner uninstall-service      → instrucciones de desinstalación

Flags globales: --provider {openai|anthropic|gemini|fake}, --endpoint URL, --local
(usa el control plane en proceso, sin red — para pruebas).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Optional

from . import __version__
from .adapters import PROVIDERS, get_adapter, detect_all
from .config import RunnerConfig
from .errors import RunnerError
from .runner import PilotRunner
from .transport import HttpTransport, InProcessTransport


def _build_runner(args) -> PilotRunner:
    cfg = RunnerConfig.load()
    if args.endpoint:
        cfg.endpoint = args.endpoint.rstrip("/")
    if args.provider:
        cfg.provider = args.provider
    adapter = get_adapter(args.provider or cfg.provider)
    transport = InProcessTransport() if args.local else HttpTransport(cfg.endpoint)
    return PilotRunner(cfg, adapter=adapter, transport=transport)


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


# ── Subcomandos ─────────────────────────────────────────────────────────────
def cmd_pair(args) -> int:
    runner = _build_runner(args)
    try:
        res = runner.pair(args.code)
    except RunnerError as e:
        print(f"Error al emparejar: {e}", file=sys.stderr)
        return 1
    print("Runner emparejado correctamente.")
    _print(res)
    return 0


def cmd_status(args) -> int:
    runner = _build_runner(args)
    status = runner.local_status(deep=args.deep)
    _print(status)
    return 0


def cmd_detect(args) -> int:
    if args.provider and args.provider != "fake":
        det = [get_adapter(args.provider).detect(deep=args.deep).to_dict()]
    else:
        det = [d.to_dict() for d in detect_all(deep=args.deep)]
    _print(det)
    return 0


def cmd_start(args) -> int:
    runner = _build_runner(args)
    if not runner.config.paired:
        print("El runner no está emparejado. Corré: pilot-runner pair PILOT-XXXX-XXXX",
              file=sys.stderr)
        return 1
    try:
        summary = runner.run_forever(max_cycles=args.max_cycles)
    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")
        return 0
    _print(summary)
    return 0


def cmd_install_service(args) -> int:
    from .service import install_service
    runner = _build_runner(args)
    info = install_service(provider=runner.config.provider, endpoint=runner.config.endpoint,
                           write=not args.dry_run)
    print(f"Servicio {info['kind']} {'(dry-run, no escrito)' if args.dry_run else 'escrito en'} "
          f"{info['path']}")
    print("Para activarlo:")
    print(f"  {info['enable_command']}")
    if args.show:
        print("\n--- contenido ---\n" + info["content"])
    return 0


def cmd_uninstall_service(args) -> int:
    from .service import uninstall_instructions
    info = uninstall_instructions()
    print(f"Desinstalar servicio {info['kind']}:")
    for c in info["commands"]:
        print(f"  {c}")
    return 0


# ── Parser ──────────────────────────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pilot-runner",
        description="Pilot Runner — ejecuta IA con tu cuenta externa (Cuenta externa).")
    p.add_argument("--version", action="version", version=f"pilot-runner {__version__}")
    p.add_argument("--provider", choices=[*PROVIDERS, "fake"], default=None,
                   help="Proveedor del CLI de IA (Codex/Claude/Gemini).")
    p.add_argument("--endpoint", default=None, help="URL del control plane de Pilot.")
    p.add_argument("--local", action="store_true",
                   help="Usar el control plane en proceso (pruebas, sin red).")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("pair", help="Empareja con un código PILOT-XXXX-XXXX.")
    sp.add_argument("code", help="Código de emparejamiento PILOT-XXXX-XXXX.")
    sp.set_defaults(func=cmd_pair)

    sp = sub.add_parser("status", help="Estado local + detección + estado remoto.")
    sp.add_argument("--deep", action="store_true", help="Sondear cuenta local iniciada.")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("detect", help="Detecta los CLIs de IA instalados.")
    sp.add_argument("--deep", action="store_true", help="Sondear cuenta local iniciada.")
    sp.set_defaults(func=cmd_detect)

    sp = sub.add_parser("start", help="Arranca el loop del runner.")
    sp.add_argument("--max-cycles", type=int, default=None,
                    help="Acota el número de ciclos (pruebas).")
    sp.set_defaults(func=cmd_start)

    sp = sub.add_parser("install-service", help="Genera systemd/LaunchAgent.")
    sp.add_argument("--dry-run", action="store_true", help="No escribe el archivo.")
    sp.add_argument("--show", action="store_true", help="Imprime el contenido generado.")
    sp.set_defaults(func=cmd_install_service)

    sp = sub.add_parser("uninstall-service", help="Instrucciones de desinstalación.")
    sp.set_defaults(func=cmd_uninstall_service)
    return p


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except RunnerError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
