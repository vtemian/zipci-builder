#!/usr/bin/env bash
# The local action passes a fixed phase by environment, never by shell interpolation.
set -euo pipefail

case "${ZIPCI_PHASE:?missing builder phase}" in
  verify)
    python3 -I release.py check
    python3 -B test_release.py
    ;;
  install-build)
    test "$(dpkg --print-architecture)" = "$ARCH"
    case "$SERIES" in
      jammy|noble) suffix=-1.91 ;;
      resolute) suffix= ;;
      *) exit 2 ;;
    esac
    apt-get -o Acquire::Retries=3 update
    apt-get install -y --no-install-recommends build-essential debhelper fakeroot \
      git openssh-client curl ca-certificates python3 xz-utils util-linux "cargo$suffix" "rustc$suffix"
    ;;
  fetch)
    exec python3 -I release.py fetch sources
    ;;
  build)
    work=$(mktemp -d)
    cp -R "sources/$SERIES" "$work/input"
    cp build.sh "$work/"
    chown -R nobody:nogroup "$work"
    cd "$work"
    exec runuser -u nobody -- env -i HOME="$work" PATH=/usr/sbin:/usr/bin:/sbin:/bin \
      bash build.sh "$SERIES" "$ARCH"
    ;;
  install-sign)
    sudo apt-get -o Acquire::Retries=3 update
    sudo apt-get install -y --no-install-recommends devscripts dput-ng gnupg
    ;;
  sign)
    exec bash sign.sh
    ;;
  simulate|publish)
    exec bash submit.sh "$ZIPCI_PHASE"
    ;;
  *)
    echo 'Unknown builder phase' >&2
    exit 2
    ;;
esac
