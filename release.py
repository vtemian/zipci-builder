#!/usr/bin/env python3
"""Pin and verify the exact unsigned ZipCI source uploads. Requires Python 3.10+."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from email.parser import BytesParser
from pathlib import Path

MANIFEST = Path(__file__).resolve().with_name("release.json")
RELEASES = "https://github.com/vtemian/zipci/releases/download"
UBUNTU = {"jammy": "22.04", "noble": "24.04", "resolute": "26.04"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink(), f"expected regular file {path}")
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        while chunk := stream.read(1024 * 1024):
            sha.update(chunk)
    return sha.hexdigest()


def package(version, revision, series):
    return f"{version}-1~ppa{revision}~ubuntu{UBUNTU[series]}"


def filenames(version, revision, series):
    prefix = "zipci_" + package(version, revision, series)
    return (f"zipci_{version}.orig.tar.xz", prefix + ".debian.tar.xz",
            prefix + ".dsc", prefix + "_source.buildinfo", prefix + "_source.changes")


def identity(version, revision, commit):
    require(isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version),
            "expected stable X.Y.Z version")
    require(type(revision) is int and revision > 0, "expected positive PPA revision")
    require(isinstance(commit, str) and re.fullmatch("[0-9a-f]{40}", commit),
            "expected a reviewed, full upstream commit ID")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate manifest property")
    return result


def load(path=MANIFEST):
    spec = json.loads(path.read_text(), object_pairs_hook=unique)
    require(set(spec) == {"version", "revision", "commit", "sha256"}, "invalid manifest fields")
    v, r = spec["version"], spec["revision"]
    identity(v, r, spec["commit"])
    names = {name for s in UBUNTU for name in filenames(v, r, s)}
    pins = spec["sha256"]
    require(isinstance(pins, dict) and set(pins) == names, "expected exactly 13 source assets")
    for name, value in pins.items():
        require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value),
                f"expected SHA-256 for {name}")
    return spec


def metadata(path, expected, members, hashes):
    """Check unsigned Debian control fields and the entire local file closure."""
    require(path.stat().st_size <= 1024 * 1024, f"oversized metadata in {path}")
    msg = BytesParser().parsebytes(path.read_bytes())
    require(not msg.defects and not msg.get_payload(), f"malformed or signed file {path}")
    for field, value in expected.items():
        require(msg.get_all(field) == [value], f"unexpected {field} in {path}")
    legacy = "Checksums-Md5" if path.suffix == ".buildinfo" else "Files"
    for field in [legacy, "Checksums-Sha1", "Checksums-Sha256"]:
        fields = msg.get_all(field, [])
        require(len(fields) == 1, f"missing or duplicate {field} in {path}")
        rows = [line.split() for line in fields[0].splitlines() if line.strip()]
        columns = 5 if field == "Files" and path.suffix == ".changes" else 3
        require(all(len(row) == columns for row in rows) and
                sorted(row[-1] for row in rows) == sorted(members),
                f"unexpected {field} members in {path}")
        for row in rows:
            name = row[-1]
            require(row[1] == str((path.parent / name).stat().st_size), f"wrong size of {name}")
            if field == "Checksums-Sha256":
                require(row[0] == hashes[name], f"wrong hash of {name} in {path}")
    return msg


def inspect(root, version, revision, commit):
    """Read three reviewed source directories without unpacking or running code."""
    identity(version, revision, commit)
    hashes = {}
    for series in UBUNTU:
        folder = root / series
        require(folder.is_dir() and not folder.is_symlink(), f"expected directory {folder}")
        names = filenames(version, revision, series)
        for name in names:
            sha = digest(folder / name)
            require(hashes.setdefault(name, sha) == sha, "original tarballs differ across series")
        orig, debian, dsc, info, changes = names
        pv = package(version, revision, series)
        common = {"Source": "zipci", "Version": pv}
        metadata(folder / dsc, {**common, "Format": "3.0 (quilt)", "Binary": "zipci",
                                "Architecture": "amd64 arm64"}, [orig, debian], hashes)
        metadata(folder / info, {**common, "Format": "1.0", "Architecture": "source"}, [dsc], hashes)
        msg = metadata(folder / changes, {**common, "Format": "1.8", "Architecture": "source",
                                          "Distribution": series}, names[:-1], hashes)
        entries = msg.get_all("Changes", [])
        require(len(entries) == 1 and
                f"* Package ZipCI {version} from {commit}." in (line.strip() for line in entries[0].splitlines()),
                f"wrong upstream revision in {changes}")
    return {"version": version, "revision": revision, "commit": commit, "sha256": hashes}


def verify(root, spec):
    actual = inspect(root, spec["version"], spec["revision"], spec["commit"])
    require(actual == spec, "unsigned files differ from the reviewed manifest")


def fetch(root, spec):
    """Create a fresh staging directory, preserving original Debian filenames."""
    root.mkdir(mode=0o700)
    version = spec["version"]
    for series in UBUNTU:
        folder = root / series
        folder.mkdir(mode=0o700)
        for name in filenames(version, spec["revision"], series):
            path = folder / name
            if name.endswith(".orig.tar.xz") and series != "jammy":
                shutil.copyfile(root / "jammy" / name, path)
                continue
            asset = name.replace("~", ".")
            subprocess.run(["curl", "-qfsSL", "--proto", "=https", "--proto-redir", "=https",
                            "--retry", "3", "--max-time", "120", "-o", str(path),
                            f"{RELEASES}/v{version}/{asset}"], check=True)
            require(digest(path) == spec["sha256"][name], f"download failed verification: {name}")
    verify(root, spec)


def update(path, spec):
    """A published version/revision is immutable and shares one upstream tarball."""
    old = json.loads(path.read_text(), object_pairs_hook=unique)
    if old["commit"] is not None:
        old = load(path)
        v, prev = spec["version"], old["version"]
        if old == spec:
            return
        if v == prev:
            orig = f"zipci_{v}.orig.tar.xz"
            require(spec["revision"] > old["revision"], "increment the packaging revision")
            require(spec["sha256"][orig] == old["sha256"][orig], "new upstream version required")
        else:
            require(tuple(map(int, v.split("."))) > tuple(map(int, prev.split("."))),
                    "refusing to downgrade the release")
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
        json.dump(spec, out, indent=2, sort_keys=True)
        out.write("\n")
    try:
        load(Path(out.name))
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    pin = sub.add_parser("pin", help="derive a manifest from reviewed local source files")
    pin.add_argument("directory", type=Path)
    pin.add_argument("--version", required=True)
    pin.add_argument("--revision", required=True, type=int)
    pin.add_argument("--commit", required=True)
    pin.add_argument("--write", action="store_true", help="replace release.json after validation")
    sub.add_parser("check", help="validate release.json without downloading anything")
    for cmd in ("verify", "fetch"):
        sub.add_parser(cmd).add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.action == "pin":
        spec = inspect(args.directory, args.version, args.revision, args.commit)
        if args.write:
            update(MANIFEST, spec)
        print(json.dumps(spec, indent=2, sort_keys=True))
    else:
        spec = load()
        if args.action == "fetch":
            fetch(args.directory, spec)
        if args.action == "verify":
            verify(args.directory, spec)
        print(f"Verified ZipCI {spec['version']} revision {spec['revision']} ({args.action})")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        sys.exit(f"release: {error}")
