#!/usr/bin/env bash
# Build czhub_<version>_all.deb in the APPLaunch layout used by M5Stack's
# AppBuilder (scripts/pack-deb.sh):
#   /usr/share/APPLaunch/applications/czhub.desktop   launcher entry
#   /usr/share/APPLaunch/bin/czhub                    GUI launcher
#   /usr/share/APPLaunch/apps/czhub/                  Python package
#   /usr/share/APPLaunch/share/images/czhub.png       icon
#   /usr/bin/czhub                                    terminal command
#
# Sign-in: set CZHUB_CLIENT_ID to your GitHub App's Client ID when
# building, and it's shipped in apps/czhub/client_id. Without it the app
# still works, but signed out (60 GitHub checks/hour).
#
# Usage: CZHUB_CLIENT_ID=Iv23li... ./build_deb.sh [output_dir]
set -euo pipefail
cd "$(dirname "$0")"

PKG=czhub
VERSION=$(python3 -c "import json;print(json.load(open('app-builder.json'))['version'])")
ARCH=all          # pure Python: runs on arm64 and anywhere else
MAINTAINER="${PKG_MAINTAINER:-Rabid Gummy <roperunner0@users.noreply.github.com>}"
OUT="${1:-dist}"
PREFIX=/usr/share/APPLaunch
APPDIR=$PREFIX/apps/$PKG

python3 -m unittest -q tests.test_core tests.test_gui tests.test_installer tests.test_updates tests.test_builder tests.test_art tests.test_helper tests.test_gh0st tests.test_device_apps

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/DEBIAN" "$STAGE$PREFIX/applications" "$STAGE$PREFIX/bin" \
         "$STAGE$PREFIX/share/images" "$STAGE$APPDIR" "$STAGE/usr/bin" \
         "$STAGE/usr/lib/systemd/system" "$STAGE/var/lib/czhub"

# Background update checker (systemd timer). The Terminal notice script is
# opt-in per user (czhub notice on), because the store doesn't allow /etc/profile.d.
install -m 0644 packaging/systemd/czhub-update-check.service "$STAGE/usr/lib/systemd/system/"
install -m 0644 packaging/systemd/czhub-update-check.timer "$STAGE/usr/lib/systemd/system/"
# The installer service: the only part of czhub that runs as root.
install -m 0644 packaging/systemd/czhub-helper.socket "$STAGE/usr/lib/systemd/system/"
install -m 0644 "packaging/systemd/czhub-helper@.service" "$STAGE/usr/lib/systemd/system/"
install -m 0644 packaging/czhub-profile.sh "$STAGE$APPDIR/czhub-profile.sh"

# Python package (no tests, no caches)
cp -r czhub "$STAGE$APPDIR/"
find "$STAGE$APPDIR" -name __pycache__ -prune -exec rm -rf {} +
if [[ -n "${CZHUB_CLIENT_ID:-}" ]]; then
    printf '%s\n' "$CZHUB_CLIENT_ID" > "$STAGE$APPDIR/client_id"
    echo "-- sign-in enabled (client ID shipped)"
else
    echo "-- CZHUB_CLIENT_ID not set: building without sign-in"
fi

# Launchers
cat > "$STAGE$PREFIX/bin/$PKG" <<EOF
#!/bin/sh
export PYTHONPATH=$APPDIR
exec python3 -m czhub.gui "\$@"
EOF
cat > "$STAGE/usr/bin/$PKG" <<EOF
#!/bin/sh
export PYTHONPATH=$APPDIR
exec python3 -m czhub "\$@"
EOF
chmod 0755 "$STAGE$PREFIX/bin/$PKG" "$STAGE/usr/bin/$PKG"

cp packaging/icon.png "$STAGE$PREFIX/share/images/$PKG.png"

cat > "$STAGE$PREFIX/applications/$PKG.desktop" <<EOF
[Desktop Entry]
Name=czhub
Exec=$PREFIX/bin/$PKG
Terminal=false
Icon=share/images/$PKG.png
Type=Application
EOF

cat > "$STAGE/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Architecture: $ARCH
Maintainer: $MAINTAINER
Section: APPLaunch
Priority: optional
Homepage: https://github.com/roperunner0/czhub
Depends: python3 (>= 3.9), python3-pil, fonts-dejavu-core
Description: GitHub companion for the CardputerZero App Store
 Checks installed App Store apps for newer GitHub releases, shows the repo,
 README and release notes for every store app. Optional GitHub sign-in
 with a device code. Help on every screen (press H).
EOF
for hook in postinst prerm postrm; do
    install -m 0755 "packaging/$hook" "$STAGE/DEBIAN/$hook"
done

mkdir -p "$OUT"
DEB="$OUT/${PKG}_${VERSION}_${ARCH}.deb"
dpkg-deb --root-owner-group -b "$STAGE" "$DEB" >/dev/null
echo "-- built $DEB"
dpkg-deb -c "$DEB" | awk '{print $6}'
