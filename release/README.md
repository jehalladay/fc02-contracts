# Release records

FC02-D01 section 7: a release tag `vMAJOR.MINOR.PATCH` identifies one immutable
commit and one release manifest. The manifest for version `X.Y.Z` is
`release/vX.Y.Z.json` and records the full source commit sha, the schema and
fixture content digests, the generated Go and Python binding digests, the
ownership-manifest digest, the compatibility classification and the required
consumer minimum version.

## Pinning convention

The manifest lives in the tree, so it cannot contain the sha of the commit that
adds it. It pins the **content commit**: the commit whose tree holds `schema/`,
`manifests/`, `fixtures/` and `bindings/`. The **release commit** adds only
files under `release/` on top of the content commit, and the tag points at the
release commit. A consumer pins the tag and the `source_commit` the manifest
records; both resolve to immutable trees.

## Cutting a release

1. Land the content. `CONTRACT_VERSION` holds the version to release and the
   working tree equals `HEAD`.
2. Build the manifest at the content commit:
   `python3 scripts/release_manifest.py build --compatibility <initial|additive|patch|breaking>`
   (`--consumer-minimum-version X.Y.Z` when older consumers stay compatible).
   The build refuses an incomplete tree: every required component (`schema/`,
   `manifests/semantic-ownership.json`, `fixtures/v<major>/`, `bindings/go/`,
   `bindings/python/`) must be present. `--allow-incomplete` writes a record
   for inspection only; a tag may not be cut from it.
3. Validate before committing: `python3 scripts/release_manifest.py validate`
   (exit 0 clean, 1 findings, 2 nothing measured). It recomputes every digest,
   checks the version and the pinned commit, and runs the ownership gate.
4. Commit only `release/vX.Y.Z.json` as the release commit, then tag it:
   `git tag -a vX.Y.Z -m "release vX.Y.Z"`.
5. Validate the exact tagged tree: `python3 scripts/release_manifest.py validate --tag vX.Y.Z`
   with the tag checked out. Push the release commit and the tag only after
   exit 0.

A release is incomplete, and no tag is cut, until all generated bindings,
fixture tests and ownership checks pass from the exact tagged tree.

## Digest algorithm

Each component digest is sha256 over rows `"<repository-relative path>\0<sha256
of the file bytes>\n"` for every file under the component path in sorted order.
A renamed file changes the digest. `__pycache__/` directories and `*.pyc`
files are not content and never enter a digest.
