# ZipCI Ubuntu builder

This repository verifies the [ZipCI source release](https://github.com/vtemian/zipci/releases), tests the Ubuntu packages and submits signed source to [ppa:vladtemian/zipci](https://launchpad.net/~vladtemian/+archive/ubuntu/zipci). The [manual workflow](.github/workflows/release.yml) runs only on `main` in `vtemian/zipci-builder`.

The workflow only selects actions. The [local action](.github/actions/builder/action.yml) passes a phase name to [ci.sh](ci.sh), which accepts a fixed list of operations. Run the offline checks locally with `ZIPCI_PHASE=verify ./ci.sh`.

## Pin a release

Follow the [ZipCI packaging instructions](https://github.com/vtemian/zipci/tree/main/packaging/launchpad) to prepare and inspect the unsigned source packages. Save the original Debian filenames under one directory with `jammy/`, `noble/` and `resolute/` subdirectories. Each contains the same upstream tarball plus its own Debian tarball, `.dsc`, `_source.buildinfo` and `_source.changes`.

Set `SOURCE_ROOT` to that directory and `COMMIT` to the reviewed 40-character upstream commit. With Python 3.10+ in this checkout, preview the pins, then write [release.json](release.json).

```sh
python3 -I release.py pin "$SOURCE_ROOT" --version 0.1.1 --revision 1 --commit "$COMMIT"
python3 -I release.py pin "$SOURCE_ROOT" --version 0.1.1 --revision 1 --commit "$COMMIT" --write
python3 -I release.py verify "$SOURCE_ROOT"
python3 -B test_release.py
```

The helper checks all three source records, including the version, commit in the changelog, distribution, architectures, member names, sizes and SHA-256 digests. Null pins block a release. Review all 13 hashes against the trusted local files. For packaging changes, increase the revision and keep the original tarball identical. For new source, increase the version and start at revision 1.

Publish the same 13 files as release assets on `vtemian/zipci` under the matching tag, for example `v0.1.1`. Replace tildes in asset names with dots. Keep tildes in the manifest and Debian control records. Check the public files in a fresh directory with `python3 -I release.py fetch sources`. The downloader restores Debian filenames. Commit the reviewed manifest on `main`.

## Build and submit

Run **Build and submit ZipCI sources** with **publish** unchecked. No credentials are required for this dry run. The matrix rebuilds and tests all six combinations of Ubuntu 22.04, 24.04 and 26.04 on native amd64 and arm64 runners. It extracts each verified source package, builds with Cargo offline, checks the resulting package and exercises the CLI. The server check uses dry-run mode and needs no KVM access.

Only after all six builds succeed does a fresh job fetch and verify the same release independently. It never unpacks or executes release code. A disposable key signs each source package in dry runs. The job verifies all nine signatures and simulates every submission.

For publication, protect the builder’s `main` branch and limit workflow access to trusted maintainers. Set **only** the two dedicated ZipCI Actions secrets in this repository.

- `ZIPCI_PGP_KEY` holds the ASCII-armored private key registered to the authorized Launchpad uploader.
- `ZIPCI_GPG_PASSPHRASE` holds its single-line passphrase.

Live signing verifies the registered public fingerprint `E899466710816ADD2B3CC9E894172BDA759DCE52`. Review the successful dry run, then dispatch the same reviewed revision with **publish** checked. The signing step alone gets the secrets. It destroys its temporary keyring before verification and submission. A successful upload confirms submission only. Check Launchpad acceptance, build logs and publication for each series and architecture before announcing availability.

### Recover a partial upload

First check the [PPA records](https://launchpad.net/~vladtemian/+archive/ubuntu/zipci/+packages) and the submission log. A pending source has already arrived. If one series is missing and its changes file never uploaded, run the workflow with the same pins and select just that series for publication. The default `all` is for a new release. Each run still builds all six packages, verifies every signature and simulates all three uploads.

[MIT license](LICENSE)
