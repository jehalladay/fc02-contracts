import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "conformance"))
import run as conf  # noqa: E402

EMPTY_ID = "entity-ref/invalid-empty-id"


def _run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = conf.main(argv)
    return code, out.getvalue()


def _tree():
    tmp = tempfile.mkdtemp(prefix="fc02-conf-")
    ignore = shutil.ignore_patterns("__pycache__")
    for part in ("bindings", "conformance", "fixtures"):
        shutil.copytree(os.path.join(ROOT, part), os.path.join(tmp, part), ignore=ignore)
    return tmp


def _swap(path, needle, replacement):
    """Replace the one source line holding needle, keeping its indentation."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.readlines()
    hit = [i for i, line in enumerate(lines) if needle in line]
    assert len(hit) == 1, (path, needle, hit)
    indent = lines[hit[0]][: len(lines[hit[0]]) - len(lines[hit[0]].lstrip())]
    lines[hit[0]] = indent + replacement + "\n"
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines(lines)


class RealTree(unittest.TestCase):
    def test_both_bindings_agree_with_each_other_and_with_every_fixture(self):
        code, out = _run([])
        self.assertEqual(code, 0, out)
        self.assertIn("2 bindings, 0 findings", out)

    def test_corpus_is_not_trivially_small(self):
        self.assertGreaterEqual(len(conf.load_cases(ROOT)), 8)


class SeededDivergence(unittest.TestCase):
    def setUp(self):
        self.tmp = _tree()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_python_path_divergence_fails_the_leg_and_names_python(self):
        _swap(os.path.join(self.tmp, "bindings", "python", "fc02_contracts", "entity_ref.py"),
              'raise ContractViolation("id: shorter than 1")', "pass")
        code, out = _run(["--root", self.tmp])
        self.assertEqual(code, 1, out)
        self.assertIn("DIVERGENCE " + EMPTY_ID + ": go=False, python=True", out)

    def test_go_path_divergence_fails_the_leg_and_names_go(self):
        _swap(os.path.join(self.tmp, "bindings", "go", "entity_ref.go"),
              'errors.New("id: shorter than 1")', "_ = 0")
        code, out = _run(["--root", self.tmp])
        self.assertEqual(code, 1, out)
        self.assertIn("DIVERGENCE " + EMPTY_ID + ": go=True, python=False", out)


class Refusals(unittest.TestCase):
    def test_fewer_than_two_bindings_is_refused_not_passed(self):
        for arg in ("python", "go", "python,python", ""):
            code, out = _run(["--bindings", arg])
            self.assertEqual(code, 2, (arg, out))
            self.assertIn("refused", out)

    def test_unknown_binding_is_refused(self):
        code, _ = _run(["--bindings", "python,rust"])
        self.assertEqual(code, 2)

    def test_zero_compared_cases_is_refused(self):
        tmp = tempfile.mkdtemp(prefix="fc02-conf-")
        self.addCleanup(shutil.rmtree, tmp)
        os.makedirs(os.path.join(tmp, "fixtures", "v1"))
        code, out = _run(["--root", tmp])
        self.assertEqual(code, 2, out)
        self.assertIn("zero fixtures", out)

    def test_a_binding_that_cannot_run_is_refused(self):
        tmp = tempfile.mkdtemp(prefix="fc02-conf-")
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(os.path.join(ROOT, "fixtures"), os.path.join(tmp, "fixtures"))
        code, out = _run(["--root", tmp])
        self.assertEqual(code, 2, out)
        self.assertIn("could not run", out)


class Compare(unittest.TestCase):
    def test_agreement_that_contradicts_expected_is_a_finding(self):
        cases = [{"id": "a", "expected": True}]
        found = conf.compare(cases, {"python": {"a": False}, "go": {"a": False}})
        self.assertEqual(len(found), 1)

    def test_a_missing_verdict_is_a_finding(self):
        found = conf.compare([{"id": "a", "expected": True}], {"python": {"a": True}, "go": {}})
        self.assertEqual(len(found), 1)

    def test_full_agreement_is_clean(self):
        self.assertEqual(conf.compare([{"id": "a", "expected": True}],
                                      {"python": {"a": True}, "go": {"a": True}}), [])


if __name__ == "__main__":
    unittest.main()
