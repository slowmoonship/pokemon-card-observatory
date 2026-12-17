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


class SignalTermination(BaseException):
    """Raised on SIGTERM/SIGINT/SIGHUP so child groups and state are cleaned up reliably."""

    def __init__(self, signum):
        self.signum = int(signum)
        try:
            self.signame = signal.Signals(self.signum).name
        except Exception:
            self.signame = f"SIG{self.signum}"
        super().__init__(f"terminated by signal {self.signame}")


def safe_print(*args, **kwargs):
    stream = kwargs.get("file", sys.stdout)
    try:
        print(*args, **kwargs)
        if stream is not None:
            stream.flush()
    except (BrokenPipeError, OSError):
        # Redirect broken stdout/stderr to devnull so Python's shutdown flush does not exit 120.
        if stream is not None:
            try:
                devnull = os.open(os.devnull, os.O_WRONLY)
                try:
                    os.dup2(devnull, stream.fileno())
                finally:
                    os.close(devnull)
            except Exception:
                pass


def is_pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.exists():
        try:
            content = proc_stat.read_text(errors="replace")
            rparen = content.rfind(")")
            if rparen != -1:
                fields = content[rparen + 2:].split()
                if fields and fields[0] == "Z":
                    return False
        except OSError:
            pass
    return True


def is_lock_held(lock_path):
    """Non-destructively probe whether an advisory flock is held by another process."""
    lock_path = Path(lock_path)
    if not lock_path.exists():
        return False
    try:
        handle = lock_path.open("a")
    except OSError:
        return False
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
        return False
    finally:
        handle.close()


def clear_running_metadata(state):
    for key in ("runner_pid", "running_log", "running_started_at"):
        state.pop(key, None)


def terminate_process_group(proc, grace_seconds=2.5):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=grace_seconds)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=2.0)
    except Exception:
        pass


def reconcile_stale_running(state, now):
    """Safely recover a stale 'running' state after confirming all locks are released."""
    stale_date = state.get("attempt_date")
    stale_attempt = state.get("last_attempt") or state.get("attempts_today") or 1
    stale_pid = state.get("runner_pid")
    stale_log = state.get("running_log")
    stale_started_at = state.get("running_started_at") or state.get("last_attempt_at")
    recovered_failure = {
        "date": stale_date,
        "attempt": stale_attempt,
        "exit_code": None,
        "error": "stale running state recovered: previous runner exited abnormally and locks are released",
        "previous_runner_pid": stale_pid,
        "previous_attempt_at": stale_started_at,
        "log": stale_log,
        "at": iso(now),
        "recovered_from_stale_running": True,
    }
    history = state.get("history") or []
    already_recorded = any(
        isinstance(item, dict) and item.get("date") == stale_date and item.get("attempt") == stale_attempt
        for item in history
    )
    if not already_recorded:
        add_history(state, {**recovered_failure, "status": "interrupted"})
    state["status"] = "failed"
    state["last_error"] = recovered_failure["error"]
    state["last_failure"] = recovered_failure
    state["last_stale_recovery"] = recovered_failure
    clear_running_metadata(state)
    save_state(state)
    append_anomaly({"type": "scheduled_update_failed", "reason": "stale_running_recovered", **recovered_failure})
    safe_print(f"recovered stale running state from {stale_date} attempt {stale_attempt}")
    return recovered_failure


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
            terminate_process_group(proc, grace_seconds=15.0)
            rc = 124
            log.write(f"\n{error}\n")
        except BaseException as exc:
            terminate_process_group(proc, grace_seconds=2.5)
            log.write(f"\ninterrupted: {type(exc).__name__}: {exc}\n")
            log.flush()
            raise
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
        safe_print("another scheduled update runner holds schedule.lock; skipping")
        return 3

    in_cleanup = [False]
    prev_handlers = {}

    def _handle_termination(signum, _frame):
        if in_cleanup[0]:
            return
        raise SignalTermination(signum)

    for sig_name in ("SIGPIPE",):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, signal.SIG_IGN)
            except (ValueError, OSError):
                pass
    for sig_name in ("SIGTERM", "SIGINT", "SIGHUP"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, _handle_termination)
            except (ValueError, OSError):
                pass

    state = None
    today = None
    current_attempt = None
    current_log = None
    attempt_started = None
    try:
        if is_lock_held(RELEASE / "update.lock"):
            safe_print("another core update process holds update.lock; skipping")
            return 3
        now = now_utc()
        today = date_key(now)
        state = load_state()
        state.setdefault("version", STATE_VERSION)
        if state.get("status") == "running":
            reconcile_stale_running(state, now)
        if state.get("last_success_date") == today:
            safe_print(f"skip: update already completed successfully today ({today})")
            return 20
        if state.get("attempt_date") != today:
            state["attempt_date"] = today
            state["attempts_today"] = 0
        if int(state.get("attempts_today") or 0) >= MAX_ATTEMPTS:
            safe_print(f"skip: daily attempt limit ({MAX_ATTEMPTS}) already reached for {today}")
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
            attempt_now = now_utc()
            log_path = RELEASE / "schedule-runs" / (
                f"{today}-attempt{attempt}-{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"
            )
            current_attempt = attempt
            current_log = log_path
            attempt_started = time.monotonic()
            state["attempt_date"] = today
            state["attempts_today"] = attempt
            state["status"] = "running"
            state["last_attempt_at"] = iso(attempt_now)
            state["last_attempt"] = attempt
            state["runner_pid"] = os.getpid()
            state["running_log"] = str(log_path)
            state["running_started_at"] = iso(attempt_now)
            save_state(state)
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
                    safe_print(tail)
            last_rc = rc
            if rc == 0:
                version = read_data_version()
                clear_running_metadata(state)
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
                current_attempt = None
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
                safe_print(json.dumps({"status": "success", "date": today, "attempt": attempt,
                                       "data_version": version, "elapsed_seconds": elapsed,
                                       "pages": state.get("pages")}, ensure_ascii=False))
                return 0
            if rc == 3:
                clear_running_metadata(state)
                state["attempts_today"] = max(0, attempt - 1)
                state["status"] = "lock_conflict"
                state["last_exit_code"] = 3
                current_attempt = None
                save_state(state)
                safe_print("another core update process holds update.lock; skipping without retry")
                return 3
            failure = {"date": today, "attempt": attempt, "exit_code": rc,
                       "error": last_error, "elapsed_seconds": elapsed,
                       "log": str(log_path), "at": iso(now_utc())}
            clear_running_metadata(state)
            state["status"] = "failed"
            state["last_exit_code"] = rc
            state["last_error"] = last_error
            state["last_failure"] = failure
            add_history(state, {**failure, "status": "failed"})
            current_attempt = None
            save_state(state)
            append_anomaly({"type": "scheduled_update_failed", **failure})
            if attempt >= MAX_ATTEMPTS:
                break
            delay = RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)] if RETRY_DELAYS else 0
            if delay + 10 > deadline - time.monotonic():
                last_error = f"retry backoff ({delay}s) would exceed deadline; stopping retries"
                break
            if delay > 0:
                safe_print(f"attempt {attempt} failed rc={rc}; retrying in {delay}s")
                time.sleep(delay)
            else:
                safe_print(f"attempt {attempt} failed rc={rc}; retrying immediately")
        clear_running_metadata(state)
        state["status"] = "failed"
        state["last_error"] = last_error
        save_state(state)
        safe_print(json.dumps({"status": "failed", "date": today,
                               "attempts_today": state.get("attempts_today"),
                               "last_exit_code": last_rc, "error": last_error}, ensure_ascii=False))
        return 1
    except BaseException as exc:
        in_cleanup[0] = True
        if isinstance(exc, SignalTermination):
            rc = 128 + exc.signum
            err_msg = f"interrupted by signal {exc.signame}"
            interrupted = True
        elif isinstance(exc, KeyboardInterrupt):
            rc = 130
            err_msg = "interrupted by KeyboardInterrupt"
            interrupted = True
        else:
            rc = 1
            err_msg = f"{type(exc).__name__}: {exc}"
            interrupted = False
        if isinstance(state, dict):
            elapsed = round(time.monotonic() - attempt_started, 3) if attempt_started is not None else 0.0
            attempt_no = current_attempt if current_attempt is not None else state.get("last_attempt")
            failure = {
                "date": today or state.get("attempt_date"),
                "attempt": attempt_no,
                "exit_code": rc,
                "error": err_msg,
                "elapsed_seconds": elapsed,
                "log": str(current_log) if current_log else state.get("running_log"),
                "at": iso(now_utc()),
                "interrupted": interrupted,
            }
            if current_attempt is not None or state.get("status") == "running":
                add_history(state, {**failure, "status": "interrupted" if interrupted else "failed"})
            clear_running_metadata(state)
            state["status"] = "failed"
            state["last_exit_code"] = rc
            state["last_error"] = err_msg
            state["last_failure"] = failure
            save_state(state)
            append_anomaly({"type": "scheduled_update_failed", **failure})
            safe_print(json.dumps({
                "status": "failed", "date": failure["date"],
                "attempts_today": state.get("attempts_today"),
                "last_exit_code": rc, "error": err_msg,
            }, ensure_ascii=False))
        return rc
    finally:
        for sig, prev in prev_handlers.items():
            try:
                signal.signal(sig, prev)
            except (ValueError, OSError):
                pass
        try:
            fcntl.flock(lock_handle, fcntl.LOCK_UN)
        finally:
            lock_handle.close()


def status():
    state = load_state()
    schedule_lock_held = is_lock_held(RELEASE / "schedule.lock")
    update_lock_held = is_lock_held(RELEASE / "update.lock")
    runner_pid = state.get("runner_pid")
    runner_alive = is_pid_alive(runner_pid) if runner_pid else False
    stale_running = (
        state.get("status") == "running"
        and not schedule_lock_held
        and not update_lock_held
        and not runner_alive
    )
    doc = {
        "state_path": str(SCHEDULE_STATE),
        "state": state,
        "now": iso(now_utc()),
        "today": date_key(now_utc()),
        "max_attempts": MAX_ATTEMPTS,
        "update_command": update_command(),
        "evidence_root": str(EVIDENCE),
        "locks": {
            "schedule_lock_held": schedule_lock_held,
            "update_lock_held": update_lock_held,
        },
        "runner_pid_alive": runner_alive,
        "stale_running": stale_running,
        "effective_status": "stale_running" if stale_running else state.get("status"),
    }
    safe_print(json.dumps(doc, ensure_ascii=False, indent=1))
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
