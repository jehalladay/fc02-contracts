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
