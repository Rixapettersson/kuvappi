#!/usr/bin/env bash
# Installs Kuvappi for the current user only. No administrator rights needed.
#   bash install.sh            install, or update to this version
#   bash install.sh --remove   remove the program; events and looks stay
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
target="$HOME/.local/opt/photo-app"
menu="$data/applications/photo-app.desktop"
icon="$data/icons/hicolor/scalable/apps/photo-app.svg"

if [[ "${1:-}" == "--remove" ]]; then
    rm -rf -- "$target"
    rm -f -- "$menu" "$icon"
    echo "Kuvappi was removed. Your events, looks and photos are still there."
    exit 0
fi

if ! command -v python3 >/dev/null; then
    echo "Python is missing. Install it with:  sudo pacman -S python"
    exit 1
fi
if ! python3 -c 'import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 15))'; then
    echo "Kuvappi needs Python 3.12 to 3.15, but this computer has $(python3 --version)."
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
trap 'rm -rf -- "$app"; rm -f -- "$target/photo-app.new"' EXIT
cp -r "$here/photoapp" "$app/photoapp"

# Versions that need the same libraries share them. A system update can change
# the Python version, and then the libraries are installed again.
key="$({ python3 -c 'import sys; print(sys.version_info[:2])'; cat "$here/requirements.txt"; } | sha256sum | cut -c1-12)"
env="$target/env-$key"
if [[ ! -e "$env/ready" ]]; then
    echo "Installing Kuvappi and its libraries, about 200 MB."
    rm -rf -- "$env"
    python3 -m venv "$env"
    "$env/bin/python" -m pip install --quiet --disable-pip-version-check --only-binary :all: -r "$here/requirements.txt"
    touch "$env/ready"
else
    echo "Installing Kuvappi."
fi
PYTHONPATH="$app" "$env/bin/python" -P -m photoapp --check

cat >"$target/photo-app.new" <<EOF
#!/bin/sh
export PYTHONPATH="$app"
exec "$env/bin/python" -P -m photoapp "\$@"
EOF
chmod +x "$target/photo-app.new"
cp "$here/photo-app.svg" "$icon"
cat >"$menu" <<EOF
[Desktop Entry]
Type=Application
Name=Kuvappi
Comment=Edit RAW photos
Exec="$target/photo-app"
Icon=photo-app
Terminal=false
Categories=Graphics;Photography;
StartupWMClass=photo-app
EOF

# What the previous version uses stays until the next update, because it may still be open.
keep=" ${app##*/} ${env##*/} ${PHOTO_APP_KEEP:-} $(grep -oE 'app\.[A-Za-z0-9]{6}|env-[0-9a-f]{12}' "$target/photo-app" 2>/dev/null | tr '\n' ' ' || true) "
sync -f "$target" || true
mv -f "$target/photo-app.new" "$target/photo-app"
trap - EXIT
for old in "$target"/app.* "$target"/env-* "$target/photoapp" "$target/env"; do
    [[ "$keep" == *" ${old##*/} "* ]] || rm -rf -- "$old" || true
done
echo "Done. Open Kuvappi from the application menu, or run: $target/photo-app"
