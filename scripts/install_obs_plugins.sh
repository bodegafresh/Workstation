#!/usr/bin/env bash
set -Eeuo pipefail

# OBS Plugin Installer for Fedora (RPM installation)
# Installs/repairs:
# - Move Transition
# - Source Clone
# - Source Record
# - Composite Blur
# - Shader Filter
# - Downstream Keyer
# - Waveform
#
# Existing RPM plugins such as Advanced Scene Switcher and Aitum Vertical
# are left untouched.

WORK_DIR="${HOME}/.cache/obs-plugin-builder"
LOG_DIR="${HOME}/obs-plugin-install-logs"
BACKUP_DIR="${HOME}/obs-plugin-backup-$(date +%Y%m%d-%H%M%S)"
PREFIX="/usr/local"
JOBS="$(nproc)"

declare -A REPOS=(
  ["move-transition"]="https://github.com/exeldro/obs-move-transition.git"
  ["source-clone"]="https://github.com/exeldro/obs-source-clone.git"
  ["source-record"]="https://github.com/exeldro/obs-source-record.git"
  ["composite-blur"]="https://github.com/FiniteSingularity/obs-composite-blur.git"
  ["shaderfilter"]="https://github.com/exeldro/obs-shaderfilter.git"
  ["downstream-keyer"]="https://github.com/exeldro/obs-downstream-keyer.git"
  ["waveform"]="https://github.com/phandasm/waveform.git"
)

SUCCESS=()
FAILED=()

blue()   { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
green()  { printf '\033[1;32mOK:\033[0m %s\n' "$*"; }
yellow() { printf '\033[1;33mAVISO:\033[0m %s\n' "$*"; }
red()    { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; }

die() {
  red "$*"
  exit 1
}

check_system() {
  blue "Verificando Fedora y OBS"

  command -v dnf >/dev/null || die "No se encontró dnf."
  command -v rpm >/dev/null || die "No se encontró rpm."
  rpm -q obs-studio >/dev/null 2>&1 || die "OBS Studio RPM no está instalado."

  if pgrep -x obs >/dev/null 2>&1; then
    die "OBS está abierto. Ciérralo antes de ejecutar el instalador."
  fi

  green "Detectado $(rpm -q obs-studio)"
}

install_dependencies() {
  blue "Instalando dependencias de compilación"

  sudo dnf install -y \
    git curl jq cmake ninja-build \
    gcc gcc-c++ make pkgconf-pkg-config \
    obs-studio-devel \
    qt6-qtbase-devel qt6-qtbase-private-devel qt6-qttools-devel \
    qt6-qtsvg-devel qt6-qtwayland-devel \
    fftw-devel \
    libcurl-devel openssl-devel \
    ffmpeg-free-devel \
    pipewire-devel \
    mesa-libGL-devel mesa-libEGL-devel \
    wayland-devel libX11-devel libxcb-devel \
    uthash-devel simde-devel
}

backup_plugins() {
  blue "Respaldando plugins instalados manualmente"
  mkdir -p "$BACKUP_DIR"

  local paths=(
    "$HOME/.config/obs-studio/plugins"
    "$HOME/.local/lib/obs-plugins"
    "/usr/local/lib/obs-plugins"
    "/usr/local/lib64/obs-plugins"
    "/usr/local/share/obs/obs-plugins"
  )

  local found=0
  for p in "${paths[@]}"; do
    if [[ -e "$p" ]]; then
      found=1
      local safe
      safe="$(sed 's#^/##;s#/#_#g' <<<"$p")"
      sudo cp -a "$p" "$BACKUP_DIR/$safe"
    fi
  done

  if (( found )); then
    green "Respaldo creado en $BACKUP_DIR"
  else
    yellow "No había plugins manuales previos que respaldar."
  fi
}

latest_tag() {
  local repo_url="$1"
  local slug="${repo_url#https://github.com/}"
  slug="${slug%.git}"

  curl -fsSL \
    -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/${slug}/releases/latest" |
    jq -r '.tag_name // empty'
}

clone_release() {
  local key="$1"
  local repo="$2"
  local src="$WORK_DIR/$key"
  local tag=""

  rm -rf "$src"
  tag="$(latest_tag "$repo" 2>/dev/null || true)"

  if [[ -n "$tag" ]]; then
    blue "$key: descargando release $tag"
    if git clone --depth 1 --branch "$tag" --recurse-submodules \
      --shallow-submodules "$repo" "$src"; then
      return 0
    fi
    yellow "$key: falló el tag; se usará la rama principal."
  fi

  git clone --depth 1 --recurse-submodules --shallow-submodules "$repo" "$src"
}

apply_gcc16_const_patch() {
  local src="$1"

  # GCC 16 diagnoses discarded const qualifiers more strictly.
  # Patch only the known pattern used by these OBS plugins.
  grep -RIl --include='*.c' \
    'char \*pos = strrchr(file_name' "$src" 2>/dev/null |
  while read -r file; do
    sed -i \
      's/char \*pos = strrchr(file_name/const char *pos = strrchr(file_name/' \
      "$file"
    green "Parche GCC 16 aplicado: $file"
  done
}

configure_build() {
  local key="$1"
  local src="$2"
  local build="$3"
  local log="$4"

  local extra=()

  case "$key" in
    waveform)
      extra+=(
        "-DPACKAGED_INSTALL=ON"
        "-DBUILTIN_FFTW=OFF"
      )
      ;;
    source-record)
      extra+=("-DBUILD_OUT_OF_TREE=ON")
      ;;
    downstream-keyer)
      extra+=("-DBUILD_OUT_OF_TREE=ON")
      ;;
    *)
      extra+=("-DBUILD_OUT_OF_TREE=ON")
      ;;
  esac

  cmake \
    -S "$src" \
    -B "$build" \
    -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$PREFIX" \
    -DCMAKE_INSTALL_LIBDIR=lib64 \
    "${extra[@]}" \
    >>"$log" 2>&1
}

normalize_source_record() {
  # Source Record may install redundant legacy paths.
  # Keep Fedora-friendly canonical paths only.
  sudo rm -rf \
    /usr/local/obs-plugins/64bit/source-record.so \
    /usr/local/data/obs-plugins/source-record

  if [[ -f /usr/local/lib/obs-plugins/source-record.so &&
        ! -f /usr/local/lib64/obs-plugins/source-record.so ]]; then
    sudo install -Dm755 \
      /usr/local/lib/obs-plugins/source-record.so \
      /usr/local/lib64/obs-plugins/source-record.so
    sudo rm -f /usr/local/lib/obs-plugins/source-record.so
  fi
}

build_plugin() {
  local key="$1"
  local repo="${REPOS[$key]}"
  local src="$WORK_DIR/$key"
  local build="$src/build"
  local log="$LOG_DIR/$key.log"

  : >"$log"
  blue "Procesando $key"

  if ! clone_release "$key" "$repo" >>"$log" 2>&1; then
    red "$key: no se pudo descargar. Log: $log"
    FAILED+=("$key")
    return
  fi

  apply_gcc16_const_patch "$src" | tee -a "$log"

  rm -rf "$build"

  if ! configure_build "$key" "$src" "$build" "$log"; then
    red "$key: falló CMake. Log: $log"
    FAILED+=("$key")
    return
  fi

  if ! cmake --build "$build" --parallel "$JOBS" >>"$log" 2>&1; then
    red "$key: falló la compilación. Log: $log"
    FAILED+=("$key")
    return
  fi

  if ! sudo cmake --install "$build" >>"$log" 2>&1; then
    red "$key: falló la instalación. Log: $log"
    FAILED+=("$key")
    return
  fi

  if [[ "$key" == "source-record" ]]; then
    normalize_source_record
  fi

  sudo ldconfig
  green "$key instalado"
  SUCCESS+=("$key")
}

verify_files() {
  blue "Plugins encontrados en /usr/local"

  find \
    /usr/local/lib64/obs-plugins \
    /usr/local/lib/obs-plugins \
    /usr/local/share/obs/obs-plugins \
    -maxdepth 4 \
    \( -type f -name '*.so' -o -type d -mindepth 1 \) \
    2>/dev/null |
    sort
}

print_summary() {
  printf '\n============================================================\n'
  printf 'RESUMEN DE INSTALACIÓN\n'
  printf '============================================================\n'

  if ((${#SUCCESS[@]})); then
    printf '\nInstalados correctamente:\n'
    printf '  - %s\n' "${SUCCESS[@]}"
  fi

  if ((${#FAILED[@]})); then
    printf '\nFallaron:\n'
    printf '  - %s\n' "${FAILED[@]}"
    printf '\nLogs: %s\n' "$LOG_DIR"
  fi

  printf '\nRespaldo: %s\n' "$BACKUP_DIR"
  printf '\nValidación recomendada:\n'
  printf '  obs --verbose 2>&1 | tee ~/obs-plugin-check.log\n'
  printf "  grep -Ei 'failed|error|module.*not|plugin.*not' ~/obs-plugin-check.log\n"
}

main() {
  check_system
  install_dependencies
  mkdir -p "$WORK_DIR" "$LOG_DIR"
  backup_plugins

  local order=(
    move-transition
    source-clone
    source-record
    composite-blur
    shaderfilter
    downstream-keyer
    waveform
  )

  for key in "${order[@]}"; do
    build_plugin "$key"
  done

  verify_files
  print_summary
}

main "$@"
