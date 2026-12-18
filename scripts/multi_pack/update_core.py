#!/usr/bin/env python3
"""Deterministic incremental update entry for the five-pack observatory.

Runs the bounded, resumable collection pipeline from the verified checkpoints:
Fair head reflection + missing set details, BSC CheckoutSuccess incremental
blocks, UTC day boundaries, official public snapshot refresh (with buyback-rule
guard), incremental observatory ingest, new-set on-chain root verification,
metrics/gate/product projection in an isolated staging copy, strict public
state validation and optional candidate state publication.

The repository data files and the published/candidate state branch are updated
only after every validation succeeds. Failures keep the last complete version,
log an anomaly, and leave verified checkpoints resumable.
"""
import argparse, fcntl, hashlib, json, os, resource, shutil, sqlite3, subprocess, sys, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts/multi_pack"
PIPELINE_VERSION = "v1.1.0-release-ready-1"

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def load(path):
    return json.loads(Path(path).read_text())

def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str))
    tmp.replace(path)

def append_anomaly(evidence, entry):
    p = Path(evidence) / "release-ready/anomalies.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps({"at": now_iso(), **entry}, ensure_ascii=False) + "\n")

def du_bytes(path, exclude_names=()):
    root = Path(path)
    total = 0
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in exclude_names]
        for fn in fns:
            try:
                total += os.path.getsize(os.path.join(dp, fn))
            except OSError:
                pass
    return total

def run_command(name, argv, run_dir, timeout, env=None):
    started = time.time()
    log_path = Path(run_dir) / f"{name}.log"
    with open(log_path, "w") as log:
        try:
            proc = subprocess.run(argv, cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT, timeout=timeout,
                                  env={**os.environ, **(env or {})})
            rc = proc.returncode
            error = None
        except subprocess.TimeoutExpired:
            rc = 124
            error = f"timeout after {timeout}s"
        except Exception as exc:
            rc = 125
            error = f"{type(exc).__name__}: {exc}"
    return {"name": name, "argv": [str(x) for x in argv], "rc": rc, "elapsed_seconds": round(time.time() - started, 3),
            "error": error, "log": str(log_path)}

def db_fingerprint(evidence, config_path, holdings_dir=None):
    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    ch = sqlite3.connect(f"file:{evidence / 'db/checkout.sqlite'}?mode=ro", uri=True)
    holdings_dir = Path(holdings_dir) if holdings_dir else Path(evidence) / "wallet-holdings"
    checkpoint_path = holdings_dir / "checkpoint.json"
    if checkpoint_path.exists():
        cp = load(checkpoint_path)
        wallets_state = {
            "block_number": cp.get("block_number"),
            "block_hash": cp.get("block_hash"),
            "snapshot_sha256": cp.get("snapshot_sha256"),
            "last_full_reconcile_at": cp.get("last_full_reconcile_at"),
        }
    else:
        wallets_state = {"block_number": None, "block_hash": None,
                         "snapshot_sha256": None, "last_full_reconcile_at": None}
    try:
        sets_n, slots_n = obs.execute("SELECT count(*), (SELECT count(*) FROM slots) FROM sets").fetchone()
        slot_sum = obs.execute("SELECT coalesce(sum(value_minor),0) FROM slots").fetchone()[0]
        active_n = obs.execute("SELECT count(*) FROM active_sets").fetchone()[0]
        raw_n, raw_draws = ch.execute("SELECT count(*), coalesce(sum(count),0) FROM checkout_raw").fetchone()
        checkout_n, checkout_draws = ch.execute("SELECT count(*), coalesce(sum(count),0) FROM checkout").fetchone()
        days_n, max_day = ch.execute("SELECT count(*), max(day) FROM day_boundaries").fetchone()
        roots_p = evidence / "reports/onchain_roots.json"
        roots = load(roots_p) if roots_p.exists() else {}
        cfg = load(config_path)
        snapshot_values = []
        for c in cfg.get("core_packs", []):
            s = c.get("official_snapshot") or {}
            snapshot_values.append({
                "key": c.get("key"),
                "price_usdt": s.get("price_usdt"),
                "expected_value_metadata_usd": s.get("expected_value_metadata_usd"),
                "active_set_expected_value_usd": s.get("active_set_expected_value_usd"),
                "current_live_pool_max_bbbv_usd": s.get("current_live_pool_max_bbbv_usd"),
                "current_live_pool_snapshot_count": s.get("current_live_pool_snapshot_count"),
                "buyback_config": s.get("buyback_config"),
                "official_tier_chances": s.get("official_tier_chances"),
                "public_api_tiers": s.get("public_api_tiers"),
                "public_status": s.get("public_status"),
            })
        payload = {
            "pipeline_version": PIPELINE_VERSION,
            "sets": sets_n, "slots": slots_n, "slot_value_sum": slot_sum, "active_sets": active_n,
            "checkout_raw_rows": raw_n, "checkout_raw_draws": raw_draws,
            "checkout_rows": checkout_n, "checkout_draws": checkout_draws,
            "day_boundaries": days_n, "max_day_boundary": max_day,
            "onchain_roots_sets": roots.get("sets_total"), "onchain_roots_match": roots.get("onchain_root_match"),
            "official_snapshot_values": snapshot_values,
            "wallet_holdings": wallets_state,
        }
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return digest, payload
    finally:
        obs.close(); ch.close()

def copy_stage_repo(repo, stage):
    stage = Path(stage)
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    shutil.copytree(repo / "web", stage / "web")
    shutil.copytree(repo / "reports/multi-pack", stage / "reports/multi-pack")
    shutil.copytree(repo / "config", stage / "config")

def promote_stage(repo, stage):
    """Copy only validated public data artifacts from staging into the working repo."""
    repo = Path(repo); stage = Path(stage)
    def atomic_copy(src, dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".partial")
        shutil.copyfile(src, tmp)
        tmp.replace(dst)
    for rel in ("config/gate-data.json", "web/core-packs.json", "web/core-species.json",
                "web/core-global.json", "web/core-wallets.json"):
        atomic_copy(stage / rel, repo / rel)
    for src in sorted((stage / "reports/multi-pack").iterdir()):
        if src.is_file():
            atomic_copy(src, repo / "reports/multi-pack" / src.name)
    for folder in ("assets/cards", "assets/packs"):
        for src in sorted((stage / "web" / folder).iterdir()):
            if src.is_file():
                atomic_copy(src, repo / "web" / folder / src.name)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["run", "status"])
    ap.add_argument("--evidence-root", default=os.environ.get("CORE_EVIDENCE_ROOT", "/home/alex/slowmoonship/TCGCard/multi-pack-evidence"))
    ap.add_argument("--repo-root", default=str(ROOT))
    ap.add_argument("--state-branch", default="core-state-candidate")
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--no-publish", action="store_true", help="validate and build but do not push the state branch")
    ap.add_argument("--allow-production-switch", action="store_true", help="explicit authorization required when --state-branch core-state")
    ap.add_argument("--dry-run", action="store_true", help="build and validate in staging; do not promote or publish")
    ap.add_argument("--fair-api-base", default="")
    ap.add_argument("--rpc-url", default="")
    ap.add_argument("--rpc-fallback-url", default="")
    ap.add_argument("--rpc-hi", type=int, default=0)
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--holdings-dir", default="", help="isolated wallet holdings evidence directory (default: <evidence>/wallet-holdings)")
    ap.add_argument("--skip-wallet-holdings", action="store_true", help="use existing snapshot without refreshing (isolated drills only)")
    ap.add_argument("--skip-official-refresh", action="store_true", help="use existing official snapshot config (offline replay/drill)")
    ap.add_argument("--skip-fair-refresh", action="store_true", help="use existing Fair archives without network refresh (offline replay/drill)")
    ap.add_argument("--fair-request-budget", type=int, default=200)
    ap.add_argument("--rpc-request-budget", type=int, default=200)
    ap.add_argument("--metrics-out", default="")
    args = ap.parse_args()
    evidence = Path(args.evidence_root).resolve()
    repo = Path(args.repo_root).resolve()
    if args.command == "status":
        obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
        ch = sqlite3.connect(f"file:{evidence / 'db/checkout.sqlite'}?mode=ro", uri=True)
        rpc_state = load(evidence / "raw/chain/rpc-state.json") if (evidence / "raw/chain/rpc-state.json").exists() else {}
        cfg = load(repo / "config/gate-data.json")
        status = {
            "fair_lists": {p.name: {k: load(p / "meta.json").get(k) for k in ("sold_count", "fetched_at")}
                           for p in sorted((evidence / "raw/fair/lists").glob("*")) if (p / "meta.json").exists()},
            "chain_covered_to": rpc_state.get("covered_to"), "chain_head": rpc_state.get("head"),
            "observatory_sets": obs.execute("SELECT count(*) FROM sets").fetchone()[0],
            "observatory_slots": obs.execute("SELECT count(*) FROM slots").fetchone()[0],
            "checkout_rows": ch.execute("SELECT count(*) FROM checkout").fetchone()[0],
            "official_snapshot": {c["key"]: c.get("official_snapshot", {}).get("snapshot_date") for c in cfg.get("core_packs", [])},
        }
        obs.close(); ch.close()
        print(json.dumps(status, ensure_ascii=False, indent=1))
        return 0

    release = evidence / "release-ready"
    release.mkdir(parents=True, exist_ok=True)
    lock = open(release / "update.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another core update is running", file=sys.stderr)
        return 3
    started_at = now_iso(); t0 = time.time()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = Path(args.run_dir) if args.run_dir else release / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    stage_repo = run_dir / "stage-repo"
    state_tree = run_dir / "state-tree"
    data_before = du_bytes(evidence, exclude_names=("release-ready",))
    repo_data_before = du_bytes(repo / "web/assets") + du_bytes(repo / "reports/multi-pack")
    rusage0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    report = {
        "run_id": run_id, "started_at": started_at, "command": "run", "pipeline_version": PIPELINE_VERSION,
        "evidence_root": str(evidence), "repo_root": str(repo),
        "state_branch": args.state_branch, "no_publish": args.no_publish, "dry_run": args.dry_run,
        "steps": [], "anomalies": [], "data_before_bytes": data_before, "repo_data_before_bytes": repo_data_before,
    }
    def finish(status, exit_code, extra=None):
        report.update({
            "status": status, "exit_code": exit_code, "finished_at": now_iso(),
            "elapsed_seconds": round(time.time() - t0, 3),
            "data_after_bytes": du_bytes(evidence, exclude_names=("release-ready",)),
            "repo_data_after_bytes": du_bytes(repo / "web/assets") + du_bytes(repo / "reports/multi-pack"),
        })
        report["data_growth_bytes"] = report["data_after_bytes"] - report["data_before_bytes"]
        rusage1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        report["children_cpu_user_seconds"] = round(rusage1.ru_utime - rusage0.ru_utime, 3)
        report["children_cpu_system_seconds"] = round(rusage1.ru_stime - rusage0.ru_stime, 3)
        report["children_max_rss_kb"] = int(rusage1.ru_maxrss)
        if extra:
            report.update(extra)
        write_json(run_dir / "run-report.json", report)
        if args.metrics_out:
            write_json(Path(args.metrics_out), report)
        print(json.dumps({k: report[k] for k in ("run_id", "status", "exit_code", "elapsed_seconds", "data_growth_bytes") if k in report}, ensure_ascii=False))
        return exit_code

    def fail(stage, message, exit_code=1, anomaly_type="update_failed"):
        anomaly = {"type": anomaly_type, "stage": stage, "message": message, "run_id": run_id}
        report["anomalies"].append(anomaly)
        append_anomaly(evidence, anomaly)
        return finish("failed", exit_code, {"message": message})

    try:
        # Stage copy is created before official refresh so config changes remain atomic.
        copy_stage_repo(repo, stage_repo)
        metrics_files = {}
        def step(name, argv, timeout):
            res = run_command(name, argv, run_dir, timeout)
            report["steps"].append(res)
            print(f"[{name}] rc={res['rc']} elapsed={res['elapsed_seconds']}s", flush=True)
            return res

        if args.skip_fair_refresh:
            report["steps"].append({"name": "fair_archive", "rc": 0, "elapsed_seconds": 0, "skipped": True, "reason": "existing_archive_reused"})
        else:
            fair_cmd = [sys.executable, "-B", str(SCRIPTS / "fair_archive.py"), "--root", str(evidence),
                        "--workers", "3", "--time-limit", "600", "--request-budget", str(args.fair_request_budget),
                        "--metrics-out", str(run_dir / "fair-metrics.json")]
            if args.fair_api_base:
                fair_cmd += ["--api-base", args.fair_api_base]
            r = step("fair_archive", fair_cmd, 900)
            if r["rc"] != 0:
                return fail("fair_archive", r["error"] or f"exit {r['rc']}", 1, "fair_api_failure")

        chain_cmd = [sys.executable, "-B", str(SCRIPTS / "chain_rpc_archive.py"), "--root", str(evidence),
                     "--time-limit", "900", "--request-budget", str(args.rpc_request_budget), "--max-chunks", "100",
                     "--metrics-out", str(run_dir / "chain-metrics.json")]
        if args.rpc_url:
            chain_cmd += ["--rpc-url", args.rpc_url]
        if args.rpc_fallback_url:
            chain_cmd += ["--fallback-url", args.rpc_fallback_url]
        if args.rpc_hi:
            chain_cmd += ["--hi", str(args.rpc_hi)]
        r = step("chain_rpc_archive", chain_cmd, 1200)
        if r["rc"] != 0:
            return fail("chain_rpc_archive", r["error"] or f"exit {r['rc']}", 1, "rpc_failure")

        r = step("day_boundaries", [sys.executable, "-B", str(SCRIPTS / "day_boundaries.py"), "--root", str(evidence),
                                    "--start-day", "2026-07-13", "--metrics-out", str(run_dir / "day-boundaries-metrics.json")], 600)
        if r["rc"] != 0:
            return fail("day_boundaries", r["error"] or f"exit {r['rc']}", 1, "boundary_failure")

        if not args.skip_official_refresh:
            official_cmd = [sys.executable, "-B", str(SCRIPTS / "refresh_official.py"), "--root", str(evidence),
                            "--repo", str(stage_repo), "--metrics-out", str(run_dir / "official-metrics.json")]
            r = step("refresh_official", official_cmd, 300)
            if r["rc"] == 2:
                return fail("refresh_official", "official buyback rule changed; affected model results not published", 3, "buyback_rule_changed")
            if r["rc"] != 0:
                return fail("refresh_official", r["error"] or f"exit {r['rc']}", 1, "official_snapshot_failure")

        # Native helpers are compiled locally on demand from reviewed C sources (no prebuilt binaries in git).
        if not (SCRIPTS / "libkeccak.so").exists() or not (SCRIPTS / "libsim.so").exists():
            r = step("build_libs", ["bash", str(SCRIPTS / "build_libs.sh")], 120)
            if r["rc"] != 0:
                return fail("build_libs", r["error"] or f"exit {r['rc']}", 1, "native_helper_build_failure")
        r = step("build_observatory", [sys.executable, "-B", str(SCRIPTS / "build_observatory.py"), "--root", str(evidence),
                                       "--metrics-out", str(run_dir / "observatory-metrics.json")], 900)
        if r["rc"] != 0:
            return fail("build_observatory", r["error"] or f"exit {r['rc']}", 1, "observatory_failure")

        r = step("verify_onchain_roots", [sys.executable, "-B", str(SCRIPTS / "verify_onchain_roots.py"), "--root", str(evidence),
                                          "--metrics-out", str(run_dir / "onchain-roots-metrics.json")], 600)
        if r["rc"] != 0:
            return fail("verify_onchain_roots", r["error"] or f"exit {r['rc']}", 1, "merkle_root_failure")

        # Run wallet_holdings AFTER build_observatory so the tokenId universe includes every newly archived set.
        holdings_dir = Path(args.holdings_dir).resolve() if args.holdings_dir else evidence / "wallet-holdings"
        if args.skip_wallet_holdings:
            report["steps"].append({"name": "wallet_holdings", "rc": 0, "elapsed_seconds": 0,
                                    "skipped": True, "reason": "existing_snapshot_reused"})
        else:
            wallet_cmd = [sys.executable, "-B", str(SCRIPTS / "wallet_holdings.py"), "--mode", "incremental",
                          "--holdings-dir", str(holdings_dir),
                          "--observatory-db", str(evidence / "db/observatory.sqlite"),
                          "--checkout-db", str(evidence / "db/checkout.sqlite"),
                          "--config", str(stage_repo / "config/gate-data.json"),
                          "--metrics-out", str(run_dir / "wallet-holdings-metrics.json")]
            if args.rpc_url:
                wallet_cmd += ["--rpc-url", args.rpc_url]
            if args.rpc_fallback_url:
                wallet_cmd += ["--fallback-url", args.rpc_fallback_url]
            r = step("wallet_holdings", wallet_cmd, 600)
            if r["rc"] != 0:
                # Fail-closed: a corrupt/failed holdings snapshot blocks the update
                # and leaves the previous valid public state untouched.
                log_tail = (run_dir / "wallet_holdings.log").read_text(errors="replace")[-1200:]
                return fail("wallet_holdings", f"wallet holdings update failed: {log_tail}", 1, "wallet_holdings_failure")

        fingerprint, fingerprint_payload = db_fingerprint(evidence, stage_repo / "config/gate-data.json", holdings_dir)
        report["data_fingerprint"] = fingerprint
        report["fingerprint_inputs"] = fingerprint_payload
        last_path = release / "last-update.json"
        last = load(last_path) if last_path.exists() else {}
        repo_version = load(repo / "web/core-packs.json").get("data_version") if (repo / "web/core-packs.json").exists() else None
        if (last.get("data_fingerprint") == fingerprint and last.get("status") == "success"
                and repo_version == last.get("data_version") and not args.dry_run):
            existing_state = last.get("state") or {}
            published_state = existing_state if (existing_state.get("sha") and existing_state.get("branch") == args.state_branch) else None
            if not args.no_publish:
                if published_state is None:
                    pub_cmd = [sys.executable, "-B", str(SCRIPTS / "core_state.py"), "publish",
                               "--repo", str(repo), "--branch", args.state_branch, "--remote", args.remote,
                               "--metrics-out", str(run_dir / "state-publish.json")]
                    if args.allow_production_switch:
                        pub_cmd += ["--allow-production-switch"]
                    r = step("core_state_publish", pub_cmd, 300)
                    if r["rc"] != 0:
                        log_tail = (run_dir / "core_state_publish.log").read_text(errors="replace")[-1200:]
                        return fail("core_state_publish", f"candidate state publish failed: {log_tail}", 5, "candidate_state_publish_failed")
                    published_state = load(run_dir / "state-publish.json")
                else:
                    # Idempotent skip still independently verifies the remote branch SHA,
                    # manifest and full state tree instead of trusting local Git objects.
                    verify_cmd = [sys.executable, "-B", str(SCRIPTS / "core_state.py"), "verify-remote",
                                  "--repo", str(repo), "--branch", args.state_branch, "--remote", args.remote,
                                  "--expected-sha", str(published_state.get("sha") or ""),
                                  "--expected-data-version", str(last.get("data_version") or ""),
                                  "--metrics-out", str(run_dir / "state-publish.json")]
                    r = step("core_state_verify_remote", verify_cmd, 300)
                    if r["rc"] != 0:
                        log_tail = (run_dir / "core_state_verify_remote.log").read_text(errors="replace")[-1200:]
                        return fail("core_state_verify_remote", f"remote state verification failed: {log_tail}", 5, "candidate_state_remote_verification_failed")
                    checked = load(run_dir / "state-publish.json")
                    published_state = {**published_state, "remote_state_verified": True,
                                       "sha": checked.get("sha", published_state.get("sha")),
                                       "remote_summary": checked.get("summary")}
                last["state"] = published_state
                write_json(last_path, last)
            report["unchanged"] = True
            report["data_version"] = last.get("data_version")
            report["dates"] = last.get("dates")
            report["previous_state"] = published_state or existing_state
            report["state"] = published_state or existing_state
            report["remote_state_verified"] = bool((published_state or existing_state).get("remote_state_verified")) if not args.no_publish else None
            report["message"] = "no data changes since last verified update; idempotent no-op"
            write_json(run_dir / "run-report.json", report)
            if args.metrics_out:
                write_json(Path(args.metrics_out), report)
            print(json.dumps({"run_id": run_id, "status": "unchanged", "data_version": last.get("data_version")}, ensure_ascii=False))
            return 0

        # Heavy offline recomputation and image/state validation happen only when data changed.
        r = step("compute_metrics", [sys.executable, "-B", str(SCRIPTS / "compute_metrics.py"), "--root", str(evidence)], 900)
        if r["rc"] != 0:
            return fail("compute_metrics", r["error"] or f"exit {r['rc']}", 1, "metrics_failure")

        r = step("gate_data", [sys.executable, "-B", str(SCRIPTS / "gate_data.py"), "--root", str(evidence),
                               "--repo", str(stage_repo), "--out", str(stage_repo / "reports/multi-pack"),
                               "--local-out", str(evidence / "reports/gate-data")], 1800)
        if r["rc"] != 0:
            return fail("gate_data", r["error"] or f"exit {r['rc']}", 1, "gate_data_failure")

        r = step("build_product_data", [sys.executable, "-B", str(SCRIPTS / "build_product_data.py"),
                                        "--evidence-root", str(evidence), "--repo-root", str(stage_repo),
                                        "--holdings-dir", str(holdings_dir)], 900)
        if r["rc"] != 0:
            log_tail = (run_dir / "build_product_data.log").read_text(errors="replace")[-1200:]
            return fail("build_product_data", f"exit {r['rc']}: {log_tail}", 4, "image_or_product_build_failure")

        # Validate the complete public state tree in staging before any publication/promotion.
        r = step("core_state_build", [sys.executable, "-B", str(SCRIPTS / "core_state.py"), "build",
                                      "--repo", str(stage_repo), "--out", str(state_tree),
                                      "--metrics-out", str(run_dir / "core-state-build.json")], 300)
        if r["rc"] != 0:
            log_tail = (run_dir / "core_state_build.log").read_text(errors="replace")[-1200:]
            return fail("core_state_build", f"public state validation failed: {log_tail}", 5, "candidate_state_invalid")

        state_result = None
        if not args.no_publish and not args.dry_run:
            r = step("core_state_publish", [sys.executable, "-B", str(SCRIPTS / "core_state.py"), "publish",
                                            "--repo", str(stage_repo), "--branch", args.state_branch,
                                            "--remote", args.remote, "--metrics-out", str(run_dir / "state-publish.json")]
                                           + (["--allow-production-switch"] if args.allow_production_switch else []), 300)
            if r["rc"] != 0:
                log_tail = (run_dir / "core_state_publish.log").read_text(errors="replace")[-1200:]
                return fail("core_state_publish", f"candidate state publish failed: {log_tail}", 5, "candidate_state_publish_failed")
            state_result = load(run_dir / "state-publish.json")
            report["state"] = state_result

        if not args.dry_run:
            promote_stage(repo, stage_repo)
            report["promoted"] = True
        else:
            report["promoted"] = False

        product_manifest = load(stage_repo / "web/core-packs.json")
        dates = product_manifest.get("dates")
        data_version = product_manifest.get("data_version")
        report["data_version"] = data_version
        report["dates"] = dates
        report["image_update_stats"] = load(stage_repo / "reports/multi-pack/product-card-images.json").get("update_stats")
        # Aggregate step metrics for the run report.
        step_metrics = {}
        for name in ("fair-metrics.json", "chain-metrics.json", "day-boundaries-metrics.json", "wallet-holdings-metrics.json", "official-metrics.json",
                     "observatory-metrics.json", "onchain-roots-metrics.json", "core-state-build.json", "state-publish.json"):
            p = run_dir / name
            if p.exists():
                try:
                    step_metrics[name[:-5]] = load(p)
                except Exception:
                    pass
        report["step_metrics"] = step_metrics
        official_values_same = True
        if not args.dry_run and not args.no_publish:
            old_last = load(last_path) if last_path.exists() else {}
        if not args.dry_run:
            write_json(last_path, {
                "status": "success", "updated_at": now_iso(), "run_id": run_id,
                "data_fingerprint": fingerprint, "data_version": data_version, "dates": dates,
                "state": report.get("state"), "promoted": True,
            })
        return finish("success", 0)
    except Exception as exc:
        return fail("exception", f"{type(exc).__name__}: {exc}", 1, "unexpected_exception")

if __name__ == "__main__":
    raise SystemExit(main())
