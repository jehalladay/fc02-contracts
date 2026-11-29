import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import release_manifest as rm  # noqa: E402

GIT_ENV = dict(
    os.environ,
    GIT_AUTHOR_NAME="fc02 test",
    GIT_AUTHOR_EMAIL="fc02-test@example.invalid",
    GIT_COMMITTER_NAME="fc02 test",
    GIT_COMMITTER_EMAIL="fc02-test@example.invalid",
    GIT_CONFIG_GLOBAL=os.devnull,
    GIT_CONFIG_NOSYSTEM="1",
)


def _git(root, *args):
    proc = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, env=GIT_ENV)
    if proc.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), proc.stderr))
    return proc.stdout.strip()


def _write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _content_tree(tmp):
    for part in ("schema", "manifests"):
        shutil.copytree(os.path.join(ROOT, part), os.path.join(tmp, part))
    shutil.copy(os.path.join(ROOT, "CONTRACT_VERSION"), tmp)
    _write(tmp, "fixtures/v1/entity-ref-minimal.json", '{"input": {"kind": "Work", "id": "x"}}\n')
    _write(tmp, "bindings/go/contracts.go", "package contracts\n")
    _write(tmp, "bindings/python/contracts.py", "VERSION = '1.0.0'\n")


def _repo(tmp, complete=True):
    _content_tree(tmp)
    if not complete:
        shutil.rmtree(os.path.join(tmp, "bindings"))
    _git(tmp, "init", "-q")
    _git(tmp, "add", "-A")
    _git(tmp, "commit", "-q", "-m", "content")
    return _git(tmp, "rev-parse", "HEAD")


def _release_commit(tmp):
    _git(tmp, "add", "-A")
    _git(tmp, "commit", "-q", "-m", "release")
    return _git(tmp, "rev-parse", "HEAD")


class Roster(unittest.TestCase):
    def test_required_components_are_the_d01_section_4_inputs_and_bindings(self):
        names = [n for n, _ in rm.required_components(1)]
        self.assertEqual(names, ["schema", "ownership_manifest", "fixtures", "bindings_go", "bindings_python"])
        paths = dict(rm.required_components(2))
        self.assertEqual(paths["fixtures"], "fixtures/v2")
        self.assertEqual(paths["ownership_manifest"], "manifests/semantic-ownership.json")

    def test_real_tree_build_names_exactly_the_absent_components(self):
        findings, manifest = rm.build(ROOT, "initial", source_commit="0" * 40, use_git=False)
        absent = [n for n, rel in rm.required_components(1) if rm.tree_digest(ROOT, rel)[0] is None]
        incomplete = [f for f in findings if f.startswith("INCOMPLETE")]
        self.assertEqual(len(incomplete), 1 if absent else 0, findings)
        for name in absent:
            self.assertIn(name, incomplete[0])
        self.assertEqual(manifest["complete"], not absent)


class Digests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fc02-rel-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        _content_tree(self.tmp)

    def test_tree_digest_is_deterministic_and_counts_files(self):
        a = rm.tree_digest(self.tmp, "schema")
        b = rm.tree_digest(self.tmp, "schema")
        self.assertEqual(a, b)
        self.assertEqual(a[1], len(os.listdir(os.path.join(self.tmp, "schema"))))
        self.assertEqual(len(a[0]), 64)

    def test_tree_digest_changes_with_content_and_with_a_path(self):
        before = rm.tree_digest(self.tmp, "schema")[0]
        _write(self.tmp, "schema/entity-ref.schema.json", "{}\n")
        self.assertNotEqual(before, rm.tree_digest(self.tmp, "schema")[0])
        _content_tree_again = rm.tree_digest(self.tmp, "fixtures/v1")[0]
        os.rename(os.path.join(self.tmp, "fixtures/v1/entity-ref-minimal.json"), os.path.join(self.tmp, "fixtures/v1/renamed.json"))
        self.assertNotEqual(_content_tree_again, rm.tree_digest(self.tmp, "fixtures/v1")[0])

    def test_bytecode_caches_are_not_content(self):
        before = rm.tree_digest(self.tmp, "bindings/python")
        _write(self.tmp, "bindings/python/__pycache__/contracts.cpython-39.pyc", "junk")
        _write(self.tmp, "bindings/python/stale.pyc", "junk")
        self.assertEqual(before, rm.tree_digest(self.tmp, "bindings/python"))

    def test_absent_and_empty_paths_measure_nothing(self):
        self.assertEqual(rm.tree_digest(self.tmp, "bindings/rust"), (None, 0))
        os.makedirs(os.path.join(self.tmp, "bindings/rust"))
        self.assertEqual(rm.tree_digest(self.tmp, "bindings/rust"), (None, 0))


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fc02-rel-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_incomplete_tree_is_refused_and_nothing_is_written(self):
        _repo(self.tmp, complete=False)
        findings, manifest = rm.build(self.tmp, "initial")
        self.assertTrue(any(f.startswith("INCOMPLETE") and "bindings_go" in f and "bindings_python" in f for f in findings), findings)
        self.assertFalse(manifest["complete"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "release", "v1.0.0.json")))
        rc = rm.main(["build", "--compatibility", "initial", self.tmp])
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "release", "v1.0.0.json")))

    def test_allow_incomplete_records_the_gap_instead_of_refusing(self):
        _repo(self.tmp, complete=False)
        rc = rm.main(["build", "--compatibility", "initial", "--allow-incomplete", self.tmp])
        self.assertEqual(rc, 0)
        manifest = json.load(open(os.path.join(self.tmp, "release", "v1.0.0.json")))
        self.assertFalse(manifest["complete"])
        self.assertIsNone(manifest["digests"]["bindings_go"]["sha256"])

    def test_complete_tree_writes_a_pinned_reproducible_manifest(self):
        head = _repo(self.tmp)
        rc = rm.main(["build", "--compatibility", "initial", self.tmp])
        self.assertEqual(rc, 0)
        path = os.path.join(self.tmp, "release", "v1.0.0.json")
        first = open(path, encoding="utf-8").read()
        manifest = json.loads(first)
        self.assertEqual(manifest["manifest_schema"], rm.MANIFEST_SCHEMA)
        self.assertEqual(manifest["contract_version"], "1.0.0")
        self.assertEqual(manifest["tag"], "v1.0.0")
        self.assertEqual(manifest["source_commit"], head)
        self.assertTrue(manifest["complete"])
        self.assertEqual(manifest["compatibility"], {"classification": "initial", "required_consumer_minimum_version": "1.0.0"})
        for name, rel in rm.required_components(1):
            self.assertEqual(manifest["digests"][name]["path"], rel)
            self.assertEqual(manifest["digests"][name]["sha256"], rm.tree_digest(self.tmp, rel)[0])
        self.assertEqual(rm.main(["build", "--compatibility", "initial", self.tmp]), 0)
        self.assertEqual(open(path, encoding="utf-8").read(), first)

    def test_dirty_content_is_refused(self):
        _repo(self.tmp)
        _write(self.tmp, "schema/entity-ref.schema.json", "{}\n")
        findings, _ = rm.build(self.tmp, "initial")
        self.assertTrue(any("differs from HEAD" in f and ": schema/entity-ref.schema.json" in f for f in findings), findings)
        _write(self.tmp, "CONTRACT_VERSION", "1.0.0\n")
        _write(self.tmp, "fixtures/v1/new.json", "{}\n")
        findings, _ = rm.build(self.tmp, "initial")
        self.assertTrue(any(": fixtures/v1/new.json, schema/entity-ref.schema.json" in f for f in findings), findings)

    def test_unknown_classification_and_bad_minimum_are_refused(self):
        _repo(self.tmp)
        findings, _ = rm.build(self.tmp, "whatever", consumer_minimum="1.0")
        self.assertTrue(any("classification" in f for f in findings), findings)
        self.assertTrue(any("minimum" in f for f in findings), findings)


class Validate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fc02-rel-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.content = _repo(self.tmp)
        self.assertEqual(rm.main(["build", "--compatibility", "initial", self.tmp]), 0)
        self.path = os.path.join(self.tmp, "release", "v1.0.0.json")

    def _validate(self, **kw):
        return rm.validate(self.tmp, **kw)

    def test_fresh_manifest_before_the_release_commit_is_valid(self):
        findings, measured = self._validate()
        self.assertEqual(findings, [])
        self.assertEqual(measured, 1)

    def test_tagged_release_commit_is_valid_and_reported(self):
        rel = _release_commit(self.tmp)
        _git(self.tmp, "tag", "-a", "v1.0.0", "-m", "release v1.0.0")
        findings, _ = self._validate(tag="v1.0.0")
        self.assertEqual(findings, [])
        self.assertEqual(rm.main(["validate", "--tag", "v1.0.0", self.tmp]), 0)
        self.assertNotEqual(rel, self.content)

    def test_tag_whose_parent_is_not_the_pinned_source_is_rejected(self):
        _release_commit(self.tmp)
        _write(self.tmp, "release/NOTES.md", "late\n")
        _release_commit(self.tmp)
        _git(self.tmp, "tag", "-a", "v1.0.0", "-m", "release v1.0.0")
        findings, _ = self._validate(tag="v1.0.0")
        self.assertTrue(any("first parent" in f for f in findings), findings)

    def test_release_commit_touching_content_is_rejected(self):
        _write(self.tmp, "README.md", "changed with the release\n")
        _release_commit(self.tmp)
        findings, _ = self._validate()
        self.assertTrue(any("outside release/" in f and "README.md" in f for f in findings), findings)

    def test_missing_tag_is_a_finding_when_named(self):
        _release_commit(self.tmp)
        findings, _ = self._validate(tag="v1.0.0")
        self.assertTrue(any("tag v1.0.0" in f and "not exist" in f for f in findings), findings)

    def test_tampered_content_breaks_the_digest(self):
        _write(self.tmp, "fixtures/v1/entity-ref-minimal.json", '{"input": {"kind": "Work", "id": "y"}}\n')
        findings, _ = self._validate(use_git=False)
        self.assertTrue(any(f.startswith("digests.fixtures") for f in findings), findings)
        self.assertFalse(any(f.startswith("digests.schema") for f in findings), findings)

    def test_version_drift_without_a_rebuild_is_rejected(self):
        _write(self.tmp, "CONTRACT_VERSION", "1.1.0\n")
        findings, measured = self._validate(manifest_path=self.path, use_git=False)
        self.assertEqual(measured, 1)
        self.assertTrue(any("contract_version" in f for f in findings), findings)

    def test_recorded_incomplete_manifest_is_rejected(self):
        manifest = json.load(open(self.path))
        manifest["complete"] = False
        json.dump(manifest, open(self.path, "w"))
        findings, _ = self._validate(use_git=False)
        self.assertTrue(any("incomplete" in f.lower() for f in findings), findings)

    def test_removed_bindings_make_the_release_incomplete(self):
        shutil.rmtree(os.path.join(self.tmp, "bindings", "go"))
        findings, _ = self._validate(use_git=False)
        self.assertTrue(any(f.startswith("INCOMPLETE") and "bindings_go" in f for f in findings), findings)

    def test_ownership_gate_findings_surface_through_validate(self):
        with open(os.path.join(self.tmp, "schema", "entity-ref.schema.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        del doc["properties"]["kind"]["x-fc02-semantic-owner"]
        with open(os.path.join(self.tmp, "schema", "entity-ref.schema.json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        findings, _ = self._validate(use_git=False)
        self.assertTrue(any(f.startswith("gate:") and "lacks" in f for f in findings), findings)

    def test_missing_manifest_measures_nothing(self):
        os.remove(self.path)
        findings, measured = self._validate()
        self.assertEqual(measured, 0)
        self.assertTrue(findings)
        self.assertEqual(rm.main(["validate", self.tmp]), 2)


if __name__ == "__main__":
    unittest.main()
