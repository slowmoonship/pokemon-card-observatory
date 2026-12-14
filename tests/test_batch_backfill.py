"""Batch executor behavior under simulated failures. No network access."""
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
import unittest.mock
import signal
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import batch_backfill as runner

FAKE_UPDATE = """
import json, sys, time
from pathlib import Path
root = Path(sys.argv[1])
scenario = json.loads((root / "scenario.json").read_text())
calls = json.loads((root / "calls.json").read_text())
calls.append(sys.argv[2:])
(root / "calls.json").write_text(json.dumps(calls))
if "--logs" in sys.argv and "0" == sys.argv[sys.argv.index("--logs") + 1]:
    kind = "integrate"
else:
    kind = "batch"
step = scenario.pop(0) if scenario else {"rc": 1, "category": "quota"}
(root / "scenario.json").write_text(json.dumps(scenario))
if step.get("sleep"):
    time.sleep(step["sleep"])
paid = step.get("paid")
if paid is not None:
    state = json.loads((root / "private/coverage.json").read_text())
    state["paid"] = paid
    (root / "private/coverage.json").write_text(json.dumps(state))
if step.get("category"):
    (root / "private/error-eth_getLogs.json").write_text(
        json.dumps({"category": step["category"], "queue": []}))
print(json.dumps({"seconds": 0.1, "kind": kind}))
sys.exit(step["rc"])
"""


class Environment:
    def __init__(self, tmp, steps):
        root = Path(tmp)
        (root / "private").mkdir()
        (root / "private/coverage.json").write_text(
            json.dumps(dict(paid=100, missingShards=9, pendingReceipts=0)))
        (root / "scenario.json").write_text(json.dumps(steps))
        (root / "calls.json").write_text("[]")
        (root / "fake_update.py").write_text(FAKE_UPDATE)
        (root / "resume.sh").write_text(
            f"#!/bin/bash\nexec {sys.executable} {root}/fake_update.py {root} \"$@\"\n")
        (root / "resume.sh").chmod(0o755)
        self.root = root

    def run(self, *extra):
        argv = ["batch_backfill.py", "--resume", str(self.root / "resume.sh"),
                "--private-root", str(self.root / "private"),
                "--log-file", str(self.root / "batch.jsonl"), *extra]
        with unittest.mock.patch.object(sys, "argv", argv):
            return runner.main()

    def log(self):
        path = self.root / "batch.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def calls(self):
        return json.loads((self.root / "calls.json").read_text())


class BatchExecutor(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, steps):
        return Environment(self.tmp.name, steps)

    def test_progress_from_checkpoint_not_stdout(self):
        env = self.env([dict(rc=0, paid=110), dict(rc=0, paid=115),
                        dict(rc=0, paid=115), dict(rc=0, paid=115)])
        code = env.run("--max-batches", "5", "--min-progress", "1",
                       "--max-consecutive-no-progress", "2", "--budget", "10")
        self.assertEqual(code, 0)
        entries = env.log()
        self.assertEqual([e["added"] for e in entries], [10, 5, 0, 0])
        self.assertEqual(entries[-1]["paid"], 115)

    def test_integrate_only_after_safe_failure(self):
        env = self.env([dict(rc=1, category="history"), dict(rc=0, paid=107),
                        dict(rc=1, category="quota"), dict(rc=1, category="quota")])
        code = env.run("--max-batches", "5", "--max-errors", "2", "--budget", "10",
                       "--integrate-after-error")
        self.assertEqual(code, 2)
        entries = env.log()
        self.assertEqual([e.get("error") for e in entries], ["history", None, "quota", "quota"])
        integrations = [e for e in entries if e.get("integration")]
        self.assertEqual(len(integrations), 1)
        self.assertEqual(integrations[0]["added"], 7)
        # The quota failure must not trigger integration: its next call is a normal batch.
        self.assertEqual(len(env.calls()), 4)

    def test_integration_failure_is_nonzero(self):
        env = self.env([dict(rc=1, category="history"), dict(rc=1, category="history")])
        code = env.run("--max-batches", "3", "--max-errors", "5", "--budget", "10",
                       "--integrate-after-error")
        self.assertEqual(code, 2)

    def test_all_failed_nonzero(self):
        env = self.env([dict(rc=1, category="quota")])
        code = env.run("--max-batches", "3", "--max-errors", "1", "--budget", "10")
        self.assertEqual(code, 2)

    def test_cumulative_budget_cap(self):
        env = self.env([dict(rc=0, paid=101), dict(rc=0, paid=102)])
        code = env.run("--max-batches", "9", "--budget", "10", "--max-total-budget", "15")
        self.assertEqual(code, 0)
        self.assertEqual(len(env.calls()), 1)

    def test_batch_numbering_resumes(self):
        env = self.env([dict(rc=0, paid=101)])
        Path(self.tmp.name, "batch.jsonl").write_text(json.dumps(dict(batch=5, added=1)) + "\n")
        code = env.run("--max-batches", "1", "--budget", "10")
        self.assertEqual(code, 0)
        self.assertEqual(env.log()[-1]["batch"], 6)

    def test_lock_contention_blocks_integration(self):
        env = self.env([dict(rc=1, category="transport")])
        code = env.run("--max-batches", "1", "--max-errors", "1", "--budget", "10",
                       "--integrate-after-error")
        self.assertEqual(code, 2)
        self.assertEqual(len(env.calls()), 1)

    def test_stale_error_files_do_not_misclassify(self):
        # An error file written before the batch starts must be ignored.
        env = self.env([dict(rc=1), dict(rc=0, paid=107)])
        (Path(self.tmp.name) / "private/error-eth_getLogs.json").write_text(
            json.dumps(dict(category="transport", queue=[])))
        code = env.run("--max-batches", "1", "--max-errors", "1", "--budget", "10",
                       "--integrate-after-error")
        self.assertEqual(code, 0)
        entries = env.log()
        self.assertEqual(entries[0]["error"], "local")
        self.assertEqual(entries[1].get("integration"), True)

    def test_ctrl_c_preserves_checkpoint_and_exits_130(self):
        env = self.env([dict(rc=0, paid=101, sleep=30)])
        argv = [sys.executable,
                str(Path(__file__).resolve().parents[1] / "scripts/batch_backfill.py"),
                "--resume", str(env.root / "resume.sh"),
                "--private-root", str(env.root / "private"),
                "--log-file", str(env.root / "batch.jsonl"),
                "--max-batches", "1", "--budget", "10"]
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(3)
        proc.send_signal(signal.SIGINT)
        _, stderr = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 130, stderr)
        state = json.loads((env.root / "private/coverage.json").read_text())
        self.assertEqual(state["paid"], 100)
        self.assertEqual(env.log()[-1]["error"], "interrupted")


if __name__ == "__main__":
    unittest.main()
