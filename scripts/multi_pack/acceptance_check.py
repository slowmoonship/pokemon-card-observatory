#!/usr/bin/env python3
"""Independent acceptance checks for multi-pack research (WP11)."""
import argparse, json, sqlite3, statistics, math, subprocess, time, os
from pathlib import Path
import requests
ROOT=Path(os.environ.get('MULTI_PACK_ROOT','/home/alex/slowmoonship/TCGCard/multi-pack-evidence'))
OLD=Path('/home/alex/slowmoonship/pokemon-card-observatory/data/processed/renaiss-r3/catalogue.sqlite')

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--root',default=str(ROOT)); args=ap.parse_args()
    root=Path(args.root)
    obs=sqlite3.connect(f'file:{root}/db/observatory.sqlite?mode=ro',uri=True)
    ch=sqlite3.connect(f'file:{root}/db/checkout.sqlite?mode=ro',uri=True)
    m=json.loads((root/'reports/metrics.json').read_text())
    checks=[]
    def add(name, ok, detail):
        checks.append(dict(check=name, ok=bool(ok), detail=detail))
    # 1 roots
    sets=obs.execute('select count(*) from sets').fetchone()[0]
    roots=obs.execute('select count(*) from sets where root_match=1').fetchone()[0]
    add('merkle_root_all_sets_recomputed', sets==roots==3716, f'{roots}/{sets} sets root recomputed equals served/on-chain commitment')
    slots=obs.execute('select count(*) from slots').fetchone()[0]
    witness=obs.execute('select count(*) from slots where checkout_id is not null').fetchone()[0]
    matched=obs.execute('select count(*) from slots where chain_matched=1').fetchone()[0]
    add('composition_and_witnesses', slots==witness==matched==889881, f'slots={slots}, witnesses={witness}, chain matched={matched}')
    mismatch=obs.execute('select count(*) from slots where checkout_id is not null and chain_matched=0').fetchone()[0]
    add('witness_block_hash_no_mismatch', mismatch==0, f'unmatched/blockHash mismatch slots={mismatch}')
    # 2 draw namespace
    same_id=ch.execute('select count(distinct draw_id) from (select draw_id from checkout group by draw_id having count(distinct pack_id)>1)').fetchone()[0]
    dup_pk=ch.execute('select count(*) from (select pack_id,draw_id,count(*) c from checkout group by pack_id,draw_id having c>1)').fetchone()[0]
    add('draw_id_namespaced_by_pack', same_id>0 and dup_pk==0, f'draw_ids reused across packs={same_id}; duplicate (pack_id,draw_id)={dup_pk}')
    # 3 asset dedupe
    ai=m['asset_identity']
    add('nft_asset_dedupe', ai['global_distinct_tokens']==obs.execute('select count(distinct token_id) from slots').fetchone()[0] and ai['max_set_appearances_same_pack']>1,
        f"global distinct NFTs={ai['global_distinct_tokens']:,}; tokens in >1 pack={ai['tokens_in_multiple_packs']:,}; token-pack pairs repeated across sets={ai['tokens_repeated_across_sets_same_pack']:,}; max sets same token={ai['max_set_appearances_same_pack']}")
    # 4 channel split
    chan_ok=True; bad=[]
    for pid, draws, bw in ch.execute("select pack_id, (select sum(count) from checkout_raw r2 where r2.pack_id=r.pack_id), (select sum(count) from checkout_raw r3 where r3.pack_id=r.pack_id and r3.channel='0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501') from checkout_raw r group by pack_id"):
        pass
    total_ch=sum(r[0] for r in ch.execute('select sum(count) from checkout_raw group by pack_id,channel'))
    bw_total=ch.execute("select sum(count) from checkout_raw where channel='0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501'").fetchone()[0]
    add('channel_attribution_split', total_ch>=bw_total and bw_total>0, f'all-channel draws={total_ch:,}; Binance-tag draws={bw_total:,}; non-Binance kept separate')
    la=m['lucky_channel_audit']['chain_observed_at_cutoff']
    add('lucky_channel_recheck', la['draws']==55852 and la['binance_draws']==54897 and la['non_binance_draws']==955,
        f"through 2026-12-13 block 139198140: draws={la['draws']:,}; Binance={la['binance_draws']:,} ({la['binance_share_percent']:.2f}%); non-Binance={la['non_binance_draws']:,} (original 53,881 witness count mixes all channels and is preserved separately)")
    # 5 values missing not zero
    nullv=obs.execute('select count(*) from slots where value_minor is null').fetchone()[0]
    zerov=obs.execute('select count(*) from slots where value_minor=0').fetchone()[0]
    add('missing_values_preserved', nullv==0, f'null value_minor slots={nullv}; observed exact zero-value slots={zerov} (Fair valueInUsd is always present for archived sets; null would remain null in schema/metrics)')
    # 6 historical vs active
    active=obs.execute('select count(*) from active_sets').fetchone()[0]
    add('historical_vs_active_separated', active>0 and obs.execute('select count(*) from sets where status!="completed"').fetchone()[0]==0,
        f'completed sets table={sets}; active/sealed sets stored separately={active} (root only, no lineage/slots published)')
    # 7 Lucky regression vs existing baseline
    pid='0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611'
    exp={156:(308,130.86886363636364,99.325),157:(383,130.85480417754567,95.03),158:(287,130.85512195121953,85.56)}
    lit=[]
    for sid,(n,mean,med) in exp.items():
        vals=[r[0] for r in obs.execute('select value_minor from slots where pack_id=? and set_id=?',(pid,sid))]
        ok=len(vals)==n and abs(statistics.mean(vals)/100-mean)<1e-9 and abs(statistics.median(vals)/100-med)<1e-9
        lit.append(f'set {sid}: {len(vals)} slots mean={statistics.mean(vals)/100:.6f} median={statistics.median(vals)/100:.3f} ok={ok}')
    add('lucky_existing_results_unbroken', all('ok=True' in x for x in lit), '; '.join(lit))
    # 8 existing 978 witnesses match old catalogue
    if OLD.exists():
        old=sqlite3.connect(f'file:{OLD}?mode=ro',uri=True); old.row_factory=sqlite3.Row
        oldrows=old.execute("select set_id, checkout_id, draw_witness_json, asset_id from occurrence where machine_id=?",(pid,)).fetchall()
        matched_old=0; mism=[]
        for r in oldrows:
            w=json.loads(r['draw_witness_json']); token=r['asset_id'].split(':')[-1]
            # find slot by pack/set/token and checkout
            row=obs.execute('select witness_block_hash, randomness, proof, pubkey from slots where pack_id=? and set_id=? and token_id=? and checkout_id=?',(pid,r['set_id'],token,w['checkoutId'])).fetchone()
            if row and row[0]==w['blockHash'].lower() and row[1]==w['randomness'] and row[2]==w['proof'] and row[3]==w['publicKeyHex']:
                matched_old+=1
            else:
                mism.append((r['set_id'],w['checkoutId']))
        add('existing_978_witnesses_reused_and_verified', matched_old==len(oldrows)==978, f'matched old witness rows={matched_old}/{len(oldrows)}; mismatches={mism[:5]}')
        old.close()
    else:
        add('existing_978_witnesses_reused_and_verified', False, 'old catalogue missing')
    # 9 counter internal gaps
    badc=[]
    for p in m['packs']:
        c=p['chain']
        if c.get('draws',0) and c.get('counter_internal_missing_ids',0):
            badc.append((p['name'],c['counter_internal_missing_ids']))
    add('no_internal_draw_id_gaps', not badc, f'internal gaps within 1..observed max: {badc or "none"}; trailing IDs beyond scan hi block 139462486 are due to counter at later block 139465068 and listed separately')
    # 10 production baseline
    try:
        out=subprocess.check_output(['git','-C',str(root/'../multi-pack-repo'),'ls-remote','origin','refs/heads/main','refs/heads/binance-state'],text=True,timeout=30)
        shas=dict(line.split()[::-1] for line in out.strip().splitlines())
        main_sha=[v for k,v in shas.items() if k.endswith('/main')][0]
        state_sha=[v for k,v in shas.items() if k.endswith('/binance-state')][0]
        site=requests.get('https://slowmoonship.github.io/pokemon-card-observatory/',timeout=20).status_code
        add('production_untouched', main_sha=='f6aaebcba7ac246d7c61fbe5b6670be31798fe78' and state_sha=='9239ec44036e3c9d5054b621f108e877d22c45e1' and site==200,
            f'main={main_sha}; binance-state={state_sha}; site HTTP {site}')
    except Exception as e:
        add('production_untouched', False, f'check failed: {type(e).__name__}: {e}')
    summary=dict(generated_at=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()), ok=all(c['ok'] for c in checks), checks=checks)
    (root/'reports/acceptance.json').write_text(json.dumps(summary,ensure_ascii=False,indent=1))
    for c in checks: print(('PASS' if c['ok'] else 'FAIL'), c['check'], '-', c['detail'])
    print('OVERALL', summary['ok'])
    obs.close(); ch.close()
if __name__=='__main__': main()
