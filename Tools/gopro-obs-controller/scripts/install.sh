#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/gopro-obs-controller"
VENV_DIR="$PROJECT_DIR/.venv"

echo "[gopro-install] Proyecto: $PROJECT_DIR"

if [[ -f /etc/os-release ]]; then . /etc/os-release; echo "[gopro-install] OS: ${PRETTY_NAME:-unknown}"; fi

for cmd in python3 ffmpeg ffprobe; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "[gopro-install] Falta dependencia: $cmd" >&2
    echo "Instálala con el gestor de paquetes de Fedora (requiere confirmación manual), p. ej.: sudo dnf install ffmpeg python3" >&2
    exit 1
  fi
done

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  python3 -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install -e "$PROJECT_DIR" >/dev/null

mkdir -p "$BIN_DIR" "$CONFIG_DIR"
ln -sfn "$VENV_DIR/bin/gopro" "$BIN_DIR/gopro"

if [[ ! -f "$CONFIG_DIR/config.toml" ]]; then
  cp "$PROJECT_DIR/config/config.example.toml" "$CONFIG_DIR/config.toml"
  echo "[gopro-install] Config creada: $CONFIG_DIR/config.toml"
else
  echo "[gopro-install] Config existente preservada: $CONFIG_DIR/config.toml"
fi

"$VENV_DIR/bin/gopro" --help >/dev/null
echo "[gopro-install] Instalación OK. Asegura que $BIN_DIR esté en PATH."
echo "Uso: gopro doctor | gopro horizontal | gopro vertical | gopro stop"
