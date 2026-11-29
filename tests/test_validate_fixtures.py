import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_fixtures as vf  # noqa: E402

FIXDIR = os.path.join(ROOT, "fixtures", "v1")


def _copy_tree():
    tmp = tempfile.mkdtemp(prefix="fc02-fx-")
    for part in ("schema", "manifests", "fixtures"):
        shutil.copytree(os.path.join(ROOT, part), os.path.join(tmp, part))
    shutil.copy(os.path.join(ROOT, "CONTRACT_VERSION"), tmp)
    return tmp


def _rewrite(path, fn):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    fn(doc)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def _all_fixtures(root):
    out = {}
    base = os.path.join(root, "fixtures", "v1")
    for dirpath, _dirnames, filenames in os.walk(base):
        for n in sorted(filenames):
            if n.endswith(".json"):
                p = os.path.join(dirpath, n)
                out[os.path.relpath(p, base)] = json.load(open(p, encoding="utf-8"))
    return out


class RealTree(unittest.TestCase):
    def test_golden_corpus_is_clean_and_measured(self):
        findings, measured = vf.validate(ROOT)
        self.assertEqual(findings, [])
        self.assertGreaterEqual(measured, 24)

    def test_every_schema_has_both_polarities(self):
        fixtures = _all_fixtures(ROOT)
        schemas = sorted(
            n for n in os.listdir(os.path.join(ROOT, "schema"))
            if n.endswith(".schema.json")
        )
        for schema in schemas:
            rows = [f for f in fixtures.values() if f["schema"] == schema]
            valid = [f for f in rows if f["expected"]["schema_valid"] is True]
            invalid = [f for f in rows if f["expected"]["schema_valid"] is False]
            self.assertGreaterEqual(len(valid), 1, schema)
            self.assertGreaterEqual(len(invalid), 1, schema)

    def test_next_action_divergence_rows_keep_both_verdicts_visible(self):
        fixtures = _all_fixtures(ROOT)
        divergent = [
            f for f in fixtures.values()
            if f["schema"] == "next-action-ref.schema.json"
            and f["expected"]["schema_valid"] is True
            and f["expected"]["binding_verdict"] != "ACCEPT"
        ]
        rejects = [f for f in divergent if f["expected"]["binding_verdict"] == "REJECT"]
        unknown = [f for f in divergent if f["expected"]["binding_verdict"] == "UNKNOWN_RAW"]
        self.assertGreaterEqual(len(rejects), 3)
        self.assertGreaterEqual(len(unknown), 1)

    def test_every_fixture_carries_requirement_and_rationale(self):
        fixtures = _all_fixtures(ROOT)
        self.assertTrue(fixtures)
        for rel, doc in fixtures.items():
            self.assertRegex(doc["requirement"], r"^FC02-R\d{3}(-[a-z0-9]+)?$", rel)
            self.assertTrue(doc["rationale"].strip(), rel)
            self.assertIn("input", doc, rel)
            self.assertIn("expected", doc, rel)


class SeededDefects(unittest.TestCase):
    def setUp(self):
        self.tmp = _copy_tree()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _validate(self):
        return vf.validate(self.tmp)

    def _one(self, schema, valid):
        base = os.path.join(self.tmp, "fixtures", "v1")
        for dirpath, _d, filenames in os.walk(base):
            for n in sorted(filenames):
                p = os.path.join(dirpath, n)
                doc = json.load(open(p, encoding="utf-8"))
                if doc["schema"] == schema and doc["expected"]["schema_valid"] is valid:
                    return p
        raise AssertionError("no fixture for %s valid=%s" % (schema, valid))

    def test_missing_corpus_measures_nothing(self):
        shutil.rmtree(os.path.join(self.tmp, "fixtures"))
        findings, measured = self._validate()
        self.assertEqual(measured, 0)
        self.assertTrue(findings)

    def test_fixture_id_must_match_path(self):
        p = self._one("entity-ref.schema.json", True)

        def fn(d):
            d["fixture_id"] = "somewhere/else"
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("fixture_id" in f for f in findings))

    def test_unknown_schema_is_rejected(self):
        p = self._one("entity-ref.schema.json", True)

        def fn(d):
            d["schema"] = "missing.schema.json"
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("missing.schema.json" in f for f in findings))

    def test_golden_mismatch_on_a_valid_case_is_rejected(self):
        p = self._one("entity-ref.schema.json", True)

        def fn(d):
            d["input"].pop("kind", None)
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("schema_valid true" in f for f in findings))

    def test_golden_mismatch_on_an_invalid_case_is_rejected(self):
        p = self._one("entity-ref.schema.json", False)

        def fn(d):
            d["input"] = {"kind": "Work", "id": "w-1"}
            d["expected"].pop("schema_findings", None)
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("schema_valid false" in f for f in findings))

    def test_missing_rationale_is_rejected(self):
        p = self._one("current-ref.schema.json", True)

        def fn(d):
            del d["rationale"]
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("rationale" in f for f in findings))

    def test_unresolvable_owner_is_rejected(self):
        p = self._one("current-ref.schema.json", True)

        def fn(d):
            d["x-fc02-semantic-owner"] = "nope.namespace"
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("does not resolve" in f for f in findings))

    def test_lost_polarity_coverage_is_rejected(self):
        base = os.path.join(self.tmp, "fixtures", "v1")
        for dirpath, _d, filenames in os.walk(base):
            for n in list(filenames):
                p = os.path.join(dirpath, n)
                doc = json.load(open(p, encoding="utf-8"))
                if (doc["schema"] == "semantic-owner-ref.schema.json"
                        and doc["expected"]["schema_valid"] is False):
                    os.remove(p)
        findings, _ = self._validate()
        self.assertTrue(any("no schema_valid=false fixture" in f for f in findings))

    def test_unevaluable_schema_keyword_is_refused(self):
        p = os.path.join(self.tmp, "schema", "entity-ref.schema.json")

        def fn(d):
            d["oneOf"] = [{"required": ["kind"]}]
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("unevaluable" in f for f in findings))

    def test_accept_binding_on_schema_invalid_fixture_is_rejected(self):
        p = self._one("entity-ref.schema.json", False)

        def fn(d):
            d["expected"]["binding_verdict"] = "ACCEPT"
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("binding_verdict" in f for f in findings))

    def test_expected_schema_findings_substrings_are_enforced(self):
        p = self._one("entity-ref.schema.json", False)

        def fn(d):
            d["expected"]["schema_findings"] = ["this text appears in no finding"]
        _rewrite(p, fn)
        findings, _ = self._validate()
        self.assertTrue(any("schema_findings" in f for f in findings))


if __name__ == "__main__":
    unittest.main()
