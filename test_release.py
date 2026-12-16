"""Offline release checks. No real network, signing or uploads."""

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import release

VERSION = "0.1.1"
COMMIT = "a" * 40


def sample(root, revision=1):
    """Produce small unsigned Debian control records with realistic file relationships."""
    for series in release.UBUNTU:
        src = root / series
        src.mkdir(parents=True)
        orig, tar, dsc, info, changes = release.filenames(VERSION, revision, series)
        (src / orig).write_bytes(b"shared upstream")
        (src / tar).write_text(series)
        version = release.package(VERSION, revision, series)
        common = f"Source: zipci\nVersion: {version}\n"

        def sums(names, legacy="Files", extras=""):
            text = ""
            for field, algo in [(legacy, "md5"), ("Checksums-Sha1", "sha1"),
                                ("Checksums-Sha256", "sha256")]:
                text += field + ":\n"
                for name in names:
                    data = (src / name).read_bytes()
                    digest = hashlib.new(algo, data).hexdigest()
                    text += f" {digest} {len(data)}{extras if field == legacy else ''} {name}\n"
            return text

        (src / dsc).write_text("Format: 3.0 (quilt)\n" + common +
                               "Binary: zipci\nArchitecture: amd64 arm64\n" + sums([orig, tar]))
        (src / info).write_text("Format: 1.0\n" + common + "Architecture: source\n" +
                                sums([dsc], legacy="Checksums-Md5"))
        (src / changes).write_text(
            "Format: 1.8\n" + common + f"Architecture: source\nDistribution: {series}\n"
            f"Changes:\n   * Package ZipCI {VERSION} from {COMMIT}.\n" +
            sums([dsc, orig, tar, info], extras=" devel optional"))
    return release.inspect(root, VERSION, revision, COMMIT)


class WorkflowTest(unittest.TestCase):
    def test_workflow_only_uses_actions(self):
        root = Path(__file__).resolve().parent
        flow = (root / ".github/workflows/release.yml").read_text()
        self.assertNotRegex(flow, r"(?m)^\s*(?:-\s*)?(?:run|shell)\s*:")
        expected = ["verify", "install-build", "fetch", "build", "install-sign",
                    "fetch", "sign", "simulate", "publish"]
        self.assertEqual(re.findall(r"(?m)^ +phase: ([a-z-]+)$", flow), expected)
        action = (root / ".github/actions/builder/action.yml").read_text()
        self.assertEqual(re.findall(r"(?m)^ +run: (.*)$", action), ["./ci.sh"])

    def test_dispatcher_rejects_unknown_phases(self):
        script = Path(__file__).resolve().with_name("ci.sh")
        result = subprocess.run([script], env={"PATH": os.defpath, "ZIPCI_PHASE": "unexpected"},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Unknown builder phase", result.stderr)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "reviewed"
        self.spec = sample(self.src)
        self.path = self.root / "release.json"
        self.path.write_text(json.dumps(self.spec))

    def test_exact_pins_and_version(self):
        self.assertEqual(len(release.load(self.path)["sha256"]), 13)
        release.verify(self.src, release.load(self.path))
        for value in [None, "0.1.1/../latest", "1.0.0-rc.3"]:
            self.path.write_text(json.dumps({**self.spec, "version": value}))
            with self.assertRaises(ValueError):
                release.load(self.path)
        self.path.write_text(json.dumps({**self.spec, "commit": None}))
        with self.assertRaises(ValueError):
            release.load(self.path)

    def test_reject_unsafe_missing_duplicate_or_unpinned_entries(self):
        pins = self.spec["sha256"]
        first = next(iter(pins))
        for bad in [{**pins, "../path": "0" * 64}, {k: v for k, v in pins.items() if k != first},
                    {**pins, first: None}, {**pins, first: "0" * 63}]:
            self.path.write_text(json.dumps({**self.spec, "sha256": bad}))
            with self.assertRaises(ValueError):
                release.load(self.path)
        self.path.write_text('{"revision": 1, ' + json.dumps(self.spec)[1:])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            release.load(self.path)

    def test_all_tampering_is_rejected(self):
        for path in self.src.glob("*/*"):
            with self.subTest(path=path):
                data = path.read_bytes()
                path.write_bytes(data + b"x")
                with self.assertRaises(ValueError):
                    release.verify(self.src, self.spec)
                path.write_bytes(data)

    def test_reject_wrong_input_before_pinning(self):
        with self.assertRaisesRegex(ValueError, "upstream revision"):
            release.inspect(self.src, VERSION, 1, "b" * 40)
        path, = (self.src / "jammy").glob("*.changes")
        data = path.read_text()
        for bad in [data.replace("jammy", "noble"), data.replace("source\n", "amd64\n"),
                    data.replace("zipci_", "../zipci_"), data + "Distribution: jammy\n",
                    "-----BEGIN PGP SIGNED MESSAGE-----\n" + data]:
            path.write_text(bad)
            with self.assertRaises(ValueError):
                release.inspect(self.src, VERSION, 1, COMMIT)

    def test_shared_tarball_and_symlinks(self):
        folder = self.src / "noble"
        tar, = folder.glob("*.orig.tar.xz")
        tar.write_text("changed")
        with self.assertRaisesRegex(ValueError, "differ"):
            release.inspect(self.src, VERSION, 1, COMMIT)
        tar.unlink()
        tar.symlink_to(self.src / "jammy" / tar.name)
        with self.assertRaisesRegex(ValueError, "regular file"):
            release.inspect(self.src, VERSION, 1, COMMIT)

    def test_repin_and_revision(self):
        before = self.path.read_bytes()
        release.update(self.path, self.spec)
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "increment"):
            release.update(self.path, {**self.spec, "commit": "b" * 40})
        upcoming = sample(self.root / "next", 2)
        release.update(self.path, upcoming)
        self.assertEqual(release.load(self.path), upcoming)
        with self.assertRaisesRegex(ValueError, "increment"):
            release.update(self.path, self.spec)
        self.assertEqual(release.load(self.path), upcoming)

    def test_downloads_only_pinned_source_assets(self):
        public = {p.name.replace("~", "."): p for p in self.src.glob("*/*")}
        calls = []

        def curl(argv, check):
            self.assertTrue(check)
            self.assertEqual(argv[0], "curl")
            asset = argv[-1].split("/")[-1]
            self.assertEqual(argv[-1], f"https://github.com/vtemian/zipci/releases/download/v{VERSION}/{asset}")
            Path(argv[-2]).write_bytes(public[asset].read_bytes())
            calls.append(asset)

        target = self.root / "staging"
        with patch("release.subprocess.run", side_effect=curl):
            release.fetch(target, self.spec)
            with self.assertRaises(FileExistsError):
                release.fetch(target, self.spec)
        self.assertCountEqual(calls, public.keys())
        release.verify(target, self.spec)
        next(iter(public.values())).write_bytes(b"corrupt")
        with patch("release.subprocess.run", side_effect=curl):
            with self.assertRaisesRegex(ValueError, "download failed verification"):
                release.fetch(self.root / "bad", self.spec)


class SubmissionTests(unittest.TestCase):
    def test_partial_retry_checks_all_signatures_and_only_sends_selected_series(self):
        script = Path(__file__).resolve().with_name("submit.sh")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sample(root / "sources")
            for name in ("gpg", "gpgconf", "gpgv", "dput"):
                program = root / name
                program.write_text('#!/bin/sh\nprintf "%s %s\\n" "$0" "$*"\n')
                program.chmod(0o700)
            for mode, series, targets in (
                ("simulate", "resolute", list(release.UBUNTU)),
                ("publish", "all", list(release.UBUNTU)),
                ("publish", "jammy", ["jammy"]),
                ("publish", "noble", ["noble"]),
                ("publish", "resolute", ["resolute"]),
                ("publish", "jammy noble", []),
                ("publish", "", []),
            ):
                with self.subTest(mode=mode, series=series):
                    env = dict(PATH=f"{root}:/usr/bin:/bin", GITHUB_REF="refs/heads/main",
                               GITHUB_EVENT_NAME="workflow_dispatch", PUBLISH="true",
                               GITHUB_REPOSITORY="vtemian/zipci-builder", UPLOAD_SERIES=series)
                    proc = subprocess.run(["bash", script, mode], cwd=root, env=env,
                                          capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0 if targets else 2, proc.stderr)
                    self.assertEqual(proc.stdout.count("/gpgv "), 9 if targets else 0)
                    uploads = [s.split("/dput ", 1)[1] for s in proc.stdout.splitlines()
                               if "/dput " in s]
                    prefix = "--simulate " if mode == "simulate" else ""
                    self.assertCountEqual(uploads, [
                        f"{prefix}ppa:vladtemian/zipci ./{release.filenames(VERSION, 1, t)[-1]}"
                        for t in targets
                    ])


if __name__ == "__main__":
    unittest.main()
