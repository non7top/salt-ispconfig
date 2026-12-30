#!/bin/sh
# usage: build-deb.sh VERSION OUTDIR
set -eu
version=$1
out=$2
src=$(cd "$(dirname "$0")/.." && pwd)
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT

mkdir -p "$out" "$root/DEBIAN" "$root/usr/share/doc/salt-ispconfig"
for dir in _modules _states _grains; do
    for file in "$src/$dir"/*.py; do
        install -D -m 0644 "$file" "$root/usr/share/salt-ispconfig/$dir/$(basename "$file")"
    done
done
install -m 0644 "$src/LICENSE" "$root/usr/share/doc/salt-ispconfig/copyright"
cat > "$root/DEBIAN/control" <<CONTROL
Package: salt-ispconfig
Version: $version
Architecture: all
Maintainer: non7top <non7top@users.noreply.github.com>
Section: admin
Priority: optional
Description: Salt modules, states and grain for ISPConfig
 Manages ISPConfig through the ispconfig-rest API.
CONTROL
chmod 0755 "$root"
dpkg-deb --root-owner-group --build "$root" "$out/salt-ispconfig_${version}_all.deb"
