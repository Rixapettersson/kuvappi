#!/usr/bin/env bash
# Installs Kuvappi for the current user only. No administrator rights needed.
#   bash install.sh            install, or update to this version
#   bash install.sh --remove   remove the program; events and looks stay
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
target="$HOME/.local/opt/kuvappi"
menu="$data/applications/kuvappi.desktop"
icon="$data/icons/hicolor/scalable/apps/kuvappi.svg"
old_target="$HOME/.local/opt/photo-app"
old_menu="$data/applications/photo-app.desktop"
old_icon="$data/icons/hicolor/scalable/apps/photo-app.svg"

if [[ "${1:-}" == "--remove" ]]; then
    rm -rf -- "$target" "$old_target"
    rm -f -- "$menu" "$icon" "$old_menu" "$old_icon"
    echo "Kuvappi was removed. Your events, looks and photos are still there."
    exit 0
fi

# What each family of systems calls the packages that are needed besides a normal desktop.
if command -v pacman >/dev/null; then
    get_python="sudo pacman -S --needed python"
    get_libraries="sudo pacman -S --needed xcb-util-cursor xcb-util-wm xcb-util-keysyms libxkbcommon-x11"
elif command -v apt-get >/dev/null; then
    get_python="sudo apt install python3-venv"
    get_libraries="sudo apt install libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxkbcommon-x11-0"
elif command -v dnf >/dev/null; then
    get_python="sudo dnf install python3"
    get_libraries="sudo dnf install xcb-util-cursor xcb-util-wm xcb-util-keysyms libxkbcommon-x11"
else
    get_python="" get_libraries=""
fi
if ! command -v python3 >/dev/null; then
    echo "Python is missing. Install it${get_python:+ with:  $get_python}"
    exit 1
fi
if ! python3 -c 'import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 15))'; then
    echo "Kuvappi needs Python 3.12 to 3.15, but this computer has $(python3 --version)."
    exit 1
fi
if ! python3 -c 'import venv, ensurepip' 2>/dev/null; then  # Debian and Ubuntu keep these in their own package
    echo "A part of Python is missing. Install it${get_python:+ with:  $get_python}"
    echo "Then run this again."
    exit 1
fi

unset PYTHONPATH PYTHONHOME  # set when the app itself runs this to update
mkdir -p "$target" "$(dirname "$menu")" "$(dirname "$icon")"
exec 9>"$target/lock"
if ! flock -n 9; then
    echo "Kuvappi is already being installed. Wait for it to finish."
    exit 1
fi

# The new version is built beside the old one. Replacing the start script is the
# last step, so until then a failure or a power cut leaves the old version as it was.
app="$(mktemp -d "$target/app.XXXXXX")"
trap 'rm -rf -- "$app"; rm -f -- "$target/kuvappi.new"' EXIT
cp -r "$here/kuvappi" "$app/kuvappi"

# Versions that need the same libraries share them. A system update can change
# the Python version, and then the libraries are installed again.
key="$({ python3 -c 'import sys; print(sys.version_info[:2])'; cat "$here/requirements.txt"; } | sha256sum | cut -c1-12)"
env="$target/env-$key"
if [[ ! -e "$env/ready" ]]; then
    echo "Installing Kuvappi and its libraries, about 200 MB."
    rm -rf -- "$env"
    python3 -m venv "$env"
    "$env/bin/python" -m pip install --quiet --disable-pip-version-check --only-binary :all: --require-hashes -r "$here/requirements.txt"
    touch "$env/ready"
else
    echo "Installing Kuvappi."
fi
if ! PYTHONPATH="$app" "$env/bin/python" -P -m kuvappi --check; then
    echo "Kuvappi can't start on this computer. The lines above say why. It needs a system with a normal desktop."
    exit 1
fi

cat >"$target/kuvappi.new" <<EOF
#!/bin/sh
export PYTHONPATH="$app"
exec "$env/bin/python" -P -m kuvappi "\$@"
EOF
chmod +x "$target/kuvappi.new"

# What the previous version uses stays until the next update, because it may still be open.
keep=" ${app##*/} ${env##*/} ${KUVAPPI_KEEP:-} $(grep -oE 'app\.[A-Za-z0-9]{6}|env-[0-9a-f]{12}' "$target/kuvappi" 2>/dev/null | tr '\n' ' ' || true) "
sync -f "$target" || true
mv -f "$target/kuvappi.new" "$target/kuvappi"
trap - EXIT
cp "$here/kuvappi.svg" "$icon"
cat >"$menu" <<EOF
[Desktop Entry]
Type=Application
Name=Kuvappi
Comment=Edit RAW photos
Exec="$target/kuvappi"
Icon=kuvappi
Terminal=false
Categories=Graphics;Photography;
StartupWMClass=kuvappi
EOF

# Versions before 0.6 were called photo-app. The app itself deletes their folder once no
# window of them is open; until then their start script opens this version.
if [[ -e "$old_target/photo-app" ]]; then
    printf '#!/bin/sh\nexec "%s/kuvappi" "$@"\n' "$target" >"$old_target/photo-app.new"
    chmod +x "$old_target/photo-app.new"
    mv -f "$old_target/photo-app.new" "$old_target/photo-app"
fi
rm -f -- "$old_menu" "$old_icon"

for old in "$target"/app.* "$target"/env-*; do
    [[ "$keep" == *" ${old##*/} "* ]] || rm -rf -- "$old" || true
done
if missing="$("$env/bin/python" -I "$app/kuvappi/windowcheck.py")"; then
    echo "Done. Open Kuvappi from the application menu, or run: $target/kuvappi"
else
    echo "Kuvappi is installed, but it can't open a window yet, because the system lacks a library:"
    echo "$missing"
    echo "Install what is missing${get_libraries:+ with:  $get_libraries}"
    echo "Then open Kuvappi from the application menu, or run: $target/kuvappi"
fi
