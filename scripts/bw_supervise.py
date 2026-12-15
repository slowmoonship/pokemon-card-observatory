"""One foreground run. Never infer completion from an old snapshot."""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone


def supervise(entry, root, command, seconds):
    log = root / f'automation-{entry}.log'
    marker = log.with_suffix('.running')
    checkpoint = root/'daily/complete.json'
    def progress():
        return checkpoint.read_bytes() if entry == 'daily-update' and checkpoint.exists() else None

    interrupted = []
    def stop(sig, frame):
        interrupted.append(sig)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, stop)

    parent = os.getpid()
    def bind_worker():
        # Linux PR_SET_PDEATHSIG. A killed supervisor cannot leave a writer behind.
        if sys.platform == 'linux':
            if ctypes.CDLL(None).prctl(1, signal.SIGKILL) or os.getppid() != parent:
                os._exit(125)

    with log.open('a') as out, log.with_suffix('.lock').open('a') as lock:
        def record(message):
            print('===', datetime.now(timezone.utc).isoformat(), entry, message, file=out, flush=True)
        def finish(rc, state):
            message = f'{entry} exit={rc} state={state}'
            record(f'exit={rc} state={state}')
            print(message)
            if rc:
                print('ALERT', message, log, file=sys.stderr)
            return rc
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return finish(3, 'locked')
        if marker.exists():
            record('state=recovery-required previous run unfinished')
        marker.write_text(str(parent))
        record(f'state=running timeout={seconds}s ' + ' '.join(command[5:]))
        before = progress()
        deadline = time.monotonic() + seconds
        rc, state = 125, 'unknown'
        with subprocess.Popen(command, stdout=out, stderr=out, preexec_fn=bind_worker) as child:
            while child.poll() is None:
                if interrupted or (seconds and time.monotonic() >= deadline):
                    child.terminate()
                    try:
                        child.wait(3)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    rc = 124
                    break
                time.sleep(.05)
            else:
                rc = child.returncode
                if rc < 0:
                    rc = 128 - rc
        if interrupted:
            rc = 128 + interrupted[0]
        state = {0:'complete', 3:'locked', 124:'timeout', 130:'interrupted',
                 143:'terminated', 137:'recovery-required', 1:'retryable',
                 4:'partial', 125:'unknown'}.get(rc, 'unknown')
        if entry == 'daily-update':
            if rc == 0 and before == progress():
                state = 'no-new-days'
            elif rc == 1 and before != progress():
                state = 'partial'
        finish(rc, state)
        if rc != 137:
            marker.unlink()
        return rc


if __name__ == '__main__':
    entry, evidence, db, budget, logs, repair, receipts = sys.argv[1:]
    root = Path(evidence)/'round5'
    if entry.startswith('preview-'):
        role = entry.split('-')[1]
        for action in ('status', 'start'):
            cmd = [sys.executable, 'scripts/bw_preview.py', action, role, str(root)]
            if action == 'start':
                os.execv(sys.executable, cmd)
            if subprocess.call(cmd) == 0:
                sys.exit(0)
    if entry == 'status':
        print((root/'snapshots/current.json').read_text())
        print(json.loads((root/'daily/complete.json').read_text())['days'][-1]['date'])
        for marker in root.glob('automation-*.running'):
            print('running or recovery required', marker.name)
        sys.exit(0)
    cmd = [sys.executable, 'scripts/bw_update.py', str(Path(evidence)/'round3'), str(root), db]
    if entry == 'daily-update':
        cmd += ['--mode', 'daily-refresh', '--budget', budget]
    elif entry == 'history-repair':
        cmd += ['--logs', logs, '--repair', repair, '--receipts', receipts, '--budget', budget]
    else:
        cmd += ['--mode', entry, '--budget', '0']
    try:
        limit = int(os.environ.get('BW_TIMEOUT_SECONDS', '3600'))
    except ValueError:
        sys.exit(2)
    if limit <= 0:
        sys.exit(2)
    sys.exit(supervise(entry, root, cmd, limit))
