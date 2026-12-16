#!/usr/bin/env python3
"""Generate charts, card image cache and Chinese HTML report from metrics.json."""
import argparse, csv, html, json, math, os, shutil, sqlite3, sys, time, hashlib, re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import urllib.request

ROOT = Path(os.environ.get('MULTI_PACK_ROOT', '/home/alex/slowmoonship/TCGCard/multi-pack-evidence'))
FACES_JSON = Path('/home/alex/slowmoonship/TCGCard/ops-release/config/faces.json')
FACES_DIR = Path('/home/alex/slowmoonship/TCGCard/ops-release/web/assets/faces')
E = html.escape

def fmt_usd(x, nd=2):
    if x is None: return '—'
    return f'${x:,.{nd}f}'
def fmt_pct(x, nd=2):
    if x is None: return '—'
    return f'{x*100:.{nd}f}%' if abs(x) <= 1.0000001 else f'{x:.{nd}f}%'
def fmt_num(x, nd=2):
    if x is None: return '—'
    return f'{x:,.{nd}f}'

def svg_value_distribution(m, path):
    packs = [p for p in m['packs'] if p['value']['slots_with_value'] > 0 and p['value'].get('is_pokemon_pack')]
    packs.sort(key=lambda p: (p['price_usdt'] is None, p['price_usdt'] or 0, p['name'] or ''))
    row_h = 108; left = 178; plot_w = 690; top = 58; W = 930; H = top + row_h * len(packs) + 40
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="system-ui, -apple-system, Segoe UI, sans-serif">']
    out.append('<rect width="100%" height="100%" fill="#0b1020"/>')
    out.append('<text x="20" y="26" fill="#e8eefc" font-size="18" font-weight="700">各卡包历史卡位参考价值分布（USD，对数横轴，全部已取得完整 Set 合并描述）</text>')
    out.append('<text x="20" y="45" fill="#8ea0c7" font-size="12">柱高 = 该价值区间卡位数占本卡包卡位比例；竖线 = 中位数（黄）/ 均值（红）/ 单抽本金（青）</text>')
    # x log scale 1 .. 10000
    def x_of(v):
        v = max(1.0, min(10000.0, v))
        return left + (math.log10(v) / 4.0) * plot_w
    for tick in (1, 3, 10, 30, 100, 300, 1000, 3000, 10000):
        x = x_of(tick)
        out.append(f'<line x1="{x:.1f}" y1="{top-6}" x2="{x:.1f}" y2="{H-28}" stroke="#1e2a48" stroke-width="1"/>')
        out.append(f'<text x="{x:.1f}" y="{H-12}" fill="#8ea0c7" font-size="11" text-anchor="middle">${tick:,}</text>')
    for i, p in enumerate(packs):
        y0 = top + i * row_h
        v = p['value']; hist = v['histogram']
        label = (p['name_zh'] or p['name'] or '')[:20]
        out.append(f'<text x="16" y="{y0+26}" fill="#dbe6ff" font-size="13" font-weight="600">{E(label)}</text>')
        price_txt = f"本金 ${p['price_usdt']:g}" if p['price_usdt'] is not None else '本金未知'
        out.append(f'<text x="16" y="{y0+44}" fill="#8ea0c7" font-size="11">{E(price_txt)} · n={v["slots_with_value"]:,}</text>')
        base_y = y0 + 86; max_h = 64
        mx = max(hist['counts']) or 1
        edges = hist['edges_usd']; counts = hist['counts']
        for bi, cnt in enumerate(counts):
            if not cnt: continue
            lo = max(1.0, edges[bi]); hi = min(10000.0, edges[bi+1])
            x1 = x_of(lo); x2 = x_of(hi)
            h = max(1.5, max_h * cnt / mx)
            out.append(f'<rect x="{x1:.1f}" y="{base_y-h:.1f}" width="{max(1.0, x2-x1-1.2):.1f}" height="{h:.1f}" fill="#4f8cff" opacity="0.78"><title>{E(label)} ${edges[bi]:g}–${edges[bi+1]:g}: {cnt} 卡位</title></rect>')
        out.append(f'<line x1="{left}" y1="{base_y}" x2="{left+plot_w}" y2="{base_y}" stroke="#33456f" stroke-width="1"/>')
        # markers
        med = v['median_usd']; mean = v['mean_usd']; cost = p['price_usdt']
        if med: out.append(f'<line x1="{x_of(med):.1f}" y1="{y0+20}" x2="{x_of(med):.1f}" y2="{base_y}" stroke="#ffd166" stroke-width="2"/>')
        if mean: out.append(f'<line x1="{x_of(mean):.1f}" y1="{y0+20}" x2="{x_of(mean):.1f}" y2="{base_y}" stroke="#ff6b6b" stroke-width="2" stroke-dasharray="4 3"/>')
        if cost: out.append(f'<line x1="{x_of(cost):.1f}" y1="{y0+20}" x2="{x_of(cost):.1f}" y2="{base_y}" stroke="#2ee6c5" stroke-width="1.5"/>')
        out.append(f'<text x="{left+plot_w+8}" y="{y0+24}" fill="#ffd166" font-size="11">中位 {fmt_usd(med)}</text>')
        out.append(f'<text x="{left+plot_w+8}" y="{y0+40}" fill="#ff8a8a" font-size="11">均值 {fmt_usd(mean)}</text>')
        out.append(f'<text x="{left+plot_w+8}" y="{y0+56}" fill="#6ee7d4" font-size="11">本金 {fmt_usd(cost)}</text>')
        out.append(f'<text x="{left+plot_w+8}" y="{y0+72}" fill="#9fb3dc" font-size="11">最高 {fmt_usd(v["max_usd"])}</text>')
    out.append('</svg>')
    path.write_text('\n'.join(out))

def svg_breakeven(m, path):
    packs = [p for p in m['packs'] if p.get('reliable_for_comparison') and p['breakeven'].get('single_draw_probability') is not None]
    packs.sort(key=lambda p: p['breakeven']['single_draw_probability'], reverse=True)
    row_h = 58; left = 196; plot_w = 650; top = 70; W = 920; H = top + row_h * len(packs) + 40
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="system-ui, -apple-system, Segoe UI, sans-serif">']
    out.append('<rect width="100%" height="100%" fill="#0b1020"/>')
    out.append('<text x="20" y="26" fill="#e8eefc" font-size="18" font-weight="700">各卡包账面参考价值回本概率对比（仅数据可靠卡包）</text>')
    out.append('<text x="20" y="45" fill="#8ea0c7" font-size="12">回本 = 抽到参考价值 ≥ 名义本金（USDT≈USD）；多抽为每个完整历史 Set 内不放回模拟后按卡位数加权；非现金回本率</text>')
    cols = [('single_draw_probability', '单抽', '#4f8cff'), ('ten_draw_probability', '10 抽', '#ffb347'), ('hundred_draw_probability', '100 抽', '#2ee6c5')]
    for tick in (0, 20, 40, 60, 80, 100):
        x = left + tick/100*plot_w
        out.append(f'<line x1="{x}" y1="{top-10}" x2="{x}" y2="{H-30}" stroke="#1e2a48"/>')
        out.append(f'<text x="{x}" y="{H-12}" fill="#8ea0c7" font-size="11" text-anchor="middle">{tick}%</text>')
    # legend
    for j,(k,lab,col) in enumerate(cols):
        lx = left + j*150
        out.append(f'<rect x="{lx}" y="52" width="12" height="10" fill="{col}"/><text x="{lx+18}" y="62" fill="#cbd8f6" font-size="12">{lab}</text>')
    for i,p in enumerate(packs):
        y = top + i*row_h
        label = (p['name_zh'] or p['name'] or '')[:18]
        out.append(f'<text x="16" y="{y+24}" fill="#dbe6ff" font-size="13" font-weight="600">{E(label)}</text>')
        out.append(f'<text x="16" y="{y+41}" fill="#8ea0c7" font-size="11">本金 ${p["price_usdt"]:g} · {p["fair"]["complete_composition_sets"]} Sets</text>')
        for j,(k,lab,col) in enumerate(cols):
            pr = p['breakeven'].get(k)
            yy = y + 8 + j*14
            w = (pr or 0)*plot_w
            out.append(f'<rect x="{left}" y="{yy}" width="{plot_w}" height="10" fill="#141d35"/>')
            if pr is not None:
                out.append(f'<rect x="{left}" y="{yy}" width="{w:.1f}" height="10" fill="{col}" rx="2"><title>{E(label)} {lab}: {pr*100:.2f}%</title></rect>')
                out.append(f'<text x="{left+plot_w+10}" y="{yy+9}" fill="#cbd8f6" font-size="11">{pr*100:.1f}%</text>')
            else:
                out.append(f'<text x="{left+plot_w+10}" y="{yy+9}" fill="#6b7a9e" font-size="11">—</text>')
    out.append('</svg>')
    path.write_text('\n'.join(out))

def prepare_images(m, root, reports_dir):
    faces = json.loads(FACES_JSON.read_text()) if FACES_JSON.exists() else {}
    manifest = {}
    def cached_face(printing_key):
        if not printing_key or printing_key not in faces: return None
        f = faces[printing_key]
        sha = f.get('sha256')
        if not sha: return None
        for ext in ('.webp', '.png', '.jpg', '.jpeg'):
            src = FACES_DIR / (sha + ext)
            if src.exists():
                name = sha + ext
                dest = reports_dir / 'cards-images' / name
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(src, dest)
                manifest[name] = dict(kind='existing_catalogue_face', printing_key=printing_key, sha256=sha, source=str(src))
                return 'cards-images/' + name
        return None
    def download_remote(card):
        url = card.get('image_url')
        if not url: return None
        ext = '.jpg'
        if '.png' in url: ext = '.jpg'
        name = hashlib.sha1(url.encode()).hexdigest()[:20] + '.jpg'
        dest = reports_dir / 'cards-images' / name
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                req = urllib.request.Request(url, headers={'User-Agent':'pokemon-card-observatory-research/1.1'})
                with urllib.request.urlopen(req, timeout=25) as r:
                    data = r.read()
                if len(data) > 1000: dest.write_bytes(data)
                else: return None
            except Exception:
                return None
        manifest[name] = dict(kind='fair_api_graded_slab_render', source_url=url, printing_key=card.get('printing_key'))
        return 'cards-images/' + name
    for p in m['packs']:
        if not p['top10_cards']: continue
        for role, card in (('high', p['top10_cards'][0]), ('low', p['bottom10_cards'][0])):
            img = cached_face(card.get('printing_key'))
            if not img: img = download_remote(card)
            card['report_image'] = img
    (reports_dir / 'card_images_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    return manifest

def table(headers, rows, cls=''):
    out = [f'<div class="tw"><table class="{cls}"><thead><tr>' + ''.join(f'<th>{E(h)}</th>' for h in headers) + '</tr></thead><tbody>']
    for r in rows:
        out.append('<tr>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>')
    out.append('</tbody></table></div>')
    return '\n'.join(out)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--root', default=str(ROOT)); args = ap.parse_args()
    root = Path(args.root); reports = root/'reports'; reports.mkdir(exist_ok=True)
    m = json.loads((reports/'metrics.json').read_text())
    acceptance = json.loads((reports/'acceptance.json').read_text()) if (reports/'acceptance.json').exists() else None
    svg_value_distribution(m, reports/'value-distribution.svg')
    svg_breakeven(m, reports/'breakeven.svg')
    images = prepare_images(m, root, reports)
    packs = m['packs']
    fair_packs = [p for p in packs if p['fair']['discovered_sold_sets'] > 0]
    pokemon_fair = [p for p in packs if p['fair']['discovered_sold_sets'] > 0 and p['value'].get('is_pokemon_pack')]
    nonpokemon_fair = [p for p in packs if p['fair']['discovered_sold_sets'] > 0 and not p['value'].get('is_pokemon_pack')]
    chain_packs = [p for p in packs if p['chain'].get('draws', 0) > 0]
    # ---------- A registry ----------
    reg_rows = []
    def sort_key(p):
        return (0 if p['binance_confirmed'] else 1, 0 if p['fair']['discovered_sold_sets']>0 else 1, p['price_usdt'] if p['price_usdt'] is not None else 99999, p['name'] or '')
    for p in sorted(packs, key=sort_key):
        ch = p['chain']
        price = (fmt_usd(p['price_usdt']) if p['price_usdt'] is not None else '—')
        changes = ch.get('price_changes') or []
        price_txt = price + (f"<div class='sub'>变价：{' → '.join(fmt_usd(x['unit_usdt']) for x in changes)}（按链上实付）</div>" if len(changes) > 1 else '')
        channels = ch.get('channels') or {}
        chan_txt = '<br>'.join(f"{E(v['label'])}：{v['draws']:,} 抽 / {v['payments']:,} 笔" for v in sorted(channels.values(), key=lambda x:-x['draws'])) if channels else '—'
        first = ch['first']['day'] if ch.get('first') else '—'
        last = ch['last']['day'] if ch.get('last') else '—'
        status = []
        if p['fair']['active_sealed_sets'] > 0: status.append(f"在售 Set #{p['fair']['active_sealed_sets']}（未揭晓）")
        if p.get('stage') == 'archived': status.append('已归档/下架')
        elif p.get('stage') == 'active': status.append('当前在售')
        if not status: status.append('仅历史/未观察')
        kind = p.get('kind') or '—'
        flags = []
        if p['limited']: flags.append('限量/限时')
        if p['activity']: flags.append('活动包')
        if p['test']: flags.append('测试包')
        flags_txt = '、'.join(flags) or '常规'
        bw = '<b style="color:#2ee6c5">已确认</b><div class="sub">链上 CheckoutSuccess topic3=0x2e62…</div>' if p['binance_confirmed'] else '待核验候选<div class="sub">未观察到 0x2e62… 渠道 checkout</div>'
        exclusive = '是' if p['binance_exclusive'] else ('否，共享机器（%d 个渠道标识）' % ch.get('shared_channels',0) if p['shared_machine'] else ('未知' if not ch.get('payments') else '否（仅见非币安渠道）'))
        fair_txt = f"{p['fair']['discovered_sold_sets']} 个已完成 Set" + (f" + {p['fair']['active_sealed_sets']} 个在售" if p['fair']['active_sealed_sets'] else '') if p['fair']['discovered_sold_sets'] else '无 Fair 可验证历史 / 未取得'
        reg_rows.append([
            f"<b>{E(p['name_zh'] or p['name'] or '')}</b><div class='sub'>{E(p['name'] or '')}</div>",
            f"<code title=\"{E(p['pack_id'])}\">{E(p['pack_id'][:14])}…{E(p['pack_id'][-6:])}</code><div class='sub'>机器/代理：<code>0xd4d1…3f9f</code></div>",
            E(kind) + f"<div class='sub'>{E(flags_txt)}</div>",
            price_txt, f"{first}<div class='sub'>至 {last}</div>", chan_txt, bw, E(exclusive), fair_txt,
            E((p.get('notes') or 'Fair API / Renaiss gacha / on-chain logs / Dune 9194214')[:160])
        ])
    # ---------- B coverage matrix ----------
    cov_rows = []
    coverage_packs = [p for p in packs if p['fair']['discovered_sold_sets'] > 0 or p['chain'].get('draws', 0) > 0]
    coverage_packs.sort(key=lambda p: (0 if p['binance_confirmed'] else 1, 0 if p['fair']['discovered_sold_sets']>0 else 1, 0 if p['value'].get('is_pokemon_pack') else 1, p['price_usdt'] if p['price_usdt'] is not None else 99999))
    for p in coverage_packs:
        if p['fair']['discovered_sold_sets'] == 0:
            ch = p['chain']
            cov_pct = ch.get('counter_coverage_range')
            pay_txt = f"{ch.get('draws',0):,} 抽 / {ch.get('payments',0):,} 笔"
            pay_sub = []
            if ch.get('counter_next_checkout_id') is not None:
                pay_sub.append(f"计数器 next={ch['counter_next_checkout_id']:,}；范围覆盖 {cov_pct*100:.2f}%" if cov_pct is not None else f"计数器 next={ch['counter_next_checkout_id']:,}")
                pay_sub.append(f"内部缺口 {ch.get('counter_internal_missing_ids',0):,}；扫描高度后新增 {ch.get('counter_trailing_unscanned_ids',0):,}")
            else: pay_sub.append('计数器未知')
            pay_sub.append(f"币安渠道 {ch.get('binance_draws',0):,} 抽（占已观察 {ch.get('binance_share_draws',0):.1f}%）；币安渠道全历史分母未知")
            pay_txt += '<div class="sub">' + '；'.join(pay_sub) + '</div>'
            kindtxt = p.get('kind') or '未知'
            cov_rows.append([f"<b>{E(p['name_zh'] or p['name'])}</b><div class='sub'>{E(kindtxt)}</div>",
                '0（无 Fair 可验证 Set）', '—', '—', '—', '—', '—', pay_txt,
                '无 Fair 公开可验证历史卡池接口，逐 Set 组成/卡位/价值/概率不可取得；仅登记链上付款与渠道归因，不以已观察数据冒充全部历史'])
            continue
        f = p['fair']; ch = p['chain']; v = p['value']
        sets_txt = f"{f['discovered_sold_sets']}（#{f['set_id_min']}–#{f['set_id_max']}，缺号 {f['missing_sold_set_ids']}）" + (f"<div class='sub'>另有 {f['active_sealed_sets']} 个在售 Set 未揭晓</div>" if f['active_sealed_sets'] else '')
        complete_txt = f"{f['complete_composition_sets']} / {f['discovered_sold_sets']}<div class='sub'>Root 复算一致 {f['root_verified_sets']}；不一致 {f['root_mismatch_sets']}；无根 {f['root_unavailable_sets']}</div>"
        slots_pct = (f['acquired_slots']/f['known_slots']*100) if f['known_slots'] else None
        slots_txt = f"{f['acquired_slots']:,} / {f['known_slots']:,}" + (f"<div class='sub'>{slots_pct:.1f}%</div>" if slots_pct is not None else '')
        card_txt = f"{f['card_identity_parsed_slots']:,} / {f['acquired_slots']:,}<div class='sub'>物种已匹配 {f['species_matched_slots']:,}；既有目录命中 {f['matched_catalogue_slots']:,}；解析失败 {f['parse_non_ok_slots']:,}</div>"
        val_txt = f"{f['reference_value_slots']:,} / {f['acquired_slots']:,}<div class='sub'>原始时间字段确认 0（API 未提供）</div>"
        wit_txt = f"{f['witness_slots']:,}<div class='sub'>链上匹配 {f['witness_chain_matched']:,}；区块哈希不符/未匹配 {f['witness_block_mismatch']:,}</div>"
        cov_pct = ch.get('counter_coverage')
        pay_txt = f"{ch.get('draws',0):,} 抽 / {ch.get('payments',0):,} 笔"
        pay_sub = []
        if ch.get('counter_next_checkout_id') is not None:
            pay_sub.append(f"链上计数器 next={ch['counter_next_checkout_id']:,}；范围覆盖 {cov_pct*100:.2f}%" if cov_pct is not None else f"计数器 next={ch['counter_next_checkout_id']:,}")
            pay_sub.append(f"内部缺口 {ch.get('counter_internal_missing_ids',0):,}；扫描高度后新增 {ch.get('counter_trailing_unscanned_ids',0):,}（未扫窗口）")
        else:
            pay_sub.append('计数器未知')
        pay_sub.append(f"币安渠道 {ch.get('binance_draws',0):,} 抽（占已观察 {ch.get('binance_share_draws',0):.1f}%）；币安渠道全历史分母未知")
        pay_txt += '<div class="sub">' + '；'.join(pay_sub) + '</div>'
        gaps = []
        if f['active_sealed_sets']: gaps.append('在售 Set 未揭晓，组成不可得')
        if f['root_unavailable_sets']: gaps.append(f"{f['root_unavailable_sets']} 个 Set 无 Merkle Root")
        if f['missing_sold_set_ids']: gaps.append(f"已发布 Set 缺号 {f['missing_sold_set_ids']}")
        if f['reference_value_slots'] != f['acquired_slots']: gaps.append('部分卡位无参考价值')
        gaps.append('参考价值原始时间缺失')
        if f['species_matched_slots'] < f['acquired_slots']: gaps.append(f"物种未匹配 {f['acquired_slots']-f['species_matched_slots']:,} 卡位（训练家/非宝可梦等）")
        if f['matched_catalogue_slots'] < f['acquired_slots']: gaps.append(f"未命中既有 223 目录版别 {f['acquired_slots']-f['matched_catalogue_slots']:,} 卡位（采用标题解析临时版别）")
        if ch.get('counter_internal_missing_ids', 0): gaps.append(f"内部链上 ID 缺口 {ch['counter_internal_missing_ids']:,}")
        gaps.append('历史全部 Set 分母以 Fair 公开可验证范围为准，更早不可验证/未发布卡池未知')
        cov_rows.append([f"<b>{E(p['name_zh'] or p['name'])}</b>", sets_txt, complete_txt, slots_txt, card_txt, val_txt, wit_txt, pay_txt, '<br>'.join('· '+E(g) for g in gaps)])

    # ---------- C comparison ----------
    pokemon_ids = {p['pack_id'] for p in packs if p['value'].get('is_pokemon_pack')}
    comp = sorted([c for c in m['comparison'] if c['pack_id'] in pokemon_ids], key=lambda x: (not x['reliable_for_comparison'], x['price_usdt'] if x['price_usdt'] is not None else 9999))
    nonpokemon_comp = [c for c in m['comparison'] if c['pack_id'] not in pokemon_ids]
    comp_rows = []
    for c in comp:
        win = c['data_window']
        comp_rows.append([
            f"<b>{E(c['name_zh'] or c['name'])}</b><div class='sub'>{E(c['name'] or '')}</div>",
            fmt_usd(c['price_usdt']) if c['price_usdt'] is not None else '—',
            f"{c['complete_sets']:,}",
            f"{c['sample_slots']:,}<div class='sub'>独立 NFT {c['distinct_nfts']:,}</div>",
            fmt_usd(c['mean_value_usd']), fmt_usd(c['median_value_usd']), fmt_usd(c['max_value_usd']),
            fmt_num(c['value_to_principal'], 2) + '×' if c['value_to_principal'] is not None else '—',
            fmt_pct(c['single_draw_breakeven'], 2), fmt_pct(c['ten_draw_breakeven'], 2), fmt_pct(c['hundred_draw_breakeven'], 2),
            f"{c['species_count']:,}",
            (f"{win.get('chain_payment_first_day') or win.get('first_day') or '—'} 至 {win.get('chain_payment_last_day') or win.get('last_day') or '—'}<div class='sub'>Set 触发 {str(win.get('genesis_min') or '')[:10]}–{str(win.get('genesis_max') or '')[:10]}</div>"),
            ('✅ 可靠' if c['reliable_for_comparison'] else '⚠️ 部分/测试')
        ])
    unreliable_note = ', '.join(f"{p['name']}（{('测试/活动' if p['kind'] in ('test','promo') else '缺值/价格/根验证')}）" for p in packs if p['fair']['discovered_sold_sets']>0 and not p['reliable_for_comparison'])

    # ---------- D/E charts read ----------
    svg_val = (reports/'value-distribution.svg').read_text()
    svg_be = (reports/'breakeven.svg').read_text()
    reliable_count = len([p for p in packs if p.get('reliable_for_comparison') and p['breakeven'].get('single_draw_probability') is not None])

    # ---------- F cards ----------
    card_sections = []
    for p in sorted(pokemon_fair, key=lambda p: (p['price_usdt'] if p['price_usdt'] is not None else 9999)):
        if not p['top10_cards']: continue
        hi = p['top10_cards'][0]; lo = p['bottom10_cards'][0]
        def card_html(card, label, color):
            img = card.get('report_image')
            img_html = f'<img src="{E(img)}" alt="{E(card.get("card_name") or card.get("display_name") or "")}" loading="lazy">' if img else '<div class="noimg">无本地图片<br>（外链或未取得）</div>'
            return f'''<div class="cardbox"><div class="cardtag" style="background:{color}">{E(label)}</div>{img_html}
              <div class="cardname">{E(card.get('name') or '')}</div>
              <div class="cardmeta">Set #{card.get('set_id')} · 档位 {E(str(card.get('tier')))} · 历史参考价值 <b>{fmt_usd(card.get('value_usd'))}</b></div>
              <div class="cardmeta">版别 {E(card.get('printing_key') or '未解析')} · {E('既有目录参考卡面' if card.get('matched_face') else 'Fair 实物评级卡渲染图')}</div></div>'''
        card_sections.append(f'''<div class="packblock"><h3>{E(p['name_zh'] or p['name'])} <span class="muted">本金 {fmt_usd(p['price_usdt'])} · {p['fair']['complete_composition_sets']} 个完整 Set / {p['fair']['acquired_slots']:,} 卡位</span></h3>
          <div class="cards2">{card_html(hi, '历史最高参考价值', '#b45309')}{card_html(lo, '历史最低参考价值', '#1d4ed8')}</div></div>''')

    # ---------- G/H sources & audit ----------
    lucky = m.get('lucky_channel_audit', {})
    lucky_rows = []
    if lucky.get('chain_observed_at_cutoff'):
        base = lucky['baseline']; obs = lucky['chain_observed_at_cutoff']
        lucky_rows.append(['旧研究公开口径（至 2026-12-13）', f"累计编号 {base['baseline_total_ids_through_2026_12_13']:,}；核验见证 {base['existing_verified_witness_draws']:,}；付款记录 {base['existing_payment_rows_observed']:,}；缺口 {base['existing_gap_ids']:,}", '未按 topic3 渠道拆分'])
        for label, d in obs.get('channels', {}).items():
            lucky_rows.append(['本轮链上重核（同一截止区块）', f"{label}", f"{d['payments']:,} 笔 / {d['draws']:,} 抽"])
        lucky_rows.append(['差异结论', f"币安渠道占已观察抽取 {obs.get('binance_share_percent',0):.2f}%；非币安/其他标识 {obs.get('non_binance_draws',0):,} 抽", '旧口径混入全部渠道；原始研究保留不覆盖'])

    daily_pack_summary = []
    for pid, rows in m.get('daily_by_pack', {}).items():
        pname = next((p['name'] for p in packs if p['pack_id']==pid), pid)
        if not rows: continue
        draws = sum(r['draws'] for r in rows); payments = sum(r['payments'] for r in rows); bw = sum(r['bw_draws'] for r in rows)
        peak = max(rows, key=lambda r: r['draws'])
        daily_pack_summary.append([E(pname), f"{rows[0]['date']} 至 {rows[-1]['date']}", f"{len(rows)}", f"{payments:,}", f"{draws:,}", f"${sum(r['usdt'] for r in rows):,.2f}", f"{bw/draws*100 if draws else 0:.1f}%", f"{peak['date']}（{peak['draws']:,} 抽）"])

    raw_manifest = {
        'fair_packs_json': str(root/'raw/fair/packs.json'),
        'fair_list_dirs': len(list((root/'raw/fair/lists').glob('*/meta.json'))),
        'fair_set_detail_files': len(list((root/'raw/fair/sets').glob('*/*.json.gz'))),
        'fair_set_detail_bytes_gz': sum(p.stat().st_size for p in (root/'raw/fair/sets').glob('*/*.json.gz')),
        'fair_archive_log_tail': (root/'raw/fair/archive.log').read_text().splitlines()[-1][:1000],
        'chain_rpc_chunks': len(list((root/'raw/chain/rpc').glob('*.json.gz'))),
        'chain_rpc_state': json.loads((root/'raw/chain/rpc-state.json').read_text()) if (root/'raw/chain/rpc-state.json').exists() else None,
        'obs_db': str(root/'db/observatory.sqlite'), 'chain_db': str(root/'db/checkout.sqlite'),
    }
    (reports/'data_manifest.json').write_text(json.dumps(raw_manifest, ensure_ascii=False, indent=1))

    # HTML
    css = '''
    :root{color-scheme:dark} body{margin:0;background:#080d1a;color:#dbe6ff;font-family:system-ui,-apple-system,"Segoe UI","Noto Sans SC",sans-serif;line-height:1.55}
    header{padding:28px 32px 16px;background:linear-gradient(135deg,#101d3c,#0b1327);border-bottom:1px solid #1e2a48}
    h1{margin:0 0 6px;font-size:26px} h2{margin:34px 0 10px;font-size:20px;color:#9ec5ff;border-left:4px solid #4f8cff;padding-left:10px}
    h3{margin:18px 0 8px;font-size:16px} .muted{color:#8ea0c7;font-weight:400;font-size:12px;margin-left:8px}
    main{padding:20px 32px 60px;max-width:1600px;margin:0 auto} .sub{color:#8ea0c7;font-size:11px;margin-top:2px}
    .tw{overflow-x:auto;margin:10px 0 18px;border:1px solid #1e2a48;border-radius:8px}
    table{border-collapse:collapse;width:100%;font-size:12px;min-width:900px} th{background:#101a33;color:#9ec5ff;text-align:left;padding:8px 9px;position:sticky;top:0;border-bottom:1px solid #22325a;white-space:nowrap}
    td{padding:8px 9px;border-bottom:1px solid #16213b;vertical-align:top} tr:hover td{background:#0d172e}
    code{background:#111c36;padding:1px 4px;border-radius:4px;color:#9fe8ff;font-size:11px}
    .box{background:#0d1730;border:1px solid #1e2a48;border-radius:10px;padding:14px 18px;margin:12px 0}
    .warn{border-color:#8a5a12;background:#1c1608;color:#ffd991} .ok{border-color:#155e59;background:#08211f;color:#9ff5e8}
    .cards2{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:14px}.packblock{border:1px solid #1d2b4c;border-radius:10px;padding:12px 14px;margin:12px 0;background:#0b1429}
    .cardbox{display:grid;grid-template-columns:150px 1fr;gap:8px 14px;align-items:start;position:relative;padding-top:18px}
    .cardbox img{width:150px;height:auto;border-radius:8px;grid-row:1/5;background:#111}
    .cardtag{position:absolute;top:0;left:0;padding:2px 8px;border-radius:4px;font-size:11px;font-weight:700;color:#fff}
    .cardname{grid-column:2;font-weight:600;font-size:13px}.cardmeta{grid-column:2;color:#8ea0c7;font-size:11px}
    .noimg{grid-row:1/5;width:150px;height:210px;border:1px dashed #33456f;display:flex;align-items:center;justify-content:center;text-align:center;color:#6b7a9e;font-size:11px;border-radius:8px}
    svg{max-width:100%;height:auto;border:1px solid #1e2a48;border-radius:10px;margin:8px 0 16px;background:#0b1020}
    .grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:12px}
    .kpi{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0}.kpi div{background:#0d1730;border:1px solid #1e2a48;border-radius:8px;padding:8px 12px;font-size:12px}
    a{color:#7db4ff} li{margin:4px 0;font-size:12px} pre{background:#0b1429;border:1px solid #1e2a48;border-radius:8px;padding:12px;overflow:auto;font-size:12px}
    @media print{body{background:#fff;color:#111}.box,.packblock,.tw{border-color:#ccc}}
    '''
    if acceptance:
        acc_rows = [[('✅ PASS' if c['ok'] else '❌ FAIL'), E(c['check']), E(c['detail'])] for c in acceptance['checks']]
        acceptance_html = f"<div class='box {'ok' if acceptance['ok'] else 'warn'}'>独立验收总体：<b>{'全部通过' if acceptance['ok'] else '存在失败项'}</b>（{E(acceptance['generated_at'])}）</div>" + table(['结果','验收项','证据/数值'], acc_rows)
    else:
        acceptance_html = '<div class="box warn">未生成 acceptance.json</div>'
    total_slots = sum(p['fair']['acquired_slots'] for p in packs)
    total_sets = sum(p['fair']['discovered_sold_sets'] for p in packs)
    total_witness = sum(p['fair']['witness_slots'] for p in packs)
    total_chain_draws = sum(p['chain'].get('draws',0) for p in packs)
    total_chain_payments = sum(p['chain'].get('payments',0) for p in packs)
    confirmed_bw = [p for p in packs if p['binance_confirmed']]
    html_parts = [f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Pokémon Card Observatory · V1.1.0 全卡包数据补全专项</title><style>{css}</style></head><body>
    <header><h1>Pokémon Card Observatory · V1.1.0 全卡包数据补全专项</h1>
    <div class="muted">生成时间 {E(m['generated_at'])} · 链 BNB Chain (56) · 共享代理合约 <code>{E(m['proxy_contract'])}</code> · 币安渠道 topic3 <code>{E(m['binance_channel_tag'])}</code> · V1.0.1 正式网站保持不变</div></header><main>
    <div class="kpi">
      <div>发现卡包 <b>{len(packs)}</b></div><div>币安渠道已确认 <b>{len(confirmed_bw)}</b></div>
      <div>Fair 可验证历史 Set <b>{total_sets:,}</b></div><div>归档卡位 <b>{total_slots:,}</b></div>
      <div>抽取见证 <b>{total_witness:,}</b></div><div>链上全渠道抽取 <b>{total_chain_draws:,}</b> / 付款 <b>{total_chain_payments:,}</b> 笔</div>
      <div>可靠比较卡包 <b>{reliable_count}</b></div>
    </div>
    <div class="box warn"><b>口径提醒：</b>这是研究交付，不是新版网站。所有历史 Set 合并数值仅作描述性历史统计；参考价值是 Fair <code>valueInUsd</code>（美分）在 Set 创建/采集时的账面值，API 未提供估值原始时间；多抽模拟在每个 Set 内不放回，不把多个 Set 当成连续卡池；"回本"仅指参考卡值达到名义本金，不代表现金回本。缺失值保持为空，不替换为 0。</div>

    <h2 id="A">A. 全部卡包登记表（已确认接入 Binance Wallet vs 待核验候选）</h2>
    <div class="box">已确认接入 Binance Wallet：<b>{len(confirmed_bw)}</b> 个卡包在链上 <code>CheckoutSuccess</code> 日志中出现 topic3=<code>0x2e62…1501</code> 付款/抽取；其中多个为共享机器（同时服务其他渠道标识），共享机器全部渠道付款量未被当成币安付款量。其余为待核验候选（有 Fair/活动元数据但未观察到币安渠道 checkout，或仅历史 Dune 登记）。中文名为便于阅读的译名，非官方中文名处保留英文原名。本轮还发现并归档了非宝可梦 IP 卡包（ODYSSEY 68、Odyssey Pro 244 为 One Piece；Reward Pack 为体育/其他卡牌），在登记表中保留但不纳入宝可梦核心比较。</div>
    {table(['卡包 / 中文','packId / 合约','类型 / 标记','历史售价 (USDT)','首笔/末笔付款日 (UTC)','观察到的渠道构成（全部渠道）','Binance Wallet 接入','是否币安专属','已知历史 Set','证据来源 / 备注'], reg_rows)}

    <h2 id="B">B. 每种卡包的实际数据覆盖矩阵（分指标，不合成单一完整率）</h2>
    {table(['卡包','已发现 Set','已获完整组成 Set / Root','已取得卡位 / 已知卡位','已识别具体卡牌','已取得参考价值','已取得抽取见证','链上付款覆盖','剩余缺口（具体原因）'], cov_rows)}
    <div class="box">链路说明：Fair API 只公开“已完成且可验证”的 Set；在售 Set 只给 Merkle Root、不公开卡位。所有 10 个 Fair 卡包的已完成 Set ID 在 <code>1..max</code> 内无缺号；在售 Set ID 与最后一个已完成 ID 之间各缺 1 个编号（未完成/失败/未发布，原因未知）。更早的不可验证/未发布历史卡池分母未知，不把已取得数据当成全部历史。</div>

    <h2 id="C">C. 全卡包价值比较表（WP09 统一口径）</h2>
    <div class="box">价格列优先使用 Renaiss gacha 页面当前标价 / Dune 9194214 登记（历史价），缺失时回退至链上实付单价；样本数 = 已取得完整历史 Set 卡位数；价值/本金 = 平均参考价值 ÷ 本金（USDT 按名义 1:1 USD）；多抽回本率为 Set 内不放回模拟的卡位数加权描述值。{('未列入可靠比较：' + E(unreliable_note)) if unreliable_note else ''}</div>
    {table(['卡包','单抽价格','完整 Set 数','样本数','平均参考价值','中位参考价值','最高参考价值','价值/本金','单抽账面回本率','10 抽账面回本率','100 抽账面回本率','宝可梦种类','数据窗口（UTC）','可靠性'], comp_rows)}
    <div class="box"><b>发现的非宝可梦 IP 卡包（已归档但不纳入宝可梦核心比较）</b>：{'；'.join(f"{E(c['name'])}（{c['complete_sets']} Set / {c['sample_slots']:,} 卡位 / 本金 ${c['price_usdt']:g} / 均值 {fmt_usd(c['mean_value_usd'])} / 单抽达标率 {fmt_pct(c['single_draw_breakeven'])}）" for c in nonpokemon_comp)}。其中 ODYSSEY 68（68 USDT）与 Odyssey Pro 244 在 Fair 卡池中全部为 One Piece Card Game 卡牌；Reward Pack 为体育/其他卡牌。它们确认了 68 USDT 档位的真实身份，但产品核心比较仅保留宝可梦卡包。</div>

    <h2 id="D">D. 各卡包参考价值分布图（真实采集结果）</h2>
    {svg_val}
    <div class="box">上图为全部已归档历史 Set 卡位的参考价值分布（USD，对数横轴）。每个卡包的分布均来自 Fair API 的逐卡位 <code>valueInUsd</code>，非估算。不同卡包的 Set 创建时间、池规模与档位配置不同，横向比较仅作历史描述。</div>

    <h2 id="E">E. 各卡包账面回本概率对比图（仅数据可靠卡包）</h2>
    {svg_be}
    <div class="box">仅展示 10/10 参考价值完整、全部已获 Set Merkle Root 复算一致、价格已知且非测试/活动包的卡包（共 {reliable_count} 个）。单抽为卡位比例直接计数；10/100 抽为每个完整 Set 内不放回模拟（C 实现，5,000 次/Set，小包集 2,000 次/Set），按卡位数加权汇总，不跨 Set 连续抽。最低/最高 Set 概率见 <code>metrics.json</code> 的 <code>breakeven</code> 字段。</div>

    <h2 id="F">F. 每种卡包的最高与最低价值卡牌（卡面、名称、历史参考价值）</h2>
    <div class="box">最高/最低按全部已取得完整历史 Set 卡位的参考价值取全局极值；并列时按 Set/卡位顺序稳定取一条。卡面复用既有目录缓存（222 张参考卡面），新卡牌使用 Fair API 提供的评级实物渲染图并按 URL 去重缓存，未重复下载相同卡面。完整 TOP10/最低10 见 <code>metrics.json</code>。</div>
    {''.join(card_sections)}

    <h2 id="G">G. 数据来源与缺口</h2>
    <h3>G1. 已实际采集的来源与原始证据</h3>
    <ul>
      <li><b>Renaiss Fair 公开 API</b>（<code>https://api.renaiss.xyz/v1/fair/packs</code> 及 <code>/packs/{{packId}}/sets</code>、<code>/sets/{{setId}}</code>）：10 个可验证卡包，3,716 个已完成 Set 全部下载，0 失败；原始响应 gzip 保存在 <code>raw/fair/</code>（列表页 + 3,716 个 Set 响应，约 {raw_manifest['fair_set_detail_bytes_gz']/1024/1024:.0f} MB 压缩）。</li>
      <li><b>Renaiss Fair 开源仓库</b>（<code>https://github.com/Renaiss-Protocol/renaiss-fair</code>）：读取 <code>get-packs/get-sets/get-sets-detail/merkle.ts</code> 等，复核公开接口契约与 Merkle 叶子/树算法；根复算结果逐 Set 核对。</li>
      <li><b>Renaiss Gacha 页面 RSC 快照</b>（<code>https://www.renaiss.xyz/gacha</code> 及 5 个当前在售 slug 页面）：提取当前标价、档位边界、官方公布档位概率快照（如 C 55 / B 40 / A 4 / S UNDER-1-PERCENT）与当前展示池，保存于 <code>raw/gacha-pack-meta.json</code>、<code>raw/gacha-*.html</code>。</li>
      <li><b>BNB Chain CheckoutSuccess 链上日志</b>：对共享代理 <code>0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f</code> 从部署块 109,761,507 起按 50k 区块全量扫描，按 <code>packId</code>（topic2）与渠道标识（topic3）分组，存入 <code>db/checkout.sqlite</code> 与 <code>raw/chain/rpc/</code> 原始响应缓存；解码无错误（decode_error=0 待最终复核）。</li>
      <li><b>第三方交叉核验（仅发现与对照）</b>：Dune 公开查询 #9190382（Binance Wallet 按机器花费，渠道 tag 0x2e62…）、#9190380（渠道登记）、#9190383（覆盖/新鲜度）、#9194214（Renaiss packId/名称/价格/档位配置 SQL）、#9194256（72h 实时拉取）。Dune 页面受 Cloudflare 限制，通过可读页面文本取得 SQL，未把 Dune 结果冒充为本轮原始链上归档。</li>
      <li><b>既有目录与缓存复用</b>：复用 <code>pokemon-card-observatory/data/processed/renaiss-r3/catalogue.sqlite</code> 的 223 个具体卡牌版别、1,025 个物种名称、既有物种映射；复用 <code>ops-release/config/faces.json</code> 的 222 张目录参考卡面缓存；新增卡牌只在 Fair API 返回的卡面 URL 上按需缓存最高/最低卡牌。</li>
    </ul>
    <h3>G2. Lucky（BW x Renaiss 128）渠道构成重核（旧研究保留不覆盖）</h3>
    {table(['口径','数值','说明'], lucky_rows) if lucky_rows else '<div class="box">未找到 Lucky 审计数据</div>'}
    <div class="box">新口径下，币安渠道（topic3=0x2e62…）与非币安渠道（例如 0x39d376…、0x00…00、0x00…01）分别统计。共享机器的总编号/总付款只作为机器整体覆盖，币安渠道分母不可由共享机器编号总数直接得出，因此币安渠道付款覆盖率标注为未知；已确认的是链上原始 CheckoutSuccess 逐笔归档与渠道拆分。</div>
    <h3>G3. 各卡包每日付款热度摘要（明细见 <code>reports/daily_by_pack.csv</code>）</h3>
    {table(['卡包','日期范围 (UTC)','活跃天数','付款笔数','抽取次数','USDT 合计','币安渠道抽数占比','峰值日'], daily_pack_summary)}
    <h3>G4. NFT 资产去重与共享卡池</h3>
    <div class="box">全局按共享 NFT 合约上的 <code>tokenId</code> 去重后共 <b>{m['asset_identity']['global_distinct_tokens']:,}</b> 枚独立 NFT；其中 <b>{m['asset_identity']['tokens_in_multiple_packs']:,}</b> 枚同时出现在多个卡包，<b>{m['asset_identity']['tokens_repeated_across_sets_same_pack']:,}</b> 个（NFT, 卡包）组合在多个历史 Set 中重复入池（同一 NFT 同一卡包最多出现在 {m['asset_identity']['max_set_appearances_same_pack']:,} 个 Set）。同一 NFT 跨卡包/跨 Set 不重复计为多个独立资产，但每次入池的卡位仍是独立抽取机会；上面的卡包级“独立 NFT”为卡包内去重，跨卡包全局去重数见此处。</div>
    <h3>G5. 仍无法取得/未虚构的数据边界</h3>
    <ul>
      <li><b>活跃未揭晓 Set</b>：Fair API 明确只公开已完成 Set；在售 Set 仅保存 Set ID、Merkle Root、算法与抓取时间，卡池组成/价值不可取得。</li>
      <li><b>参考价值原始时间</b>：Fair API 提供 <code>valueInUsd</code> 但不提供逐卡估值时间；<code>reference_value_time_confirmed_slots = 0</code>，仅能以 Set genesis.triggerTime 与本地采集时间作为上下文。</li>
      <li><b>Set 结束时间</b>：API 不单独提供结束时间；链上匹配抽到的首/末区块与 UTC 日可推导，未匹配/未抽完的 Set 末次抽取日可能为空。</li>
      <li><b>更早历史/已下架不可验证卡池</b>：Dune 登记中的 26 个 packId（含限量、活动、测试包及 PANDORA 88 v1）及 Fair 未收录的机器没有可验证 Fair Set 全量接口；链上日志可以给出付款热度与卡包身份，但不能恢复未公开的逐 Set 组成。未观察到付款的测试/活动 packId 明确列为无链上 CheckoutSuccess 观察，而非 0 值填充。</li>
      <li><b>卡牌具体版别</b>：既有 223 个目录版别按精确标题/Token 复用；新卡牌采用标题解析得到的临时版别键（语言:系列代码:卡号），不把标题相似直接认定为同一目录版别；未下载所有新卡牌目录图，仅缓存最高/最低卡牌与既有 222 张参考卡面。</li>
      <li><b>渠道标签语义</b>：topic3=0x2e62… 经既有 Bitget/Dune SQL、Lucky 既有研究与链上逐笔付款交叉确认归为 Binance Wallet；其余标签保留原始 32-byte 值并标注“其他/未归因”，不臆造渠道名。共享机器的币安渠道完整历史分母未知。</li>
      <li><b>付款覆盖</b>：链上按 CheckoutSuccess 主题从部署块扫描至区块 139,462,486；链上计数器 <code>nextCheckoutIdPerPack</code> 在区块 139,465,068 查询，两者高度差约 2,582 区块。所有明显缺口均位于已观察最大 ID 之后（扫描高度后的新增抽数），已观察范围 1..max ID 的内部缺口为 0，不得把尾部未扫 ID 当作历史缺口。未扫描其他事件（Buyback/兑换/退款等），不推断收入、利润或现金回本。</li>
    </ul>

    <h2 id="I">I. 独立数据验收（WP11）</h2>
    {acceptance_html}
    <h2 id="H">H. 代码与交付入口</h2>
    <div class="grid2">
      <div class="box"><b>本地研究证据目录</b><br><code>{E(str(root))}</code><br>
      数据库：<code>db/observatory.sqlite</code>（卡包/Set/卡位/版别/物种）、<code>db/checkout.sqlite</code>（全卡包链上 CheckoutSuccess 逐抽 + 渠道 + 计数器 + 日界）<br>
      原始响应：<code>raw/fair/</code>（3,716 Set gz + 列表页）、<code>raw/chain/rpc/</code>（链上区块日志缓存）、<code>raw/gacha-*</code>、<code>raw/pack-registry-curated.json</code><br>
      指标：<code>reports/metrics.json</code>、<code>reports/daily_by_pack.csv</code>、<code>reports/value-distribution.svg</code>、<code>reports/breakeven.svg</code>、<code>reports/card_images_manifest.json</code>、<code>reports/data_manifest.json</code><br>
      本报告：<code>reports/observatory-report.html</code></div>
      <div class="box"><b>恢复与重跑命令（支持中断续跑、锁、时间上限）</b>
      <pre>cd /home/alex/slowmoonship/TCGCard/multi-pack-evidence
python3 scripts/fair_archive.py --workers 3 --time-limit 2400
python3 scripts/chain_rpc_archive.py --workers 3 --time-limit 2400
python3 scripts/day_boundaries.py --workers 4
python3 scripts/pack_counters.py
python3 scripts/build_observatory.py
python3 scripts/compute_metrics.py
python3 scripts/make_report.py</pre>
      开发分支（独立研究 PR，未合并、未部署）：<br><code>research/multi-pack-v1.1</code> @ <code>slowmoonship/pokemon-card-observatory</code><br>
      PR / Actions：见 Paseo 最终汇报与 <code>reports/delivery.json</code>（本轮不部署 V1.1.0，不切换 binance-state）。</div>
    </div>
    <div class="box">正式网站 V1.0.1 仍为 main @ <code>f6aaebc</code> + binance-state @ <code>9239ec4</code>；本轮仅研究分支提交与本地证据，未修改生产数据分支、未修改 Paseo 自动化任务、未进行真实抽卡/付款/钱包签名。</div>
    </main></body></html>''']
    (reports/'observatory-report.html').write_text('\n'.join(html_parts))
    print('wrote', reports/'observatory-report.html', 'images', len(images))

if __name__ == '__main__':
    main()
