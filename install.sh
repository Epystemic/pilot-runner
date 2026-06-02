#!/usr/bin/env bash
#
# Pilot Runner — instalador (naming mockeado: https://pilot.cr/runner/install.sh)
#
# Este script es el destino de:  curl -fsSL https://pilot.cr/runner/install.sh | bash
# PUBLICARLO en pilot.cr/runner/install.sh es una COMPUERTA EXTERNA (NEEDS_USER_DECISION):
# este archivo es el contenido auditable, todavía NO publicado.
#
# Qué hace:
#   1. Verifica python3 (el runner es 100% stdlib, cero dependencias).
#   2. Instala el paquete pilot_runner en el home del runner ($PILOT_RUNNER_HOME/pilot_runner).
#      Fuente: un directorio LOCAL (RUNNER_SRC_DIR, modo auditable/pruebas) o un tarball
#      del repo público (RUNNER_SRC_URL, al publicar = COMPUERTA EXTERNA).
#   3. Crea un wrapper `pilot-runner` en ~/.local/bin que apunta al paquete instalado
#      (PYTHONPATH=$PILOT_RUNNER_HOME), de modo que funciona desde CUALQUIER carpeta.
#   4. Imprime los próximos pasos (pair / start).
#
# NO instala ningún CLI de IA: el cliente ya tiene su Codex/Claude/Gemini instalado y con
# sesión iniciada. NO pide credenciales: la cuenta del proveedor vive solo en la máquina
# del cliente; a Pilot solo viaja el token de runner del emparejamiento.

set -euo pipefail

PILOT_RUNNER_HOME="${PILOT_RUNNER_HOME:-$HOME/.pilot-runner}"
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
# Fuente del paquete:
#  · RUNNER_SRC_DIR : directorio LOCAL que contiene `pilot_runner/` (modo auditable/pruebas).
#  · RUNNER_SRC_URL : (al publicar) tarball del repo público — COMPUERTA EXTERNA pendiente.
RUNNER_SRC_DIR="${RUNNER_SRC_DIR:-}"
RUNNER_SRC_URL="${RUNNER_SRC_URL:-https://pilot.cr/runner/pilot_runner.tar.gz}"

echo "==> Pilot Runner — instalación"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: se requiere python3 (no se encontró en el PATH)." >&2
  exit 1
fi

mkdir -p "$PILOT_RUNNER_HOME" "$BIN_DIR"
chmod 700 "$PILOT_RUNNER_HOME"

if [ -n "$RUNNER_SRC_DIR" ]; then
  if [ ! -d "$RUNNER_SRC_DIR/pilot_runner" ]; then
    echo "ERROR: RUNNER_SRC_DIR=$RUNNER_SRC_DIR no contiene un paquete pilot_runner/." >&2
    exit 1
  fi
  echo "==> Instalando el runner desde $RUNNER_SRC_DIR (modo local/auditable)"
  rm -rf "$PILOT_RUNNER_HOME/pilot_runner"
  cp -R "$RUNNER_SRC_DIR/pilot_runner" "$PILOT_RUNNER_HOME/pilot_runner"
else
  echo "==> Descargando el runner desde $RUNNER_SRC_URL"
  curl -fsSL "$RUNNER_SRC_URL" | tar -xz -C "$PILOT_RUNNER_HOME"
fi

# Verificación dura: el paquete tiene que haber quedado instalado de verdad.
if [ ! -f "$PILOT_RUNNER_HOME/pilot_runner/__main__.py" ]; then
  echo "ERROR: la instalación no produjo $PILOT_RUNNER_HOME/pilot_runner/__main__.py." >&2
  echo "       (Publicar pilot.cr/runner/pilot_runner.tar.gz es una compuerta externa pendiente;" >&2
  echo "        para pruebas use RUNNER_SRC_DIR apuntando a un checkout local del paquete.)" >&2
  exit 1
fi

# El wrapper apunta al paquete INSTALADO vía PYTHONPATH → corre desde cualquier directorio,
# sin depender del repo ni del cwd.
cat > "$BIN_DIR/pilot-runner" <<EOF
#!/usr/bin/env bash
exec env PYTHONPATH="$PILOT_RUNNER_HOME\${PYTHONPATH:+:\$PYTHONPATH}" python3 -m pilot_runner "\$@"
EOF
chmod +x "$BIN_DIR/pilot-runner"

echo "==> Instalado en $PILOT_RUNNER_HOME/pilot_runner. Asegurate de tener $BIN_DIR en tu PATH."
echo
echo "Próximos pasos:"
echo "  1) Iniciá sesión en tu CLI de IA (una vez):  codex   |   claude   |   gemini"
echo "  2) Emparejá este runner con tu organización: pilot-runner pair PILOT-XXXX-XXXX"
echo "  3) Arrancá el runner:                          pilot-runner start"
echo "  (opcional) Instalar como servicio:             pilot-runner install-service"
