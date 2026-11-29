#!/usr/bin/env python3
"""Source-repository gate, slice 1: validate schemas and ownership metadata.

FC02-D01 s.3-4. Checks, with the standard library only:
  * CONTRACT_VERSION is semantic versioning;
  * the ownership manifest is well formed and every namespace names declared owners;
  * every schema declares an absolute $id rooted at the canonical prefix, with no
    release tag, commit sha, raw-content URL or consumer path;
  * the schema root and every property carry x-fc02-semantic-owner and the value
    resolves through the manifest;
  * every relative $ref resolves to another schema in schema/.
Exit 0 clean, 1 findings, 2 nothing measured.
"""
import json
import os
import re
import sys

ID_ROOT = "https://github.com/jehalladay/fc02-contracts/schema/"
ID_RE = re.compile(r"^" + re.escape(ID_ROOT) + r"([a-z0-9][a-z0-9-]*)\.schema\.json$")
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
OWNER_KEY = "x-fc02-semantic-owner"
FORBIDDEN_ID = re.compile(r"(raw\.githubusercontent|/v\d+\.\d+\.\d+/|[0-9a-f]{40}|/vendor/|forge|beads|gastown|library)", re.I)


def _load(path, findings):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        findings.append("%s: unreadable JSON (%s)" % (path, exc))
        return None


def check_manifest(manifest, label="manifests/semantic-ownership.json"):
    findings = []
    if not isinstance(manifest, dict):
        return ["%s: not an object" % label]
    owners = manifest.get("owners")
    namespaces = manifest.get("namespaces")
    if not isinstance(owners, dict) or not owners:
        findings.append("%s: owners missing or empty" % label)
        owners = {}
    if not isinstance(namespaces, dict) or not namespaces:
        findings.append("%s: namespaces missing or empty" % label)
        namespaces = {}
    for name, body in owners.items():
        if not isinstance(body, dict) or not body.get("domain"):
            findings.append("%s: owner %s lacks a domain" % (label, name))
    for name, body in namespaces.items():
        approvers = body.get("approvers") if isinstance(body, dict) else None
        if not approvers:
            findings.append("%s: namespace %s lists no approvers" % (label, name))
            continue
        for a in approvers:
            if a not in owners:
                findings.append("%s: namespace %s approver %s is not a declared owner" % (label, name, a))
    return findings


def check_schema(name, doc, namespaces, schema_names):
    findings = []
    if not isinstance(doc, dict):
        return ["%s: not an object" % name]
    sid = doc.get("$id")
    m = ID_RE.match(sid) if isinstance(sid, str) else None
    if not m:
        findings.append("%s: $id %r is not rooted at %s<name>.schema.json" % (name, sid, ID_ROOT))
    else:
        if m.group(1) + ".schema.json" != name:
            findings.append("%s: $id names %s.schema.json, not the file" % (name, m.group(1)))
        if FORBIDDEN_ID.search(sid[len(ID_ROOT):]):
            findings.append("%s: $id carries a tag, sha, raw URL or consumer path" % name)

    def need_owner(node, where):
        v = node.get(OWNER_KEY)
        if v is None:
            findings.append("%s: %s lacks %s" % (name, where, OWNER_KEY))
        elif v not in namespaces:
            findings.append("%s: %s %s=%r does not resolve in the ownership manifest" % (name, where, OWNER_KEY, v))

    need_owner(doc, "schema root")

    def walk(node, where):
        if isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                for key, sub in props.items():
                    if not isinstance(sub, dict):
                        findings.append("%s: %s.properties.%s is not an object" % (name, where, key))
                        continue
                    need_owner(sub, "%s.properties.%s" % (where, key))
            ref = node.get("$ref")
            if isinstance(ref, str) and ref not in schema_names:
                findings.append("%s: $ref %r does not resolve to a schema in schema/" % (name, ref))
            for k, v in node.items():
                walk(v, where + "." + k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, "%s[%d]" % (where, i))

    walk(doc, "$")
    return findings


def validate(root):
    findings = []
    vpath = os.path.join(root, "CONTRACT_VERSION")
    try:
        version = open(vpath, encoding="utf-8").read().strip()
    except OSError:
        version = None
    if version is None or not SEMVER_RE.match(version):
        findings.append("CONTRACT_VERSION: missing or not MAJOR.MINOR.PATCH (%r)" % version)
    manifest = _load(os.path.join(root, "manifests", "semantic-ownership.json"), findings)
    namespaces = {}
    if manifest is not None:
        findings.extend(check_manifest(manifest))
        if isinstance(manifest.get("namespaces"), dict):
            namespaces = manifest["namespaces"]
    sdir = os.path.join(root, "schema")
    names = sorted(f for f in os.listdir(sdir)) if os.path.isdir(sdir) else []
    names = [n for n in names if n.endswith(".schema.json")]
    if not names:
        findings.append("schema/: no *.schema.json measured")
        return findings, 0
    for n in names:
        doc = _load(os.path.join(sdir, n), findings)
        if doc is not None:
            findings.extend(check_schema(n, doc, namespaces, set(names)))
    return findings, len(names)


def main(argv):
    root = argv[1] if len(argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    findings, measured = validate(root)
    for f in findings:
        print(f)
    if measured == 0:
        return 2
    if findings:
        return 1
    print("ok: %d schemas, ownership resolved" % measured)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
