#!/usr/bin/env python3
"""Release manifest for fc02-contracts: build and validate (FC02-D01 s.6-7).

A release tag vMAJOR.MINOR.PATCH identifies one immutable commit and one
release manifest, release/v<version>.json, that records:
  * the full source commit sha of the content it describes;
  * the schema and fixture content digests;
  * the generated Go and Python binding digests;
  * the ownership-manifest digest;
  * the compatibility classification and the required consumer minimum version.

Pinning convention. The manifest is part of the tree, so it cannot hold the sha
of the commit that adds it. The manifest pins the CONTENT commit: the commit
whose tree holds schema/, manifests/, fixtures/ and bindings/. The release
commit adds only files under release/ on top of the content commit, and the tag
points at the release commit. `validate` checks that the tagged commit's first
parent is the pinned source commit and that the release commit touches nothing
outside release/.

Completeness. A release is incomplete unless every required component is
present (FC02-D01 s.7). `build` refuses to write a manifest for an incomplete
tree unless --allow-incomplete is given; `validate` reports an incomplete
manifest or tree as a finding, and runs the slice-1 ownership gate.

Usage:
  python3 scripts/release_manifest.py build --compatibility initial [ROOT]
  python3 scripts/release_manifest.py validate [--tag vX.Y.Z] [ROOT]
Exit 0 clean, 1 findings, 2 nothing measured. Standard library only.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

MANIFEST_SCHEMA = "fc02-contracts.release-manifest/v1"
COMPATIBILITY = ("initial", "additive", "patch", "breaking")
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
EXCLUDED_DIRS = frozenset(["__pycache__"])
EXCLUDED_SUFFIXES = (".pyc", ".pyo")


class GitError(Exception):
    pass


def required_components(major):
    """The components a release must digest, as (name, path) pairs (FC02-D01 s.4, s.7)."""
    return [
        ("schema", "schema"),
        ("ownership_manifest", "manifests/semantic-ownership.json"),
        ("fixtures", "fixtures/v%d" % major),
        ("bindings_go", "bindings/go"),
        ("bindings_python", "bindings/python"),
    ]


def read_version(root):
    try:
        with open(os.path.join(root, "CONTRACT_VERSION"), encoding="utf-8") as fh:
            version = fh.read().strip()
    except OSError:
        return None
    return version if SEMVER_RE.match(version) else None


def tree_digest(root, rel):
    """Return (sha256 hex, file count) for the file or tree at root/rel; (None, 0) when absent or empty.

    Files are hashed in sorted repository-relative order as "<path>\\0<sha256>\\n" rows,
    so a renamed file changes the digest. Bytecode caches are not content.
    """
    path = os.path.join(root, rel)
    if os.path.isfile(path):
        files = [rel]
    elif os.path.isdir(path):
        files = []
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
            for fn in filenames:
                if fn.endswith(EXCLUDED_SUFFIXES):
                    continue
                files.append(os.path.relpath(os.path.join(dirpath, fn), root).replace(os.sep, "/"))
        files.sort()
    else:
        return None, 0
    if not files:
        return None, 0
    digest = hashlib.sha256()
    for rel_file in files:
        with open(os.path.join(root, rel_file), "rb") as fh:
            content = hashlib.sha256(fh.read()).hexdigest()
        digest.update(rel_file.encode("utf-8") + b"\0" + content.encode("ascii") + b"\n")
    return digest.hexdigest(), len(files)


def _git(root, *args, **kwargs):
    proc = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True)
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or "git %s failed" % " ".join(args))
    # status --porcelain rows start with a status column that may be a space, so
    # callers that parse rows ask for the raw output.
    return proc.stdout if kwargs.get("raw") else proc.stdout.strip()


def _first_parent(root, sha):
    try:
        return _git(root, "rev-parse", "--verify", "-q", sha + "^")
    except GitError:
        return None


def _tag_commit(root, tag):
    try:
        return _git(root, "rev-parse", "--verify", "-q", "refs/tags/%s^{commit}" % tag)
    except GitError:
        return None


def _outside_release(root, parent, child):
    changed = _git(root, "diff", "--name-only", parent, child).splitlines()
    return sorted(p for p in changed if p.strip() and not p.startswith("release/"))


def _digest_components(root, major):
    digests = {}
    absent = []
    for name, rel in required_components(major):
        sha, count = tree_digest(root, rel)
        digests[name] = {"path": rel, "files": count, "sha256": sha}
        if sha is None:
            absent.append("%s (%s)" % (name, rel))
    return digests, absent


def build(root, compatibility, consumer_minimum=None, source_commit=None, allow_incomplete=False, use_git=True):
    """Return (findings, manifest). The manifest is written by main() only when findings is empty."""
    findings = []
    version = read_version(root)
    if version is None:
        return ["CONTRACT_VERSION: missing or not MAJOR.MINOR.PATCH"], None
    if compatibility not in COMPATIBILITY:
        findings.append("compatibility classification %r is not one of %s" % (compatibility, ", ".join(COMPATIBILITY)))
    consumer_minimum = consumer_minimum or version
    if not SEMVER_RE.match(consumer_minimum):
        findings.append("required consumer minimum version %r is not MAJOR.MINOR.PATCH" % consumer_minimum)
    if use_git:
        try:
            status = _git(root, "status", "--porcelain", "--untracked-files=all", raw=True).splitlines()
            dirty = sorted(line[3:] for line in status if len(line) > 3 and not line[3:].startswith("release/"))
            if dirty:
                findings.append("working tree differs from HEAD (commit the content first): %s" % ", ".join(dirty[:10]))
            head = _git(root, "rev-parse", "HEAD")
            if source_commit is None:
                source_commit = head
            elif source_commit != head:
                findings.append("--source-commit %s is not HEAD %s" % (source_commit, head))
        except GitError as exc:
            findings.append("git: %s" % exc)
    if source_commit is None or not SHA_RE.match(source_commit):
        findings.append("source commit: missing or not a 40-hex sha (%r)" % source_commit)
    digests, absent = _digest_components(root, int(version.split(".")[0]))
    if absent and not allow_incomplete:
        findings.append("INCOMPLETE: absent %s" % ", ".join(absent))
    manifest = {
        "manifest_schema": MANIFEST_SCHEMA,
        "contract_version": version,
        "tag": "v" + version,
        "source_commit": source_commit,
        "digests": digests,
        "compatibility": {
            "classification": compatibility,
            "required_consumer_minimum_version": consumer_minimum,
        },
        "complete": not absent,
    }
    return findings, manifest


def _ownership_gate(root):
    try:
        import validate_contracts  # noqa: F401  (sibling module in scripts/)
    except ImportError:
        return ["gate: scripts/validate_contracts.py is not importable"]
    gate_findings, measured = validate_contracts.validate(root)
    findings = ["gate: " + f for f in gate_findings]
    if measured == 0:
        findings.append("gate: no schemas measured")
    return findings


def validate(root, manifest_path=None, tag=None, use_git=True, run_gate=True):
    """Return (findings, measured); measured is 1 when a manifest was read, else 0."""
    findings = []
    version = read_version(root)
    if version is None:
        findings.append("CONTRACT_VERSION: missing or not MAJOR.MINOR.PATCH")
    if manifest_path is None:
        if version is None:
            return findings, 0
        manifest_path = os.path.join(root, "release", "v%s.json" % version)
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError) as exc:
        findings.append("%s: unreadable manifest (%s)" % (manifest_path, exc))
        return findings, 0
    if not isinstance(manifest, dict):
        return findings + ["%s: manifest is not an object" % manifest_path], 1
    if manifest.get("manifest_schema") != MANIFEST_SCHEMA:
        findings.append("manifest_schema %r != %r" % (manifest.get("manifest_schema"), MANIFEST_SCHEMA))
    recorded_version = manifest.get("contract_version")
    if not isinstance(recorded_version, str) or not SEMVER_RE.match(recorded_version):
        findings.append("contract_version %r is not MAJOR.MINOR.PATCH" % (recorded_version,))
    elif version is not None and recorded_version != version:
        findings.append("manifest contract_version %s != CONTRACT_VERSION %s: rebuild the manifest" % (recorded_version, version))
    if manifest.get("tag") != "v%s" % recorded_version:
        findings.append("tag %r does not name v<contract_version>" % (manifest.get("tag"),))
    source_commit = manifest.get("source_commit")
    if not isinstance(source_commit, str) or not SHA_RE.match(source_commit):
        findings.append("source_commit %r is not a 40-hex sha" % (source_commit,))
    compat = manifest.get("compatibility")
    if not isinstance(compat, dict):
        findings.append("compatibility: missing")
    else:
        if compat.get("classification") not in COMPATIBILITY:
            findings.append("compatibility.classification %r is not one of %s" % (compat.get("classification"), ", ".join(COMPATIBILITY)))
        minimum = compat.get("required_consumer_minimum_version")
        if not isinstance(minimum, str) or not SEMVER_RE.match(minimum):
            findings.append("compatibility.required_consumer_minimum_version %r is not MAJOR.MINOR.PATCH" % (minimum,))
    major_source = version or (recorded_version if isinstance(recorded_version, str) and SEMVER_RE.match(recorded_version) else None)
    if major_source is not None:
        recorded = manifest.get("digests") if isinstance(manifest.get("digests"), dict) else {}
        absent = []
        for name, rel in required_components(int(major_source.split(".")[0])):
            row = recorded.get(name)
            sha, count = tree_digest(root, rel)
            if sha is None:
                absent.append("%s (%s)" % (name, rel))
            if not isinstance(row, dict):
                findings.append("digests.%s: missing" % name)
                continue
            if row.get("path") != rel:
                findings.append("digests.%s: path %r != %r" % (name, row.get("path"), rel))
            if row.get("sha256") != sha or row.get("files") != count:
                findings.append("digests.%s: tree %s/%s files != manifest %s/%s" % (name, sha, count, row.get("sha256"), row.get("files")))
        if absent:
            findings.append("INCOMPLETE: absent %s" % ", ".join(absent))
    if manifest.get("complete") is not True:
        findings.append("complete: the manifest records an incomplete release; a tag may not be cut from it")
    if use_git and isinstance(source_commit, str) and SHA_RE.match(source_commit):
        try:
            head = _git(root, "rev-parse", "HEAD")
            tagged = _tag_commit(root, tag) if tag else None
            if tag and tagged is None:
                findings.append("tag %s does not exist in this repository" % tag)
            elif tagged is not None:
                if tag != manifest.get("tag"):
                    findings.append("tag %s is not the manifest tag %r" % (tag, manifest.get("tag")))
                if tagged != head:
                    findings.append("tag %s points at %s but HEAD is %s: check out the tag to validate the exact tagged tree" % (tag, tagged, head))
                parent = _first_parent(root, tagged)
                if parent != source_commit:
                    findings.append("tag %s: first parent %s != source_commit %s" % (tag, parent, source_commit))
                else:
                    outside = _outside_release(root, parent, tagged)
                    if outside:
                        findings.append("release commit %s touches %s outside release/" % (tagged, ", ".join(outside)))
            else:
                parent = _first_parent(root, head)
                if source_commit == head:
                    pass
                elif source_commit == parent:
                    outside = _outside_release(root, parent, head)
                    if outside:
                        findings.append("release commit %s touches %s outside release/" % (head, ", ".join(outside)))
                else:
                    findings.append("source_commit %s is neither HEAD %s nor its first parent %s" % (source_commit, head, parent))
        except GitError as exc:
            findings.append("git: %s" % exc)
    if run_gate:
        findings.extend(_ownership_gate(root))
    return findings, 1


def _default_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="release_manifest.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    sub.required = True
    b = sub.add_parser("build", help="write release/v<CONTRACT_VERSION>.json for the content at HEAD")
    b.add_argument("root", nargs="?", default=_default_root())
    b.add_argument("--compatibility", required=True, choices=COMPATIBILITY)
    b.add_argument("--consumer-minimum-version", default=None)
    b.add_argument("--source-commit", default=None)
    b.add_argument("--output", default=None)
    b.add_argument("--allow-incomplete", action="store_true")
    b.add_argument("--no-git", action="store_true")
    v = sub.add_parser("validate", help="check the release manifest against the tree, the git history and the ownership gate")
    v.add_argument("root", nargs="?", default=_default_root())
    v.add_argument("--manifest", default=None)
    v.add_argument("--tag", default=None)
    v.add_argument("--no-git", action="store_true")
    v.add_argument("--no-gate", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "build":
        findings, manifest = build(
            args.root,
            args.compatibility,
            consumer_minimum=args.consumer_minimum_version,
            source_commit=args.source_commit,
            allow_incomplete=args.allow_incomplete,
            use_git=not args.no_git,
        )
        for f in findings:
            print(f)
        if findings:
            return 1
        output = args.output or os.path.join(args.root, "release", "v%s.json" % manifest["contract_version"])
        os.makedirs(os.path.dirname(output), exist_ok=True)
        with open(output, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2, sort_keys=True)
            fh.write("\n")
        print("wrote %s (complete=%s, source_commit=%s)" % (output, manifest["complete"], manifest["source_commit"]))
        return 0
    findings, measured = validate(args.root, manifest_path=args.manifest, tag=args.tag, use_git=not args.no_git, run_gate=not args.no_gate)
    for f in findings:
        print(f)
    if measured == 0:
        return 2
    if findings:
        return 1
    print("ok: release manifest valid%s" % (" for tag %s" % args.tag if args.tag else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
