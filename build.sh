#!/usr/bin/env bash
# Run in a scratch directory with only this script and the verified input/ files.
set -euo pipefail
series=$1
arch=$2
test "$(id -u)" -ne 0
test "$(dpkg --print-architecture)" = "$arch"
# shellcheck source=/dev/null
. /etc/os-release
test "$VERSION_CODENAME" = "$series"
export LC_ALL=C.UTF-8 CARGO_NET_OFFLINE=true DEB_BUILD_OPTIONS=parallel=2
dsc=(input/zipci_*.dsc)
test "${#dsc[@]}" -eq 1
version=$(sed -n 's/^Version: //p' "${dsc[0]}")
dpkg-source -x "${dsc[0]}" unpacked
(
  cd unpacked
  # The release's debian/rules builds and tests with Cargo --frozen.
  dpkg-buildpackage -b -us -uc 2>&1 | tee ../build.log
)
grep -E '^test result: ok\. [1-9][0-9]* passed; 0 failed;' build.log
deb="zipci_${version}_${arch}.deb"
test "$(dpkg-deb -f "$deb" Package)" = zipci
test "$(dpkg-deb -f "$deb" Architecture)" = "$arch"
test "$(dpkg-deb -f "$deb" Version)" = "$version"
dpkg-deb -x "$deb" extracted
test "$(extracted/usr/bin/zipci --version)" = "zipci ${version%%-*}"
extracted/usr/bin/zipci client doctor --json
extracted/usr/bin/zipci server setup --dry-run --json
