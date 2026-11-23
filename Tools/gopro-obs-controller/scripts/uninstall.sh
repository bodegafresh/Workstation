#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/gopro-obs-controller"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/gopro-obs-controller"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/gopro-obs-controller"

if [[ -L "$BIN_DIR/gopro" ]]; then
  target="$(readlink -f "$BIN_DIR/gopro" || true)"
  if [[ "$target" == "$PROJECT_DIR/.venv/bin/gopro" ]]; then
    rm -f "$BIN_DIR/gopro"
    echo "[gopro-uninstall] Eliminado enlace $BIN_DIR/gopro"
  else
    echo "[gopro-uninstall] $BIN_DIR/gopro apunta a otro destino; no se elimina"
  fi
fi

rm -rf "$PROJECT_DIR/.venv" "$PROJECT_DIR/src/gopro_obs_controller.egg-info" "$PROJECT_DIR/.pytest_cache"
rm -rf "$RUNTIME_DIR"
echo "[gopro-uninstall] Conservados config/logs en $CONFIG_DIR y $STATE_DIR (elimina manualmente si deseas)."
