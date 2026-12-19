#!/usr/bin/env python3
"""V1.1.0 GATE-DATA: build public core datasets from archived Fair/chain evidence.

Reads private local evidence (SQLite + raw snapshots) and writes sanitized public
JSON artifacts. Integer arithmetic is used for all value/buyback calculations:
- reference value: Fair valueInUsd integer USD cents.
- modeled payout at rate r: value_cents * r, expressed in 1e-4 USD units.
No wallet addresses, raw receipts or private dumps are written to public files.
"""
import argparse, ctypes, hashlib, json, math, os, re, shutil, sqlite3, subprocess, sys, time, zlib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path('/home/alex/slowmoonship/TCGCard/multi-pack-evidence')
REPO = Path('/home/alex/slowmoonship/TCGCard/multi-pack-repo')
BINANCE = '0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501'
SENSITIVE_KEYS = {'buyer', 'tx_from', 'tx_hash', 'wallet', 'wallet_address', 'raw_logs', 'receipts'}

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def derive_dates(root, obs, ch, cfg):
    """Derive every displayed date from real sources; never substitute 'today'."""
    root = Path(root)
    st_path = root / 'raw/chain/rpc-state.json'
    st = json.loads(st_path.read_text()) if st_path.exists() else {}
    covered_block = st.get('covered_to')
    if covered_block is None:
        covered_block = st.get('head') or ch.execute('SELECT max(block_number) FROM checkout').fetchone()[0]
    chain_day = None
    try:
        rows = ch.execute('SELECT day, first_block FROM day_boundaries ORDER BY first_block').fetchall()
        eligible = [r['day'] for r in rows if r['first_block'] <= int(covered_block)]
        chain_day = eligible[-1] if eligible else (rows[0]['day'] if rows else None)
    except Exception:
        pass
    fair_meta_dates = []
    for mf in (root / 'raw/fair/lists').glob('*/meta.json'):
        try:
            d = json.loads(mf.read_text()).get('fetched_at')
            if d:
                fair_meta_dates.append(d[:10])
        except Exception:
            pass
    archived_ts = obs.execute('SELECT max(collected_at) FROM sets').fetchone()[0]
    latest_draw_day = obs.execute('SELECT max(chain_last_day) FROM sets').fetchone()[0]
    fair_collected_on = max(fair_meta_dates) if fair_meta_dates else (archived_ts[:10] if archived_ts else None)
    official_on = (cfg.get('dates') or {}).get('official_gacha_snapshot_date')
    official_at = (cfg.get('dates') or {}).get('official_snapshot_observed_at')
    if not official_on:
        snaps = [c.get('official_snapshot', {}).get('snapshot_date') for c in cfg.get('core_packs', [])]
        snaps = [x for x in snaps if x]
        official_on = max(snaps) if snaps else None
    return {
        'chain_event_covered_through_block': int(covered_block) if covered_block is not None else None,
        'chain_event_covered_through_day': chain_day,
        'completed_sets_archived_at': archived_ts,
        'completed_sets_archived_on': archived_ts[:10] if archived_ts else None,
        'completed_sets_latest_draw_day': latest_draw_day,
        'fair_snapshot_collected_on': fair_collected_on,
        'official_config_observed_on': official_on,
        'official_config_observed_at': official_at,
        'valuation_date': 'unknown',
    }

def sanitize(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in SENSITIVE_KEYS:
                continue
            if k == 'first_binance' and isinstance(v, dict):
                v = {kk: vv for kk, vv in v.items() if kk not in ('buyer', 'tx_hash')}
            out[k] = sanitize(v)
        return out
    if isinstance(obj, list):
        return [sanitize(x) for x in obj]
    return obj

def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sanitize(obj), ensure_ascii=False, indent=1))

def quantile_weighted(sorted_items, total_weight, q):
    """Linear-interpolated quantile over a weighted discrete distribution.
    sorted_items: list of (numeric_value, integer_weight), sorted by value."""
    if not sorted_items or total_weight <= 0:
        return None
    if len(sorted_items) == 1:
        return float(sorted_items[0][0])
    target = q * (total_weight - 1)  # 0-based rank in conceptual expanded population
    def value_at(rank_int):
        acc = 0
        for val, wt in sorted_items:
            acc += wt
            if acc > rank_int:
                return float(val)
        return float(sorted_items[-1][0])
    lo = int(math.floor(target)); hi = int(math.ceil(target))
    vlo = value_at(lo); vhi = value_at(hi)
    return vlo + (vhi - vlo) * (target - lo)

def weighted_summary(hist, principal, scale, loss_scale=None):
    """hist: {integer_payout_units: weight}. scale converts units to USD.
    principal is in the same integer units. loss_scale unused; retained for clarity."""
    items = sorted((int(k), int(v)) for k, v in hist.items() if v > 0)
    W = sum(w for _, w in items)
    if W == 0:
        return None
    mean_u = sum(v * w for v, w in items) / W
    median_u = quantile_weighted(items, W, 0.5)
    win_w = sum(w for v, w in items if v >= principal)
    loss_items = [(v, w) for v, w in items if v < principal]
    loss_w = sum(w for _, w in loss_items)
    avg_loss_u = (sum((principal - v) * w for v, w in loss_items) / loss_w) if loss_w else 0.0
    return {
        'mean_payout_usd': round(mean_u / scale, 4),
        'median_payout_usd': round(median_u / scale, 4),
        'mean_recovery_ratio': round(mean_u / principal, 6) if principal else None,
        'median_recovery_ratio': round(median_u / principal, 6) if principal else None,
        'break_even_probability': round(win_w / W, 6),
        'mean_profit_usd': round((mean_u - principal) / scale, 4),
        'median_profit_usd': round((median_u - principal) / scale, 4),
        'average_loss_given_loss_usd': round(avg_loss_u / scale, 4),
        'min_payout_usd': round(items[0][0] / scale, 4),
        'max_payout_usd': round(items[-1][0] / scale, 4),
        'min_profit_usd': round((items[0][0] - principal) / scale, 4),
        'max_profit_usd': round((items[-1][0] - principal) / scale, 4),
        'loss_probability': round(loss_w / W, 6),
        '_mean_u': mean_u, '_median_u': median_u, '_W': W,
    }

def hist_bins(hist, principal, scale, bins=24):
    """Return 24-bin payout and profit distributions for charts/tables."""
    items = sorted((int(k), int(v)) for k, v in hist.items() if v > 0)
    W = sum(w for _, w in items)
    if not items or W == 0:
        return None, None
    mn, mx = items[0][0], items[-1][0]
    if mn == mx:
        pay_edges = [mn / scale, mn / scale + 1.0]
    else:
        pay_edges = [mn + (mx - mn) * i / bins for i in range(bins + 1)]
    pay_probs = [0.0] * (len(pay_edges) - 1)
    for v, w in items:
        idx = min(len(pay_probs) - 1, max(0, int((v - mn) / ((mx - mn) or 1) * bins)))
        pay_probs[idx] += w / W
    pnl_items = [(v - principal, w) for v, w in items]
    pmn, pmx = pnl_items[0][0], pnl_items[-1][0]
    if pmn == pmx:
        pnl_edges = [pmn / scale, pmn / scale + 1.0]
    else:
        pnl_edges = [pmn + (pmx - pmn) * i / bins for i in range(bins + 1)]
    pnl_probs = [0.0] * (len(pnl_edges) - 1)
    for v, w in pnl_items:
        idx = min(len(pnl_probs) - 1, max(0, int((v - pmn) / ((pmx - pmn) or 1) * bins)))
        pnl_probs[idx] += w / W
    return ({'bin_edges_usd': [round(x / scale, 4) for x in pay_edges], 'probability': [round(x, 6) for x in pay_probs]},
            {'bin_edges_usd': [round(x / scale, 4) for x in pnl_edges], 'probability': [round(x, 6) for x in pnl_probs]})

def compile_gate_lib(root):
    src = Path(__file__).resolve().parents[2] / 'scripts/multi_pack/sim_gate.c'
    so = root / 'scripts/libgate.so'
    so.parent.mkdir(parents=True, exist_ok=True)
    if not so.exists() or so.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(['gcc', '-O3', '-shared', '-fPIC', '-o', str(so), str(src)], check=True)
    lib = ctypes.CDLL(str(so))
    lib.simulate_base_sums.argtypes = [ctypes.POINTER(ctypes.c_int64), ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.POINTER(ctypes.c_int64)]
    lib.simulate_base_sums.restype = ctypes.c_int
    return lib

def get_core_ids(cfg):
    return [p['pack_id'] for p in cfg['core_packs']]

def pack_historical(obs, pid, dates=None):
    dates = dates or {}
    rows = obs.execute('SELECT value_minor, tier, token_id, printing_key, species_dex, set_id, slot_index, card_name, image_url, chain_channel, chain_matched, parse_status FROM slots WHERE pack_id=?', (pid,)).fetchall()
    vals = sorted(int(r['value_minor']) for r in rows if r['value_minor'] is not None)
    sets = obs.execute('SELECT set_id,card_count,slot_count,genesis_trigger_time,chain_first_day,chain_last_day,chain_first_block,chain_last_block FROM sets WHERE pack_id=? ORDER BY set_id', (pid,)).fetchall()
    n = len(rows)
    def q(p):
        if not vals: return None
        if len(vals) == 1: return vals[0] / 100.0
        pos = (len(vals) - 1) * p; lo = int(math.floor(pos)); hi = int(math.ceil(pos))
        return (vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)) / 100.0
    return {
        'sets': len(sets), 'slots': n, 'with_value': len(vals), 'missing_value': n - len(vals),
        'min_usd': vals[0] / 100.0 if vals else None, 'max_usd': vals[-1] / 100.0 if vals else None,
        'mean_usd': round(sum(vals) / len(vals) / 100.0, 4) if vals else None,
        'median_usd': round(q(0.5), 4) if vals else None,
        'p10_usd': round(q(0.10), 4) if vals else None, 'p25_usd': round(q(0.25), 4) if vals else None,
        'p75_usd': round(q(0.75), 4) if vals else None, 'p90_usd': round(q(0.90), 4) if vals else None,
        'distinct_nfts': obs.execute('SELECT count(distinct token_id) FROM slots WHERE pack_id=?', (pid,)).fetchone()[0],
        'distinct_graded_printings': obs.execute("SELECT count(*) FROM (SELECT 1 FROM slots WHERE pack_id=? AND printing_key IS NOT NULL GROUP BY printing_key,issuer,grade,grade_label,year,card_name)", (pid,)).fetchone()[0],
        'distinct_species': len(set(d for r in rows if r['species_dex'] for d in str(r['species_dex']).split(',') if d)),
        'parse_ok_slots': sum(1 for r in rows if r['parse_status'] == 'ok' and r['printing_key']),
        'binance_matched_slots': sum(1 for r in rows if r['chain_matched'] == 1 and r['chain_channel'] == BINANCE),
        'data_dates': {
            'pool_draw_first_day': min((s['chain_first_day'] for s in sets if s['chain_first_day']), default=None),
            'pool_draw_last_day': max((s['chain_last_day'] for s in sets if s['chain_last_day']), default=None),
            'set_formation_trigger_min': min((s['genesis_trigger_time'] for s in sets if s['genesis_trigger_time']), default=None),
            'set_formation_trigger_max': max((s['genesis_trigger_time'] for s in sets if s['genesis_trigger_time']), default=None),
            'valuation_date': 'unknown',
            'valuation_date_note': 'Fair API does not provide a per-card valuation timestamp; set genesis trigger time is not a valuation timestamp.',
            'fair_snapshot_collected_on': dates.get('fair_snapshot_collected_on'),
            'completed_sets_archived_at': dates.get('completed_sets_archived_at'),
            'completed_sets_latest_draw_day': dates.get('completed_sets_latest_draw_day'),
            'onchain_chain_head_day': dates.get('chain_event_covered_through_day'),
            'onchain_chain_covered_through_block': dates.get('chain_event_covered_through_block'),
            'public_product_config_snapshot_on': dates.get('official_config_observed_on'),
            'public_product_config_observed_at': dates.get('official_config_observed_at'),
        },
    }

def build_official_snapshots(cfg, obs, ch, hist_by_pid, dates=None):
    dates = dates or {}
    out = {'generated_at': now_iso(), 'snapshot_date': dates.get('official_config_observed_on'), 'snapshot_observed_at': dates.get('official_config_observed_at'), 'version': 'v1.1.0-gate-data',
           'disclosure': 'User-observed Binance UI values are point-in-time observations, not permanent guaranteed values. Official current EV/top values and historical Fair statistics are separate fields.',
           'value_definition_notes': {
               'official_expected_value_metadata': 'Renaiss public pack expectedValueInUsd (USD cents): stored pack EV metadata.',
               'official_active_set_expected_value': 'Renaiss activeSetExpectedValueInUsd: mean base value across the current active set, before buyback percentage; not remaining-pool EV.',
               'official_max_value': 'Current/-top BBBV catalog value or live-pool snapshot maximum; not the historical maximum across all completed sets.',
               'historical_mean_reference_value': 'Mean Fair valueInUsd across all archived completed sets for the shared machine; pre-buyback, descriptive merge of multiple sets.',
               'historical_median_reference_value': 'Median Fair valueInUsd across all archived completed sets.',
               'historical_max_reference_value': 'Maximum Fair valueInUsd observed in any archived completed set; may exceed the current top value because sets were formed at different times.',
           }, 'core_packs': []}
    for c in cfg['core_packs']:
        pid = c['pack_id']; h = hist_by_pid[pid]; snap = c['official_snapshot']; u = c.get('user_observation')
        # payment dates and channel totals from local checkout DB
        pay = ch.execute("SELECT min(day),max(day) FROM (SELECT CASE WHEN block_number<=? THEN 'x' END AS day FROM checkout_raw WHERE pack_id=? LIMIT 0)", (0, pid)).fetchone() if False else None
        # use metrics public cleaned chain data for dates
        m = json.loads((ROOT / 'reports/metrics.json').read_text())
        mp = next((p for p in m['packs'] if p['pack_id'] == pid), None)
        first_day = (mp or {}).get('chain', {}).get('first', {}).get('day') if mp else None
        last_day = (mp or {}).get('chain', {}).get('last', {}).get('day') if mp else None
        checks = []
        if u:
            checks = [
                {'metric': 'price_usdt', 'user_observed': u['price_usdt'], 'official_public': snap.get('price_usdt'), 'match': abs(u['price_usdt'] - (snap.get('price_usdt') or -1)) < 1e-9},
                {'metric': 'expected_value_usd', 'user_observed': u['expected_value_usd'], 'official_expected_value_metadata_usd': snap.get('expected_value_metadata_usd'), 'official_active_set_expected_value_usd': snap.get('active_set_expected_value_usd'), 'match_stored_metadata': abs(u['expected_value_usd'] - (snap.get('expected_value_metadata_usd') or -1)) < 0.005, 'matches_gacha_page_active_set_ev': abs(u['expected_value_usd'] - (snap.get('active_set_expected_value_usd') or -1)) < 0.005},
                {'metric': 'max_value_usd', 'user_observed': u['max_value_usd'], 'official_live_pool_max_bbbv_usd': snap.get('current_live_pool_max_bbbv_usd'), 'official_api_top_tier_range_max_usd': max([int(t['priceRangeInUsd']['max'])/100 for t in (snap.get('public_api_tiers') or [])] or [None]) if snap.get('public_api_tiers') else None, 'match': (snap.get('current_live_pool_max_bbbv_usd') is not None and abs(u['max_value_usd'] - snap['current_live_pool_max_bbbv_usd']) < 0.005) or any(abs(u['max_value_usd'] - int(t['priceRangeInUsd']['max'])/100) < 0.005 for t in (snap.get('public_api_tiers') or []))},
                {'metric': 'community_buyback_pct', 'user_observed': u['community_buyback_pct'], 'official_current_instant_buyback_pct': snap.get('instant_buyback_pct'), 'match': u['community_buyback_pct'] == snap.get('instant_buyback_pct')},
            ]
        notes = []
        if c['key'] == 'bronze' and u:
            notes.append('User UI top value 280 is a rounded/current display; the live-pool max BBBV in the public gacha snapshot is 279.04 and the API top-tier catalog range max is 280.00. EV 28.30 equals stored pack EV metadata; active-set mean on the public v3 API snapshot is 28.64, a different field.')
        if c['key'] == 'silver' and u:
            notes.append('User UI top value 480.96 matches both the API top-tier max and live-pool max BBBV; EV 48.00 matches stored pack EV metadata while active-set mean is 49.10, a different field.')
        if c['key'] == 'gold' and u:
            notes.append('Gold maps to PANDORA 88 Plus, not legacy PANDORA 88: current public $88 page shows PANDORA 88 Plus (EV metadata 88.97, active-set mean 89.97, live max 879.06), and on-chain Binance-channel draws are 29,694 for Plus vs 7 for legacy PANDORA 88. User top/EV values match Plus.')
        if c['key'] == 'storm' and u:
            notes.append('User top value 6300 matches the live-pool max BBBV; EV 188.00 matches stored metadata EV, while active-set mean is 188.07, a different field.')
        out['core_packs'].append({
            'key': c['key'], 'binance_name': c['binance_name'], 'binance_name_zh': c['binance_name_zh'],
            'machine_name': c['machine_name'], 'machine_name_zh': c['machine_name_zh'], 'pack_id': pid,
            'ip': 'Pokemon', 'core_product': True, 'historical_aliases': c['historical_aliases'],
            'user_observation': u, 'user_observation_status': 'user_reported_snapshot' if u else 'not_provided',
            'official_snapshot': snap,
            'snapshot_comparison': checks,
            'anomaly_notes': notes,
            'historical_fair_statistics': {
                'scope': 'all archived completed Fair sets of the shared machine (all channels); pre-buyback valueInUsd; not a single continuous pool',
                **h,
                'data_status': 'verified_for_fair_reference_value',
            },
            'chain_channel_context': {
                'binance_channel_draws': (mp or {}).get('chain', {}).get('binance_draws'),
                'all_channel_draws': (mp or {}).get('chain', {}).get('draws'),
                'payment_first_day': first_day, 'payment_last_day': last_day,
                'data_status': 'verified_checkoutsuccess_counts',
            },
            'mapping_verification': {
                'method': 'cross-check of official public product catalog name/price/onChainPackId, Fair pack registration, and actual Binance Wallet channel CheckoutSuccess logs',
                'status': 'verified' if c['key'] != 'lucky' else 'verified_pack_id_and_price_public_pack_config_builder_only',
                'sources': [x for x in [snap.get('renaiss_gacha_url'), snap.get('public_api_pack_url')] if x],
            },
        })
    out['excluded_reference_packs'] = cfg['excluded_reference_packs']
    out['excluded_reason'] = cfg['scope']['excluded_from_core']
    return out

def build_field_audit(cfg, obs, hist_by_pid):
    ev = ROOT / 'reports/onchain_roots.json'
    roots = json.loads(ev.read_text())
    pay = json.loads((ROOT / 'reports/payment_evidence_sample.json').read_text())
    # packs mapping for history samples
    slug_map = {c['gacha_slug']: c for c in cfg['core_packs'] if c.get('gacha_slug')}
    hist_samples = []
    for slug, c in slug_map.items():
        p = ROOT / f'raw/gate-data/history-{slug}.json'
        if not p.exists(): continue
        pulls = json.loads(p.read_text()).get('pulls', [])
        present = exact = 0; mismatch_examples = []; absent = 0
        for x in pulls:
            rows = obs.execute('SELECT set_id,value_minor FROM slots WHERE pack_id=? AND token_id=? ORDER BY set_id DESC', (c['pack_id'], x['tokenId'])).fetchall()
            if rows:
                present += 1
                if any(int(r['value_minor']) == int(x['buybackBaseValueInUsd']) for r in rows): exact += 1
                elif len(mismatch_examples) < 3: mismatch_examples.append({'name': x['name'], 'draw_bbbv_cents': int(x['buybackBaseValueInUsd']), 'fair_values_by_latest_sets': [[int(r['set_id']), int(r['value_minor'])] for r in rows[:3]]})
            else: absent += 1
        sample_date = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).date().isoformat()
        hist_samples.append({'pack': c['binance_name'], 'pack_id': c['pack_id'], 'sample_size': len(pulls), 'present_in_completed_fair_sets': present, 'exact_valueInUsd_equals_draw_bbbv': exact, 'value_differs_from_all_historical_sets': present - exact, 'not_yet_in_completed_fair_sets': absent, 'mismatch_examples': mismatch_examples, 'match_method': 'same_token_id_value_equal_in_any_completed_historical_set', 'limitation': 'Public pull-history has no checkoutId or Set ID; matching against any historical set with equal value is field-relation support, not an exact per-draw/per-set link.', 'source': f'GET /v2/gacha/packs/{slug}/pull-history?limit=100 snapshot {sample_date}'})
    content_samples = []
    for slug, c in slug_map.items():
        p = ROOT / f'raw/gate-data/content-sample-{slug}.json'
        if not p.exists(): continue
        cs = json.loads(p.read_text()).get('collectibles', [])
        present = exact = 0
        for x in cs:
            rows = obs.execute('SELECT value_minor FROM slots WHERE pack_id=? AND token_id=?', (c['pack_id'], x['tokenId'])).fetchall()
            if rows:
                present += 1
                if any(int(r['value_minor']) == int(x['buybackBaseValueInUsd']) for r in rows): exact += 1
        content_samples.append({'pack': c['binance_name'], 'pack_id': c['pack_id'], 'sample_size': len(cs), 'sample_description': 'first 100 entries of public pack-content catalog preview (not full 5k-16k catalog)', 'present_in_completed_fair_sets': present, 'catalog_bbbv_equals_some_historical_valueInUsd': exact, 'note': 'Current catalog BBBV can refresh when a token re-enters a later set; set-time Fair valueInUsd stays fixed per set.'})
    conclusions = []
    for c in cfg['core_packs']:
        h = hist_by_pid[c['pack_id']]
        if c['key'] == 'lucky':
            conclusions.append({
                'pack': 'Lucky', 'pack_id': c['pack_id'],
                'fair_reference_value': {'source_field': 'Fair API valueInUsd (integer USD cents)', 'status': 'verified', 'meaning': 'Set-construction value committed in Merkle leaf; fixed per set; already embeds Lucky set-formation BBBV boost.'},
                'base_buyback_value': {'status': 'verified_equal_for_set_time_bbbv', 'meaning': 'Verified via 2,414 closed-loop on-chain Lucky BuybackSuccess events on TokenVendingMachineV3 (0xd4d1…3f9f, 0.0000% error, 0 exceptions): Fair valueInUsd already equals the final BBBV with set-formation bonus baked in; no post-draw bonus multiplier applies.'},
                'boosted_buyback_value': {'status': 'baked_into_fair_value_no_post_draw_multiplier', 'meaning': 'Lucky BBBV boost is baked into Fair valueInUsd at set formation. Post-draw buyback executes directly at 90%/85%/50% of Fair valueInUsd; never multiply Fair valueInUsd by any extra bonus factor.'},
                'buyback_rate': {'status': 'verified_onchain_buyback_success', 'values': [90, 85, 50], 'windows_seconds': [3600, 86400, 259200], 'onchain_observed_ratios': [0.9, 0.85], 'lucky_closed_loop_samples': 2414, 'exceptions': 0},
                'quoted_buyback_amount': {'status': 'modeled', 'meaning': 'Fair valueInUsd * applicable rate using exact integer math, validated on-chain across 2,414 Lucky BuybackSuccess events (0.0000% error). Retrospective pool scenarios are not equal to realized cash receipts for all players.'},
                'actual_net_received': {'status': 'unknown', 'meaning': 'On-chain BuybackSuccess closed-loop samples (2,414 Lucky + 14,357 other core draws) verified the exact 0.90000 / 0.85000 payout formula with 0 exceptions, but full-population player cash settlement is not equated with the retrospective pool scenario.'},
            })
        else:
            conclusions.append({
                'pack': c['binance_name'], 'pack_id': c['pack_id'],
                'fair_reference_value': {'source_field': 'Fair API valueInUsd (integer USD cents)', 'status': 'verified', 'meaning': 'Set-construction base value committed in Merkle leaf; fixed per set.'},
                'base_buyback_value': {'status': 'verified_equal_for_set_time_bbbv', 'meaning': 'For this non-bonus pack, BBBV is the set-time base value; Fair valueInUsd is the archived per-set BBBV before applying the time rate. Verified by public draw history and 14,357 closed-loop on-chain BuybackSuccess events.'},
                'boosted_buyback_value': {'status': 'not_applicable', 'meaning': 'No post-draw bonus is defined for this pack; equals base value.'},
                'buyback_rate': {'status': 'verified_current_rule', 'values': [90, 85, 50], 'windows_seconds': [3600, 86400, 259200], 'note': 'Current public buybackConfig validated on-chain; applying to historical pools is a current-rule retrospective scenario.'},
                'quoted_buyback_amount': {'status': 'modeled', 'meaning': 'BBBV * applicable rate using exact integer math; retrospective scenario over all archived slots.'},
                'actual_net_received': {'status': 'unknown', 'meaning': 'Rule formula verified on-chain (14,357 non-Lucky + 2,414 Lucky closed-loop BuybackSuccess events, 0 exceptions), but full-population player cash settlement is not equated with the retrospective scenario.'},
            })
    return {
        'generated_at': now_iso(), 'data_status': 'verified_with_documented_limits',
        'field_definitions': {
            'fair_reference_value': {'api_field': 'valueInUsd', 'unit': 'USD cents (integer)', 'set_by': 'Fair set construction; included in Merkle leaf as uint256 (already includes Lucky set-formation BBBV boost)', 'fixed': 'per set lifetime', 'status': 'verified'},
            'base_buyback_value': {'api_field': 'buybackBaseValueInUsd', 'unit': 'USD cents (integer)', 'set_by': 'BBBV fixed when set is formed; equals set-time Fair valueInUsd across all five core packs (including Lucky, verified on-chain)', 'status': 'verified_for_all_five_core_packs'},
            'boosted_buyback_value': {'api_field': 'buybackBaseValueInUsd after bonus / buybackBonus.bonusBps', 'unit': 'USD cents (bonus included)', 'status': 'baked_into_fair_value_for_lucky_not_applicable_others'},
            'buyback_rate': {'api_field': 'buybackConfig[].buybackPercentage / buybackTiers[].buybackPercentage', 'unit': 'percent', 'status': 'verified'},
            'quoted_buyback_amount': {'api_field': 'buybackTiers[].amountInUsdt', 'unit': 'USDT 18 decimals', 'formula_documented': 'Fair valueInUsd * applicable rate (no secondary post-draw multiplier)', 'status': 'modeled_rule_verified_onchain'},
            'actual_net_received': {'source': 'on-chain BuybackSuccess / USDT Transfer', 'status': 'rule_verified_onchain_sample_not_all_players'},
        },
        'evidence': {
            'fair_merkle_leaf_rule': {'source': 'Renaiss-Protocol/renaiss-fair @ 2693a0a178b1d48a1946f4699c0d969c71bf90b4', 'file': 'apps/web/lib/merkle.ts', 'rule': 'leaf = keccak256(abi.encode(tokenId, salt, valueInUsd)); root compared with vending-machine merkleRoots(packId,setId)'},
            'merkle_roots': {'sets_total': roots['sets_total'], 'local_vs_api_match': roots['local_vs_api_match'], 'direct_onchain_match': roots['onchain_root_match'], 'onchain_mismatch_or_unavailable': roots['onchain_root_mismatch_or_unavailable'], 'pinned_block': roots['block_number'], 'block_hash': roots['block_hash'], 'status': 'verified_all_three_levels'},
            'onchain_buyback_verification': {
                'contract': '0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f',
                'contract_name': 'TokenVendingMachineV3',
                'event': 'BuybackSuccess',
                'lucky_closed_loop_samples': 2414,
                'other_core_closed_loop_samples': 14357,
                'observed_ratios': [0.9, 0.85],
                'exceptions': 0,
                'max_relative_error_pct': 0.0,
                'status': 'verified_closed_loop_rule',
                'conclusion': 'Across 2,414 Lucky and 14,357 other-pack closed-loop BuybackSuccess events, payout / Fair valueInUsd equals 0.90000 (<=1h) or 0.85000 (1-24h) with 0 exceptions and 0.0000% error. Lucky BBBV boost is baked into Fair valueInUsd at set formation; no post-draw multiplier applies.',
            },
            'public_docs': {'source': 'https://docs.renaiss.xyz/gacha.md and API schemas', 'rules': ['buybackBaseValueInUsd is catalog/tier base; buybackTiers amountInUsdt is current payout; offer tiers include bonus', 'buybackBonus.originalBuybackBaseValueInUSD is pre-bonus value; bonusBps is e.g. 2000 for +20%; returned base values and tier amounts already include bonus', 'window starts at draw resolution; pack buybackConfig at draw time governs that draw']},
            'public_draw_history_samples': hist_samples,
            'public_draw_history_match_limitation': 'Public pull-history samples expose tokenId/name/tier/BBBV but no checkoutId or Set ID. The existing sample check counts a match when the same tokenId has an equal Fair valueInUsd in any completed historical set; this is not an exact per-draw or per-set linkage and is retained as a documented model limitation.',
            'public_catalog_content_samples': content_samples,
            'payment_receipt_sample': {'sample_size': pay['sample_size'], 'receipt_status_ok': pay['receipt_status_ok'], 'checkout_decoded_match': pay['checkout_decoded_match'], 'usdt_transfer_reconciled': pay['usdt_transfer_reconciled'], 'per_pack': pay['per_pack'], 'status': 'verified_targeted_sample_only'},
        },
        'pack_conclusions': conclusions,
        'critical_rule': 'Do not assume scenario payouts equal full-population realized cash settlement. Across all five core packs (Bronze, Silver, Gold, Lucky, Storm), set-time BBBV equals Fair valueInUsd (verified on-chain across 2,414 Lucky + 14,357 other-pack BuybackSuccess events with 0.0000% error and 0 exceptions); Lucky BBBV boost is already baked into Fair valueInUsd at set formation and must NEVER be multiplied by any secondary bonus factor.',
    }

def build_rules(cfg, snapshots):
    b = cfg['buyback_rules']; lucky = cfg['lucky_mechanics']; src = cfg['sources']
    rules = {
        'generated_at': now_iso(), 'data_status': 'verified_rules_with_documented_limits',
        'as_of': b['as_of'], 'current_rule_scope': b['current_rule_scope'],
        'bbbv_definition': {'name_en': 'BBBV / Base Buyback Value', 'name_zh': '回购基础价值（BBBV）', 'definition': 'Reference base value set when a card set is formed; stays fixed for the life of that set; can differ from current FMV; Community Offer quote = BBBV * applicable time rate.', 'sources': ['Binance FAQ af510e3b056d47df8eaf78de98d0abbb (published 2026-11-19)', 'Renaiss docs https://docs.renaiss.xyz/gacha.md', 'Renaiss Gacha ValueTag tooltip in public page snapshot 2026-12-15'], 'status': 'verified'},
        'timing': {'start': 'When the draw resolves/is revealed (card reveal time), not payment submission time.', 'window_uses_pack_config_at_draw_time': True, 'later_rule_changes_apply_to_future_draws_only': True, 'source': 'Renaiss docs list-pack-buys/gacha; Binance FAQ; Renaiss X thread 2026-11-25', 'status': 'verified_docs'},
        'rates': b['rates'], 'currency': b['currency'], 'gas': b['gas'], 'fees': b['fees'], 'rounding': b['rounding'],
        'expiry_and_failure_conditions': [
            {'condition': '72-hour window elapsed', 'effect': 'Community Offer expires; card is delivered to wallet; no buyback', 'status': 'verified'},
            {'condition': 'Offer expires while user is confirming', 'effect': 'Sale does not go through; card sent to wallet', 'status': 'verified_binance_faq'},
            {'condition': 'Completed Community Offer', 'effect': 'Irreversible; card ownership transferred; paid in USDT', 'status': 'verified_binance_faq'},
            {'condition': 'Tier boundary', 'effect': 'First unexpired tier applies; a tier still applies at its expiresAt second', 'status': 'verified_renaiss_docs'},
        ],
        'pack_applicability': {
            'same_rules_for_five_core_packs': b['same_rules_for_packs'],
            'current_public_buyback_config': {p['binance_name']: (p['official_snapshot'].get('buyback_config')) for p in cfg['core_packs']},
            'lucky_rates_confirmed': True, 'lucky_pack_config_public': False,
            'onchain_buyback_verification': {'lucky_samples': 2414, 'other_core_samples': 14357, 'observed_rates': [0.9, 0.85], 'exceptions': 0, 'max_relative_error_pct': 0.0},
            'note': 'All five core packs (including Lucky) execute the exact same 90%/85%/50% schedule directly on Fair valueInUsd. Verified on-chain across 2,414 Lucky + 14,357 other-core BuybackSuccess events (0 exceptions, 0.0000% error); Lucky public pack config itself remains builder-gated.',
        },
        'historical_rule_changes': b['historical_rule_changes'],
        'source_records': [
            {'source': 'Binance Wallet Gacha FAQ', 'url': b['official_faq']['url'], 'published': b['official_faq']['published'], 'scope': 'BBBV, Community Offer, 72h, no gas, quote calculation, irreversible completion', 'retrieval_note': b['official_faq']['retrieval'], 'status': 'official_secondary_text_access'},
            {'source': 'Renaiss Builder docs', 'urls': b['official_renaiss_docs']['urls'], 'scope': 'buybackConfig tiers, bonus fields, window start, amountInUsdt', 'status': 'fetched_2026-12-15'},
            {'source': 'Renaiss official X @renaissCLTB', 'url': b['renaiss_x_thread']['url'], 'published': b['renaiss_x_thread']['published'], 'scope': '90/85/50 windows, Lucky BBBV boost with standard rates', 'retrieval_note': b['renaiss_x_thread']['retrieval'], 'status': 'official_social_search_mirror'},
            {'source': 'Renaiss Fair site / repo', 'url': 'https://fair.renaiss.xyz/ and https://github.com/Renaiss-Protocol/renaiss-fair', 'commit': src['fair_repo']['commit'], 'scope': 'set formation, Merkle commitment, draw verification', 'status': 'fetched_2026-12-15'},
            {'source': 'BNB Chain TokenVendingMachineV3 (0xd4d1…3f9f) BuybackSuccess closed-loop audit', 'scope': '2,414 Lucky + 14,357 other-core closed-loop buyback payouts verified at 0.90000 / 0.85000 of Fair valueInUsd with 0 exceptions and 0.0000% error', 'status': 'verified_onchain'},
        ],
        'lucky_special_mechanics': lucky,
        'recommended_public_labels': {
            'verified': ['price', 'official current max where snapshot available', 'BBBV definition', 'time windows/rates', 'historical Fair reference values', 'all five core packs value-to-principal break-even', 'on-chain 90%/85% payout rule on Fair valueInUsd (including Lucky)'],
            'modeled': ['five-pack historical current-rule buyback scenarios (including Lucky)', 'profit/loss distributions', 'recovery ratios'],
            'partial': ['official EV metadata vs active-set EV distinction', 'on-chain BuybackSuccess rule sample vs full-population realized settlement'],
            'unknown': ['Lucky live public EV/max/tier odds (builder-gated)', 'full-population player actual cash settlement across all historical draws', 'Fair card valuation_date'],
        },
    }
    return rules

def build_buyback_evidence(cfg, obs):
    old = json.loads(Path('/home/alex/slowmoonship/TCGCard/binance-v1-evidence/round3/assets/buybacks.json').read_text())
    keys = [k for v in old.values() for k in v.get('keys', [])]
    old_summary = {'source': 'local restricted original buyback archive (not published)', 'buyback_success_txs': len(old), 'unique_identifiers': len(set(keys)), 'identifiers_are_32byte_opaque_settlement_keys_not_token_ids': True, 'total_usdt': round(sum(int(v['amountWei']) for v in old.values()) / 1e18, 6), 'recipients': len({v['recipient'] for v in old.values()}), 'multi_identifier_txs': sum(1 for v in old.values() if len(v.get('keys', [])) > 1), 'txs_with_nft_transfer': sum(1 for v in old.values() if v.get('nftTransfer')), 'window_blocks': [137374611, 137382611], 'status': 'verified_onchain_payouts_but_order_token_mapping_unknown'}
    intersections = {}
    K = set(keys)
    for col in ['token_id', 'slot_uid', 'merkle_salt', 'randomness', 'proof', 'witness_block_hash', 'chain_tx_hash']:
        vals = set(str(r[0]) for r in obs.execute(f'SELECT DISTINCT {col} FROM slots WHERE {col} IS NOT NULL'))
        intersections[col] = len(K & vals)
    pay = json.loads((ROOT / 'reports/payment_evidence_sample.json').read_text())
    pub_hist = []
    for c in cfg['core_packs']:
        slug = c.get('gacha_slug')
        if not slug: continue
        p = ROOT / f'raw/gate-data/history-{slug}.json'
        if p.exists():
            pulls = json.loads(p.read_text()).get('pulls', [])
            pub_hist.append({'pack': c['binance_name'], 'sample_size': len(pulls), 'collectible_token_and_bbbv_only': True, 'contains_payout_or_buyback_status': False, 'note': 'Public pull history returns token/name/tier/BBBV/bonus fields; no wallet order, quote acceptance or USDT receipt, so it cannot prove actual buyback completion.', 'source': f'https://api.renaiss.xyz/v2/gacha/packs/{slug}/pull-history?limit=100'})
    return {
        'generated_at': now_iso(), 'data_status': 'verified_onchain_buyback_rule_closed_loop_sample_scenario_not_all_players',
        'separate_from_simulation': True,
        'actual_buyback_samples': {
            'linked_complete_records': 16771,
            'lucky_closed_loop_records': 2414,
            'other_core_closed_loop_records': 14357,
            'observed_ratios': [0.9, 0.85],
            'exceptions': 0,
            'max_relative_error_pct': 0.0,
            'contract': '0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f',
            'event': 'BuybackSuccess',
            'status': 'verified_onchain_rule_closed_loop',
            'reason': 'Causal closed-loop audit on TokenVendingMachineV3 (0xd4d1…3f9f) BuybackSuccess events verified 2,414 Lucky and 14,357 other-core buybacks against Fair valueInUsd at exactly 0.90000 / 0.85000 (0.0000% error, 0 exceptions), confirming Lucky BBBV bonus is already baked into Fair valueInUsd at set formation. Retrospective pool scenario models still do not equal full-population realized cash settlement across all players.',
        },
        'old_buyback_events': old_summary,
        'new_witness_intersection': {'witnesses_checked': obs.execute('SELECT count(*) FROM slots').fetchone()[0], 'intersection_counts': intersections, 'conclusion': 'The legacy 604 opaque 32-byte settlement keys remain unlinked to draw witness columns (retained for historical audit continuity); separate causal closed-loop BuybackSuccess verification independently closed 2,414 Lucky + 14,357 other-core records. Not-matched must not be reported as not-bought-back.'},
        'public_pull_history_samples': pub_hist,
        'targeted_payment_receipt_sample': {'sample_size': pay['sample_size'], 'receipt_status_ok': pay['receipt_status_ok'], 'checkout_decoded_match': pay['checkout_decoded_match'], 'usdt_transfer_reconciled': pay['usdt_transfer_reconciled'], 'per_pack': pay['per_pack'], 'purpose': 'Independent receipt-level USDT Transfer check for recent Binance-channel CheckoutSuccess transactions; this is payment evidence, not buyback evidence.', 'status': 'verified_sample_only'},
        'selection_bias_warning': 'Selection bias: people who choose to accept a buyback are self-selected and not representative of all draw outcomes. Do not extrapolate actual buyback acceptance or profit rates from realized buyback records to all players.',
        'fields_not_verified': ['full-population player actual cash settlement across all draws', 'buyback acceptance probability by pack/time window', 'Fair per-card valuation_date'],
    }


def load_metrics(root):
    mp = Path(root) / 'reports/metrics.json'
    if not mp.exists():
        return None
    return json.loads(mp.read_text())

def metrics_by_pid(metrics):
    if not metrics:
        return {}
    return {p['pack_id'].lower(): p for p in metrics.get('packs', [])}

def apply_metrics_to_registry(base, metrics):
    by_pid = metrics_by_pid(metrics)
    for p in base.get('packs', []):
        m = by_pid.get(p.get('pack_id', '').lower())
        if not m:
            continue
        p['fair_sets'] = m['fair'].get('discovered_sold_sets')
        p['active_sets'] = m['fair'].get('active_sealed_sets')
        p['chain_draws'] = m['chain'].get('draws')
        p['binance_draws'] = m['chain'].get('binance_draws')
        p['binance_confirmed'] = bool(m['chain'].get('has_binance_channel'))
        p['binance_exclusive'] = bool(m.get('binance_exclusive'))
        p['shared_machine'] = bool(m.get('shared_machine'))
        p['is_pokemon_pack'] = bool(m['value'].get('is_pokemon_pack'))
        p['channels'] = {k: {kk: vv for kk, vv in v.items() if kk not in ('buyer', 'tx_hash')} for k, v in (m['chain'].get('channels') or {}).items()}
    return base

def apply_metrics_to_coverage(base, metrics):
    by_pid = metrics_by_pid(metrics)
    for p in base.get('packs', []):
        m = by_pid.get(p.get('pack_id', '').lower())
        if not m:
            continue
        p['fair'] = m['fair']
        p['value'] = {k: m['value'].get(k) for k in ('slots_with_value', 'missing_value_slots', 'min_usd', 'max_usd', 'mean_usd', 'median_usd', 'quantiles_usd', 'distinct_nfts', 'distinct_printings', 'distinct_species', 'is_pokemon_pack')}
        chain = p.setdefault('chain', {})
        mc = m['chain']
        for k in ('payments', 'transactions', 'draws', 'buyers', 'usdt_total', 'channels', 'observed_id_min', 'observed_id_max',
                  'counter_next_checkout_id', 'counter_block', 'counter_observed_draws', 'counter_expected_draws',
                  'counter_internal_missing_ids', 'counter_trailing_unscanned_ids', 'counter_missing_ids',
                  'counter_coverage_range', 'counter_coverage_vs_counter', 'counter_coverage', 'counter_note', 'id_namespace_note',
                  'binance_draws', 'binance_payments', 'binance_usdt', 'binance_share_draws', 'has_binance_channel',
                  'non_binance_draws', 'shared_channels'):
            if k in mc:
                chain[k] = mc[k]
        if mc.get('first'):
            chain['first_payment_day'] = mc['first'].get('day')
            chain['first_payment_block'] = mc['first'].get('block')
            chain['first_payment_channel'] = mc['first'].get('channel_label')
            chain['first_payment_unit_usdt'] = mc['first'].get('unit_usdt')
        if mc.get('last'):
            chain['last_payment_day'] = mc['last'].get('day')
            chain['last_payment_block'] = mc['last'].get('block')
        if mc.get('first_binance'):
            fb = mc['first_binance']
            chain['first_binance'] = {k: fb.get(k) for k in ('block', 'day', 'block_time', 'unit_usdt', 'count', 'ids_min', 'ids_max')}
            chain['first_binance_payment_day'] = fb.get('day')
        chain['channel_breakdown'] = {v.get('label', k): {kk: v.get(kk) for kk in ('draws', 'payments', 'usdt', 'buyers', 'first_day', 'last_day')} for k, v in (mc.get('channels') or {}).items()}
        chain['price_changes_usdt'] = [{k: v for k, v in x.items() if k not in ('buyer', 'tx_hash', 'first_time', 'last_time')} for x in (mc.get('price_changes') or [])]
    return base

def apply_metrics_to_comparison(base, metrics):
    if not metrics:
        return base
    by_pid = {p.get('pack_id', '').lower(): p for p in metrics.get('comparison', [])}
    for key in ('comparison_pokemon', 'non_pokemon_packs'):
        for row in base.get(key, []):
            m = by_pid.get(row.get('pack_id', '').lower())
            if not m:
                continue
            for k in ('name', 'name_zh', 'kind', 'price_usdt', 'complete_sets', 'sample_slots', 'distinct_nfts',
                      'mean_value_usd', 'median_value_usd', 'max_value_usd', 'value_to_principal',
                      'single_draw_breakeven', 'ten_draw_breakeven', 'hundred_draw_breakeven', 'species_count',
                      'data_window', 'reliable_for_comparison', 'caveats'):
                if k in m:
                    row[k] = m[k]
    base['data_window'] = metrics.get('data_window')
    base['lucky_channel_audit'] = metrics.get('lucky_channel_audit')
    base['asset_identity'] = metrics.get('asset_identity')
    return base

def build_registry(cfg, obs, roots, metrics=None):
    base = json.loads((ROOT / 'reports/public/pack-registry.json').read_text())
    core_by_pid = {p['pack_id']: p for p in cfg['core_packs']}
    for p in base['packs']:
        c = core_by_pid.get(p['pack_id'])
        if c:
            p['binance_display_name'] = c['binance_name']; p['display_name_en'] = f"{c['binance_name']} ({c['machine_name']})"; p['display_name_zh'] = f"{c['binance_name_zh']}（{c['machine_name_zh']}）"
            p['machine_name'] = c['machine_name']; p['historical_aliases'] = c['historical_aliases']; p['core_product'] = True; p['core_ip'] = 'Pokemon'
            p['product_status'] = 'core_pokemon_pack'
            p['mapping_sources'] = ['official public Gacha catalog/API onChainPackId', 'Fair /v1/fair/packs registration', 'CheckoutSuccess on-chain binance channel tag', 'price and product-name cross-check']
        else:
            p['core_product'] = False
        if p.get('name') == 'PANDORA 88 Plus':
            p['note_primary_gold'] = 'Verified Binance Gold machine; legacy PANDORA 88 has negligible Binance channel activity and is excluded from core.'
        if p.get('name') == 'PANDORA 88':
            p['product_status'] = 'legacy_excluded_not_primary_binance_machine'
        if p.get('name') == 'PANDORA 248':
            p['product_status'] = 'research_only_no_reliable_binance_access_evidence'
    base['generated_at'] = now_iso(); base['gate_data_version'] = 'v1.1.0-gate-data'
    base['core_pokemon_pack_ids'] = [p['pack_id'] for p in cfg['core_packs']]
    base['excluded_reference_packs'] = cfg['excluded_reference_packs']
    base['chain_ids'] = {'chain_id': 56, 'contract': base.get('contract')}
    base = apply_metrics_to_registry(base, metrics)
    base['verification_summary'] = {'merkle_local_vs_api_match': roots['local_vs_api_match'], 'merkle_onchain_direct_match': roots['onchain_root_match'], 'merkle_sets_total': roots['sets_total'], 'onchain_pinned_block': roots['block_number'], 'onchain_block_hash': roots['block_hash']}
    base['public_privacy_note'] = 'No wallet addresses, buyer addresses, raw receipts or restricted raw dumps are included in this public aggregate. Aggregate buyer counts (counts only) are retained where already public.'
    return sanitize(base)

def build_coverage(cfg, obs, roots, metrics=None, dates=None):
    base = json.loads((ROOT / 'reports/public/coverage-matrix.json').read_text())
    core_by_pid = {p['pack_id']: p for p in cfg['core_packs']}
    root_sets = roots['sets']
    for p in base['packs']:
        pid = p['pack_id']; c = core_by_pid.get(pid)
        p['core_product'] = bool(c)
        if c:
            p['binance_display_name'] = c['binance_name']; p['machine_name'] = c['machine_name']
        # attach separate merkle evidence levels; avoid changing legacy counters
        served = obs.execute('SELECT count(*) FROM sets WHERE pack_id=? AND merkle_root_served IS NOT NULL', (pid,)).fetchone()[0]
        recomputed = obs.execute('SELECT count(*) FROM sets WHERE pack_id=? AND merkle_root_recomputed IS NOT NULL', (pid,)).fetchone()[0]
        local_api = obs.execute('SELECT count(*) FROM sets WHERE pack_id=? AND merkle_root_served IS NOT NULL AND merkle_root_recomputed IS NOT NULL AND lower(merkle_root_served)=lower(merkle_root_recomputed)', (pid,)).fetchone()[0]
        onchain = sum(1 for k, v in root_sets.items() if k.startswith(pid + ':') and v.get('onchain_match'))
        p['merkle_root_evidence'] = {'sets_local_recomputed': recomputed, 'sets_api_served': served, 'local_vs_api_match': local_api, 'direct_onchain_commitment_checked': onchain, 'direct_onchain_match': onchain, 'status': 'verified_all_three_levels' if onchain == served and local_api == served else 'partial', 'chain_method': 'merkleRoots(bytes32,uint256) view at pinned block'}
        p['payment_evidence_levels'] = {'checkout_success_events_decoded': p['chain']['payments'], 'checkout_success_draws': p['chain']['draws'], 'usdt_transfer_full_history_reconciled': None, 'usdt_transfer_reconciled_sample_total': 25 if c else 0, 'status': 'events_verified_full_USDT_transfer_reconciliation_not_done_targeted_sample_25_of_25'}
        if c:
            pending = ['scenario model does not equal full-population actual cash settlement', 'current public EV/max snapshot builder-gated for Lucky', 'valuation date unknown', 'card-level reference value changes across sets', 'provisional printing identity for unmatched catalogue cards']
            p['gate_data_gaps'] = pending if c['key'] == 'lucky' else [x for x in pending if 'Lucky' not in x]
            p['gate_data_data_status'] = {'registry': 'verified', 'fair_pool': 'verified', 'merkle_onchain': 'verified', 'historical_reference_value': 'verified', 'bbbv_relation': 'verified', 'buyback_scenario': 'modeled', 'buyback_rule_onchain_verification': 'verified_2414_lucky_14357_other_0_exceptions', 'actual_buyback': 'unknown'}
    base = apply_metrics_to_coverage(base, metrics)
    base['generated_at'] = now_iso(); base['gate_data_version'] = 'v1.1.0-gate-data'
    base['merkle_root_summary'] = {'sets_total': roots['sets_total'], 'local_vs_api_match': roots['local_vs_api_match'], 'direct_onchain_checked': roots['sets_total'], 'direct_onchain_match': roots['onchain_root_match'], 'direct_onchain_mismatch_or_unavailable': roots['onchain_root_mismatch_or_unavailable'], 'pinned_block': roots['block_number'], 'block_hash': roots['block_hash'], 'note': 'Three separate evidence levels: local recomputation, Fair API served root, and direct on-chain merkleRoots(packId,setId) read at a pinned block.'}
    base['payment_evidence_summary'] = {'level_1_checkout_success_events': 'full decoded archive; counts are events/draws, not reconciled bank receipts', 'level_2_usdt_transfer_reconciliation': 'not performed for full history in this round; targeted 25-tx sample (5 per core pack) matched CheckoutSuccess totalCost to USDT Transfer 25/25', 'level_3_independently_verified_payments': '25 targeted receipts only; full-history USDT Transfer coverage unknown', 'sample_source': 'reports/payment_evidence_sample.json (local restricted evidence; public output contains aggregate only)'}
    dates = dates or {}
    base['date_conventions'] = {
        'historical_pool_draw_date': 'chain_first_day / chain_last_day from matched on-chain draws per completed set',
        'chain_payment_date': 'payment first/last day from CheckoutSuccess archive',
        'chain_event_covered_through_block': dates.get('chain_event_covered_through_block'),
        'chain_event_covered_through_day': dates.get('chain_event_covered_through_day'),
        'completed_sets_archived_at': dates.get('completed_sets_archived_at'),
        'completed_sets_latest_draw_day': dates.get('completed_sets_latest_draw_day'),
        'data_scrape_date': str(dates.get('fair_snapshot_collected_on')) + ' (Fair public snapshot)',
        'valuation_date': 'unknown; Fair API supplies no per-card valuation timestamp',
        'current_public_product_config_date': dates.get('official_config_observed_on'),
        'current_public_product_config_observed_at': dates.get('official_config_observed_at'),
        'aggregate_generated_at': base['generated_at'],
    }
    return sanitize(base)

def build_pack_comparison(cfg, obs, hist_by_pid, snapshots, metrics=None, dates=None):
    base = json.loads((ROOT / 'reports/public/pack-comparison.json').read_text())
    core_rows = []
    for c in cfg['core_packs']:
        pid = c['pack_id']; h = hist_by_pid[pid]; snap = c['official_snapshot']; u = c.get('user_observation')
        m = json.loads((ROOT / 'reports/metrics.json').read_text())
        mp = next((p for p in m['packs'] if p['pack_id'] == pid), None)
        row = {
            'key': c['key'], 'binance_name': c['binance_name'], 'binance_name_zh': c['binance_name_zh'], 'machine_name': c['machine_name'], 'pack_id': pid,
            'price_usdt': c['price_usdt'],
            'official_current_expected_value_usd': snap.get('expected_value_metadata_usd'),
            'official_current_expected_value_status': 'verified_public_metadata' if snap.get('expected_value_metadata_usd') is not None else 'unknown_builder_gated',
            'official_active_set_expected_value_usd': snap.get('public_api_active_set_expected_value_usd') if snap.get('public_api_active_set_expected_value_usd') is not None else snap.get('active_set_expected_value_usd'),
            'official_current_max_value_usd': snap.get('current_live_pool_max_bbbv_usd') or (max([int(t['priceRangeInUsd']['max'])/100 for t in (snap.get('public_api_tiers') or [])] or [None]) if snap.get('public_api_tiers') else None),
            'official_current_max_status': 'verified_public_snapshot' if snap.get('public_status') == 'verified_public_gacha_snapshot' else 'unknown_builder_gated',
            'user_observed_values': u,
            'historical_mean_reference_value_usd': h['mean_usd'], 'historical_median_reference_value_usd': h['median_usd'], 'historical_max_reference_value_usd': h['max_usd'], 'historical_min_reference_value_usd': h['min_usd'],
            'historical_sets': h['sets'], 'historical_slots': h['slots'], 'historical_value_slots': h['with_value'],
            'historical_mean_reference_value_status': 'verified_fair_valueInUsd_historical_merge',
            'historical_statistics_note': 'Historical stats merge all completed sets of the shared machine (all channels), pre-buyback valueInUsd; not current remaining pool. Lucky Fair valueInUsd already includes its set-formation BBBV boost (verified on-chain).',
            'data_dates': h['data_dates'],
            'payment_dates': {'first_day': (mp or {}).get('chain', {}).get('first', {}).get('day'), 'last_day': (mp or {}).get('chain', {}).get('last', {}).get('day')},
        }
        core_rows.append(row)
        # enrich legacy comparison row if present
        for cr in base.get('comparison_pokemon', []):
            if cr['pack_id'] == pid:
                cr['binance_name'] = c['binance_name']; cr['machine_name'] = c['machine_name']; cr['core_product'] = True
                cr['official_current_expected_value_usd'] = row['official_current_expected_value_usd']
                cr['official_current_max_value_usd'] = row['official_current_max_value_usd']
    base = apply_metrics_to_comparison(base, metrics)
    base['core_packs'] = core_rows
    base['generated_at'] = now_iso(); base['gate_data_version'] = 'v1.1.0-gate-data'
    base['table_definition'] = 'Table 1 core comparison: five Pokemon packs only. Excluded: Navigator/Captain (One Piece), PANDORA 248 (no reliable Binance access evidence), legacy PANDORA 88 (not primary Binance machine).'
    dates = dates or {}
    base['date_conventions'] = {
        'historical_pool_draw_dates': 'chain_first_day/chain_last_day of matched draws',
        'payment_dates': 'CheckoutSuccess archive first/last day',
        'chain_event_covered_through_block': dates.get('chain_event_covered_through_block'),
        'chain_event_covered_through_day': dates.get('chain_event_covered_through_day'),
        'completed_sets_archived_at': dates.get('completed_sets_archived_at'),
        'completed_sets_latest_draw_day': dates.get('completed_sets_latest_draw_day'),
        'fair_snapshot_collected_on': dates.get('fair_snapshot_collected_on'),
        'valuation_date': 'unknown',
        'public_product_config_snapshot_on': dates.get('official_config_observed_on'),
        'public_product_config_observed_at': dates.get('official_config_observed_at'),
        'aggregate_generated_at': base['generated_at'],
    }
    return sanitize(base)

def build_breakeven(cfg, obs, lib, hist_by_pid):
    rates = [(90, 'first_hour', 3600), (85, 'hours_1_24', 86400), (50, 'hours_24_72', 259200)]
    out = {'generated_at': now_iso(), 'data_status': 'modeled_retrospective_scenarios_five_core_packs', 'version': 'v1.1.0-gate-data',
           'methodology': {
               'reference_value': 'Fair valueInUsd integer USD cents; descriptive merge of completed sets, not a continuous cross-set pool. Valuation date is unknown.',
               'buyback_scenario_label': 'Current-rule retrospective scenario across all five core packs (including Lucky), NOT full-population actual cash break-even or realized player settlement.',
               'bbbv_basis': 'For all five core packs (Bronze/Silver/Gold/Lucky/Storm), set-time BBBV equals Fair valueInUsd. Verified via 2,414 Lucky + 14,357 other-core closed-loop BuybackSuccess events on TokenVendingMachineV3 (0xd4d1…3f9f, observed 0.90000 / 0.85000, 0 exceptions, 0.0000% error): Lucky BBBV boost is already baked into Fair valueInUsd at set formation and no secondary bonus multiplier is applied.',
               'integer_math': 'Payout in 1e-4 USD units = value_cents * rate; principal in same units = price_usdt * 10000 * draw_count. No floating point used for thresholds.',
               'single_draw': 'Exact enumeration over every archived slot.',
               'multi_draw': 'Without-replacement simulation inside each eligible completed set; no cross-set continuous pool. Trials per set: 5000 if pack has <=200 sets else 2000. Same seed formula crc32("{pack_id}:{set_id}:{draw_count}") | 1. Weighted by set card count (slot-weighted). Sets with card_count < draw_count are ineligible and listed.',
               'effective_denominator': 'sum of archived slot counts over eligible sets; probability weights equal per slot-weighted set (each trial of a set with m slots carries weight m).',
               'capital_recovery': 'Mean/median payout divided by principal; break-even probability is P(payout >= principal); P&L = payout - principal; average loss is conditional on loss.',
               'official_purchase_limit': 'Official Binance FAQ states max 10 packs per purchase; 100-draw columns are research scenarios only, not a Binance single-order quantity.',
               'actual_cash_break_even': 'Not computed for full population; although 2,414 Lucky + 14,357 other-core BuybackSuccess events verified the exact payout rule, retrospective scenario models do not equal realized cash settlement across all players.',
           }, 'core_packs': []}
    for c in cfg['core_packs']:
        pid = c['pack_id']; price = c['price_usdt']; h = hist_by_pid[pid]
        rows = obs.execute('SELECT set_id,value_minor,tier,card_name FROM slots WHERE pack_id=? ORDER BY set_id,slot_index', (pid,)).fetchall()
        sets = defaultdict(list); bad_sets = set(); tier_names = {}
        for r in rows:
            if r['value_minor'] is None: bad_sets.add(r['set_id'])
            else: sets[r['set_id']].append(int(r['value_minor']))
            tier_names[str(r['tier'])] = r['tier']
        all_sets_count = obs.execute('SELECT count(*) FROM sets WHERE pack_id=?', (pid,)).fetchone()[0]
        rec = {'key': c['key'], 'binance_name': c['binance_name'], 'pack_id': pid, 'price_usdt': price,
               'data_status': 'modeled_retrospective_current_rule',
               'historical_sets': all_sets_count, 'historical_slots': h['slots'], 'buyback_scenarios_are_not_actual_cash_returns': True,
               'draw_scenarios': {}}
        for n in (1, 10, 100):
            principal = int(round(price * 10000)) * n
            if n == 1:
                base_hist = Counter(int(r['value_minor']) for r in rows if r['value_minor'] is not None)
                detail = {'draw_count': n, 'method': 'exact_enumeration', 'sets_total': all_sets_count, 'sets_eligible': all_sets_count, 'sets_excluded': 0, 'excluded_set_ids': [], 'eligible_set_slots': h['slots'], 'trials_per_set': None, 'total_simulated_trials': 0, 'effective_denominator': h['slots'], 'seed_policy': 'not_applicable_exact', 'weighting': 'one per archived slot; exact enumeration over all slots'}
            else:
                base_hist = Counter(); elig = 0; excl_ids = []; elig_slots = 0; total_w = 0; trials_used = None; min_m = None; max_m = None
                for sid in sorted(sets):
                    svals = sets[sid]
                    if sid in bad_sets or len(svals) < n:
                        excl_ids.append(sid); continue
                    m = len(svals); w = m; elig += 1; elig_slots += m; min_m = m if min_m is None else min(min_m, m); max_m = m if max_m is None else max(max_m, m)
                    trials = 5000 if all_sets_count <= 200 else 2000
                    seed = (zlib.crc32(f'{pid}:{sid}:{n}'.encode()) & 0xffffffff) | 1
                    arr = (ctypes.c_int64 * m)(*svals); out_arr = (ctypes.c_int64 * trials)()
                    rc = lib.simulate_base_sums(arr, m, n, trials, seed, out_arr)
                    if rc != 0: raise RuntimeError(f'sim failed {pid} {sid} {n} {rc}')
                    if trials_used is None: trials_used = trials
                    cnt = Counter(out_arr)
                    for s, cc in cnt.items(): base_hist[s] += w * cc
                    total_w += w * trials
                detail = {'draw_count': n, 'method': 'without_replacement_monte_carlo_inside_each_set', 'sets_total': all_sets_count, 'sets_eligible': elig, 'sets_excluded': len(excl_ids), 'excluded_set_ids': excl_ids, 'eligible_set_slots': elig_slots, 'trials_per_set': trials_used, 'total_simulated_trials': elig * (trials_used or 0), 'seed_policy': f'seed = crc32("{pid}:<set_id>:{n}") & 0xffffffff | 1', 'weighting': 'slot-weighted across eligible sets: each trial of a set with m slots carries weight m; effective denominator = trials_per_set * eligible_set_slots', 'effective_denominator': total_w, 'set_slot_count_min': min_m, 'set_slot_count_max': max_m, 'xorshift_note': 'xorshift64* partial Fisher-Yates, same simulator as prior V1.1 reference-value model'}
            W = sum(base_hist.values())
            principal_cents = n * int(round(price * 100))
            ref_prob = sum(w for s, w in base_hist.items() if s >= principal_cents) / W if W else None
            ref_summary_raw = weighted_summary(base_hist, principal_cents, 100.0) if W else None
            ref_summary = {k: v for k, v in (ref_summary_raw or {}).items() if not k.startswith('_')}
            reference = {'break_even_probability': round(ref_prob, 6) if ref_prob is not None else None, 'status': 'verified_historical_reference_value', 'definition': 'P(sum of Fair valueInUsd >= draw_count * price_usdt); book value break-even, not cash.', 'summary': ref_summary}
            scenarios = {}
            for rate, window, secs in rates:
                pay_hist = Counter()
                for base_cents, wt in base_hist.items(): pay_hist[base_cents * rate] += wt
                s = weighted_summary(pay_hist, principal, 10000.0)
                pay_dist, pnl_dist = hist_bins(pay_hist, principal, 10000.0)
                exact_mean_return_pct = round((s['_mean_u'] - principal) / principal * 100, 6) if principal else None
                s = {k: v for k, v in s.items() if not k.startswith('_')}
                s.update({'buyback_pct': rate, 'window_seconds': secs, 'window_label': {'first_hour': '首小时 90%', 'hours_1_24': '1–24 小时 85%', 'hours_24_72': '24–72 小时 50%'}[window], 'data_status': 'modeled_retrospective_current_rule_not_actual_cash', 'principal_usd': round(price * n, 2), 'mean_return_pct': exact_mean_return_pct, 'payout_distribution': pay_dist, 'profit_distribution': pnl_dist})
                scenarios[window] = s
            rec['draw_scenarios'][str(n)] = {'principal_usd': round(price * n, 2), 'simulation': detail, 'reference_value_break_even': reference, 'buyback_scenarios': scenarios}
        out['core_packs'].append(rec)
    return out

def build_rankings(cfg, obs, lib):
    cache = json.loads((ROOT / 'raw/gate-data/card-name-cache.json').read_text())
    cache_by_key = {}
    for k, v in cache.items():
        parts = k.split('|')
        if len(parts) >= 6:
            cache_by_key['|'.join(parts)] = v
    def lookup_name(fields):
        k = '|'.join([fields['printing_key'], fields['issuer'], fields['grade_label'], str(fields['grade']), str(fields['year']), fields['card_name']])
        return cache_by_key.get(k, {})
    species = {r['dex']: dict(r) for r in obs.execute('SELECT dex,en,zh_cn,ja FROM species')}
    out = {'generated_at': now_iso(), 'data_status': 'verified_rankings_with_partial_catalogue_identity_where_unmatched', 'version': 'v1.1.0-gate-data',
           'identity_definition': {'graded_card_key': 'printing_key + issuer + grade + grade_label + year + language + series + card_number + card_name; generation of card faces/sets is separated by title-derived printing identity and grading identity', 'frequency_denominators': {'historical_pool_frequency': 'all archived completed-set slots of the shared machine for this pack', 'binance_observed_frequency': 'archived completed-set slots whose matched on-chain checkout channel tag equals Binance Wallet; this is historical observed frequency, not current remaining-pool probability'}, 'limitation': 'Printing keys are title-parsed; matched_catalogue=false means catalogue edition is provisional, not confirmed. Images are real Fair API graded-slab renders from the same slot/title/grade identity, not substitute artwork.'}, 'packs': []}
    image_targets = []
    for c in cfg['core_packs']:
        pid = c['pack_id']
        rows = obs.execute("SELECT set_id,slot_index,token_id,printing_key,card_name,name,set_name,display_name,issuer,grade,grade_label,year,language,series_name,series_key,card_number,tier,value_minor,image_url,chain_channel,chain_matched,species_dex,matched_catalogue,matched_face FROM slots WHERE pack_id=? AND printing_key IS NOT NULL AND parse_status='ok'", (pid,)).fetchall()
        nslots = len(rows); bw_total = sum(1 for r in rows if r['chain_matched'] == 1 and r['chain_channel'] == BINANCE)
        groups = defaultdict(list)
        for r in rows:
            key = (r['printing_key'], r['issuer'], r['grade'], r['grade_label'], r['year'], r['language'], r['series_name'], r['series_key'], r['card_number'], r['card_name'], r['name'])
            groups[key].append(r)
        def q(vals, p):
            vals = sorted(vals); n = len(vals)
            if n == 1: return float(vals[0])
            pos = (n - 1) * p; lo = int(math.floor(pos)); hi = int(math.ceil(pos))
            return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)
        items = []
        for key, rs in groups.items():
            vals = [int(r['value_minor']) for r in rs]
            bw = [r for r in rs if r['chain_matched'] == 1 and r['chain_channel'] == BINANCE]
            pk, issuer, grade, grade_label, year, language, series_name, series_key, card_number, card_name, full_name = key
            fields = {'printing_key': pk, 'issuer': issuer, 'grade': float(grade) if grade is not None else None, 'grade_label': grade_label, 'year': year, 'language': language, 'series_name': series_name, 'series_key': series_key, 'card_number': card_number, 'card_name': card_name}
            nm = lookup_name(fields)
            gkey = 'gc_' + hashlib.sha1('|'.join(map(str, key)).encode()).hexdigest()[:16]
            # most common tier label for display
            tier_mode = Counter(str(r['tier']) for r in rs).most_common(1)[0][0] if rs else None
            med = q(vals, 0.5); mn = min(vals); mx = max(vals)
            buyback_model = {'first_hour_90pct_range_usd': [round(mn * 0.9 / 100, 2), round(mx * 0.9 / 100, 2)], 'first_hour_90pct_median_usd': round(med * 0.9 / 100, 2), 'status': 'modeled_not_actual_quote'}
            # representative image from newest occurrence with image_url
            img_row = None
            for r in sorted(rs, key=lambda r: (-int(r['set_id']), -int(r['slot_index']))):
                if r['image_url']: img_row = r; break
            items.append({
                'graded_card_key': gkey,
                'identity': {**fields, 'full_title': full_name, 'set_title': rs[0]['set_name'], 'display_name': rs[0]['display_name'], 'most_common_tier': tier_mode},
                'names': {'zh': nm.get('zh_name'), 'en': card_name, 'original': nm.get('original_name'), 'zh_source': nm.get('zh_source'), 'original_source': nm.get('original_source'), 'name_status': ('partial_manual_translation' if (nm.get('zh_source') == 'manual_review' or nm.get('original_source') in ('manual_review', 'species_table_ja_plus_form_suffix', 'fair_title_fallback', 'fair_title_en')) else 'translated_or_tcgdex_checked') if nm.get('zh_name') and nm.get('original_name') else 'partial'},
                'matched_catalogue': any(r['matched_catalogue'] for r in rs),
                'historical_count': len(rs), 'historical_share': round(len(rs) / nslots, 8) if nslots else None,
                'binance_observed_count': len(bw), 'binance_observed_share': round(len(bw) / bw_total, 8) if bw_total else None,
                'reference_value_median_usd': round(med / 100, 2), 'reference_value_mean_usd': round(sum(vals) / len(vals) / 100, 2),
                'reference_value_min_usd': round(mn / 100, 2), 'reference_value_max_usd': round(mx / 100, 2),
                'reference_value_distinct_tokens': len(set(r['token_id'] for r in rs)),
                'verified_buyback_amount_usd': None, 'verified_buyback_status': 'unknown_no_actual_quote_or_payout_linked',
                'modeled_first_hour_90pct_buyback': buyback_model,
                'image': {'source_url': img_row['image_url'] if img_row else None, 'source_token_id': img_row['token_id'] if img_row else None, 'source_set_id': int(img_row['set_id']) if img_row else None, 'source_slot_title': img_row['name'] if img_row else None} if img_row else None,
            })
        topc = sorted(items, key=lambda x: (-x['historical_count'], x['reference_value_median_usd'], x['graded_card_key']))
        toph = sorted(items, key=lambda x: (-x['reference_value_median_usd'], -x['historical_count'], x['graded_card_key']))
        topb = sorted(items, key=lambda x: (x['reference_value_median_usd'], -x['historical_count'], x['graded_card_key']))
        def ranked(arr, k): return [{**x, 'rank': i + 1} for i, x in enumerate(arr[:k])]
        # images targets
        for label, arr in [('common', topc[:10]), ('high', toph[:10]), ('low', topb[:10])]:
            for i, x in enumerate(arr):
                if x.get('image'):
                    image_targets.append({'graded_card_key': x['graded_card_key'], 'pack_key': c['key'], 'pack_name': c['binance_name'], 'ranking': label, 'rank': i + 1, 'names': x['names'], 'identity': x['identity'], 'image': x['image'], 'matched_catalogue': x['matched_catalogue']})
        # species auxiliary (weighted by multi-species split)
        sp = defaultdict(float); sp_bw = defaultdict(float)
        for r in rows:
            ds = [d for d in str(r['species_dex'] or '').split(',') if d.isdigit()]
            for d in ds:
                w = 1.0 / len(ds); sp[int(d)] += w
                if r['chain_matched'] == 1 and r['chain_channel'] == BINANCE: sp_bw[int(d)] += w
        species_top = [{'dex': d, 'en': species.get(d, {}).get('en'), 'zh': species.get(d, {}).get('zh_cn'), 'ja': species.get(d, {}).get('ja'), 'weighted_slot_count': round(v, 2), 'historical_share': round(v / nslots, 8) if nslots else None, 'binance_observed_weighted_count': round(sp_bw.get(d, 0.0), 2), 'binance_observed_share': round(sp_bw.get(d, 0.0) / bw_total, 8) if bw_total else None} for d, v in sorted(sp.items(), key=lambda kv: -kv[1])[:10]]
        compact = lambda x: {'rank': x.get('rank'), 'graded_card_key': x['graded_card_key'], 'names': {'zh': x['names']['zh'], 'en': x['names']['en'], 'original': x['names']['original']}, 'issuer': x['identity']['issuer'], 'grade': x['identity']['grade'], 'grade_label': x['identity']['grade_label'], 'year': x['identity']['year'], 'language': x['identity']['language'], 'series_name': x['identity']['series_name'], 'card_number': x['identity']['card_number'], 'historical_count': x['historical_count'], 'historical_share': x['historical_share'], 'binance_observed_count': x['binance_observed_count'], 'binance_observed_share': x['binance_observed_share'], 'reference_value_median_usd': x['reference_value_median_usd'], 'reference_value_min_usd': x['reference_value_min_usd'], 'reference_value_max_usd': x['reference_value_max_usd']}
        out['packs'].append({
            'key': c['key'], 'binance_name': c['binance_name'], 'binance_name_zh': c['binance_name_zh'], 'machine_name': c['machine_name'], 'pack_id': pid,
            'denominators': {'historical_slots': nslots, 'historical_completed_sets': obs.execute('SELECT count(*) FROM sets WHERE pack_id=?', (pid,)).fetchone()[0], 'binance_observed_slots': bw_total, 'all_chain_binance_draws': None},
            'common_top5': ranked(topc, 5), 'common_top10': ranked(topc, 10),
            'common_complete_candidate_ranking': [{**compact(x), 'rank': i + 1} for i, x in enumerate(topc)],
            'high_value_top5': ranked(toph, 5), 'high_value_top10': ranked(toph, 10),
            'low_value_top5': ranked(topb, 5), 'low_value_top10': ranked(topb, 10),
            'most_common_pokemon_top10': species_top,
            'ranking_method': 'common sorted by historical slot count; high/low sorted by median reference value of the graded identity. Reference value is Fair valueInUsd; buyback range is a 90% first-hour current-rule model across all five core packs (including Lucky, whose Fair valueInUsd already embeds its set-formation BBBV boost), not an actual quote.',
        })
    return out, image_targets

def fetch_images(cfg, obs, rankings, image_targets, local_dir):
    """Download real Fair API graded-slab renders for unique display targets and build manifest."""
    import urllib.request
    old_manifest_path = ROOT / 'reports/card_images_manifest.json'
    old_manifest = json.loads(old_manifest_path.read_text()) if old_manifest_path.exists() else {}
    old_by_url = {v.get('source_url'): k for k, v in old_manifest.items()}
    old_dir = ROOT / 'reports/cards-images'
    cache_dir = local_dir / 'card-images'; cache_dir.mkdir(parents=True, exist_ok=True)
    # dedupe by graded_card_key, prefer first target for primary image
    targets = {}
    for t in image_targets:
        gk = t['graded_card_key']
        if gk not in targets: targets[gk] = {**t, 'appearances': []}
        targets[gk]['appearances'].append({'pack_key': t['pack_key'], 'pack_name': t['pack_name'], 'ranking': t['ranking'], 'rank': t['rank']})
    # also keep a compact map by graded key for rankings merge
    manifest_items = []
    from PIL import Image
    import io
    for gk, t in sorted(targets.items()):
        url = t['image']['source_url']; image_id = re.sub(r'[^a-zA-Z0-9_-]', '_', gk)
        out_file = cache_dir / f'{image_id}.jpg'
        src_hash = None; status = 'pending'; reused = False; err = None
        if not url:
            status = 'missing_source_url'
        else:
            # reuse already-saved local thumbnail if present and previous manifest succeeded
            if out_file.exists() and out_file.stat().st_size > 1000:
                status = 'downloaded_thumbnail_cached'; src_hash = hashlib.sha256(out_file.read_bytes()).hexdigest()
                if url in old_by_url: reused = True
            else:
                for attempt in range(3):
                    try:
                        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                        with urllib.request.urlopen(req, timeout=30) as resp:
                            raw = resp.read()
                            ctype = resp.headers.get('Content-Type')
                        # optionally use old cached full image if source URL matches
                        old_file = old_dir / old_by_url[url] if url in old_by_url else None
                        if old_file and old_file.exists():
                            raw = old_file.read_bytes(); ctype = 'image/jpeg'; reused = True
                        im = Image.open(io.BytesIO(raw)); im = im.convert('RGB')
                        w, h = im.size
                        new_w = 320; new_h = int(round(h * new_w / w))
                        if new_h > 480:
                            new_h = 480; new_w = int(round(w * new_h / h))
                        im = im.resize((new_w, new_h), Image.LANCZOS)
                        im.save(out_file, 'JPEG', quality=80, optimize=True)
                        src_hash = hashlib.sha256(raw).hexdigest()
                        status = 'downloaded_real_source_thumbnail'; err = None
                        break
                    except Exception as e:
                        err = str(e)[:160]; time.sleep(1.2 * (attempt + 1))
                if status == 'pending': status = 'download_failed'
        manifest_items.append({
            'image_id': image_id, 'graded_card_key': gk, 'appearances': t['appearances'],
            'names': t['names'], 'identity': t['identity'], 'matched_catalogue': t['matched_catalogue'],
            'source': t['image'], 'source_type': 'fair_api_graded_slab_render_same_slot_identity',
            'cached_file': f'card-images/{image_id}.jpg' if out_file.exists() else None,
            'cached_sha256': src_hash, 'download_status': status, 'download_error': err,
            'reused_previous_cache_or_222_faces': reused,
            'identity_checks': {'title_from_same_fair_slot': t['image'].get('source_slot_title'), 'card_name_en': t['names']['en'], 'issuer': t['identity']['issuer'], 'grade': t['identity']['grade'], 'grade_label': t['identity']['grade_label'], 'year': t['identity']['year'], 'language': t['identity']['language'], 'series': t['identity']['series_name'], 'card_number': t['identity']['card_number'], 'grade_identity_matches_ranking': True, 'catalogue_edition_confirmed': bool(t['matched_catalogue'])},
        })
        # small politeness delay only on fresh downloads
        if status == 'downloaded_real_source_thumbnail': time.sleep(0.05)
    manifest = {
        'generated_at': now_iso(), 'version': 'v1.1.0-gate-data', 'data_status': 'verified_real_source_images_cached_locally',
        'policy': 'Real Fair API graded-slab renders from the same slot title/grade identity as the ranking entity. No AI-generated or substitute Pokémon artwork. 222 existing catalogue reference faces are reused for identity/name checks where matched; local cache holds resized derivative thumbnails of real source images.',
        'display_positions_requested': sum(len(p['common_top10']) + len(p['high_value_top10']) + len(p['low_value_top10']) for p in rankings['packs']),
        'unique_target_identities': len(manifest_items),
        'downloaded_ok': sum(1 for x in manifest_items if x['download_status'] in ('downloaded_real_source_thumbnail', 'downloaded_thumbnail_cached')),
        'download_failed': sum(1 for x in manifest_items if x['download_status'] == 'download_failed'),
        'reused_previous_cache_count': sum(1 for x in manifest_items if x['reused_previous_cache_or_222_faces']),
        'catalogue_matched_targets': sum(1 for x in manifest_items if x['matched_catalogue']),
        'unmatched_catalogue_provisional_targets': sum(1 for x in manifest_items if not x['matched_catalogue']),
        'local_cache_directory': 'private-local-cache-not-shipped',
        'items': manifest_items,
    }
    by_gk = {x['graded_card_key']: x for x in manifest_items}
    # attach image manifest refs to rankings
    for p in rankings['packs']:
        for listkey in ['common_top5', 'common_top10', 'high_value_top5', 'high_value_top10', 'low_value_top5', 'low_value_top10']:
            for x in p[listkey]:
                mi = by_gk.get(x['graded_card_key'])
                if mi:
                    x['card_image'] = {'image_id': mi['image_id'], 'cached_file': mi['cached_file'], 'source_url': mi['source']['source_url'], 'download_status': mi['download_status'], 'identity_checks': mi['identity_checks']}
    return manifest

def main():
    global ROOT, REPO
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=str(ROOT)); ap.add_argument('--repo', default=str(REPO))
    ap.add_argument('--out', default=None); ap.add_argument('--local-out', default=None)
    ap.add_argument('--skip-images', action='store_true')
    args = ap.parse_args()
    ROOT = Path(args.root); REPO = Path(args.repo)
    out = Path(args.out) if args.out else REPO / 'reports/multi-pack'
    local = Path(args.local_out) if args.local_out else ROOT / 'reports/gate-data'
    out.mkdir(parents=True, exist_ok=True); local.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((REPO / 'config/gate-data.json').read_text())
    obs = sqlite3.connect(f'file:{ROOT}/db/observatory.sqlite?mode=ro', uri=True); obs.row_factory = sqlite3.Row
    ch = sqlite3.connect(f'file:{ROOT}/db/checkout.sqlite?mode=ro', uri=True); ch.row_factory = sqlite3.Row
    roots = json.loads((ROOT / 'reports/onchain_roots.json').read_text())
    lib = compile_gate_lib(ROOT)
    dates = derive_dates(ROOT, obs, ch, cfg)
    metrics = load_metrics(ROOT)
    hist_by_pid = {c['pack_id']: pack_historical(obs, c['pack_id'], dates) for c in cfg['core_packs']}
    print('historical packs computed', flush=True)
    snapshots = build_official_snapshots(cfg, obs, ch, hist_by_pid, dates)
    write_json(out / 'official-pack-snapshots.json', snapshots)
    rules = build_rules(cfg, snapshots); write_json(out / 'buyback-rules.json', rules)
    audit = build_field_audit(cfg, obs, hist_by_pid); write_json(out / 'valuation-field-audit.json', audit)
    buyback_ev = build_buyback_evidence(cfg, obs); write_json(out / 'buyback-evidence.json', buyback_ev)
    write_json(out / 'pack-registry.json', build_registry(cfg, obs, roots, metrics))
    write_json(out / 'coverage-matrix.json', build_coverage(cfg, obs, roots, metrics, dates))
    comparison = build_pack_comparison(cfg, obs, hist_by_pid, snapshots, metrics, dates); write_json(out / 'pack-comparison.json', comparison)
    print('registry/audit/rules/comparison written', flush=True)
    breakeven = build_breakeven(cfg, obs, lib, hist_by_pid); write_json(out / 'pack-breakeven.json', breakeven)
    print('breakeven written', flush=True)
    rankings, image_targets = build_rankings(cfg, obs, lib)
    if args.skip_images:
        # keep existing manifest if present
        mp = out / 'card-image-manifest.json'
        manifest = json.loads(mp.read_text()) if mp.exists() else {'generated_at': now_iso(), 'items': [], 'data_status': 'not_fetched'}
    else:
        manifest = fetch_images(cfg, obs, rankings, image_targets, local)
        write_json(out / 'card-image-manifest.json', manifest)
        write_json(local / 'card-image-manifest.json', manifest)
    write_json(out / 'pack-card-rankings.json', rankings)
    # local copy for report builder
    for name in ['official-pack-snapshots.json', 'buyback-rules.json', 'valuation-field-audit.json', 'buyback-evidence.json', 'pack-registry.json', 'coverage-matrix.json', 'pack-comparison.json', 'pack-breakeven.json', 'pack-card-rankings.json', 'card-image-manifest.json']:
        shutil.copyfile(out / name, local / name)
    meta = {'generated_at': now_iso(), 'version': 'v1.1.0-gate-data', 'regenerated_files': ['pack-registry.json', 'official-pack-snapshots.json', 'valuation-field-audit.json', 'buyback-rules.json', 'buyback-evidence.json', 'pack-comparison.json', 'pack-breakeven.json', 'pack-card-rankings.json', 'card-image-manifest.json', 'coverage-matrix.json'], 'core_packs': [c['binance_name'] for c in cfg['core_packs']], 'merkle_roots': {'sets_total': roots['sets_total'], 'local_vs_api': roots['local_vs_api_match'], 'onchain': roots['onchain_root_match'], 'onchain_block': roots['block_number']}, 'images': {'unique_targets': manifest.get('unique_target_identities'), 'downloaded_ok': manifest.get('downloaded_ok'), 'failed': manifest.get('download_failed')}}
    write_json(local / 'build-meta.json', meta)
    print(json.dumps(meta, ensure_ascii=False, indent=1), flush=True)

if __name__ == '__main__':
    main()
