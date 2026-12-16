#!/usr/bin/env python3
"""Compute per-pack coverage, value, probability, breakeven and cross-pack metrics."""
import argparse, bisect, ctypes, json, math, os, random, re, sqlite3, statistics, time, zlib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get('MULTI_PACK_ROOT', '/home/alex/slowmoonship/TCGCard/multi-pack-evidence'))
PROXY = '0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f'
NFT = '0xf8646a3ca093e97bb404c3b25e675c0394dd5b30'
BINANCE_CHANNEL = '0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501'
CHANNEL_LABELS = {
    BINANCE_CHANNEL: 'Binance Wallet',
    '0x0000000000000000000000000000000000000000000000000000000000000000': 'Unattributed tag 0x00…00',
    '0x0000000000000000000000000000000000000000000000000000000000000001': 'Unattributed tag 0x00…01',
    '0x39d376db07a68fbc2ebdd7001dd76c0c6c88b0a0f086f19308c293bb0e38e496': 'Non-BW tag 0x39d3…e496',
}
_libsim = ctypes.CDLL(str(Path(__file__).resolve().parent / 'libsim.so'))
_libsim.simulate_hits.argtypes = [ctypes.POINTER(ctypes.c_int64), ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_int64]
_libsim.simulate_hits.restype = ctypes.c_double

def iso_now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def wei_to_usdt(w): return int(w) / 1e18
def cents_to_usd(c): return None if c is None else c / 100.0

def quantile(sorted_vals, q):
    n = len(sorted_vals)
    if n == 0: return None
    if n == 1: return float(sorted_vals[0])
    pos = (n - 1) * q
    lo = int(math.floor(pos)); hi = int(math.ceil(pos)); frac = pos - lo
    return float(sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=str(ROOT))
    args = ap.parse_args()
    root = Path(args.root)
    obs = sqlite3.connect(f'file:{root}/db/observatory.sqlite?mode=ro', uri=True)
    obs.row_factory = sqlite3.Row
    ch = sqlite3.connect(f'file:{root}/db/checkout.sqlite?mode=ro', uri=True)
    ch.row_factory = sqlite3.Row
    curated = {p['pack_id'].lower(): p for p in json.loads((root/'raw/pack-registry-curated.json').read_text())['packs']}

    # day boundaries
    boundaries = sorted(ch.execute('SELECT day, first_block FROM day_boundaries').fetchall(), key=lambda r: r['day'])
    bdays = [r['day'] for r in boundaries]; bblocks = [r['first_block'] for r in boundaries]
    def block_day(bn):
        if bn is None or not bblocks: return None
        i = bisect.bisect_right(bblocks, bn) - 1
        return bdays[i] if i >= 0 else None
    block_time_cache = {r['block']: r['ts'] for r in ch.execute('SELECT block, ts FROM block_time_cache')} if ch.execute("SELECT 1 FROM sqlite_master WHERE name='block_time_cache'").fetchone() else {}
    def block_iso(bn):
        if bn is None: return None
        if bn in block_time_cache:
            return datetime.fromtimestamp(block_time_cache[bn], timezone.utc).isoformat(timespec='seconds')
        return None
    # counters
    counters = {}
    try:
        for r in ch.execute('SELECT pack_id, next_checkout_id, block, block_hash, queried_at FROM pack_counters'):
            counters[r['pack_id'].lower()] = dict(next_checkout_id=r['next_checkout_id'], block=r['block'], block_hash=r['block_hash'], queried_at=r['queried_at'])
    except Exception: pass

    # chain coverage checkpoint from the incremental RPC archive state
    rpc_state_path = root / 'raw/chain/rpc-state.json'
    rpc_state = json.loads(rpc_state_path.read_text()) if rpc_state_path.exists() else {}
    scan_covered_to = rpc_state.get('covered_to')
    if scan_covered_to is None:
        scan_covered_to = rpc_state.get('head') or ch.execute('SELECT max(block_number) FROM checkout').fetchone()[0]
    fair_meta_dates = []
    for mf in (root / 'raw/fair/lists').glob('*/meta.json'):
        try:
            d = json.loads(mf.read_text()).get('fetched_at')
            if d: fair_meta_dates.append(d[:10])
        except Exception:
            pass
    fair_snapshot_collected_on = max(fair_meta_dates) if fair_meta_dates else datetime.fromtimestamp((root / 'raw/fair/packs.json').stat().st_mtime, timezone.utc).date().isoformat()
    packs = [dict(r) for r in obs.execute('SELECT * FROM packs ORDER BY pack_id')]
    pack_ids = [p['pack_id'] for p in packs]
    # include any pack appearing in chain logs or curated not in packs
    extra = set(r['pack_id'].lower() for r in ch.execute('SELECT DISTINCT pack_id FROM checkout_raw')) | set(curated)
    for pid in sorted(extra - set(pack_ids)):
        c = curated.get(pid, {})
        packs.append(dict(pack_id=pid, fair_name=c.get('fair_name'), dune_name=c.get('dune_name'), name_zh=c.get('name_zh'),
                          kind=c.get('kind'), price_usdt=c.get('price_usdt'), expected_value_usd=None, pack_type=c.get('pack_type'),
                          stage=c.get('stage'), active_from=c.get('active_from'), active_until=c.get('active_until'),
                          gacha_url=None, fair_image_url=None, tiers_json=None, official_tier_chances_json=None, official_chances_observed_at=None, notes=c.get('notes')))
        pack_ids.append(pid)

    # species name lookup
    species_names = {r['dex']: (r['en'], r['zh_cn']) for r in obs.execute('SELECT dex, en, zh_cn FROM species')}

    results = []
    daily_all = {}
    for p in packs:
        pid = p['pack_id']
        c = curated.get(pid, {})
        name = p['fair_name'] or p['dune_name'] or c.get('gacha_name') or pid[:10]
        # ---------- chain raw stats ----------
        raw_rows = ch.execute('SELECT tx_hash, log_index, block_number, channel, buyer, token, cost_wei, count, ids_json FROM checkout_raw WHERE pack_id=? ORDER BY block_number, log_index', (pid,)).fetchall()
        chain = dict(payments=0, transactions=len({r['tx_hash'] for r in raw_rows}), draws=0, buyers=len({r['buyer'] for r in raw_rows}),
                     usdt_total=0.0, first=None, last=None, channels={}, daily=[], price_changes=[], batches=Counter(),
                     first_binance=None)
        if raw_rows:
            draw_ids = set(); per_day = defaultdict(lambda: dict(draws=0, payments=0, usdt=0.0, buyers=set(), bw_draws=0, bw_payments=0, bw_usdt=0.0, first_id=None, last_id=None, transactions=set(), batches=Counter()))
            unit_groups = defaultdict(lambda: dict(draws=0, payments=0, usdt=0.0, first_block=None, last_block=None, first_day=None, last_day=None))
            for r in raw_rows:
                count = r['count']; cost = int(r['cost_wei']); unit = cost // count if count else 0
                ids = json.loads(r['ids_json'])
                draw_ids.update(ids)
                chain['draws'] += count; chain['payments'] += 1
                usdt = wei_to_usdt(cost); chain['usdt_total'] += usdt
                chan = r['channel']; chl = CHANNEL_LABELS.get(chan, f'Other tag {chan[:10]}…{chan[-4:]}')
                cc = chain['channels'].setdefault(chan, dict(label=chl, draws=0, payments=0, usdt=0.0, buyers=set(), first_block=None, last_block=None))
                cc['draws'] += count; cc['payments'] += 1; cc['usdt'] += usdt; cc['buyers'].add(r['buyer'])
                if cc['first_block'] is None or r['block_number'] < cc['first_block']: cc['first_block'] = r['block_number']
                if cc['last_block'] is None or r['block_number'] > cc['last_block']: cc['last_block'] = r['block_number']
                day = block_day(r['block_number']) or 'unknown'
                pd = per_day[day]; pd['draws'] += count; pd['payments'] += 1; pd['usdt'] += usdt; pd['buyers'].add(r['buyer']); pd['transactions'].add(r['tx_hash']); pd['batches'][count] += 1
                if pd['first_id'] is None or min(ids) < pd['first_id']: pd['first_id'] = min(ids)
                if pd['last_id'] is None or max(ids) > pd['last_id']: pd['last_id'] = max(ids)
                if chan == BINANCE_CHANNEL:
                    pd['bw_draws'] += count; pd['bw_payments'] += 1; pd['bw_usdt'] += usdt
                    if chain['first_binance'] is None:
                        chain['first_binance'] = dict(block=r['block_number'], day=day, block_time=block_iso(r['block_number']), tx_hash=r['tx_hash'], log_index=r['log_index'], unit_usdt=wei_to_usdt(unit), count=count, buyer=r['buyer'], ids_min=min(ids), ids_max=max(ids))
                ug = unit_groups[str(unit)]; ug['draws'] += count; ug['payments'] += 1; ug['usdt'] += usdt
                if ug['first_block'] is None or r['block_number'] < ug['first_block']:
                    ug['first_block'] = r['block_number']; ug['first_day'] = day; ug['first_time'] = block_iso(r['block_number'])
                if ug['last_block'] is None or r['block_number'] > ug['last_block']:
                    ug['last_block'] = r['block_number']; ug['last_day'] = day; ug['last_time'] = block_iso(r['block_number'])
            first_row = raw_rows[0]; last_row = raw_rows[-1]
            first_ids = json.loads(first_row['ids_json'])
            chain['first'] = dict(block=first_row['block_number'], day=block_day(first_row['block_number']), block_time=block_iso(first_row['block_number']),
                                  tx_hash=first_row['tx_hash'], log_index=first_row['log_index'], channel=first_row['channel'],
                                  channel_label=CHANNEL_LABELS.get(first_row['channel'], first_row['channel']), unit_usdt=wei_to_usdt(int(first_row['cost_wei'])//first_row['count']),
                                  count=first_row['count'], buyer=first_row['buyer'], ids_min=min(first_ids), ids_max=max(first_ids))
            chain['last'] = dict(block=last_row['block_number'], day=block_day(last_row['block_number']), block_time=block_iso(last_row['block_number']),
                                 tx_hash=last_row['tx_hash'], log_index=last_row['log_index'], channel=last_row['channel'])
            chain['channels'] = {k: dict(label=v['label'], draws=v['draws'], payments=v['payments'], usdt=round(v['usdt'], 4), buyers=len(v['buyers']),
                                         first_block=v['first_block'], last_block=v['last_block'], first_day=block_day(v['first_block']), last_day=block_day(v['last_block']))
                                 for k, v in chain['channels'].items()}
            chain['price_changes'] = [dict(unit_usdt=wei_to_usdt(int(u)), **{k: v for k, v in ug.items()}) for u, ug in sorted(unit_groups.items())]
            chain['daily'] = [dict(date=d, draws=pd['draws'], payments=pd['payments'], usdt=round(pd['usdt'], 4), buyers=len(pd['buyers']),
                                   transactions=len(pd['transactions']), bw_draws=pd['bw_draws'], bw_payments=pd['bw_payments'], bw_usdt=round(pd['bw_usdt'], 4),
                                   first_id=pd['first_id'], last_id=pd['last_id'], max_batch=max(pd['batches']) if pd['batches'] else 0,
                                   batches={str(k): v for k, v in sorted(pd['batches'].items())}) for d, pd in sorted(per_day.items())]
            chain['batches'] = {str(k): v for k, v in sorted(Counter({c2: sum(pd['batches'].get(c2, 0) for pd in per_day.values()) for c2 in set().union(*[set(pd['batches']) for pd in per_day.values()])}).items())}
            # id coverage
            obs_ids = sorted(draw_ids)
            max_id = obs_ids[-1] if obs_ids else 0
            counter = counters.get(pid, {}).get('next_checkout_id')
            expected_ids = (counter - 1) if counter and counter > 0 else max_id
            internal_missing = max_id - len(obs_ids)
            trailing = max(0, expected_ids - max_id)
            chain['observed_id_min'] = obs_ids[0] if obs_ids else None
            chain['observed_id_max'] = max_id
            chain['counter_next_checkout_id'] = counter
            chain['counter_block'] = counters.get(pid, {}).get('block')
            chain['counter_observed_draws'] = len(obs_ids)
            chain['counter_expected_draws'] = expected_ids
            chain['counter_internal_missing_ids'] = internal_missing
            chain['counter_trailing_unscanned_ids'] = trailing
            chain['counter_missing_ids'] = internal_missing
            chain['counter_coverage_range'] = (len(obs_ids) / max_id) if max_id > 0 else None
            chain['counter_coverage_vs_counter'] = (len(obs_ids) / expected_ids) if expected_ids > 0 else None
            chain['counter_coverage'] = chain['counter_coverage_range']
            chain['counter_note'] = f"counter queried at block {counters.get(pid, {}).get('block')}; chain log scan covered through block {scan_covered_to}; trailing IDs after scan height are not unexplained gaps."
            chain['id_namespace_note'] = 'Checkout IDs are per-pack (packId namespace); same numeric ID in another pack is a different draw.'
            daily_all[pid] = chain['daily']
            # binance share
            bw = chain['channels'].get(BINANCE_CHANNEL)
            chain['binance_draws'] = bw['draws'] if bw else 0
            chain['binance_payments'] = bw['payments'] if bw else 0
            chain['binance_usdt'] = bw['usdt'] if bw else 0.0
            chain['binance_share_draws'] = (bw['draws'] / chain['draws'] * 100) if bw and chain['draws'] else 0.0
            chain['has_binance_channel'] = bool(bw)
            chain['non_binance_draws'] = chain['draws'] - (bw['draws'] if bw else 0)
            chain['shared_channels'] = len([k for k in chain['channels']])
        else:
            chain.update(dict(binance_draws=0, binance_payments=0, binance_usdt=0.0, binance_share_draws=0.0, has_binance_channel=False,
                              non_binance_draws=0, shared_channels=0, counter_next_checkout_id=counters.get(pid, {}).get('next_checkout_id'),
                              counter_block=counters.get(pid, {}).get('block'), counter_observed_draws=0, counter_expected_draws=0,
                              counter_missing_ids=0, counter_coverage=None))

        # ---------- fair sets / slots ----------
        sets = [dict(r) for r in obs.execute('SELECT * FROM sets WHERE pack_id=? ORDER BY set_id', (pid,))]
        active_sets = [dict(r) for r in obs.execute('SELECT * FROM active_sets WHERE pack_id=? ORDER BY set_id', (pid,))]
        slot_count = obs.execute('SELECT count(*) FROM slots WHERE pack_id=?', (pid,)).fetchone()[0]
        # coverage counts
        cov = dict(
            discovered_sold_sets=len(sets), active_sealed_sets=len(active_sets),
            set_id_min=(sets[0]['set_id'] if sets else None), set_id_max=(sets[-1]['set_id'] if sets else None),
            missing_sold_set_ids=((sets[-1]['set_id'] - sets[0]['set_id'] + 1 - len(sets)) if sets else None),
            complete_composition_sets=sum(1 for s in sets if s['slot_count'] == s['card_count'] and (s['card_count'] or 0) > 0),
            root_verified_sets=sum(1 for s in sets if s['root_match'] == 1),
            root_mismatch_sets=sum(1 for s in sets if s['root_match'] == 0),
            root_unavailable_sets=sum(1 for s in sets if s['root_match'] is None),
            known_slots=sum((s['card_count'] or 0) for s in sets), acquired_slots=slot_count,
            witness_slots=obs.execute('SELECT count(*) FROM slots WHERE pack_id=? AND checkout_id IS NOT NULL', (pid,)).fetchone()[0],
            witness_chain_matched=obs.execute('SELECT count(*) FROM slots WHERE pack_id=? AND chain_matched=1', (pid,)).fetchone()[0],
            witness_block_mismatch=obs.execute('SELECT count(*) FROM slots WHERE pack_id=? AND checkout_id IS NOT NULL AND chain_matched=0', (pid,)).fetchone()[0],
            species_matched_slots=obs.execute("SELECT count(*) FROM slots WHERE pack_id=? AND species_dex IS NOT NULL AND species_dex != ''", (pid,)).fetchone()[0],
            card_identity_parsed_slots=obs.execute("SELECT count(*) FROM slots WHERE pack_id=? AND parse_status='ok' AND printing_key IS NOT NULL", (pid,)).fetchone()[0],
            matched_catalogue_slots=obs.execute('SELECT count(*) FROM slots WHERE pack_id=? AND matched_catalogue=1', (pid,)).fetchone()[0],
            reference_value_slots=obs.execute('SELECT count(*) FROM slots WHERE pack_id=? AND value_minor IS NOT NULL', (pid,)).fetchone()[0],
            reference_value_time_confirmed_slots=0,
            matched_catalogue_face_slots=obs.execute('SELECT count(*) FROM slots WHERE pack_id=? AND matched_face=1', (pid,)).fetchone()[0],
            parse_non_ok_slots=obs.execute("SELECT count(*) FROM slots WHERE pack_id=? AND parse_status != 'ok'", (pid,)).fetchone()[0],
        )
        # set timing/channel aggregates
        if sets:
            cov['set_trigger_min'] = min((s['genesis_trigger_time'] for s in sets if s['genesis_trigger_time']), default=None)
            cov['set_trigger_max'] = max((s['genesis_trigger_time'] for s in sets if s['genesis_trigger_time']), default=None)
            cov['set_chain_first_day'] = min((s['chain_first_day'] for s in sets if s['chain_first_day']), default=None)
            cov['set_chain_last_day'] = max((s['chain_last_day'] for s in sets if s['chain_last_day']), default=None)
            cov['set_channels'] = {}
            for s in sets:
                if s['channels_json']:
                    for k, v in json.loads(s['channels_json']).items():
                        cov['set_channels'][k] = cov['set_channels'].get(k, 0) + v

        # ---------- values ----------
        val_rows = obs.execute('SELECT value_minor, tier, token_id, printing_key, species_dex, franchise, set_id, slot_index, chain_matched, chain_channel, chain_unit_wei, chain_block_number, checkout_id FROM slots WHERE pack_id=?', (pid,)).fetchall()
        vals = sorted(int(r['value_minor']) for r in val_rows if r['value_minor'] is not None)
        nslots = len(val_rows); nvals = len(vals)
        price = p.get('price_usdt')
        # fall back to observed chain unit prices for price display only if gacha/fair missing
        observed_units = [x['unit_usdt'] for x in chain.get('price_changes', [])]
        price_source = 'Renaiss gacha page snapshot / Dune pack registry' if price else None
        if price is None and observed_units:
            price = observed_units[0] if len(set(observed_units)) == 1 else max(Counter(round(u, 6) for u in observed_units).items(), key=lambda kv: kv[1])[0]
            price_source = 'On-chain observed checkout unit price'
        cost_cents = int(round(price * 100)) if price is not None else None
        hist_edges_usd = [0,5,10,20,30,50,75,100,150,200,300,500,1000,2000,5000,100000]
        hist_counts = [0]*(len(hist_edges_usd)-1)
        for v in vals:
            usd = v/100.0; idx = 0
            for i in range(len(hist_edges_usd)-1):
                if hist_edges_usd[i] <= usd < hist_edges_usd[i+1]: idx = i; break
            else: idx = len(hist_counts)-1
            hist_counts[idx] += 1
        value = dict(slots_with_value=nvals, missing_value_slots=nslots - nvals,
                     histogram=dict(edges_usd=hist_edges_usd, counts=hist_counts),
                     min_usd=cents_to_usd(vals[0]) if vals else None, max_usd=cents_to_usd(vals[-1]) if vals else None,
                     mean_usd=cents_to_usd(statistics.mean(vals)) if vals else None,
                     median_usd=cents_to_usd(quantile(vals, 0.5)) if vals else None,
                     quantiles_usd={str(q): cents_to_usd(quantile(vals, q)) for q in (0.01,0.05,0.10,0.25,0.50,0.75,0.90,0.95,0.99)} if vals else {},
                     ratio_to_principal=(statistics.mean(vals) / cost_cents) if (vals and cost_cents) else None,
                     price_usdt=price, price_source=price_source, distinct_nfts=obs.execute('SELECT count(distinct token_id) FROM slots WHERE pack_id=?', (pid,)).fetchone()[0],
                     distinct_printings=obs.execute('SELECT count(distinct printing_key) FROM slots WHERE pack_id=? AND printing_key IS NOT NULL', (pid,)).fetchone()[0],
                     distinct_species=len(set(d for r in val_rows if r['species_dex'] for d in str(r['species_dex']).split(',') if d)),
                     non_pokemon_slots=sum(1 for r in val_rows if r['franchise'] and r['franchise'] != 'pokemon'),
                     franchise_counts=dict(Counter(r['franchise'] or 'unknown' for r in val_rows)))
        # top/bottom cards
        def card_dict(r):
            return dict(set_id=r['set_id'], slot_index=r['slot_index'], value_usd=cents_to_usd(r['value_minor']), tier=r['tier'],
                        name=r['name'], set_name=r['set_name'], display_name=r['display_name'], printing_key=r['printing_key'],
                        token_id=r['token_id'], species_dex=r['species_dex'], matched_face=r['matched_face'], image_url=r['image_url'],
                        checkout_id=r['checkout_id'], chain_channel=r['chain_channel'])
        top10 = [card_dict(r) for r in obs.execute('SELECT * FROM slots WHERE pack_id=? AND value_minor IS NOT NULL ORDER BY value_minor DESC, set_id ASC, slot_index ASC LIMIT 10', (pid,))]
        bottom10 = [card_dict(r) for r in obs.execute('SELECT * FROM slots WHERE pack_id=? AND value_minor IS NOT NULL ORDER BY value_minor ASC, set_id ASC, slot_index ASC LIMIT 10', (pid,))]
        # tier breakdown
        tier_pool = Counter(); tier_obs = Counter(); tier_obs_w = 0
        for r in val_rows:
            t = str(r['tier']) if r['tier'] is not None else 'unknown'
            tier_pool[t] += 1
            if r['chain_matched']:
                tier_obs[t] += 1; tier_obs_w += 1
        official = None
        if p.get('official_tier_chances_json'):
            try: official = json.loads(p['official_tier_chances_json'])
            except Exception: official = None
        tiers = dict(pool_counts=dict(tier_pool), pool_shares={k: v/nslots*100 for k,v in tier_pool.items()} if nslots else {},
                     observed_counts=dict(tier_obs), observed_shares={k: v/tier_obs_w*100 for k,v in tier_obs.items()} if tier_obs_w else {},
                     observed_denominator=tier_obs_w,
                     official_chances_current_snapshot=official,
                     official_chances_observed_at=p.get('official_chances_observed_at'),
                     note='Official tier chances are a current web snapshot (UNDER-1-PERCENT as published); pool shares are computed from all acquired historical set slots; observed shares use witnessed draws matched to on-chain checkouts.')
        # ---------- species / observed draw frequency (witness + chain matched) ----------
        sp_weights = Counter(); obs_slots = 0; card_obs = Counter(); card_obs_species = defaultdict(set)
        # map printing_key -> display name for frequency tables
        printing_meta = {r['printing_key']: dict(card_name=r['card_name'], language=r['language'], series_name=r['series_name'], matched_catalogue=1 if r['matched_catalogue_id'] else 0)
                         for r in obs.execute('SELECT DISTINCT printing_key, card_name, language, series_name, matched_catalogue_id FROM printings WHERE printing_key IN (SELECT DISTINCT printing_key FROM slots WHERE pack_id=?)', (pid,))}
        for r in val_rows:
            if not r['chain_matched']: continue
            obs_slots += 1
            if r['printing_key']: card_obs[r['printing_key']] += 1
            sps = [d for d in str(r['species_dex'] or '').split(',') if d]
            if sps:
                w = 1.0 / len(sps)
                for d in sps:
                    try: sp_weights[int(d)] += w
                    except: pass
        den = sum(sp_weights.values())
        pdi = None
        if den > 0:
            probs = sorted([x/den for x in sp_weights.values()], reverse=True)
            def imbalance(p, k):
                if k <= 1: return None
                return sum(max(0.0, x - 1.0/k) for x in p) / (1.0 - 1.0/k) * 100.0
            pdi = dict(identified_obs_slots=int(den), distinct_species=len(probs), effective_species=(1.0/sum(x*x for x in probs)),
                       fixed_k=1025, fixed_pdi=imbalance(probs, 1025), observed_pdi=imbalance(probs, len(probs)),
                       top10_share=sum(probs[:10]), max_species_share=probs[0])
        species_obs = [dict(dex=dex, en=species_names.get(dex, (None,None))[0], zh_cn=species_names.get(dex, (None,None))[1],
                            weighted_count=round(w, 4), share=round(w/den, 6) if den else None)
                       for dex, w in sp_weights.most_common()]
        # pool species appearance distribution (slot-level, multi-species counted fully)
        sp_pool = Counter()
        for r in val_rows:
            for d in str(r['species_dex'] or '').split(','):
                if d:
                    try: sp_pool[int(d)] += 1
                    except: pass
        species_pool = [dict(dex=dex, en=species_names.get(dex,(None,None))[0], zh_cn=species_names.get(dex,(None,None))[1], slot_count=cnt) for dex,cnt in sp_pool.most_common()]
        def freq_item(pk, count):
            m = printing_meta.get(pk, {})
            return dict(printing_key=pk, card_name=m.get('card_name'), language=m.get('language'), series_name=m.get('series_name'),
                        matched_catalogue=m.get('matched_catalogue'), count=count, share=(count/obs_slots if obs_slots else None))
        most_common_cards = [freq_item(pk, cnt) for pk, cnt in card_obs.most_common(10)]
        least_common_cards = [freq_item(pk, cnt) for pk, cnt in sorted(card_obs.items(), key=lambda kv: (kv[1], kv[0]))[:10]]
        # ---------- breakeven & Monte Carlo per set ----------
        breakeven = dict(single_draw_probability=None, single_draw_shortfall_usd=None, ten_draw_probability=None, hundred_draw_probability=None,
                         ten_draw_sets_eligible=0, hundred_draw_sets_eligible=0, trials_policy='5000 trials per set (C), without replacement within each full set; slot-weighted mean across eligible sets')
        if cost_cents and vals:
            wins = sum(1 for v in vals if v >= cost_cents)
            losses = [cost_cents - v for v in vals if v < cost_cents]
            breakeven['single_draw_probability'] = wins / nvals
            breakeven['single_draw_shortfall_usd'] = (sum(losses) / len(losses) / 100.0) if losses else 0.0
            breakeven['loss_probability'] = len(losses) / nvals
            # per set simulation
            sets_slots = defaultdict(list); set_has_missing = set()
            for r in val_rows:
                if r['value_minor'] is None: set_has_missing.add(r['set_id'])
                else: sets_slots[r['set_id']].append(int(r['value_minor']))
            for n, key, elig_key in ((10, 'ten_draw_probability', 'ten_draw_sets_eligible'), (100, 'hundred_draw_probability', 'hundred_draw_sets_eligible')):
                probs = []; weights = []
                for sid, svals in sets_slots.items():
                    if sid in set_has_missing or len(svals) < n: continue
                    arr = (ctypes.c_int64 * len(svals))(*svals)
                    trials = 5000 if len(sets_slots) <= 200 else 2000
                    seed = (zlib.crc32(f'{pid}:{sid}:{n}'.encode()) & 0xffffffff) | 1
                    pr = _libsim.simulate_hits(arr, len(svals), n, trials, seed, cost_cents * n)
                    if pr >= 0: probs.append(pr); weights.append(len(svals))
                if probs:
                    breakeven[key] = sum(pr*w for pr,w in zip(probs, weights)) / sum(weights)
                    breakeven[elig_key] = len(probs)
                    breakeven[f'{n}_draw_probability_min_set'] = min(probs)
                    breakeven[f'{n}_draw_probability_max_set'] = max(probs)
                    breakeven[f'{n}_draw_probability_median_set'] = quantile(sorted(probs), 0.5)
        # ---------- flags ----------
        fc = value['franchise_counts']
        pokemon_slots = fc.get('pokemon', 0)
        is_pokemon_pack = bool(nslots > 0 and pokemon_slots * 2 > nslots)
        value['is_pokemon_pack'] = is_pokemon_pack
        value['pokemon_slot_share'] = (pokemon_slots / nslots) if nslots else None
        reliable = bool(cov['complete_composition_sets'] > 0 and cov['acquired_slots'] > 0 and nvals == nslots and price is not None and price > 0 and p.get('kind') not in ('test','promo','reward') and is_pokemon_pack)
        comparison_eligible = reliable and cov['root_verified_sets'] == cov['complete_composition_sets']
        rec = dict(
            pack_id=pid, name=name, fair_name=p.get('fair_name'), dune_name=p.get('dune_name'), name_zh=p.get('name_zh'), aliases=c.get('aliases'),
            kind=p.get('kind'), pack_type=p.get('pack_type'), stage=p.get('stage'), active_from=p.get('active_from'), active_until=p.get('active_until'),
            gacha_url=p.get('gacha_url'), price_usdt=price, price_source=price_source, expected_value_usd=p.get('expected_value_usd'),
            notes=p.get('notes'), evidence_sources=c.get('source'),
            binance_confirmed=chain.get('has_binance_channel', False),
            binance_status=('confirmed_onchain_checkout' if chain.get('has_binance_channel') else 'candidate_no_binance_channel_checkout_observed'),
            binance_exclusive=(chain.get('has_binance_channel') and chain.get('channels') and len(chain.get('channels'))==1),
            shared_machine=(chain.get('shared_channels', 0) > 1),
            limited=(p.get('kind')=='limited' or p.get('pack_type')=='v3-limited'), activity=(p.get('kind')=='promo'), test=(p.get('kind')=='test'),
            fair=cov, chain=chain, value=value, tiers=tiers,
            observed=dict(matched_slots=obs_slots, most_common_cards=most_common_cards, least_common_cards=least_common_cards,
                          species_observed=species_obs[:10], species_observed_bottom=[dict(dex=d, en=species_names.get(d,(None,None))[0], zh_cn=species_names.get(d,(None,None))[1], weighted_count=w, share=(w/den if den else None)) for d, w in sorted(sp_weights.items(), key=lambda kv: (kv[1], kv[0]))[:10]] if sp_weights else [],
                          species_pool_top=[dict(dex=s['dex'], en=s['en'], zh_cn=s['zh_cn'], slot_count=s['slot_count'], share=(s['slot_count']/nslots if nslots else None)) for s in species_pool[:10]],
                          species_pool_bottom=[dict(dex=s['dex'], en=s['en'], zh_cn=s['zh_cn'], slot_count=s['slot_count'], share=(s['slot_count']/nslots if nslots else None)) for s in species_pool[-10:]] if species_pool else [],
                          pdi=pdi),
            breakeven=breakeven, top10_cards=top10, bottom10_cards=bottom10,
            reliable_for_comparison=comparison_eligible,
            quality_flags=dict(value_complete=(nvals==nslots and nslots>0), root_all_verified=(cov['root_verified_sets']==cov['complete_composition_sets'] and cov['complete_composition_sets']>0),
                               price_known=price is not None, non_test= p.get('kind') not in ('test','promo')),
        )
        results.append(rec)

    # ---------- comparison table ----------
    comp = []
    for r in results:
        if r['fair']['complete_composition_sets'] == 0: continue
        comp.append(dict(
            pack_id=r['pack_id'], name=r['name'], name_zh=r['name_zh'], kind=r['kind'],
            price_usdt=r['price_usdt'], complete_sets=r['fair']['complete_composition_sets'],
            sample_slots=r['value']['slots_with_value'], distinct_nfts=r['value']['distinct_nfts'],
            mean_value_usd=r['value']['mean_usd'], median_value_usd=r['value']['median_usd'], max_value_usd=r['value']['max_usd'],
            value_to_principal=r['value']['ratio_to_principal'],
            single_draw_breakeven=r['breakeven']['single_draw_probability'],
            ten_draw_breakeven=r['breakeven']['ten_draw_probability'],
            hundred_draw_breakeven=r['breakeven']['hundred_draw_probability'],
            species_count=r['value']['distinct_species'],
            data_window=dict(first_day=r['fair'].get('set_chain_first_day'), last_day=r['fair'].get('set_chain_last_day'),
                             genesis_min=r['fair'].get('set_trigger_min'), genesis_max=r['fair'].get('set_trigger_max'),
                             chain_payment_first_day=r['chain']['first']['day'] if r['chain'].get('first') else None,
                             chain_payment_last_day=r['chain']['last']['day'] if r['chain'].get('last') else None),
            reliable_for_comparison=r['reliable_for_comparison'],
            caveats=('Descriptive merge of multiple historical sets; not a single continuous pool. Reference value = Fair valueInUsd (USD cents) at set creation/fetch; valuation time not supplied by API.' if r['fair']['complete_composition_sets'] > 1 else 'Single historical set; reference value = Fair valueInUsd; valuation time not supplied by API.')
        ))

    # ---------- Lucky channel re-attribution audit ----------
    lucky_id = '0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611'
    lucky_cutoff_block = 139198140  # end of 2026-12-13 in existing publication snapshot
    la = ch.execute('SELECT channel, count(*), sum(count) FROM checkout_raw WHERE pack_id=? AND block_number<=? GROUP BY channel', (lucky_id, lucky_cutoff_block)).fetchall()
    lucky_audit = dict(baseline={
        'source': 'binance-state 2026-12-13 + binance-v1-evidence round9 DATA.md',
        'published_window_days': 11, 'baseline_total_ids_through_2026_12_13': 55852,
        'existing_verified_witness_draws': 53881, 'existing_payment_rows_observed': 38548, 'existing_gap_ids': 1971,
        'note': 'Existing research decoded CheckoutSuccess with pack filter but did not split by topic3 channel tag.'},
        cutoff_block=lucky_cutoff_block, cutoff_day=block_day(lucky_cutoff_block),
        chain_observed_at_cutoff=dict(
            draws=sum(r[2] for r in la), payments=sum(r[1] for r in la),
            channels={ (CHANNEL_LABELS.get(r[0], r[0])): dict(payments=r[1], draws=r[2]) for r in la }),
        full_scan_to_head=next((r['chain'] for r in results if r['pack_id']==lucky_id), None).get('channels') if any(r['pack_id']==lucky_id for r in results) else None)
    if la:
        total_d = sum(r[2] for r in la); bw_d = sum(r[2] for r in la if r[0]==BINANCE_CHANNEL)
        lucky_audit['chain_observed_at_cutoff']['binance_draws'] = bw_d
        lucky_audit['chain_observed_at_cutoff']['binance_share_percent'] = (bw_d/total_d*100) if total_d else None
        lucky_audit['chain_observed_at_cutoff']['non_binance_draws'] = total_d - bw_d
        lucky_audit['old_scope_difference'] = 'Non-Binance channel draws (topic3 != 0x2e62…) are included in the old 53,881 verified-witness figure; Binance-only draws must be separated. Original research is preserved and not overwritten.'

    asset_identity = dict(
        global_distinct_tokens=obs.execute('SELECT count(distinct token_id) FROM slots').fetchone()[0],
        tokens_in_multiple_packs=obs.execute('SELECT count(*) FROM (SELECT token_id FROM slots GROUP BY token_id HAVING count(distinct pack_id)>1)').fetchone()[0],
        token_pack_pairs_repeated_within_pack=obs.execute('SELECT count(*) FROM (SELECT token_id,pack_id FROM slots GROUP BY token_id,pack_id HAVING count(*)>1)').fetchone()[0],
        tokens_repeated_across_sets_same_pack=obs.execute('SELECT count(*) FROM (SELECT token_id,pack_id FROM slots GROUP BY token_id,pack_id HAVING count(distinct set_id)>1)').fetchone()[0],
        max_set_appearances_same_pack=obs.execute('SELECT max(c) FROM (SELECT count(distinct set_id) c FROM slots GROUP BY token_id,pack_id)').fetchone()[0],
        note='Global asset identity = token_id on shared registry contract 0xf864…5b30. Per-pack distinct_nfts is pack-scoped; cross-pack duplicate tokenIds represent one shared NFT asset appearing in multiple machines/sets, while each slot appearance remains a distinct draw opportunity.')
    out = dict(generated_at=iso_now(), chain_id=56, proxy_contract=PROXY, nft_contract=NFT,
               asset_identity=asset_identity,
               binance_channel_tag=BINANCE_CHANNEL, channel_labels=CHANNEL_LABELS,
               data_window=dict(chain_scan_start_block=109761507,
                                chain_scan_covered_to_block=scan_covered_to,
                                chain_scan_head_block=max([v.get('block') for v in counters.values() if v.get('block')] or [None]),
                                fair_snapshot_fetched_at=fair_snapshot_collected_on,
                                fair_sets_archived=obs.execute('SELECT count(*) FROM sets').fetchone()[0],
                                fair_slots_archived=obs.execute('SELECT count(*) FROM slots').fetchone()[0]),
               packs=results, comparison=comp, daily_by_pack=daily_all, lucky_channel_audit=lucky_audit,
               methodology_notes=[
                 'Coverage metrics are reported separately and never combined into one completeness score.',
                 'Reference value is Fair valueInUsd integer USD cents per slot; no per-card valuation timestamp is served by the API (reference_value_time_confirmed_slots=0).',
                 'Official tier probabilities are current gacha-page snapshots (e.g. UNDER-1-PERCENT as published), pool composition shares come from all acquired historical sets, and observed draw shares come from witness slots matched to on-chain CheckoutSuccess events.',
                 'If a pack has multiple historical sets they are reported as a descriptive merged historical statistic; Monte Carlo without-replacement draws are performed inside each set and never across sets.',
                 'Missing values are preserved as null and never replaced with zero.',
                 'Set-level NFT identity uses tokenId within the shared registry contract; repeated tokenId appearances across sets are distinct draw opportunities but one asset.',
                 'Checkout IDs are namespaced by packId; numeric equality across different packs does not imply the same draw.'
               ])
    (root/'reports').mkdir(exist_ok=True)
    (root/'reports/metrics.json').write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    # CSV for daily by pack
    import csv
    with open(root/'reports/daily_by_pack.csv','w',newline='') as f:
        w = csv.writer(f)
        w.writerow(['pack_id','pack_name','date','payments','draws','usdt','buyers','bw_payments','bw_draws','bw_usdt','first_id','last_id','max_batch'])
        for pid, rows in daily_all.items():
            pname = next((r['name'] for r in results if r['pack_id']==pid), pid)
            for d in rows:
                w.writerow([pid,pname,d['date'],d['payments'],d['draws'],d['usdt'],d['buyers'],d['bw_payments'],d['bw_draws'],d['bw_usdt'],d['first_id'],d['last_id'],d['max_batch']])
    print('packs', len(results), 'fair packs', len([r for r in results if r['fair']['discovered_sold_sets']>0]))
    for r in results:
        if r['fair']['discovered_sold_sets'] or r['chain'].get('draws'):
            print(f"{r['name'][:28]:28} sets={r['fair']['discovered_sold_sets']:4} slots={r['fair']['acquired_slots']:6} chain_draws={r['chain'].get('draws',0):7} bw_share={r['chain'].get('binance_share_draws',0):5.1f}% mean=${r['value']['mean_usd'] or 0:8.2f} p1={r['breakeven']['single_draw_probability']}")
    obs.close(); ch.close()

if __name__ == '__main__':
    main()
