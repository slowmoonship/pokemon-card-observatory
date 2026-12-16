"""Isolated acceptance tests for the Paseo scheduled-update guard."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/multi_pack"))
import update_schedule

FORMAL_ARGS = ["run", "--state-branch", "core-state", "--allow-production-switch"]


FAKE_ENTRY = r'''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
root = Path(os.environ["FAKE_DIR"])
root.mkdir(parents=True, exist_ok=True)
with (root / "calls.jsonl").open("a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "at": time.time()}) + "\n")
mode = os.environ.get("FAKE_MODE", "success")
if mode == "sleep":
    time.sleep(float(os.environ.get("FAKE_SLEEP", "2")))
elif mode == "locked":
    sys.exit(3)
elif mode == "fail_always":
    sys.exit(1)
elif mode == "fail_n":
    counter = root / "counter"
    n = int(counter.read_text()) if counter.exists() else 0
    n += 1
    counter.write_text(str(n))
    if n <= int(os.environ.get("FAKE_FAIL_COUNT", "2")):
        sys.exit(1)
elif mode == "fixed_fail":
    sys.exit(int(os.environ.get("FAKE_RC", "4")))
evidence = Path(os.environ["CORE_EVIDENCE_ROOT"]) / "release-ready"
evidence.mkdir(parents=True, exist_ok=True)
(evidence / "last-update.json").write_text(json.dumps({
    "status": "success",
    "data_version": os.environ.get("FAKE_DATA_VERSION", "v1.1.0-test-version"),
    "dates": {"data_observed_on": "2026-12-17"},
}))
print(json.dumps({"status": os.environ.get("FAKE_MODE", "success"), "args": sys.argv[1:]}))
'''


class UpdateScheduleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="schedule-test-")
        self.base = Path(self.tmp.name)
        self.evidence = self.base / "evidence"
        self.fake_dir = self.base / "fake"
        self.entry = self.base / "fake-update.sh"
        self.entry.write_text(FAKE_ENTRY)
        self.entry.chmod(self.entry.stat().st_mode | stat.S_IXUSR)
        self.state_path = self.evidence / "release-ready/schedule-state.json"

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, now, **extra):
        env = dict(os.environ)
        env.update({
            "CORE_EVIDENCE_ROOT": str(self.evidence),
            "CORE_SCHEDULE_STATE": str(self.state_path),
            "CORE_SCHEDULE_UPDATE_ENTRY": str(self.entry),
            "CORE_SCHEDULE_SKIP_PAGES": "1",
            "CORE_SCHEDULE_RETRY_DELAYS": "0,0",
            "CORE_SCHEDULE_DEADLINE_SECONDS": "60",
            "CORE_SCHEDULE_NOW": now,
            "FAKE_DIR": str(self.fake_dir),
        })
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def run_guard(self, now, **extra):
        return subprocess.run(
            [str(ROOT / "scripts/update_core_scheduled.sh"), "run"],
            cwd=ROOT, env=self.env(now, **extra), text=True, capture_output=True, timeout=60,
        )

    def calls(self):
        path = self.fake_dir / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def anomalies(self):
        path = self.evidence / "release-ready/anomalies.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def state(self):
        return json.loads(self.state_path.read_text())

    def test_normal_run_uses_formal_entry_and_skips_same_day_repeat(self):
        first = self.run_guard("2026-12-17T09:00:00+08:00")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["args"], FORMAL_ARGS)
        st = self.state()
        self.assertEqual(st["last_success_date"], "2026-12-17")
        self.assertEqual(st["last_data_version"], "v1.1.0-test-version")
        self.assertEqual(st["status"], "success")
        second = self.run_guard("2026-12-17T09:05:00+08:00")
        self.assertEqual(second.returncode, 20)
        self.assertEqual(len(self.calls()), 1)
        self.assertIn("already completed successfully today", second.stdout)

    def test_noop_success_counts_as_daily_completion(self):
        first = self.run_guard("2026-12-17T09:00:00+08:00", FAKE_MODE="noop")
        self.assertEqual(first.returncode, 0)
        self.assertEqual(self.state()["last_success_date"], "2026-12-17")
        second = self.run_guard("2026-12-17T18:00:00+08:00", FAKE_MODE="noop")
        self.assertEqual(second.returncode, 20)
        self.assertEqual(len(self.calls()), 1)

    def test_multi_day_gap_is_one_incremental_run_and_same_day_repeat_skips(self):
        # More than one missed day: the guard invokes the incremental pipeline exactly once.
        result = self.run_guard("2026-12-20T11:30:00+08:00")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.state()["last_success_date"], "2026-12-20")
        self.assertEqual(self.calls()[0]["args"], FORMAL_ARGS)
        again = self.run_guard("2026-12-20T12:00:00+08:00")
        self.assertEqual(again.returncode, 20)
        self.assertEqual(len(self.calls()), 1)
        next_day = self.run_guard("2026-12-21T09:00:00+08:00")
        self.assertEqual(next_day.returncode, 0)
        self.assertEqual(len(self.calls()), 2)

    def test_failure_retries_finitely_then_succeeds(self):
        result = self.run_guard("2026-12-17T09:00:00+08:00", FAKE_MODE="fail_n", FAKE_FAIL_COUNT="2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 3)
        anomalies = self.anomalies()
        self.assertEqual(len(anomalies), 2)
        self.assertTrue(all(a["type"] == "scheduled_update_failed" for a in anomalies))
        st = self.state()
        self.assertEqual(st["last_success_date"], "2026-12-17")
        self.assertEqual(st["attempts_used"], 3)
        self.assertEqual(self.run_guard("2026-12-17T10:00:00+08:00").returncode, 20)
        self.assertEqual(len(self.calls()), 3)

    def test_permanent_failure_exhausts_retry_limit_and_is_not_success(self):
        result = self.run_guard("2026-12-17T09:00:00+08:00", FAKE_MODE="fail_always")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(self.calls()), 3)
        st = self.state()
        self.assertNotEqual(st.get("last_success_date"), "2026-12-17")
        self.assertEqual(st["attempts_today"], 3)
        self.assertEqual(st["status"], "failed")
        self.assertEqual(len(self.anomalies()), 3)
        again = self.run_guard("2026-12-17T11:00:00+08:00", FAKE_MODE="fail_always")
        self.assertEqual(again.returncode, 1)
        self.assertEqual(len(self.calls()), 3)
        # Next calendar day gets a fresh finite retry budget.
        next_day = self.run_guard("2026-12-18T09:00:00+08:00", FAKE_MODE="fail_always")
        self.assertEqual(next_day.returncode, 1)
        self.assertEqual(len(self.calls()), 6)

    def test_inner_update_lock_conflict_skips_without_retry_or_attempt_charge(self):
        result = self.run_guard("2026-12-17T09:00:00+08:00", FAKE_MODE="locked")
        self.assertEqual(result.returncode, 3)
        self.assertEqual(len(self.calls()), 1)
        st = self.state()
        self.assertEqual(st["attempts_today"], 0)
        self.assertEqual(st["status"], "lock_conflict")
        self.assertEqual(self.anomalies(), [])

    def test_concurrent_invocation_cannot_start_second_update(self):
        first = subprocess.Popen(
            [str(ROOT / "scripts/update_core_scheduled.sh"), "run"],
            cwd=ROOT, env=self.env("2026-12-17T09:00:00+08:00", FAKE_MODE="sleep", FAKE_SLEEP="2"),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        calls_path = self.fake_dir / "calls.jsonl"
        deadline = time.time() + 5
        while not calls_path.exists() and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(calls_path.exists())
        second = self.run_guard("2026-12-17T09:00:01+08:00", FAKE_MODE="sleep", FAKE_SLEEP="2")
        self.assertEqual(second.returncode, 3)
        out, err = first.communicate(timeout=30)
        self.assertEqual(first.returncode, 0, out + err)
        self.assertEqual(len(self.calls()), 1)

    def test_pages_trigger_only_after_scheduled_build_and_once_per_data_version(self):
        version = "v1.1.0-test-version"
        state = {}
        with mock.patch.object(update_schedule, "fetch_live_version", return_value="v1.1.0-old"), \
             mock.patch.object(update_schedule, "dispatch_pages") as dispatch:
            dispatch.return_value = {"at": "2026-12-17T03:00:00+00:00"}
            before = update_schedule.maybe_trigger_pages(
                version, datetime(2026, 12, 17, 1, 5, tzinfo=timezone.utc), state)
            self.assertFalse(before["triggered"])
            self.assertEqual(before["reason"], "before_today_pages_schedule")
            dispatch.assert_not_called()
            after = update_schedule.maybe_trigger_pages(
                version, datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc), state)
            self.assertTrue(after["triggered"])
            self.assertEqual(after["reason"], "after_today_pages_schedule")
            dispatch.assert_called_once()
            state["last_pages_trigger_version"] = version
            repeated = update_schedule.maybe_trigger_pages(
                version, datetime(2026, 12, 17, 3, 10, tzinfo=timezone.utc), state)
            self.assertFalse(repeated["triggered"])
            self.assertEqual(repeated["reason"], "already_triggered_for_data_version")
            dispatch.assert_called_once()
        with mock.patch.object(update_schedule, "fetch_live_version", return_value=version), \
             mock.patch.object(update_schedule, "dispatch_pages") as dispatch:
            current = update_schedule.maybe_trigger_pages(
                version, datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc), {})
            self.assertFalse(current["triggered"])
            self.assertEqual(current["reason"], "live_site_already_current")
            dispatch.assert_not_called()

    def test_pages_workflow_supports_dispatch_and_skips_same_version_deploy(self):
        workflow = (ROOT / ".github/workflows/pages.yml").read_text()
        self.assertIn("repository_dispatch:", workflow)
        self.assertIn("core-state-updated", workflow)
        self.assertIn("deploy_needed", workflow)
        self.assertIn("if: needs.prepare.outputs.deploy_needed == 'true'", workflow)
        self.assertIn("core-state-build.json", workflow)


if __name__ == "__main__":
    unittest.main()
