import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_contracts as vc  # noqa: E402


def _copy_tree():
    tmp = tempfile.mkdtemp(prefix="fc02-")
    for part in ("schema", "manifests"):
        shutil.copytree(os.path.join(ROOT, part), os.path.join(tmp, part))
    shutil.copy(os.path.join(ROOT, "CONTRACT_VERSION"), tmp)
    return tmp


def _rewrite(path, fn):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    fn(doc)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


class RealTree(unittest.TestCase):
    def test_repository_tree_is_clean_and_measures_schemas(self):
        findings, measured = vc.validate(ROOT)
        self.assertEqual(findings, [])
        self.assertGreaterEqual(measured, 4)

    def test_every_property_carries_a_resolving_owner(self):
        manifest = json.load(open(os.path.join(ROOT, "manifests", "semantic-ownership.json")))
        count = 0
        for n in os.listdir(os.path.join(ROOT, "schema")):
            doc = json.load(open(os.path.join(ROOT, "schema", n)))
            for key, sub in doc.get("properties", {}).items():
                self.assertIn(sub["x-fc02-semantic-owner"], manifest["namespaces"], n + key)
                count += 1
        self.assertGreater(count, 10)


class SeededDefects(unittest.TestCase):
    def setUp(self):
        self.tmp = _copy_tree()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _validate(self):
        return vc.validate(self.tmp)[0]

    def test_property_without_owner_is_rejected(self):
        def fn(d):
            del d["properties"]["kind"]["x-fc02-semantic-owner"]
        _rewrite(os.path.join(self.tmp, "schema", "entity-ref.schema.json"), fn)
        self.assertTrue(any("properties.kind lacks" in f for f in self._validate()))

    def test_unresolvable_owner_is_rejected(self):
        def fn(d):
            d["properties"]["id"]["x-fc02-semantic-owner"] = "nope.namespace"
        _rewrite(os.path.join(self.tmp, "schema", "entity-ref.schema.json"), fn)
        self.assertTrue(any("does not resolve" in f for f in self._validate()))

    def test_root_without_owner_is_rejected(self):
        def fn(d):
            del d["x-fc02-semantic-owner"]
        _rewrite(os.path.join(self.tmp, "schema", "current-ref.schema.json"), fn)
        self.assertTrue(any("schema root lacks" in f for f in self._validate()))

    def test_id_with_release_tag_or_wrong_root_is_rejected(self):
        def fn(d):
            d["$id"] = "https://raw.githubusercontent.com/jehalladay/fc02-contracts/v1.0.0/entity-ref.schema.json"
        _rewrite(os.path.join(self.tmp, "schema", "entity-ref.schema.json"), fn)
        self.assertTrue(any("$id" in f for f in self._validate()))

    def test_dangling_ref_is_rejected(self):
        def fn(d):
            d["properties"]["entity"]["$ref"] = "missing.schema.json"
        _rewrite(os.path.join(self.tmp, "schema", "current-ref.schema.json"), fn)
        self.assertTrue(any("does not resolve to a schema" in f for f in self._validate()))

    def test_manifest_approver_not_an_owner_is_rejected(self):
        def fn(d):
            d["namespaces"]["fc02.representation"]["approvers"].append("ghost")
        _rewrite(os.path.join(self.tmp, "manifests", "semantic-ownership.json"), fn)
        self.assertTrue(any("ghost" in f for f in self._validate()))

    def test_bad_contract_version_is_rejected(self):
        open(os.path.join(self.tmp, "CONTRACT_VERSION"), "w").write("1.0\n")
        self.assertTrue(any("CONTRACT_VERSION" in f for f in self._validate()))

    def test_empty_schema_dir_measures_nothing(self):
        for n in os.listdir(os.path.join(self.tmp, "schema")):
            os.remove(os.path.join(self.tmp, "schema", n))
        findings, measured = vc.validate(self.tmp)
        self.assertEqual(measured, 0)
        self.assertTrue(findings)


if __name__ == "__main__":
    unittest.main()
