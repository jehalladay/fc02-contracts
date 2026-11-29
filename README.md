# fc02-contracts
Canonical neutral source for FC-02 semantic contracts

## Layout (slice 1)

- `CONTRACT_VERSION` - semantic version of the contract set.
- `schema/` - language-neutral JSON Schemas, `$id` rooted at
  `https://github.com/jehalladay/fc02-contracts/schema/`.
- `manifests/semantic-ownership.json` - owners and namespaces that every
  `x-fc02-semantic-owner` value must resolve through.
- `scripts/validate_contracts.py` - source gate: `python3 scripts/validate_contracts.py`
  (exit 0 clean, 1 findings, 2 nothing measured). Tests: `python3 -m unittest discover -s tests`.

## Layout (slice 5)

- `release/` - one release manifest per version, `release/vX.Y.Z.json`, pinned
  to the content commit it digests; `release/README.md` is the release procedure.
- `scripts/release_manifest.py` - `build` writes the manifest for the content at
  `HEAD` and refuses an incomplete tree; `validate [--tag vX.Y.Z]` recomputes the
  digests, checks the pinned commit and the tag, and runs the ownership gate
  (exit 0 clean, 1 findings, 2 nothing measured).

## Layout (slice 4)

- `generator/go_target.py` - Go generator target. Reads `schema/` and
  `CONTRACT_VERSION`, writes the module `bindings/go/` (one file per schema, a
  `Validate` method and a strict `Decode<Type>` per type). It refuses a schema
  keyword outside its subset instead of ignoring it.
  `python3 generator/go_target.py` writes; `python3 generator/go_target.py --check`
  exits 1 when a committed binding differs from regeneration (the dirty-diff gate).
- `bindings/go/` - generated, never hand-edited. Tests: `tests/test_go_target.py`.
