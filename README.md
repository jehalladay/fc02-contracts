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

## Layout (slice 3)

- `generator/python_target.py` - Python generator target. Reads `schema/` and
  `CONTRACT_VERSION`, writes the distribution `bindings/python/` (package
  `fc02_contracts`: one module per schema, a shared `_runtime`, `version`,
  `__init__` and `pyproject.toml`). Each type is a dataclass with `validate()`,
  `to_dict()`, a strict `from_dict()` and a module-level `decode_<type>()`
  that refuses an unknown member, then validates. It refuses a schema keyword
  outside its subset, and a `$ref` cycle, instead of ignoring them.
  `python3 generator/python_target.py` writes; `python3 generator/python_target.py --check`
  exits 1 when a committed binding differs from regeneration (the dirty-diff
  gate). Bytecode caches under the binding are not content.
- `bindings/python/` - generated, never hand-edited. Tests:
  `tests/test_python_target.py` (standard library, Python 3.9+).

## Layout (slice 4)

- `generator/go_target.py` - Go generator target. Reads `schema/` and
  `CONTRACT_VERSION`, writes the module `bindings/go/` (one file per schema, a
  `Validate` method and a strict `Decode<Type>` per type). It refuses a schema
  keyword outside its subset instead of ignoring it.
  `python3 generator/go_target.py` writes; `python3 generator/go_target.py --check`
  exits 1 when a committed binding differs from regeneration (the dirty-diff gate).
- `bindings/go/` - generated, never hand-edited. Tests: `tests/test_go_target.py`.
## Fixtures (slice 2)

- `fixtures/v1/` - golden fixture corpus (FC02-D01 s.5): one JSON document
  per case with the canonical `input`, the `expected` semantic
  interpretation (`schema_valid` and `binding_verdict` recorded
  separately so divergence stays visible), the requirement identifier and
  the rationale.
- `scripts/validate_fixtures.py` - fixtures gate:
  `python3 scripts/validate_fixtures.py` (exit 0 clean, 1 findings,
  2 nothing measured). It evaluates every fixture input against its named
  schema with the deliberate JSON Schema subset the schemas use, refuses a
  schema keyword it cannot evaluate, and requires one valid and one
  invalid fixture per schema.

## Conformance (FC02-D01 s.4 items 3-5)

- `conformance/run.py` - the conformance leg. Decodes every `fixtures/v1`
  input through the committed Python binding and, via `conformance/godriver`
  (a small Go program on `bindings/go`), through the committed Go binding,
  then compares the per-fixture accept/reject verdicts with each other and
  with `expected.binding_verdict`. Gate command: `python3 conformance/run.py`
  (exit 0 all agree, 1 a divergence with one `DIVERGENCE <fixture>` line naming
  each binding's verdict, 2 nothing measured). It refuses, exit 2, a run with
  fewer than two bindings, zero compared cases, or a binding that cannot run.
  Needs a Go toolchain: `FC02_GO`, else `go` on PATH, else `mise exec go -- go`.
  Tests: `tests/test_conformance.py` seeds one divergence in each binding path
  (a dropped `id` minimum in the Python and in the Go binding) and proves the
  run fails naming that binding.
