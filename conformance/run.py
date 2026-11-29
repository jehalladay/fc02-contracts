#!/usr/bin/env python3
"""Conformance leg (FC02-D01 s.4 items 3-5): fixtures/v1 through both bindings.

Every fixture input is decoded by the committed Python binding and by the
committed Go binding (via conformance/godriver). Per-fixture accept/reject
verdicts are compared with each other and with expected.binding_verdict (REJECT refused, ACCEPT and UNKNOWN_RAW decoded).

  python3 conformance/run.py [--root DIR] [--bindings python,go]

Exit 0: every case agrees. 1: a divergence (one line per case naming the
bindings that differ). 2: nothing measured: fewer than two bindings ran, zero
cases were compared, or a binding could not be run. A refusal is never a pass.
Standard library only (Python 3.9+). Set FC02_GO to the go executable
(default: go on PATH, else mise exec go -- go).
"""
import argparse
import importlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)
KNOWN = ("python", "go")


def load_cases(root):
    cases = []
    corpus = os.path.join(root, "fixtures", "v1")
    for dirpath, _dirs, names in sorted(os.walk(corpus)):
        for name in sorted(names):
            if name.endswith(".json"):
                with open(os.path.join(dirpath, name), encoding="utf-8") as fh:
                    doc = json.load(fh)
                cases.append({"id": doc["fixture_id"], "schema": doc["schema"],
                              "input": doc["input"], "expected": doc["expected"]["binding_verdict"] != "REJECT"})
    return cases


def _purge():
    for mod in [m for m in sys.modules if m == "fc02_contracts" or m.startswith("fc02_contracts.")]:
        del sys.modules[mod]


def python_verdicts(root, cases):
    path = os.path.join(root, "bindings", "python")
    sys.path.insert(0, path)
    _purge()
    try:
        fc = importlib.import_module("fc02_contracts")
        out = {}
        for c in cases:
            decoder = getattr(fc, "decode_" + c["schema"][: -len(".schema.json")].replace("-", "_"))
            try:
                decoder(json.dumps(c["input"]))
                out[c["id"]] = True
            except fc.ContractViolation:
                out[c["id"]] = False
        return out
    finally:
        sys.path.remove(path)
        _purge()  # never leave another tree's binding cached for the caller


def go_command():
    env = os.environ.get("FC02_GO")
    if env:
        return [env]
    if shutil.which("go"):
        return ["go"]
    if shutil.which("mise"):
        return ["mise", "exec", "go", "--", "go"]
    return None


def go_verdicts(root, cases):
    cmd = go_command()
    if cmd is None:
        raise RuntimeError("go toolchain not found (set FC02_GO)")
    req = json.dumps([{"id": c["id"], "schema": c["schema"], "input": c["input"]} for c in cases])
    proc = subprocess.run(cmd + ["run", "."], input=req, capture_output=True, text=True,
                          cwd=os.path.join(root, "conformance", "godriver"))
    if proc.returncode != 0:
        raise RuntimeError("go driver exited %d: %s" % (proc.returncode, proc.stderr.strip()))
    return json.loads(proc.stdout)


RUNNERS = {"python": python_verdicts, "go": go_verdicts}


def compare(cases, verdicts):
    """One finding per case where any binding differs from the others or from expected."""
    findings = []
    for c in cases:
        row = {name: v[c["id"]] for name, v in verdicts.items() if c["id"] in v}
        if len(row) != len(verdicts) or len(set(row.values())) > 1 or c["expected"] not in row.values():
            parts = ", ".join("%s=%s" % (n, row.get(n, "missing")) for n in sorted(verdicts))
            findings.append("%s: %s, expected accepted=%s" % (c["id"], parts, c["expected"]))
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--bindings", default=",".join(KNOWN))
    args = ap.parse_args(argv)
    names = [n for n in args.bindings.split(",") if n]
    unknown = [n for n in names if n not in RUNNERS]
    if unknown or len(set(names)) < 2:
        print("conformance: refused: need at least two known bindings, got %r" % names)
        return 2
    cases = load_cases(args.root)
    if not cases:
        print("conformance: refused: zero fixtures to compare")
        return 2
    verdicts = {}
    for n in sorted(set(names)):
        try:
            verdicts[n] = RUNNERS[n](args.root, cases)
        except Exception as exc:  # a binding that cannot run measured nothing
            print("conformance: refused: binding %s could not run: %s" % (n, exc))
            return 2
    findings = compare(cases, verdicts)
    for f in findings:
        print("DIVERGENCE " + f)
    print("conformance: %d cases, %d bindings, %d findings" % (len(cases), len(verdicts), len(findings)))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
