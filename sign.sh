#!/usr/bin/env bash
# Only this step receives the two optional signing secrets.
set -euo pipefail
umask 077
key_material=${ZIPCI_PGP_KEY:-}
unset ZIPCI_PGP_KEY
GNUPGHOME=$(mktemp -d)
export GNUPGHOME
trap 'gpgconf --kill gpg-agent || true; rm -rf -- "$GNUPGHOME"' EXIT

case "$PUBLISH" in
  true)
    test -n "$key_material" || { echo "Missing ZipCI signing key" >&2; exit 1; }
    [[ "$ZIPCI_GPG_PASSPHRASE" != *$'\n'* && "$ZIPCI_GPG_PASSPHRASE" != *$'\r'* ]]
    printf '%s\n' "$key_material" | gpg --batch --import
    ;;
  false)
    export ZIPCI_GPG_PASSPHRASE=disposable-ci-test
    gpg --batch --pinentry-mode loopback --passphrase-fd 3 \
      --quick-generate-key 'ZipCI CI <ci@example.invalid>' ed25519 sign 1d 3<<<"$ZIPCI_GPG_PASSPHRASE"
    gpgconf --kill gpg-agent
    ;;
  *) exit 2 ;;
esac
unset key_material

key=$(gpg --batch --with-colons --list-secret-keys | awk -F: '
  $1 == "sec" { count++; primary=1 }
  $1 == "fpr" && primary { print $10; primary=0 }
  END { if (count != 1) exit 1 }')
[[ "$key" =~ ^[0-9A-F]{40}$ ]]
if [[ "$PUBLISH" == true ]]; then
  test "$key" = E899466710816ADD2B3CC9E894172BDA759DCE52
fi
cat >"$GNUPGHOME/sign" <<'GPG'
#!/bin/bash
set -euo pipefail
exec gpg --batch --yes --no-tty --pinentry-mode loopback \
  --passphrase-fd 3 "$@" 3<<<"$ZIPCI_GPG_PASSPHRASE"
GPG
chmod 0700 "$GNUPGHOME/sign"
for series in jammy noble resolute; do
  debsign -p"$GNUPGHOME/sign" -k"$key" "sources/$series"/*_source.changes
done
unset ZIPCI_GPG_PASSPHRASE
gpg --batch --export "$key" > signer.gpg
