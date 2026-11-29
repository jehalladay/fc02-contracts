#!/usr/bin/env python3
"""Source-repository gate, slice 2: validate the golden fixture corpus.

FC02-D01 s.4-5. Checks, with the standard library only:
  * fixtures/v1 exists and holds at least one fixture document;
  * every fixture carries fixture_id, schema, requirement, rationale, input
    and expected, plus x-fc02-semantic-owner resolving through the manifest;
  * fixture_id equals the fixture's own path under fixtures/v1;
  * the named schema exists in schema/ and the input evaluates against it
    with the deliberate JSON Schema subset the schemas use; a schema that
    carries an assertion keyword this evaluator cannot evaluate is refused,
    never half-checked;
  * the evaluation verdict equals expected.schema_valid, and each
    expected.schema_findings entry appears in the evaluation errors;
  * expected.binding_verdict is ACCEPT, REJECT or UNKNOWN_RAW, recorded
    separately from the schema verdict so divergence stays visible, and it
    never contradicts a schema_valid false verdict;
  * every schema in schema/ has at least one schema_valid=true and one
    schema_valid=false fixture.
Exit 0 clean, 1 findings, 2 nothing measured.
"""
import json
import os
import re
import sys

OWNER_KEY = "x-fc02-semantic-owner"
REQUIREMENT_RE = re.compile(r"^FC02-R\d{3}(-[a-z0-9]+)?$")
VERDICTS = ("ACCEPT", "REJECT", "UNKNOWN_RAW")
ANNOTATIONS = frozenset((
    "$schema", "$id", "title", "description", "$comment", "examples",
    "default", OWNER_KEY, "x-fc02-requires-when",
))
ASSERTIONS = frozenset((
    "type", "required", "properties", "additionalProperties", "minLength",
    "minimum", "pattern", "$ref",
))


class UnevaluableSchema(Exception):
    """The schema carries a construct this deliberate subset cannot evaluate."""


def _load(path, findings):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        findings.append("%s: unreadable JSON (%s)" % (path, exc))
        return None


def evaluate(instance, schema, schemas, path, label):
    """Evaluate instance against schema; return a list of error strings.

    Raises UnevaluableSchema on any assertion keyword outside the subset,
    because validating against a keyword you ignore answers a question
    about a weaker contract.
    """
    errors = []
    for key in schema:
        if key not in ANNOTATIONS and key not in ASSERTIONS:
            raise UnevaluableSchema(
                "%s: unevaluable assertion keyword %r (%s)" % (path, key, label))
    ref = schema.get("$ref")
    if ref is not None:
        if not isinstance(ref, str):
            raise UnevaluableSchema("%s: unevaluable $ref form (%s)" % (path, label))
        target = schemas.get(ref)
        if target is None:
            errors.append("%s: $ref %r does not resolve to a schema in schema/" % (path, ref))
        else:
            errors.extend(evaluate(instance, target, schemas, path, ref))
    t = schema.get("type")
    if t == "object":
        if not isinstance(instance, dict):
            errors.append("%s: type object not matched" % path)
            return errors
    elif t == "string":
        if not isinstance(instance, str):
            errors.append("%s: type string not matched" % path)
            return errors
    elif t == "integer":
        if isinstance(instance, bool) or not isinstance(instance, int):
            errors.append("%s: type integer not matched" % path)
            return errors
    elif t is not None:
        raise UnevaluableSchema("%s: unevaluable type %r (%s)" % (path, t, label))
    if isinstance(instance, dict):
        for member in schema.get("required", ()):
            if member not in instance:
                errors.append("%s.%s: required member absent" % (path, member))
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties")
        if extra is False:
            for key in instance:
                if key not in props:
                    errors.append(
                        "%s: additionalProperties false forbids member %r" % (path, key))
        elif extra not in (None, True):
            raise UnevaluableSchema(
                "%s: unevaluable additionalProperties form (%s)" % (path, label))
        for key, sub in props.items():
            if key in instance and isinstance(sub, dict):
                errors.extend(
                    evaluate(instance[key], sub, schemas, "%s.%s" % (path, key), label))
    if isinstance(instance, str):
        min_len = schema.get("minLength")
        if min_len is not None and len(instance) < min_len:
            errors.append("%s: minLength %d not met" % (path, min_len))
        pattern = schema.get("pattern")
        if pattern is not None and re.search(pattern, instance) is None:
            errors.append("%s: pattern not matched: %s" % (path, pattern))
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        minimum = schema.get("minimum")
        if minimum is not None and instance < minimum:
            errors.append("%s: minimum %s not met" % (path, minimum))
    return errors


def _check_expected(rel, expected, findings):
    if not isinstance(expected, dict):
        findings.append("%s: expected is not an object" % rel)
        return None, None, None
    schema_valid = expected.get("schema_valid")
    if not isinstance(schema_valid, bool):
        findings.append("%s: expected.schema_valid must be true or false" % rel)
        schema_valid = None
    verdict = expected.get("binding_verdict")
    if verdict not in VERDICTS:
        findings.append(
            "%s: binding_verdict %r is not one of %s" % (rel, verdict, ", ".join(VERDICTS)))
        verdict = None
    semantic = expected.get("semantic")
    if not isinstance(semantic, str) or not semantic.strip():
        findings.append("%s: expected.semantic missing or empty" % rel)
    sub = expected.get("schema_findings")
    if sub is not None:
        if (not isinstance(sub, list) or not sub
                or not all(isinstance(s, str) and s for s in sub)):
            findings.append("%s: schema_findings must be a non-empty string list" % rel)
            sub = None
        elif schema_valid is True:
            findings.append(
                "%s: schema_findings is only meaningful beside schema_valid false" % rel)
    if schema_valid is False and verdict == "ACCEPT":
        findings.append(
            "%s: binding_verdict ACCEPT contradicts schema_valid false" % rel)
    return schema_valid, verdict, sub


def validate(root):
    findings = []
    manifest = _load(os.path.join(root, "manifests", "semantic-ownership.json"), findings)
    namespaces = {}
    if isinstance(manifest, dict) and isinstance(manifest.get("namespaces"), dict):
        namespaces = manifest["namespaces"]
    schema_dir = os.path.join(root, "schema")
    schema_names = sorted(
        n for n in os.listdir(schema_dir)
        if n.endswith(".schema.json")) if os.path.isdir(schema_dir) else []
    schemas = {}
    for name in schema_names:
        doc = _load(os.path.join(schema_dir, name), findings)
        if doc is not None:
            schemas[name] = doc
    if not schemas:
        findings.append("schema/: no schemas to validate fixtures against")

    base = os.path.join(root, "fixtures", "v1")
    if not os.path.isdir(base):
        findings.append("fixtures/v1: missing (FC02-D01 s.5 requires the golden corpus)")
        return findings, 0
    paths = []
    for dirpath, _dirnames, filenames in os.walk(base):
        for name in sorted(filenames):
            if name.endswith(".json"):
                paths.append(os.path.join(dirpath, name))
    paths.sort()
    if not paths:
        findings.append("fixtures/v1: no fixtures measured")
        return findings, 0

    coverage = {}
    measured = 0
    for path in paths:
        measured += 1
        rel = os.path.relpath(path, base).replace(os.sep, "/")
        doc = _load(path, findings)
        if doc is None:
            continue
        if not isinstance(doc, dict):
            findings.append("%s: not an object" % rel)
            continue
        for member in ("fixture_id", "schema", "requirement", "rationale",
                       "input", "expected"):
            if member not in doc:
                findings.append("%s: %s missing" % (rel, member))
        owner = doc.get(OWNER_KEY)
        if owner is None:
            findings.append("%s: lacks %s" % (rel, OWNER_KEY))
        elif owner not in namespaces:
            findings.append(
                "%s: %s %r does not resolve in the ownership manifest" % (rel, OWNER_KEY, owner))
        fid = doc.get("fixture_id")
        if fid is not None and fid != rel[:-len(".json")]:
            findings.append("%s: fixture_id %r does not match its path" % (rel, fid))
        requirement = doc.get("requirement")
        if requirement is not None and (
                not isinstance(requirement, str) or not REQUIREMENT_RE.match(requirement)):
            findings.append(
                "%s: requirement %r is not an FC02 requirement identifier" % (rel, requirement))
        rationale = doc.get("rationale")
        if "rationale" in doc and (not isinstance(rationale, str) or not rationale.strip()):
            findings.append("%s: rationale missing or empty" % rel)
        schema_valid, verdict, expected_findings = (None, None, None)
        if "expected" in doc:
            schema_valid, verdict, expected_findings = _check_expected(
                rel, doc["expected"], findings)
        schema_name = doc.get("schema")
        if schema_name is not None and schema_name not in schemas:
            findings.append(
                "%s: schema %r does not resolve to a schema in schema/" % (rel, schema_name))
            schema_name = None
        if schema_name is not None and schema_valid is not None:
            coverage.setdefault(schema_name, set()).add(schema_valid)
        if schema_name is None or "input" not in doc or schema_valid is None:
            continue
        try:
            errors = evaluate(
                doc["input"], schemas[schema_name], schemas, "$", schema_name)
        except UnevaluableSchema as exc:
            findings.append("%s: %s" % (rel, exc))
            continue
        if schema_valid and errors:
            findings.append(
                "%s: expected schema_valid true, evaluation found: %s"
                % (rel, "; ".join(errors[:3])))
        if not schema_valid and not errors:
            findings.append(
                "%s: expected schema_valid false but the input validates" % rel)
        if not schema_valid and errors and expected_findings:
            for sub in expected_findings:
                if not any(sub in e for e in errors):
                    findings.append(
                        "%s: schema_findings entry %r not found in the evaluation errors"
                        % (rel, sub))

    for name in sorted(schemas):
        polarities = coverage.get(name, set())
        if True not in polarities:
            findings.append("schema %s: no schema_valid=true fixture in fixtures/v1" % name)
        if False not in polarities:
            findings.append("schema %s: no schema_valid=false fixture in fixtures/v1" % name)
    return findings, measured


def main(argv):
    root = argv[1] if len(argv) > 1 else os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))
    findings, measured = validate(root)
    for finding in findings:
        print(finding)
    if measured == 0:
        return 2
    if findings:
        return 1
    print("ok: %d fixtures validated" % measured)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
