#!/usr/bin/env python3
"""Build the local GATE-DATA review HTML and SVG charts from public JSON artifacts."""
import argparse, html, json, math, os, sqlite3, subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path('/home/alex/slowmoonship/TCGCard/multi-pack-evidence')
REPO = Path('/home/alex/slowmoonship/TCGCard/multi-pack-repo')
COLORS = {'bronze': '#b87333', 'silver': '#7b8794', 'gold': '#c79a1a', 'lucky': '#7b4cc2', 'storm': '#2b6cb0'}

def esc(s): return html.escape(str(s)) if s is not None else ''
def usd(v, nd=2):
    if v is None: return '<span class="unknown">未知</span>'
    return f"${v:,.{nd}f}"
def pct(v, nd=2):
    if v is None: return '<span class="unknown">未知</span>'
    return f"{v*100:.{nd}f}%"
def dtnow(): return datetime.now(timezone.utc).isoformat(timespec='seconds')

def chart_value_distribution(obs, out_path, cfg):
    packs = cfg['core_packs']
    lo, hi, bins = math.log10(10.0), math.log10(10000.0), 36
    W, left, right = 1040, 150, 30
    row_h = 108; top = 54; H = top + row_h * len(packs) + 42
    colors = [COLORS[p['key']] for p in packs]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="五种卡包历史参考卡值分布（对数横轴）">',
             '<rect width="100%" height="100%" fill="#ffffff"/>',
             f'<text x="{left}" y="26" font-family="Arial, sans-serif" font-size="18" font-weight="700" fill="#17202a">五种卡包历史参考卡值分布（Fair valueInUsd，对数横轴）</text>',
             f'<text x="{left}" y="44" font-family="Arial, sans-serif" font-size="11" fill="#667085">纵轴为各卡包全部已完成 Set 的卡位占比；竖线：红色=单抽价格，蓝灰=历史中位参考卡值</text>']
    plot_w = W - left - right
    # x grid
    for val in [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]:
        x = left + (math.log10(val) - lo) / (hi - lo) * plot_w
        parts.append(f'<line x1="{x:.1f}" y1="{top-6}" x2="{x:.1f}" y2="{H-34}" stroke="#e4e7ec" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="{H-18}" font-family="Arial, sans-serif" font-size="10" text-anchor="middle" fill="#667085">${val:,}</text>')
    for i, p in enumerate(packs):
        pid = p['pack_id']; y0 = top + i * row_h
        vals = [int(r[0]) for r in obs.execute('SELECT value_minor FROM slots WHERE pack_id=? AND value_minor IS NOT NULL', (pid,))]
        histc = [0] * bins
        for c in vals:
            v = c / 100.0
            if v <= 0: continue
            idx = int((math.log10(max(v, 10.0)) - lo) / (hi - lo) * bins)
            idx = min(bins - 1, max(0, idx)); histc[idx] += 1
        mx = max(histc) or 1
        color = colors[i]
        parts.append(f'<text x="14" y="{y0+26}" font-family="Arial, sans-serif" font-size="14" font-weight="700" fill="#17202a">{esc(p["binance_name"])}</text>')
        parts.append(f'<text x="14" y="{y0+43}" font-family="Arial, sans-serif" font-size="10" fill="#667085">{esc(p["machine_name"])}</text>')
        parts.append(f'<text x="14" y="{y0+58}" font-family="Arial, sans-serif" font-size="10" fill="#667085">{len(vals):,} 卡位</text>')
        parts.append(f'<line x1="{left}" y1="{y0+84}" x2="{left+plot_w}" y2="{y0+84}" stroke="#d0d5dd" stroke-width="1"/>')
        bw = plot_w / bins
        for j, c in enumerate(histc):
            if c <= 0: continue
            bh = (c / mx) * 62
            x = left + j * bw
            parts.append(f'<rect x="{x:.1f}" y="{y0+84-bh:.1f}" width="{max(1.0,bw-1.4):.1f}" height="{bh:.1f}" fill="{color}" opacity="0.82"><title>${10**(lo+(hi-lo)*(j+0.5)/bins):,.0f}: {c/len(vals)*100:.2f}%</title></rect>')
        # median and price markers
        sv = sorted(vals); med = (sv[(len(sv)-1)//2] + sv[len(sv)//2]) / 2 / 100.0
        for marker, mcol, label in [(p['price_usdt'], '#d92d20', '价格'), (med, '#344054', '中位')]:
            if marker and marker > 0:
                x = left + (math.log10(max(marker, 10.0)) - lo) / (hi - lo) * plot_w
                parts.append(f'<line x1="{x:.1f}" y1="{y0+12}" x2="{x:.1f}" y2="{y0+88}" stroke="{mcol}" stroke-width="1.6" stroke-dasharray="4 3"/>')
                parts.append(f'<text x="{x+3:.1f}" y="{y0+12}" font-family="Arial, sans-serif" font-size="9" fill="{mcol}">{label} ${marker:,.2f}</text>')
    parts.append('</svg>')
    out_path.write_text('\n'.join(parts))

def chart_pnl(obs, out_path, cfg, be):
    packs = cfg['core_packs']
    bins = [(-1.0, -0.75, '<-75%'), (-0.75, -0.5, '-75~-50%'), (-0.5, -0.25, '-50~-25%'), (-0.25, -0.1, '-25~-10%'), (-0.1, 0.0, '-10~0%'), (0.0, 0.1, '0~+10%'), (0.1, 0.25, '+10~25%'), (0.25, 0.5, '+25~50%'), (0.5, 1.0, '+50~100%'), (1.0, 2.0, '+100~200%'), (2.0, 999, '>+200%')]
    W, left, right = 1040, 150, 30; row_h = 118; top = 62; H = top + row_h * len(packs) + 50
    plot_w = W - left - right; bw = plot_w / len(bins)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="首小时90%回购情景单抽盈亏分布（相对本金）">',
             '<rect width="100%" height="100%" fill="#ffffff"/>',
             f'<text x="{left}" y="24" font-family="Arial, sans-serif" font-size="18" font-weight="700" fill="#17202a">首小时 90% 回购情景单抽盈亏分布（相对单抽本金，当前规则历史情景复算）</text>',
             f'<text x="{left}" y="43" font-family="Arial, sans-serif" font-size="11" fill="#667085">纵轴为抽中卡位占比；盈亏 = Fair valueInUsd × 90% − 单抽价格。不是实际现金回本率；Lucky 正式回购未知。</text>']
    for i, p in enumerate(packs):
        y0 = top + i * row_h; color = COLORS[p['key']]
        parts.append(f'<text x="14" y="{y0+26}" font-family="Arial, sans-serif" font-size="14" font-weight="700" fill="#17202a">{esc(p["binance_name"])}</text>')
        parts.append(f'<text x="14" y="{y0+43}" font-family="Arial, sans-serif" font-size="10" fill="#667085">{esc(p["machine_name"])}</text>')
        parts.append(f'<text x="14" y="{y0+58}" font-family="Arial, sans-serif" font-size="10" fill="#667085">本金 ${p["price_usdt"]:g}</text>')
        parts.append(f'<line x1="{left}" y1="{y0+90}" x2="{left+plot_w}" y2="{y0+90}" stroke="#d0d5dd" stroke-width="1"/>')
        if p['key'] == 'lucky':
            parts.append(f'<text x="{left+20}" y="{y0+42}" font-family="Arial, sans-serif" font-size="13" fill="#667085">未知：Lucky 逐卡 BBBV 提升值未公开；不将 valueInUsd × 90% 宣称为真实回购结果。</text>')
            parts.append(f'<text x="{left+20}" y="{y0+62}" font-family="Arial, sans-serif" font-size="11" fill="#98a2b3">JSON 仅保留明确标注的条件上下界敏感性，不作为正式产品指标。</text>')
            continue
        vals = [int(r[0]) for r in obs.execute('SELECT value_minor FROM slots WHERE pack_id=? AND value_minor IS NOT NULL', (p['pack_id'],))]
        price_cents = int(round(p['price_usdt'] * 100)); counts = [0] * len(bins); n = len(vals)
        for vc in vals:
            pnl = vc * 0.9 - price_cents  # cents, exact enough for display bins
            rel = pnl / price_cents
            idx = next((j for j, (a, b, _) in enumerate(bins) if a <= rel < b), len(bins) - 1)
            counts[idx] += 1
        mx = max(counts) or 1
        for j, c in enumerate(counts):
            if c <= 0: continue
            bh = (c / mx) * 66; x = left + j * bw + 3
            parts.append(f'<rect x="{x:.1f}" y="{y0+90-bh:.1f}" width="{bw-6:.1f}" height="{bh:.1f}" fill="{color}" opacity="{0.55 if j < 5 else 0.88}"><title>{bins[j][2]}: {c/n*100:.2f}%</title></rect>')
            if c / n >= 0.025:
                parts.append(f'<text x="{x+(bw-6)/2:.1f}" y="{y0+86-bh:.1f}" font-family="Arial, sans-serif" font-size="9" text-anchor="middle" fill="#344054">{c/n*100:.1f}%</text>')
        # zero line roughly bin boundary between loss and profit
        xzero = left + 5 * bw
        parts.append(f'<line x1="{xzero:.1f}" y1="{y0+16}" x2="{xzero:.1f}" y2="{y0+94}" stroke="#d92d20" stroke-width="1.2" stroke-dasharray="4 3"/>')
        parts.append(f'<text x="{xzero+3:.1f}" y="{y0+30}" font-family="Arial, sans-serif" font-size="9" fill="#d92d20">盈亏平衡</text>')
    # x labels under final row baseline
    ylab = H - 18
    for j, (_, _, label) in enumerate(bins):
        x = left + j * bw + bw / 2
        parts.append(f'<text x="{x:.1f}" y="{ylab}" font-family="Arial, sans-serif" font-size="8.5" text-anchor="middle" fill="#667085">{esc(label)}</text>')
    parts.append('</svg>')
    out_path.write_text('\n'.join(parts))

def img_tag(item, base=''):
    img = item.get('card_image') or {}
    src = img.get('cached_file')
    if src:
        return f'<img src="{esc(src)}" alt="{esc(item["names"]["zh"] or item["names"]["en"])}" loading="lazy">'
    return '<div class="noimg">无图</div>'

def card_cell(x, show_share=True):
    ident = x['identity']; names = x['names']; bb = x.get('modeled_first_hour_90pct_buyback')
    if bb:
        bbtxt = f"首小时90%模型 ${bb['first_hour_90pct_range_usd'][0]:,.2f}–${bb['first_hour_90pct_range_usd'][1]:,.2f}"
        bbcls = 'modeled'
    else:
        bbtxt = '回购未知（Lucky 提升未公开）'; bbcls = 'unknown'
    return f'''<div class="card">
      <div class="thumb">{img_tag(x)}</div>
      <div class="cardbody">
        <div class="rank">#{x['rank']}</div>
        <div class="zh">{esc(names['zh'])}</div>
        <div class="en">{esc(names['en'])}</div>
        <div class="orig">{esc(names['original'])}</div>
        <div class="meta">{esc(ident['issuer'])} {esc(ident['grade'])} {esc(ident['grade_label'])} · {esc(ident['language'])} · {esc(ident['series_name'])} #{esc(ident['card_number'])}</div>
        <div class="metric"><b>{x['historical_count']:,}</b> 次 · {pct(x['historical_share'],3)} <span class="muted">(池内卡位)</span></div>
        <div class="metric">Binance 已匹配 <b>{x['binance_observed_count']:,}</b> · {pct(x['binance_observed_share'],3)}</div>
        <div class="metric">参考值中位 <b>${x['reference_value_median_usd']:,.2f}</b> <span class="muted">(${x['reference_value_min_usd']:,.2f}–${x['reference_value_max_usd']:,.2f})</span></div>
        <div class="metric"><span class="{bbcls}">{esc(bbtxt)}</span></div>
        <div class="metric muted">实际已核验回购：未知（无逐抽闭环）</div>
      </div>
    </div>'''

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=str(ROOT)); ap.add_argument('--repo', default=str(REPO))
    ap.add_argument('--commit', default=''); ap.add_argument('--tests', default=''); ap.add_argument('--pr-url', default='https://github.com/slowmoonship/pokemon-card-observatory/pull/9')
    args = ap.parse_args()
    root = Path(args.root); repo = Path(args.repo)
    data_dir = root / 'reports/gate-data'; data_dir.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((repo / 'config/gate-data.json').read_text())
    J = lambda n: json.loads((data_dir / n).read_text())
    snap = J('official-pack-snapshots.json'); audit = J('valuation-field-audit.json'); rules = J('buyback-rules.json'); be = J('pack-breakeven.json'); rankings = J('pack-card-rankings.json'); cov = J('coverage-matrix.json'); cmp_ = J('pack-comparison.json'); bev = J('buyback-evidence.json'); images = J('card-image-manifest.json'); registry = J('pack-registry.json')
    obs = sqlite3.connect(f'file:{root}/db/observatory.sqlite?mode=ro', uri=True)
    chart_value_distribution(obs, data_dir / 'value-distribution.svg', cfg)
    chart_pnl(obs, data_dir / 'buyback-pnl-distribution.svg', cfg, be)
    be_by_key = {p['key']: p for p in be['core_packs']}; rk_by_key = {p['key']: p for p in rankings['packs']}; cov_by_pid = {p['pack_id']: p for p in cov['packs']}; cmp_by_key = {p['key']: p for p in cmp_['core_packs']}
    commit = args.commit or '（提交生成后回填）'
    commit = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip() or commit if commit.startswith('（') else commit
    # ---------- Table 1 ----------
    t1 = ''.join(f'''<tr><td><b>{esc(c['binance_name'])}</b><div class="muted">{esc(c['binance_name_zh'])} · {esc(c['machine_name'])}</div></td>
      <td>${r['price_usdt']:g}</td><td>{usd(r['official_current_expected_value_usd'])}<div class="muted">metadata{'；active-set '+usd(r['official_active_set_expected_value_usd']) if r['official_active_set_expected_value_usd'] is not None else ''}</div></td>
      <td>{usd(r['historical_mean_reference_value_usd'])}</td><td>{usd(r['historical_median_reference_value_usd'])}</td><td>{usd(r['historical_max_reference_value_usd'])}</td>
      <td>{r['historical_sets']:,} Set<div class="muted">{r['historical_slots']:,} 卡位</div></td></tr>''' for c in cfg['core_packs'] for r in [cmp_by_key[c['key']]])
    # ---------- Table 2 ----------
    def first_hour_row(c):
        rk = rk_by_key[c['key']]; sc = be_by_key[c['key']]['draw_scenarios']['1']; bb = sc['buyback_scenarios'].get('first_hour')
        if c['key'] == 'lucky':
            return f'''<tr><td><b>{esc(c['binance_name'])}</b><div class="muted">{esc(c['machine_name'])}</div></td><td>{pct(sc['reference_value_break_even']['break_even_probability'])}<div class="muted">仅 pre-bonus Fair valueInUsd ≥ 本金</div></td>
              <td><span class="unknown">未知</span><div class="muted">逐卡 BBBV 提升未公开；不得将 valueInUsd × 90% 当作真实回购</div></td><td><span class="unknown">未知</span></td><td><span class="unknown">未知</span></td><td><span class="unknown">未知</span></td><td><span class="unknown">未知</span></td></tr>'''
        return f'''<tr><td><b>{esc(c['binance_name'])}</b><div class="muted">{esc(c['machine_name'])}</div></td><td>{pct(sc['reference_value_break_even']['break_even_probability'])}</td>
          <td>{pct(bb['break_even_probability'])}<div class="muted">modeled · 当前规则历史情景</div></td><td>${bb['mean_payout_usd']:,.2f}</td><td>${bb['median_payout_usd']:,.2f}</td><td>${bb['mean_profit_usd']:,.2f}</td><td>${bb['median_profit_usd']:,.2f}</td></tr>'''
    t2 = ''.join(first_hour_row(c) for c in cfg['core_packs'])
    # full scenario table rows for details
    full_rows = []
    for c in cfg['core_packs']:
        for n in ['1', '10', '100']:
            sc = be_by_key[c['key']]['draw_scenarios'][n]
            for w, label in [('first_hour', '首小时 90%'), ('hours_1_24', '1–24h 85%'), ('hours_24_72', '24–72h 50%')]:
                b = sc['buyback_scenarios'].get(w, {})
                if b.get('data_status') == 'unknown':
                    full_rows.append(f'<tr><td>{esc(c["binance_name"])}</td><td>{n} 抽</td><td>{label}</td><td>{pct(sc["reference_value_break_even"]["break_even_probability"])}</td><td colspan="7" class="unknown">未知：Lucky 逐卡 BBBV 提升未公开</td></tr>')
                else:
                    full_rows.append(f'<tr><td>{esc(c["binance_name"])}</td><td>{n} 抽</td><td>{label}</td><td>{pct(sc["reference_value_break_even"]["break_even_probability"])}</td><td>{pct(b["break_even_probability"])}</td><td>${b["mean_payout_usd"]:,.2f}</td><td>${b["median_payout_usd"]:,.2f}</td><td>{pct(b["mean_recovery_ratio"])}</td><td>{pct(b["median_recovery_ratio"])}</td><td>${b["mean_profit_usd"]:,.2f}</td><td>${b["median_profit_usd"]:,.2f}</td></tr>')
    full_table = '<table class="compact"><thead><tr><th>卡包</th><th>抽数</th><th>窗口</th><th>参考卡值回本率</th><th>回购回本率</th><th>平均回购</th><th>中位回购</th><th>平均回收比例</th><th>中位回收比例</th><th>平均盈亏</th><th>中位盈亏</th></tr></thead><tbody>' + ''.join(full_rows) + '</tbody></table>'
    # ---------- Table 3 common card grids ----------
    def pack_cards_grid(pk, list_key):
        return ''.join(card_cell(x) for x in pk[list_key])
    common_sections = []
    for c in cfg['core_packs']:
        pk = rk_by_key[c['key']]
        common_sections.append(f'''<div class="packblock"><h3>{esc(c['binance_name'])} {esc(c['binance_name_zh'])} · {esc(c['machine_name'])} <span class="muted">最常见具体卡牌 TOP 5</span></h3>
          <div class="denom">历史分母：{pk['denominators']['historical_completed_sets']:,} 个已完成 Set / {pk['denominators']['historical_slots']:,} 个卡位；Binance 渠道已匹配历史抽数：{pk['denominators']['binance_observed_slots']:,}（占比以各自分母计算，非当前剩余卡池实时概率）</div>
          <div class="cards">{pack_cards_grid(pk, 'common_top5')}</div></div>''')
    highlow_sections = []
    for c in cfg['core_packs']:
        pk = rk_by_key[c['key']]
        highlow_sections.append(f'''<details class="packblock"><summary><b>{esc(c['binance_name'])}</b> · 最高/最低价值卡牌 TOP 5（按评级版别中位参考值排序）</summary>
          <h4>最高价值 TOP 5</h4><div class="cards">{pack_cards_grid(pk, 'high_value_top5')}</div>
          <h4>最低价值 TOP 5</h4><div class="cards">{pack_cards_grid(pk, 'low_value_top5')}</div></details>''')
    # ---------- Lucky section ----------
    lc = be_by_key['lucky']['draw_scenarios']['1']['conditional_sensitivity']
    lucky_html = f'''<ul>
      <li><b>官方已确认：</b>Lucky $128 为 Binance Wallet 专属包；抽到符合条件的卡牌时 BBBV 会增加，增加幅度因卡而异；Community Offer 使用提升后的 BBBV 乘以对应时间档位费率；标准 90%/85%/50% 时间窗口不变（Renaiss 官方 X，2026-11-25；Renaiss 文档确认 bonusBps/originalBuybackBaseValueInUSD 字段且返回的 base/tier 金额已包含 bonus）。</li>
      <li><b>未取得 / 不可确认：</b>官方 Medium 指南在当前网络环境未能直接抓取；官方公开 Gacha API 对 Lucky 需要 builder key，未绕过。Lucky 当前官方 EV、最高值、逐卡资格清单和逐卡 bonusBps 未取得；不能把社区指南当作官方逐卡数据。</li>
      <li><b>社区指南（二手来源，2026-12-10 更新）给出的暂定口径：</b>名称含 “Pikachu” 的卡牌可获提升；档位目标区间 C +30–40%、B +20–30%、A +10–15%、S +5–10%。仅用于条件敏感性，不进入正式产品指标。</li>
      <li><b>条件敏感性（仅单抽、首小时 90%，非正式回购结果）：</b>假定仅名称含 Pikachu 的卡牌按档位下限/上限提升，Pikachu 卡位 {lc['eligible_slots']:,}/{lc['slots']:,}（{lc['eligible_slot_share']*100:.2f}%）；无提升基线：回本率 {lc['no_bonus_baseline']['break_even_probability']*100:.2f}%，平均回购 ${lc['no_bonus_baseline']['mean_payout_usd']:.2f}；下限：回本率 {lc['lower_bound_if_eligible_at_tier_min_bonus']['break_even_probability']*100:.2f}%，平均回购 ${lc['lower_bound_if_eligible_at_tier_min_bonus']['mean_payout_usd']:.2f}；上限：回本率 {lc['upper_bound_if_eligible_at_tier_max_bonus']['break_even_probability']*100:.2f}%，平均回购 ${lc['upper_bound_if_eligible_at_tier_max_bonus']['mean_payout_usd']:.2f}。未采用范围中点，Lucky 正式回购概率保持未知。</li>
      <li><b>是否已包含在 Fair valueInUsd：</b>Fair valueInUsd 是入池/Set 形成时写入 Merkle Leaf 的基础价值，不是抽取后 Lucky 提升值；不能再次把提升乘到最终报价上重复计算，也不能把提升后的 BBBV 当作 Fair 历史值。</li>
    </ul>'''
    # ---------- BBBV section ----------
    field_rows = ''.join(f'<tr><td><code>{esc(k)}</code></td><td>{esc(v.get("api_field") or v.get("source") or "")}</td><td>{esc(v.get("status") or "")}</td><td>{esc(v.get("meaning") or v.get("fixed") or v.get("formula_documented") or "")}</td></tr>' for k, v in audit['field_definitions'].items())
    concl_rows = ''.join(f'<tr><td><b>{esc(x["pack"])}</b></td><td>{esc(x["fair_reference_value"]["status"])}</td><td>{esc(x["base_buyback_value"]["status"])}</td><td>{esc(x["boosted_buyback_value"]["status"])}</td><td>{esc(x["quoted_buyback_amount"]["status"])}</td><td>{esc(x["actual_net_received"]["status"])}</td></tr>' for x in audit['pack_conclusions'])
    # ---------- Coverage table ----------
    cov_rows = []
    for c in cfg['core_packs']:
        p = cov_by_pid[c['pack_id']]; h = cmp_by_key[c['key']]
        gaps = '；'.join(p.get('gate_data_gaps', []))
        cov_rows.append(f'''<tr><td><b>{esc(c['binance_name'])}</b></td><td>{p['fair']['discovered_sold_sets']:,}</td><td>{p['fair']['acquired_slots']:,}</td><td>{p['merkle_root_evidence']['local_vs_api_match']:,}/{p['merkle_root_evidence']['sets_api_served']:,}</td><td>{p['merkle_root_evidence']['direct_onchain_match']:,}/{p['merkle_root_evidence']['sets_api_served']:,}</td><td>{h['official_current_expected_value_status']}</td><td>{'unknown' if c['key']=='lucky' else 'modeled'}</td><td>unknown（0 个闭环；旧 604 标识未解）</td><td>{esc(gaps)}</td></tr>''')
    merkle = cov['merkle_root_summary']; pay = cov['payment_evidence_summary']
    gaps_list = '''<ul>
      <li><b>Lucky：</b>逐卡 BBBV 提升值 / 官方当前 EV 与最高值 / 真实回购报价与实际 USDT 到账未取得；正式回购概率未知。</li>
      <li><b>真实回购关联：</b>旧 595 笔 BuybackSuccess / 604 个 32-byte 标识与新 889,881 个抽取见证交集为 0；无法确认 packId/Set/checkout/卡牌/付款成本闭环。0 个已关联真实回购样本，不得把未匹配当作未回购。</li>
      <li><b>付款证据：</b>CheckoutSuccess 全量解码；USDT Transfer 仅完成定向 25 笔（5 核心包各 5 笔）回执核对 25/25，全历史逐笔 Transfer 未对账；旧 Lucky 付款证据保留单独口径。</li>
      <li><b>估值时间与版别：</b>Fair API 不提供逐卡估值时间，valuation_date=unknown；134 个排行目标卡面中 14 个命中既有目录版别，其余 120 个为标题解析的临时版别，不能把解析成功当作目录版别已确认；但图片均取自同一 Fair 卡位的真实评级卡面渲染。</li>
      <li><b>历史规则：</b>90/85/50 为当前公开规则；对历史卡池是当前规则历史情景复算，不代表每一笔历史抽取当时实际适用的回购规则。</li>
    </ul>'''
    # counts/tests
    tests_txt = args.tests or '见下方最新测试结果（回填）'
    html_doc = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pokémon Card Observatory · V1.1.0 GATE-DATA 卡包核心数据验收</title>
<style>
:root{{--ink:#17202a;--muted:#667085;--line:#e4e7ec;--bg:#f7f8fa;--card:#fff;--accent:#1d4ed8;--warn:#b54708;--bad:#b42318;--ok:#067647}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC","Microsoft YaHei",Arial,sans-serif;line-height:1.55}}
.wrap{{max-width:1280px;margin:0 auto;padding:28px 22px 70px}} h1{{font-size:27px;margin:0 0 6px}} h2{{font-size:21px;margin:38px 0 10px;border-left:5px solid var(--accent);padding-left:11px}} h3{{font-size:16px;margin:24px 0 4px}} h4{{margin:16px 0 8px}}
.sub{{color:var(--muted);font-size:13px}} .box{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:15px 18px;margin:12px 0}} .callout{{border-left:4px solid var(--accent)}}
.badges span{{display:inline-block;font-size:11px;padding:2px 8px;border-radius:20px;border:1px solid var(--line);margin:2px 4px 2px 0;background:#fff}}
.verified{{color:var(--ok)}} .modeled{{color:#175cd3}} .partial{{color:var(--warn)}} .unknown{{color:var(--bad);font-weight:600}} .muted{{color:var(--muted);font-weight:400}} table{{width:100%;border-collapse:collapse;background:#fff;font-size:13px;margin:10px 0 16px}} th,td{{border:1px solid var(--line);padding:8px 9px;text-align:left;vertical-align:top}} th{{background:#eef2f7;font-weight:700;white-space:nowrap}} tr:nth-child(even) td{{background:#fbfcfd}} table.compact{{font-size:11.5px}} table.compact th,table.compact td{{padding:5px 6px}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:14px}} @media(max-width:900px){{.grid2{{grid-template-columns:1fr}}}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:8px;overflow:auto}} .chart img{{width:100%;height:auto;min-width:760px;display:block}}
.packblock{{margin-top:16px}} .cards{{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin-top:8px}} @media(max-width:1150px){{.cards{{grid-template-columns:repeat(3,minmax(0,1fr))}}}} @media(max-width:720px){{.cards{{grid-template-columns:repeat(1,minmax(0,1fr))}}}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden;display:flex;flex-direction:column;min-width:0}} .thumb{{height:182px;background:#f2f4f7;display:flex;align-items:center;justify-content:center;padding:7px}} .thumb img{{height:168px;width:auto;max-width:100%;object-fit:contain;border-radius:5px;box-shadow:0 2px 8px #10182822}} .noimg{{color:var(--muted);font-size:12px}}
.cardbody{{padding:9px 10px 11px;font-size:11px}} .rank{{font-size:11px;color:var(--muted)}} .zh{{font-size:14px;font-weight:800;line-height:1.25}} .en{{font-size:11.5px;font-weight:700;color:#344054}} .orig{{font-size:10.5px;color:var(--muted);margin-bottom:4px}} .meta{{color:var(--muted);border-top:1px dashed var(--line);padding-top:4px;margin-bottom:4px;word-break:break-word}} .metric{{margin:2px 0;word-break:break-word}}
.denom{{font-size:12px;color:var(--muted);margin-bottom:2px}} details.packblock{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px 14px}} details summary{{cursor:pointer;font-size:14px}} code{{font-size:11.5px;background:#f2f4f7;padding:1px 4px;border-radius:4px}} ul{{margin:8px 0;padding-left:22px}} li{{margin:5px 0;font-size:13px}} .small{{font-size:12px;color:var(--muted)}} .two-col{{display:grid;grid-template-columns:1fr 1fr;gap:14px}} @media(max-width:900px){{.two-col{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<h1>Pokémon Card Observatory · V1.1.0 GATE-DATA 卡包核心数据验收</h1>
<div class="sub">生成时间：{dtnow()} · 研究分支 <code>research/multi-pack-v1.1</code> · 研究 PR <a href="{esc(args.pr_url)}">#9</a> · 最新提交 <code>{esc(commit)}</code> · 正式版本基线仍为 <code>binance-v1.0.1</code>（main f6aaebc）· 本地验收页，不部署生产前端</div>
<div class="box callout"><b>范围：</b>只围绕普通玩家两个问题——我最可能抽到什么卡？抽完能不能回本？核心仅五种 Pokemon 卡包：Bronze $28、Silver $48、Gold $88、Lucky $128、Storm $184。Navigator/Captain 为 One Piece 仅保留原始数据；PANDORA 248 无可靠币安接入证据不纳入核心；旧 PANDORA 88 不再是币安主要 Gold 机器（Plus 29,694 次 vs 旧版 7 次 Binance 渠道抽取）。
<div class="badges" style="margin-top:8px"><span class="verified">verified 已验证</span><span class="modeled">modeled 模型复算</span><span class="partial">partial 部分/有假设</span><span class="unknown">unknown 未知</span></div></div>
<div class="grid2">
<div class="box"><b>Merkle Root 三级证据</b><br>本地复算 <b>{merkle['local_vs_api_match']:,}/{merkle['sets_total']:,}</b> 与 Fair API 一致；直接链上 <code>merkleRoots</code> 核验 <b>{merkle['direct_onchain_match']:,}/{merkle['sets_total']:,}</b> 一致（固定区块 {merkle['pinned_block']:,}）。不是只做了本地与 API 比较。</div>
<div class="box"><b>付款与回购证据分开</b><br>CheckoutSuccess 全量解码 491,164 笔 / 950,998 抽（事件口径）；USDT Transfer 仅定向样本 25/25 一致（回执口径）；真实回购闭环 0 条，旧 604 个标识未匹配；实际现金回本率仍为 <span class="unknown">未知</span>。</div></div>

<h2>表一：五种卡包价值比较</h2>
<table><thead><tr><th>卡包（币安 / 机器）</th><th>单抽价格</th><th>官方当前预期价值</th><th>历史平均参考卡值</th><th>历史中位参考卡值</th><th>历史最高参考卡值</th><th>历史统计抽数（已完成 Set / 卡位）</th></tr></thead><tbody>{t1}</tbody></table>
<div class="small">口径：官方当前预期价值取 Renaiss 公开包配置 <code>expectedValueInUsd</code>（美元分）；另列 active-set 平均作为不同字段。Bronze/Silver/Gold/Storm 与用户 2026-12-15 观测逐项对照：价格、预期价值（metadata）和当前最高值均相符（Bronze UI 最高 280 为取整/当前展示，live-pool 最高 BBBV 279.04；Storm、Silver、Gold 精确一致）。Lucky 无用户详情截图，且公开接口 builder-gated，EV/最高值保持未知；不编造。历史均值/中位/最高来自 Fair <code>valueInUsd</code>，是全部已完成 Set 的描述性合并，不是当前剩余卡池；历史最高可以高于当前最高（不同 Set 形成时估值不同）。Lucky 历史值为提升前基础值，不是提升后的回购 BBBV。</div>

<h2>表二：五种卡包回本比较（单抽）</h2>
<table><thead><tr><th>卡包</th><th>参考卡值达到本金的概率</th><th>首小时回购情景达到本金的概率</th><th>首小时平均回购金额</th><th>首小时中位回购金额</th><th>首小时平均盈亏</th><th>首小时中位盈亏</th></tr></thead><tbody>{t2}</tbody></table>
<div class="small">口径：参考卡值回本 = P(Fair <code>valueInUsd</code> ≥ 单抽价格)；首小时回购情景 = 当前公开规则 90% × 已验证/可复算 BBBV 的历史情景复算（modeled，<b>不是实际现金回本率</b>）。Lucky 因逐卡 post-draw BBBV 提升未知，正式回购概率/金额/盈亏均保持 <span class="unknown">未知</span>；不得直接用 <code>valueInUsd × 90%</code> 冒充真实回购。Bronze/Silver/Gold/Storm 使用整数最小单位（1e-4 USD）计算，阈值不存在浮点误差。</div>
<details class="packblock"><summary>展开：单抽 / 10 抽 / 100 抽 × 90% / 85% / 50% 完整情景表（100 抽为研究情景；官方 FAQ 当前单笔最多 10 包）</summary>
{full_table}
<div class="small">多抽在每个完整 Set 内不放回模拟，不把多个 Set 拼成连续卡池。Bronze 100 抽仅 {be_by_key['bronze']['draw_scenarios']['100']['simulation']['sets_eligible']:,}/{be_by_key['bronze']['draw_scenarios']['100']['simulation']['sets_total']:,} 个 Set 可参与（卡位不足 100 的 Set 被排除），Silver 为 {be_by_key['silver']['draw_scenarios']['100']['simulation']['sets_eligible']:,}/{be_by_key['silver']['draw_scenarios']['100']['simulation']['sets_total']:,}；Gold {be_by_key['gold']['draw_scenarios']['100']['simulation']['sets_eligible']:,}/{be_by_key['gold']['draw_scenarios']['100']['simulation']['sets_total']:,}；Storm {be_by_key['storm']['draw_scenarios']['100']['simulation']['sets_eligible']:,}/{be_by_key['storm']['draw_scenarios']['100']['simulation']['sets_total']:,}；Lucky {be_by_key['lucky']['draw_scenarios']['100']['simulation']['sets_eligible']:,}/{be_by_key['lucky']['draw_scenarios']['100']['simulation']['sets_total']:,}。每次 Set 模拟 {be_by_key['storm']['draw_scenarios']['10']['simulation']['trials_per_set']} 次（大包集 2,000 次，小包集 5,000 次），按 Set 卡位数加权；随机种子 <code>crc32("pack_id:set_id:draw_count") | 1</code>；细节见 <code>pack-breakeven.json</code>。</div></details>

<h2>表三：五种卡包最常见卡牌 TOP 5（真实卡面）</h2>
<div class="small">身份 = 卡牌版别 × 评级身份（系列、卡号、语言、评级机构/分数、年版等）；图片为该卡位在同一 Fair 标题/评级身份下的真实评级卡面渲染，缓存缩略图；未用其他宝可梦卡图替代，无 AI 生成。历史出现次数/比例分母为该包全部已完成 Set 卡位；Binance 已匹配频率分母为该包已完成 Set 中链上 checkout 渠道标签为 Binance Wallet 的抽取卡位，是历史观察频率，不是当前剩余卡池实时概率。回购金额列：实际已核验逐抽回购 unknown；非 Lucky 仅展示首小时 90% 当前规则模型范围。</div>
{''.join(common_sections)}

<h2>价值与盈亏分布图</h2>
<div class="chart"><img src="value-distribution.svg" alt="五种卡包历史参考卡值分布"></div>
<div class="chart" style="margin-top:12px"><img src="buyback-pnl-distribution.svg" alt="首小时回购情景单抽盈亏分布"></div>

<h2>最高价值 / 最低价值卡牌（TOP 5，真实卡面）</h2>
{''.join(highlow_sections)}

<h2>Lucky 特殊机制核验结论</h2>
<div class="box">{lucky_html}</div>

<h2>BBBV 字段关系结论</h2>
<div class="box"><p style="margin-top:0"><b>结论：六个字段不能默认相等。</b>对 Bronze/Silver/Gold/Storm：非奖励包的 <code>base_buyback_value</code> 等于该 Set 形成时写入 Merkle Leaf 的 Fair <code>valueInUsd</code>，无额外 post-draw 提升；实际报价的 <code>quoted_buyback_amount</code> 仍是“模型金额”，实际到账 <code>actual_net_received</code> 未验证。对 Lucky：Fair <code>valueInUsd</code> 是提升前基础值，抽取后的 <code>boosted_buyback_value</code> 因卡而异且不包含在 Fair 历史字段中，正式报价未知。</p>
<table class="compact"><thead><tr><th>独立字段</th><th>来源/API 字段</th><th>状态</th><th>说明</th></tr></thead><tbody>{field_rows}</tbody></table>
<table class="compact"><thead><tr><th>卡包</th><th>fair_reference_value</th><th>base_buyback_value</th><th>boosted_buyback_value</th><th>quoted_buyback_amount</th><th>actual_net_received</th></tr></thead><tbody>{concl_rows}</tbody></table>
<div class="small">证据：Fair 开源仓库 @ <code>2693a0a1</code> 中 <code>lib/merkle.ts</code> 明确 leaf = keccak256(abi.encode(tokenId, salt, valueInUsd))；<code>lib/onchain.ts</code> 对比 <code>merkleRoots(packId,setId)</code>。公开 Gacha pull-history 样本：Bronze 100/100、Silver 100/100、Gold 96/98 已归档（另 2 条来自尚未完成的新 Set，2 条目录价值有刷新）、Storm 99/100 精确相等；公开目录抽样 49–73/100 与历史某 Set 的 valueInUsd 完全一致，差异来自 NFT 重新入池后目录 BBBV 刷新。Renaiss 文档确认 bonus 字段口径，Binance FAQ 确认 BBBV 在 Set 形成时固定并按时间档位计费。未根据“金额接近”推断语义。</div></div>

<h2>数据覆盖与缺口清单</h2>
<table class="compact"><thead><tr><th>卡包</th><th>已完成 Set</th><th>卡位</th><th>本地=API Root</th><th>链上承诺 Root</th><th>官方当前 EV</th><th>回购情景</th><th>实际回购闭环</th><th>主要缺口</th></tr></thead><tbody>{''.join(cov_rows)}</tbody></table>
<div class="box">{gaps_list}</div>
<div class="small">日期字段分开记录：历史卡池实际抽取日期（matched CheckoutSuccess day）≠ 链上付款日期 ≠ 抓取日期 2026-12-15 ≠ 估值日期（unknown）≠ 当前公开产品配置日期 2026-12-15。公开 JSON 已移除钱包地址、首笔付款地址、原始回执与私有转储；私人研究数据库保留原始证据。</div>

<h2>来源、复现与验收</h2>
<div class="two-col">
<div class="box"><b>官方与公开来源</b><ul>
<li>Binance Wallet Gacha FAQ（2026-11-19，直连超时；经检索索引读取并由官方文档交叉核对）：<a href="https://www.binance.com/zh-CN/support/faq/detail/af510e3b056d47df8eaf78de98d0abbb">af510e3b…</a></li>
<li>Renaiss 官方文档：<a href="https://docs.renaiss.xyz/gacha.md">gacha.md</a>、<a href="https://docs.renaiss.xyz/api-reference/gacha/list-buybacks.md">list-buybacks</a>、<a href="https://docs.renaiss.xyz/api-reference/gacha/list-pack-contents.md">list-pack-contents</a></li>
<li>Renaiss 官方 X（2026-11-25）：<a href="https://x.com/renaissCLTB/status/2125472123045150731">Lucky/社区回购规则帖</a>（经公开搜索镜像读取）</li>
<li>Renaiss Fair 开源仓库 @ <code>2693a0a178b1d48a1946f4699c0d969c71bf90b4</code>；公开 API/页面快照 2026-12-15</li>
<li>社区指南 <a href="https://renaiss-guide.netlify.app/">renaiss-guide.netlify.app</a>（仅用于 Lucky 二手区间，不作为官方逐卡事实）</li>
</ul></div>
<div class="box"><b>本地复现与交付文件</b><ul>
<li>数据目录：<code>{esc(str(data_dir))}</code></li>
<li>十份 JSON：<code>pack-registry.json</code>、<code>official-pack-snapshots.json</code>、<code>valuation-field-audit.json</code>、<code>buyback-rules.json</code>、<code>buyback-evidence.json</code>、<code>pack-comparison.json</code>、<code>pack-breakeven.json</code>、<code>pack-card-rankings.json</code>、<code>card-image-manifest.json</code>、<code>coverage-matrix.json</code></li>
<li>复算脚本：<code>scripts/multi_pack/gate_data.py</code>、<code>sim_gate.c</code>、<code>make_gate_report.py</code></li>
<li>验收页：<code>{esc(str(data_dir / 'review.html'))}</code>；图片缓存 134 张真实来源缩略图（成功 {images['downloaded_ok']}/{images['unique_target_identities']}）</li>
<li>PR：<a href="{esc(args.pr_url)}">#9</a>；提交：<code>{esc(commit)}</code>；测试：{esc(args.tests or '见交付时测试结果')}</li>
</ul></div></div>
<div class="small" style="margin-top:10px">边界：未重新扫描全部历史区块、未合并 PR、未改生产分支/生产网站/Paseo、未真实抽卡或付款、未购买付费接口、未绕过 builder-gated 接口。本页停止于核心数据验收，等待用户确认新版界面。</div>
</div></body></html>'''
    (data_dir / 'review.html').write_text(html_doc)
    print('wrote', data_dir / 'review.html', 'bytes', len(html_doc.encode()))
    print('charts written', data_dir / 'value-distribution.svg', data_dir / 'buyback-pnl-distribution.svg')

if __name__ == '__main__':
    main()
