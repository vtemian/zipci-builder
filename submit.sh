#!/usr/bin/env bash
set -euo pipefail
umask 077
case "$1" in
  simulate) options=(--simulate) ;;
  publish)
    test "${PUBLISH:-}" = true
    test "${GITHUB_REPOSITORY:-}" = vtemian/zipci-builder
    test "${GITHUB_REF:-}" = refs/heads/main
    test "${GITHUB_EVENT_NAME:-}" = workflow_dispatch
    options=()
    ;;
  *) exit 2 ;;
esac
GNUPGHOME=$(mktemp -d)
export GNUPGHOME
trap 'gpgconf --kill gpg-agent || true; rm -rf -- "$GNUPGHOME"' EXIT
gpg --batch --import signer.gpg
for series in jammy noble resolute; do
  dir="sources/$series"
  for file in "$dir"/*.dsc "$dir"/*_source.buildinfo "$dir"/*_source.changes; do
    gpgv --keyring "$PWD/signer.gpg" "$file"
  done
done
for series in jammy noble resolute; do
  (cd "sources/$series" && dput "${options[@]}" ppa:vladtemian/zipci ./*_source.changes)
done
