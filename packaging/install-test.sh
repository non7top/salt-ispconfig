#!/bin/sh
# usage: install-test.sh DEBDIR
set -eu
dist=$(cd "$1" && pwd)
for release in 22.04 24.04 26.04; do
    docker run --rm --label local.repo=non7top/salt-ispconfig \
        --label local.purpose="package install test" --label local.lifecycle=disposable \
        -v "$dist:/dist:ro" "ubuntu:$release" \
        sh -c 'dpkg -i /dist/*.deb && test -f /usr/share/salt-ispconfig/_modules/ispconfig_rest.py'
done
