#!/bin/bash
# usage: packaging/build-deb.sh [version]   (a leading "v" is stripped)
set -euo pipefail
cd "$(dirname "$0")/.."
V="${1:-0.1.0}"; V="${V#v}"
R="build/ginlay_${V}_all"
rm -rf build
mkdir -p "$R/usr/share/icons/hicolor/scalable/apps" "$R/DEBIAN" "$R/usr/lib/ginlay" "$R/usr/bin" "$R/usr/share/applications"
cp -r ginlay main.py "$R/usr/lib/ginlay/"
sed -i "s/^__version__ = \"dev\"/__version__ = \"$V\"/" "$R/usr/lib/ginlay/ginlay/__init__.py"
find "$R" -name __pycache__ -prune -exec rm -rf {} +
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/lib/ginlay/main.py "$@"\n' > "$R/usr/bin/ginlay"
chmod 755 "$R/usr/bin/ginlay"
mkdir -p "$R/usr/share/doc/ginlay"; { printf 'Copyright 2026 Hristo Iliev <hsiliev@gmail.com>\n\n'; cat LICENSE; } > "$R/usr/share/doc/ginlay/copyright"
cp ginlay/icons/org.ginlay.GInlay.svg "$R/usr/share/icons/hicolor/scalable/apps/"
cp packaging/org.ginlay.GInlay.desktop "$R/usr/share/applications/"
sed "s/@VERSION@/$V/" packaging/control > "$R/DEBIAN/control"
find "$R" -type d -exec chmod 755 {} +
find "$R/usr" -type f ! -perm -u+x -exec chmod 644 {} +
chmod 755 "$R/usr/lib/ginlay/main.py"
fakeroot dpkg-deb --build "$R" build/
echo "built build/ginlay_${V}_all.deb"
