"""Tests for the five-pack public state validator, publisher and offline build."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/multi_pack"))
import core_state
from prepare import prepare


class CoreStateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="core-state-test-")
        cls.state_dir = Path(cls.tmp.name) / "state"
        cls.manifest, cls.summary = core_state.build_state_tree(ROOT, cls.state_dir)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def copy_state(self, name):
        dst = Path(self.tmp.name) / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(self.state_dir, dst)
        return dst

    def test_built_state_is_valid_self_consistent_and_public(self):
        summary = core_state.verify_state_dir(self.state_dir)
        self.assertTrue(summary["ok"])
        manifest = json.loads((self.state_dir / "manifest.json").read_text())
        docs = {name: json.loads((self.state_dir / name).read_text()) for name in core_state.CORE_FILES}
        self.assertEqual(len({d["data_version"] for d in docs.values()}), 1)
        self.assertEqual(docs["core-packs.json"]["data_version"], manifest["data_version"])
        self.assertEqual(docs["core-packs.json"]["dates"], manifest["dates"])
        self.assertTrue(manifest["dates"]["official_config_observed_on"])
        self.assertEqual(manifest["dates"]["valuation_date"], "unknown")
        self.assertIsNone(manifest["dates"]["site_published_at"])
        self.assertTrue((self.state_dir / "image-index.json").is_file())
        self.assertGreater(manifest["totals"]["card_images"], 0)
        self.assertEqual(manifest["totals"]["pack_images"], 5)
        prohibited = ("/home/", "64a9df0874fb4a93b9d0a3849de012d3", "ghp_", "gho_", "-----BEGIN")
        for f in manifest["files"]:
            rel = f["path"]
            data = (self.state_dir / rel).read_bytes()
            self.assertEqual(core_state.sha256_bytes(data), f["sha256"], rel)
            self.assertNotIn("..", rel.split("/"))
            if Path(rel).suffix in {".json", ".js", ".css", ".md", ".html"}:
                text = data.decode()
                for token in prohibited:
                    self.assertNotIn(token, text, rel)

    def test_rejects_corrupt_incomplete_or_inconsistent_state(self):
        # 1. corrupted file bytes
        d = self.copy_state("corrupt")
        p = d / "core-packs.json"
        p.write_text(p.read_text().replace('"Bronze"', '"BronzeX"', 1))
        with self.assertRaises(ValueError):
            core_state.verify_state_dir(d)
        # 2. missing referenced image
        d = self.copy_state("missing-image")
        manifest = json.loads((d / "manifest.json").read_text())
        card = next(r for r in manifest["resources"] if r["kind"] == "card_image")
        (d / card["path"]).unlink()
        with self.assertRaises(ValueError):
            core_state.verify_state_dir(d)
        # 3. inconsistent data_version across the three core JSONs
        d = self.copy_state("version-mismatch")
        doc = json.loads((d / "core-species.json").read_text())
        doc["data_version"] = "v1.1.0-inconsistent"
        (d / "core-species.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
        with self.assertRaises(ValueError):
            core_state.verify_state_dir(d)
        # 4. date mismatch between page data and manifest
        d = self.copy_state("date-mismatch")
        doc = json.loads((d / "core-packs.json").read_text())
        doc["dates"]["official_config_observed_on"] = "1999-01-01"
        (d / "core-packs.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
        with self.assertRaises(ValueError):
            core_state.verify_state_dir(d)
        # 5. private key / local absolute path leakage
        d = self.copy_state("private-leak")
        doc = json.loads((d / "core-packs.json").read_text())
        doc["leak"] = {"buyer": "0xabc", "path": "/home/alex/private.sqlite"}
        (d / "core-packs.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
        with self.assertRaises(ValueError):
            core_state.verify_state_dir(d)
        # 6. unexpected research cache file
        d = self.copy_state("extra-file")
        (d / "notes.txt").write_text("unrelated cache")
        with self.assertRaises(ValueError):
            core_state.verify_state_dir(d)
        # 7. ongoing UTC day without incomplete marking is rejected
        d = self.copy_state("missing-incomplete-flag")
        doc = json.loads((d / "core-global.json").read_text())
        if doc["daily"] and doc["daily"][-1]["date"] == doc["dates"]["chain_event_covered_through_day"]:
            doc["daily"][-1]["incomplete"] = False
            doc["daily"][-1]["complete"] = True
            (d / "core-global.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
            with self.assertRaises(ValueError):
                core_state.verify_state_dir(d)

    def test_offline_prepare_from_pinned_state_and_date_consistency(self):
        with tempfile.TemporaryDirectory() as td:
            site = Path(td) / "site"
            sha = "0123456789abcdef0123456789abcdef01234567"
            prepare(ROOT / "config/seed.json", site, core_state_dir=self.state_dir, core_state_sha=sha)
            for name in ("core-packs.json", "core-species.json", "core-global.json", "core-state-build.json", "archive.html", "index.html"):
                self.assertTrue((site / name).is_file(), name)
            for name in core_state.CORE_FILES:
                self.assertEqual((site / name).read_bytes(), (self.state_dir / name).read_bytes())
            build = json.loads((site / "core-state-build.json").read_text())
            manifest = json.loads((self.state_dir / "manifest.json").read_text())
            self.assertEqual(build["state_sha"], sha)
            self.assertEqual(build["data_version"], manifest["data_version"])
            self.assertEqual(build["dates"], manifest["dates"])
            self.assertIsNone(build["site_published_at"])
            packs = json.loads((site / "core-packs.json").read_text())
            self.assertEqual(packs["data_version"], manifest["data_version"])
            self.assertEqual(packs["dates"]["data_observed_on"], manifest["dates"]["data_observed_on"])

    def test_remote_resolution_from_staging_dir_without_git(self):
        # Production updates publish from a stage copy that has no .git directory.
        with tempfile.TemporaryDirectory() as td:
            self.assertTrue(core_state._resolve_remote(Path(td), "origin") != "origin")

    def test_publish_is_atomic_and_idempotent(self):
        if shutil.which("git") is None:
            self.skipTest("git not available")
        with tempfile.TemporaryDirectory() as td:
            remote = Path(td) / "remote.git"
            subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
            first = core_state.publish_state(ROOT, "core-state-candidate", str(remote))
            self.assertTrue(first["pushed"])
            self.assertRegex(first["sha"], r"^[0-9a-f]{40}$")
            self.assertTrue(first["remote_state_verified"])
            # Read back the pushed tree independently.
            check_dir = Path(td) / "check"
            check_dir.mkdir()
            archive = subprocess.check_output(["git", "-C", str(remote), "archive", "core-state-candidate"])
            subprocess.run(["tar", "-x", "-C", str(check_dir)], input=archive, check=True)
            self.assertTrue(core_state.verify_state_dir(check_dir, expected_sha=first["sha"])["ok"])
            # Re-publishing identical data must not create a duplicate commit.
            second = core_state.publish_state(ROOT, "core-state-candidate", str(remote))
            self.assertFalse(second["pushed"])
            self.assertEqual(second["reason"], "unchanged_data_version")
            self.assertEqual(second["sha"], first["sha"])
            self.assertTrue(second["remote_state_verified"])
            head = subprocess.check_output(["git", "-C", str(remote), "rev-parse", "core-state-candidate"]).decode().strip()
            self.assertEqual(head, first["sha"])
            # Independent remote verification works directly too.
            checked = core_state.verify_remote_state(ROOT, "core-state-candidate", str(remote), expected_sha=first["sha"])
            self.assertTrue(checked["remote_state_verified"])
            self.assertEqual(checked["manifest"]["data_version"], first["summary"]["data_version"])
            # If the remote tree is tampered with while keeping the same data_version,
            # both the idempotent skip path and remote verification must fail.
            work = Path(td) / "tamper"
            work.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=work, check=True)
            subprocess.run(["git", "fetch", "-q", "--depth=1", str(remote), "core-state-candidate"], cwd=work, check=True)
            subprocess.run(["git", "checkout", "-q", "FETCH_HEAD"], cwd=work, check=True)
            core = work / "core-packs.json"
            data = core.read_bytes()
            core.write_bytes(data[:-1] + b" ")
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=work, check=True)
            subprocess.run(["git", "config", "user.name", "test"], cwd=work, check=True)
            subprocess.run(["git", "add", "-A"], cwd=work, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "tamper"], cwd=work, check=True)
            subprocess.run(["git", "push", "-q", str(remote), "HEAD:refs/heads/core-state-candidate"], cwd=work, check=True)
            with self.assertRaises(ValueError):
                core_state.publish_state(ROOT, "core-state-candidate", str(remote))
            with self.assertRaises(ValueError):
                core_state.verify_remote_state(ROOT, "core-state-candidate", str(remote))
            # Production core-state branch remains guarded behind an explicit switch flag.
            with self.assertRaises(ValueError):
                core_state.publish_state(ROOT, "core-state", str(remote))


if __name__ == "__main__":
    unittest.main()
