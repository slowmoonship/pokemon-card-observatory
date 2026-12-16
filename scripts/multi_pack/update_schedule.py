#!/usr/bin/env python3
"""Scheduled runner guard for the deterministic five-pack production update.

Invoked by Paseo Automations Script mode (no AI Agent). The actual data work is
always delegated to the formal entry:

    scripts/update_core.sh run --state-branch core-state --allow-production-switch

Responsibilities:
  * at most one successful update per Asia/Shanghai calendar day; a verified
    unchanged/no-op success counts as that day's completion
  * finite per-day retries with persisted state and anomaly logs
  * process lock in addition to update_core.py's own update.lock
  * after a successful changed update, trigger Pages once for a new data version
    when today's scheduled Pages build has already run (avoiding the same
    data_version being deployed twice; pages.yml also dedupes deployments)

Exit codes: 0 success, 20 skipped (already complete today), 3 lock conflict,
1 failure after retries.
"""
import fcntl
import json
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_EVIDENCE = Path("/home/alex/slowmoonship/TCGCard/multi-pack-evidence")
EVIDENCE = Path(os.environ.get("CORE_EVIDENCE_ROOT", str(DEFAULT_EVIDENCE))).resolve()
RELEASE = EVIDENCE / "release-ready"
SCHEDULE_STATE = Path(os.environ.get("CORE_SCHEDULE_STATE", str(RELEASE / "schedule-state.json")))
TZ = ZoneInfo(os.environ.get("CORE_SCHEDULE_TZ", "Asia/Shanghai"))
SITE_URL = os.environ.get("CORE_SCHEDULE_SITE_URL", "https://slowmoonship.github.io/pokemon-card-observatory/")
REPO_SLUG = os.environ.get("CORE_SCHEDULE_REPO", "slowmoonship/pokemon-card-observatory")
MAX_ATTEMPTS = max(1, int(os.environ.get("CORE_SCHEDULE_MAX_ATTEMPTS", "3")))
DEADLINE_SECONDS = max(30, int(os.environ.get("CORE_SCHEDULE_DEADLINE_SECONDS", "3300")))
RETRY_DELAYS = [float(x) for x in os.environ.get("CORE_SCHEDULE_RETRY_DELAYS", "60,300").split(",") if x.strip()]
PAGES_SCHEDULE_UTC = os.environ.get("CORE_SCHEDULE_PAGES_UTC", "02:00")
SKIP_PAGES = os.environ.get("CORE_SCHEDULE_SKIP_PAGES", "").lower() in {"1", "true", "yes"}
STATE_VERSION = 1


def now_utc():
    raw = os.environ.get("CORE_SCHEDULE_NOW", "").strip()
    if raw:
        if raw.isdigit():
            return datetime.fromtimestamp(int(raw), tz=timezone.utc)
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def date_key(dt):
    return dt.astimezone(TZ).strftime("%Y-%m-%d")


def load_state():
    if SCHEDULE_STATE.exists():
        try:
            data = json.loads(SCHEDULE_STATE.read_text())
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"version": STATE_VERSION}


def save_state(state):
    SCHEDULE_STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SCHEDULE_STATE.with_suffix(SCHEDULE_STATE.suffix + ".partial")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1, default=str))
    tmp.replace(SCHEDULE_STATE)


def append_anomaly(entry):
    path = RELEASE / "anomalies.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps({"at": iso(now_utc()), **entry}, ensure_ascii=False) + "\n")


def add_history(state, entry):
    history = state.get("history") or []
    history.append(entry)
    state["history"] = history[-40:]


def update_command():
    override = os.environ.get("CORE_SCHEDULE_UPDATE_ENTRY", "").strip()
    entry = Path(override).resolve() if override else ROOT / "scripts/update_core.sh"
    if not entry.exists():
        raise FileNotFoundError(f"update entry not found: {entry}")
    if override:
        return [str(entry), "run", "--state-branch", "core-state", "--allow-production-switch"]
    # Formal production entry is invoked explicitly; all arguments are fixed.
    return ["/bin/bash", str(entry), "run", "--state-branch", "core-state", "--allow-production-switch"]


def read_data_version():
    candidates = [RELEASE / "last-update.json", ROOT / "web/core-packs.json"]
    for path in candidates:
        try:
            doc = json.loads(path.read_text())
            version = doc.get("data_version")
            if version:
                return version
        except Exception:
            continue
    return None


def run_attempt(command, log_path, timeout_seconds):
    started = time.monotonic()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    error = None
    rc = 125
    with log_path.open("w") as log:
        log.write(
            f"# scheduled update attempt\n"
            f"started_at={iso(now_utc())}\n"
            f"cwd={ROOT}\n"
            f"command={' '.join(shlex.quote(x) for x in command)}\n"
            f"timeout_seconds={int(timeout_seconds)}\n\n"
        )
        log.flush()
        try:
            proc = subprocess.Popen(
                command,
                cwd=str(ROOT),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            log.write(f"\nspawn error: {error}\n")
            return 125, error, round(time.monotonic() - started, 3)
        try:
            rc = proc.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            error = f"timeout after {int(timeout_seconds)}s"
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=15)
            except Exception:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except Exception:
                    pass
                try:
                    proc.wait(timeout=15)
                except Exception:
                    pass
            rc = 124
            log.write(f"\n{error}\n")
    return rc, error, round(time.monotonic() - started, 3)


def parse_pages_schedule(now):
    hour, minute = (int(x) for x in PAGES_SCHEDULE_UTC.split(":", 1))
    utc_now = now.astimezone(timezone.utc)
    return utc_now.replace(hour=hour, minute=minute, second=0, microsecond=0)


def fetch_live_version():
    url = SITE_URL.rstrip("/") + "/core-state-build.json"
    with urllib.request.urlopen(url, timeout=20) as response:
        doc = json.loads(response.read())
    return doc.get("data_version")


def dispatch_pages(version, now):
    override = os.environ.get("CORE_SCHEDULE_DISPATCH_CMD", "").strip()
    payload = json.dumps({"event_type": "core-state-updated", "client_payload": {"data_version": version}})
    if override:
        command = shlex.split(override)
        proc = subprocess.run(command, input=payload, text=True, capture_output=True, timeout=90)
    else:
        proc = subprocess.run(
            ["gh", "api", "-X", "POST", f"repos/{REPO_SLUG}/dispatches", "--input", "-"],
            input=payload, text=True, capture_output=True, timeout=90,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"repository dispatch failed rc={proc.returncode}: {(proc.stderr or proc.stdout)[-500:]}")
    return {"at": iso(now), "event_type": "core-state-updated", "data_version": version}


def maybe_trigger_pages(version, now, state):
    if not version:
        return {"data_version": None, "triggered": False, "reason": "no_data_version"}
    try:
        live = fetch_live_version()
    except Exception as exc:
        live = None
        live_error = f"{type(exc).__name__}: {exc}"
    else:
        live_error = None
    if live == version:
        return {"data_version": version, "triggered": False, "reason": "live_site_already_current",
                "live_data_version": live}
    if state.get("last_pages_trigger_version") == version:
        return {"data_version": version, "triggered": False, "reason": "already_triggered_for_data_version",
                "live_data_version": live}
    scheduled = parse_pages_schedule(now)
    if now.astimezone(timezone.utc) < scheduled:
        return {"data_version": version, "triggered": False, "reason": "before_today_pages_schedule",
                "live_data_version": live, "scheduled_pages_utc": iso(scheduled)}
    dispatched = dispatch_pages(version, now)
    return {"data_version": version, "triggered": True, "reason": "after_today_pages_schedule",
            "live_data_version": live, "scheduled_pages_utc": iso(scheduled), "live_error": live_error,
            "dispatch": dispatched}


def run():
    RELEASE.mkdir(parents=True, exist_ok=True)
    (RELEASE / "schedule-runs").mkdir(parents=True, exist_ok=True)
    lock_path = RELEASE / "schedule.lock"
    lock_handle = lock_path.open("a")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_handle.close()
        print("another scheduled update runner holds schedule.lock; skipping")
        return 3

    try:
        now = now_utc()
        today = date_key(now)
        state = load_state()
        state.setdefault("version", STATE_VERSION)
        if state.get("last_success_date") == today:
            print(f"skip: update already completed successfully today ({today})")
            return 20
        if state.get("attempt_date") != today:
            state["attempt_date"] = today
            state["attempts_today"] = 0
        if int(state.get("attempts_today") or 0) >= MAX_ATTEMPTS:
            print(f"skip: daily attempt limit ({MAX_ATTEMPTS}) already reached for {today}")
            return 1
        deadline = time.monotonic() + DEADLINE_SECONDS
        last_rc = 1
        last_error = None
        while int(state.get("attempts_today") or 0) < MAX_ATTEMPTS:
            attempt = int(state.get("attempts_today") or 0) + 1
            remaining = deadline - time.monotonic()
            if remaining <= 5:
                last_error = "deadline reached before next attempt"
                break
            state["attempt_date"] = today
            state["attempts_today"] = attempt
            state["status"] = "running"
            state["last_attempt_at"] = iso(now_utc())
            state["last_attempt"] = attempt
            save_state(state)
            log_path = RELEASE / "schedule-runs" / (
                f"{today}-attempt{attempt}-{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"
            )
            try:
                command = update_command()
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                rc = 125
                elapsed = 0.0
                append_anomaly({"type": "scheduled_update_spawn_failed", "date": today,
                                "attempt": attempt, "message": last_error})
            else:
                rc, error, elapsed = run_attempt(command, log_path, remaining)
                last_error = error
                tail = log_path.read_text(errors="replace")[-2500:]
                if tail:
                    print(tail)
            last_rc = rc
            if rc == 0:
                version = read_data_version()
                state.update({
                    "status": "success",
                    "last_success_date": today,
                    "last_success_at": iso(now_utc()),
                    "last_data_version": version,
                    "last_exit_code": 0,
                    "last_log": str(log_path),
                    "attempts_used": attempt,
                })
                add_history(state, {
                    "date": today, "attempt": attempt, "status": "success",
                    "exit_code": 0, "elapsed_seconds": elapsed, "data_version": version,
                    "log": str(log_path), "at": iso(now_utc()),
                })
                save_state(state)
                if not SKIP_PAGES:
                    try:
                        pages = maybe_trigger_pages(version, now_utc(), state)
                    except Exception as exc:
                        pages = {"data_version": version, "triggered": False,
                                 "error": f"{type(exc).__name__}: {exc}"}
                        append_anomaly({"type": "pages_trigger_failed", "date": today,
                                        "data_version": version, "message": pages["error"]})
                    if pages.get("triggered"):
                        state["last_pages_trigger_version"] = version
                        state["last_pages_trigger_at"] = pages.get("dispatch", {}).get("at")
                    state["pages"] = pages
                    save_state(state)
                print(json.dumps({"status": "success", "date": today, "attempt": attempt,
                                  "data_version": version, "elapsed_seconds": elapsed,
                                  "pages": state.get("pages")}, ensure_ascii=False))
                return 0
            if rc == 3:
                state["attempts_today"] = max(0, attempt - 1)
                state["status"] = "lock_conflict"
                state["last_exit_code"] = 3
                save_state(state)
                print("another core update process holds update.lock; skipping without retry")
                return 3
            failure = {"date": today, "attempt": attempt, "exit_code": rc,
                       "error": last_error, "elapsed_seconds": elapsed,
                       "log": str(log_path), "at": iso(now_utc())}
            state["status"] = "failed"
            state["last_exit_code"] = rc
            state["last_failure"] = failure
            add_history(state, {**failure, "status": "failed"})
            save_state(state)
            append_anomaly({"type": "scheduled_update_failed", **failure})
            if attempt >= MAX_ATTEMPTS:
                break
            delay = RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)] if RETRY_DELAYS else 0
            if delay + 10 > deadline - time.monotonic():
                last_error = f"retry backoff ({delay}s) would exceed deadline; stopping retries"
                break
            if delay > 0:
                print(f"attempt {attempt} failed rc={rc}; retrying in {delay}s")
                time.sleep(delay)
            else:
                print(f"attempt {attempt} failed rc={rc}; retrying immediately")
        state["status"] = "failed"
        state["last_error"] = last_error
        save_state(state)
        print(json.dumps({"status": "failed", "date": today,
                          "attempts_today": state.get("attempts_today"),
                          "last_exit_code": last_rc, "error": last_error}, ensure_ascii=False))
        return 1
    finally:
        try:
            fcntl.flock(lock_handle, fcntl.LOCK_UN)
        finally:
            lock_handle.close()


def status():
    doc = {"state_path": str(SCHEDULE_STATE), "state": load_state(), "now": iso(now_utc()),
           "today": date_key(now_utc()), "max_attempts": MAX_ATTEMPTS,
           "update_command": update_command(), "evidence_root": str(EVIDENCE)}
    print(json.dumps(doc, ensure_ascii=False, indent=1))
    return 0


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    if command == "run":
        return run()
    if command == "status":
        return status()
    print(f"unknown command: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
