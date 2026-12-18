const params = new URLSearchParams(location.search);
const VIEWS = { pack: ["卡包统计", "Pack Stats"], pokemon: ["宝可梦统计", "Pokémon Stats"], global: ["全局统计", "Global Stats"], wallets: ["钱包分析", "Wallet Analytics"] };
const requested = params.get("view");
const view = Object.hasOwn(VIEWS, requested) ? requested : "pack";
const lang = params.get("lang") === "en" ? "en" : "zh";
const tr = (zh, en) => (lang === "en" ? en : zh);
const loc = tr("zh-CN", "en-US");
document.documentElement.lang = loc;
const text = value => String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (value, digits = 0) => !Number.isFinite(value) ? "—" : Number(value).toLocaleString(loc, { maximumFractionDigits: digits });
const pct = (value, digits = 2) => !Number.isFinite(value) ? "—" : num(value * 100, digits) + "%";
const usdValue = (value, digits = 2) => !Number.isFinite(value) ? "—" : "$" + Number(value).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const usd = value => usdValue(value, 2);
const signedUsd = value => {
  if (!Number.isFinite(value)) return "—";
  return (value > 0 ? "+" : value < 0 ? "-" : "") + "$" + Math.abs(value).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};
const cleanGrade = value => String(value ?? "").replace(/(\d+)\.0\b/g, "$1");
const gradeOf = card => cleanGrade(card.grade || card.g || [card.grade_raw?.issuer, card.grade_raw?.grade, card.grade_raw?.label].filter(x => x != null && x !== "").join(" "));
const shortGrade = card => card.grade_raw?.issuer && card.grade_raw?.grade != null ? cleanGrade(`${card.grade_raw.issuer} ${card.grade_raw.grade}`) : gradeOf(card).split(" ").slice(0, 2).join(" ");
const safe = value => value == null || value === "" ? "—" : value;
const displayName = card => lang === "en" ? (card.names?.en || card.names?.zh || card.name_en || card.name || "") : (card.names?.zh || card.names?.en || card.name || card.name_en || "");
const speciesName = row => lang === "en" ? (row.en || row.zh) : (row.zh || row.en);
const packName = pack => pack.binance_name;
const qs = (extra = {}) => {
  const next = new URLSearchParams(params);
  for (const [key, value] of Object.entries(extra)) {
    if (value == null) next.delete(key); else next.set(key, value);
  }
  return "?" + next.toString();
};
const viewHref = (target, extra = {}) => {
  const keepPack = target !== "global" && params.get("pack");
  return qs({ view: target, lang, ...(keepPack ? { pack: keepPack } : {}), ...extra });
};
const safeHref = href => {
  try {
    const url = new URL(href);
    return ["https:", "http:"].includes(url.protocol) ? url.href : null;
  } catch { return null; }
};
const external = (href, label) => {
  const url = safeHref(href);
  return url ? `<a href="${text(url)}" target="_blank" rel="noopener noreferrer">${text(label)} ↗</a>` : "";
};
const sourceLink = href => external(href, tr("来源", "Source"));

async function getJSON(file) {
  const response = await fetch(file);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function setupShell(activeView, extra = {}) {
  document.title = tr(...VIEWS[activeView]) + tr(" · 呆河马的卡牌研究所", " · Pokémon Card Observatory");
  document.querySelector("#site-name").textContent = tr("呆河马的卡牌研究所", "Pokémon Card Observatory");
  document.querySelector("#skip").textContent = tr("跳至正文", "Skip to content");
  document.querySelector("#brand").href = viewHref("pack");
  document.querySelector("#core-nav").innerHTML = Object.entries(VIEWS).map(([id, names]) =>
    `<a href="${text(viewHref(id))}" ${id === activeView ? 'aria-current="page"' : ""}>${tr(...names)}</a>`).join("");
  document.querySelector("#core-nav").setAttribute("aria-label", tr("主要导航", "Main navigation"));
  const date = document.querySelector("#data-date");
  date.dateTime = extra.date || "";
  date.textContent = extra.dateLabel || tr("数据观测 ", "Observed ") + (date.dateTime || "—");
  const toggle = document.querySelector("#language");
  const other = tr("en", "zh");
  toggle.href = qs({ lang: other });
  toggle.lang = other;
  toggle.textContent = tr("English", "中文");
  const footer = document.querySelector("#core-footer");
  footer.innerHTML = `<a href="./archive.html">${tr("收藏档案", "Collection archive")}</a>
    <a href="./methodology.html">${tr("档案数据说明", "Archive guide")}</a>
    <a href="./BINANCE-METHODS.md">${tr("统计怎么算？", "How we count")}</a>
    <a href="./archive.html?view=archive">${tr("旧版 Collector Crypt 档案", "Legacy Collector Crypt archive")}</a>
    <p>${tr("这是宝可梦玩家一起看卡、聊卡的非商业粉丝站，与 Pokémon、Nintendo、Binance Wallet 和 Renaiss 无官方关联。作品和商标归各自权利人所有。", "A noncommercial fan site for Pokémon card collectors. Unaffiliated with Pokémon, Nintendo, Binance Wallet or Renaiss. Art and trademarks belong to their owners.")}
    <a href="https://github.com/slowmoonship/pokemon-card-observatory" target="_blank" rel="noopener noreferrer">slowmoonship</a></p>`;
  const authorLabels = [tr("关注我的 X", "Follow me on X"), tr("查看项目源码", "View on GitHub")];
  document.querySelectorAll(".author-links a").forEach((link, index) => {
    link.title = authorLabels[index];
    link.setAttribute("aria-label", authorLabels[index]);
  });
}

function complementaryPct(win) {
  if (!Number.isFinite(win)) return [null, null];
  const clamped = Math.max(0, Math.min(1, win));
  const winPct = Math.round(clamped * 10000) / 100;
  const losePct = Math.round((100 - winPct) * 100) / 100;
  return [winPct, losePct];
}

function ratioBar(win, lose, winLabel, loseLabel) {
  const [winPct, losePct] = complementaryPct(win);
  const w = winPct == null ? 0 : winPct;
  const l = losePct == null ? 0 : losePct;
  const fmt = value => value == null ? "—" : value.toLocaleString(loc, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + "%";
  return `<div class="ratio-bar" role="img" aria-label="${text(winLabel)} ${fmt(winPct)}; ${text(loseLabel)} ${fmt(losePct)}">
      <span class="ratio-win" style="width:${w.toFixed(2)}%"></span><span class="ratio-lose" style="width:${l.toFixed(2)}%"></span>
    </div>
    <div class="ratio-labels"><span>${text(winLabel)} <b>${fmt(winPct)}</b></span><span>${text(loseLabel)} <b>${fmt(losePct)}</b></span></div>`;
}

function cardTile(card, index, scope, denom) {
  const count = scope === "all" ? card.historical_count : card.binance_observed_count;
  const share = scope === "all" ? card.historical_share : card.binance_observed_share;
  const name = displayName(card);
  const image = card.image ? `<img src="./${text(card.image)}" alt="${text(name)}" width="320" height="320" loading="${index < 5 ? "eager" : "lazy"}" decoding="async">` : `<span class="card-img-missing">${tr("卡面待补", "Image pending")}</span>`;
  return `<button class="card-tile" type="button" data-card-key="${text(card.key)}">
    <span class="card-image-wrap">${image}<span class="card-rank">#${card.rank || index + 1}</span></span>
    <span class="card-name">${text(name)}</span>
    <span class="card-grade" title="${text(gradeOf(card))}">${text(shortGrade(card))}</span>
    <span class="card-share"><b>${pct(share)}</b><small>${num(count)} / ${num(denom)}</small></span>
    <span class="card-ref">${tr("参考中位", "Ref. median")} <b>${usd(card.reference_value_median_usd)}</b></span>
  </button>`;
}

function packSelector(packs, currentKey) {
  return `<section class="pack-selector" aria-label="${tr("选择卡包", "Choose a pack")}">
    ${packs.map(pack => {
      const href = qs({ view: "pack", lang, pack: pack.key, top: null, draws: null, rule: null });
      return `<a class="pack-chip${pack.key === currentKey ? " current" : ""}" href="${text(href)}#pack-top" data-pack="${pack.key}" ${pack.key === currentKey ? 'aria-current="true"' : ""}>
        <span class="pack-art"><img src="./${text(pack.pack_image.asset)}" alt="${text(tr(pack.binance_name + " 卡包包装", pack.binance_name + " pack"))}" width="140" height="140" loading="eager" decoding="async"></span>
        <span class="pack-copy"><strong class="pack-name">${text(pack.binance_name)}</strong><span class="pack-price">${num(pack.price_usdt)} USDT</span></span>
      </a>`;
    }).join("")}
  </section>`;
}

function returnPanel(pack) {
  const fh = pack.first_hour;
  const isLucky = pack.key === "lucky";
  return `<article class="core-panel return-panel" id="return-panel">
    <div class="panel-head"><div><p class="eyebrow">${tr("首小时回购情景 · 全渠道历史卡池", "First-hour buyback scenario · full historical pool")}</p><h2>${tr("抽卡能回本吗？", "Does one draw cover its price?")}</h2></div></div>
    <div class="big-prob"><strong>${pct(fh.break_even_probability)}</strong><span>${tr("首小时回购回本概率", "First-hour buyback break-even probability")}</span></div>
    ${ratioBar(fh.break_even_probability, fh.loss_probability, tr("达到本金", "At or above price"), tr("低于本金", "Below price"))}
    <dl class="key-metrics">
      <div><dt>${tr("回购金额中位数", "Median buyback amount")}</dt><dd>${usd(fh.median_payout_usd)}</dd></div>
      <div><dt>${tr("平均盈亏", "Average P&L")}</dt><dd class="${fh.mean_profit_usd < 0 ? "neg" : "pos"}">${signedUsd(fh.mean_profit_usd)}</dd></div>
      <div><dt>${tr("中位盈亏", "Median P&L")}</dt><dd class="${fh.median_profit_usd < 0 ? "neg" : "pos"}">${signedUsd(fh.median_profit_usd)}</dd></div>
    </dl>
    ${isLucky
      ? `<p class="fine">${tr("Lucky 建池 Fair 参考值已含加成，经 2,414 笔链上真实回购核验严格执行 90%/85%/50% 折扣；模型情景不代表实际到账。", "Lucky's Fair reference value already includes its set-formation boost, verified across 2,414 on-chain buybacks at the standard 90%/85%/50% rates; modeled scenarios are not actual payouts.")}</p>`
      : `<p class="fine">${tr("按完整历史卡池及当前回购规则计算，不代表实际到账。", "Calculated from the full historical pool under current buyback rules; not the amount you will actually receive.")}</p>`}
    <p class="fine">${tr("这是全渠道历史卡池模型，不是币安渠道独立模型。", "This is a full all-channel historical-pool model, not a Binance-channel-only model.")}</p>
  </article>`;
}

function signedPct(value, digits = 2) {
  if (!Number.isFinite(value)) return "—";
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  return sign + Number(Math.abs(value)).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }) + "%";
}

function comparisonTable(data, currentKey) {
  const rows = [...data.comparison].sort((a, b) => a.price_usdt - b.price_usdt);
  const rowsHtml = rows.map(row => `<tr class="${row.key === currentKey ? "current" : ""}">
    <th scope="row"><a href="${text(qs({ view: "pack", lang, pack: row.key, top: null, draws: null, rule: null }))}">${text(row.binance_name)}</a></th>
    <td data-label="${tr("单抽价格", "Price")}" class="nowrap"><span class="compare-value">${num(row.price_usdt)} USDT</span></td>
    <td data-label="${tr("历史参考卡值中位数", "Median reference value")}" class="nowrap"><span class="compare-value">${usd(row.median_reference_value_usd)}</span></td>
    <td data-label="${tr("首小时回购回本概率", "First-hour buyback break-even")}" class="nowrap"><span class="compare-value">${row.in_buyback_ranking ? pct(row.first_hour_break_even_probability) : `<span class="muted">—</span> <small>${tr("未核实", "unverified")}</small>`}</span></td>
    <td data-label="${tr("首小时回购金额中位数", "First-hour median buyback")}" class="nowrap"><span class="compare-value">${row.in_buyback_ranking ? usd(row.first_hour_median_buyback_usd) : `<span class="muted">—</span>`}</span></td>
    <td data-label="${tr("平均盈亏", "Average P&L")}" class="nowrap ${row.in_buyback_ranking && row.first_hour_mean_profit_usd < 0 ? "neg" : ""}"><span class="compare-value">${row.in_buyback_ranking ? signedUsd(row.first_hour_mean_profit_usd) : `<span class="muted">—</span>`}</span></td>
    <td data-label="${tr("首小时平均收益率", "First-hour average return")}" class="nowrap ${row.in_buyback_ranking && row.first_hour_mean_return_pct < 0 ? "neg" : ""}"><span class="compare-value">${row.in_buyback_ranking && Number.isFinite(row.first_hour_mean_return_pct) ? signedPct(row.first_hour_mean_return_pct) : `<span class="muted">—</span>`}</span></td>
  </tr>`).join("");
  return `<section class="compare-section panel" id="compare">
    <div class="section-head"><div><h2>${tr("卡包比较", "Pack comparison")}</h2></div></div>
    <div class="compare-scroll" tabindex="0"><table class="compare-table">
      <thead><tr>
        <th scope="col">${tr("卡包", "Pack")}</th><th scope="col">${tr("单抽价格", "Price")}</th><th scope="col">${tr("历史参考卡值中位数", "Median reference value")}</th><th scope="col">${tr("首小时回购回本概率", "First-hour buyback break-even")}</th><th scope="col">${tr("首小时回购金额中位数", "First-hour median buyback")}</th><th scope="col">${tr("平均盈亏", "Average P&L")}</th><th scope="col">${tr("首小时平均收益率", "First-hour average return")}</th>
      </tr></thead><tbody>${rowsHtml}</tbody>
    </table></div>
    <p class="fine">${tr("首小时平均收益率 = 平均盈亏 ÷ 单抽本金（按未舍入均值计算）。历史参考卡值高于本金不代表实际盈利。五个核心卡包（含 Lucky，其建池 Fair 参考值已含加成并经 2,414 笔链上真实回购核验严格执行 90%/85%/50% 折扣）统一按当前规则与全渠道历史卡池测算，情景模型不代表全部玩家实际到账。", "First-hour average return = unrounded average P&L ÷ one-draw cost. A reference value above the pack price does not mean real profit. All five core packs (including Lucky, whose Fair reference value already embeds its set-formation boost and was verified across 2,414 on-chain buybacks at 90%/85%/50%) use the same first-hour current-rule model over the full historical pool; modeled scenarios are not actual payouts.")}</p>
  </section>`;
}

function drawStudy(pack) {
  const isLucky = pack.key === "lucky";
  const drawCount = ["1", "10", "100"].includes(params.get("draws")) ? params.get("draws") : "1";
  const rule = ["first_hour", "hours_1_24", "hours_24_72"].includes(params.get("rule")) ? params.get("rule") : "first_hour";
  const scenario = pack.draw_scenarios[drawCount];
  const sim = scenario.simulation;
  const open = params.has("draws") || params.has("rule") || params.has("drawOpen");
  const drawLinks = ["1", "10", "100"].map(n => `<a class="pill-button" href="${text(qs({ draws: n, rule, drawOpen: "1" }))}#draw-study" ${n === drawCount ? 'aria-current="true"' : ""}>${n === "1" ? tr("单抽", "1 draw") : tr(`${n} 抽`, `${n} draws`)}</a>`).join("");
  const rules = [["first_hour", "首小时 90%", "First hour · 90%"], ["hours_1_24", "1–24 小时 85%", "1–24 hours · 85%"], ["hours_24_72", "24–72 小时 50%", "24–72 hours · 50%"]];
  const ruleLinks = rules.map(([id, zh, en]) => `<a class="pill-button" href="${text(qs({ draws: drawCount, rule: id, drawOpen: "1" }))}#draw-study" ${id === rule ? 'aria-current="true"' : ""}>${tr(zh, en)}</a>`).join("");
  const b = scenario.buyback[rule];
  const metricsHtml = `<dl class="metric-grid compact">
    <div><dt>${tr("总本金", "Total cost")}</dt><dd>${usd(b.principal_usd)}</dd></div>
    <div><dt>${tr("回本概率", "Break-even probability")}</dt><dd>${pct(b.break_even_probability)}</dd></div>
    <div><dt>${tr("平均盈亏", "Average P&L")}</dt><dd class="${b.mean_profit_usd < 0 ? "neg" : "pos"}">${signedUsd(b.mean_profit_usd)}</dd></div>
    <div><dt>${tr("中位盈亏", "Median P&L")}</dt><dd class="${b.median_profit_usd < 0 ? "neg" : "pos"}">${signedUsd(b.median_profit_usd)}</dd></div>
  </dl>`;
  let scopeLine;
  if (sim.method === "exact_enumeration") {
    scopeLine = tr(`参与模拟：全部 ${num(sim.sets_eligible)} 个已完成历史 Set，共 ${num(sim.eligible_set_slots)} 个历史卡位（逐个枚举，不放回）。`, `Simulation scope: all ${num(sim.sets_eligible)} completed historical sets, ${num(sim.eligible_set_slots)} historical slots (exact enumeration, without replacement).`);
  } else {
    const excluded = sim.sets_excluded ? tr(`另有 ${num(sim.sets_excluded)} 个卡位不足 ${drawCount} 抽的 Set 未参与。`, `${num(sim.sets_excluded)} sets with fewer than ${drawCount} slots were excluded.`) : "";
    scopeLine = tr(`参与模拟：${num(sim.sets_eligible)} / ${num(sim.sets_total)} 个 Set，${num(sim.eligible_set_slots)} 个卡位。${excluded} 每个 Set 内不放回模拟，按卡位加权，不跨 Set 拼接；每 Set ${num(sim.trials_per_set)} 次。`, `Simulation scope: ${num(sim.sets_eligible)} / ${num(sim.sets_total)} sets, ${num(sim.eligible_set_slots)} slots. ${excluded} Without replacement inside each set, slot-weighted, no cross-set splicing; ${num(sim.trials_per_set)} trials per set.`);
  }
  return `<details class="fold draw-study" id="draw-study" ${open ? "open" : ""}>
    <summary><span>${tr("多抽分析", "Multiple-draw analysis")}</span><small>${tr("单抽 · 10 抽 · 100 抽研究情景", "1 draw · 10 draws · 100-draw research scenario")}</small></summary>
    <div class="fold-body">
      <div class="control-row"><span class="control-label">${tr("抽几抽？", "How many draws?")}</span><div class="pill-group">${drawLinks}</div></div>
      <div class="control-row"><span class="control-label">${tr("回购时间档位", "Buyback window")}</span><div class="pill-group">${ruleLinks}</div></div>
      ${metricsHtml}
      <p class="scope-line">${scopeLine}</p>
      ${scenario.is_research_scenario ? `<p class="fine accent-note">${tr("100 抽是研究情景，不是币安一次下单支持的数量（官方 FAQ 当前单笔最多 10 包）。", "The 100-draw scenario is for research only, not a Binance single-order quantity (official FAQ currently allows at most 10 packs per purchase).")}</p>` : ""}
      <p class="fine">${isLucky
        ? tr("Lucky 建池 Fair 参考值已含加成，经 2,414 笔链上真实回购核验严格执行 90%/85%/50% 折扣；模型情景按全渠道历史卡池计算，不代表实际到账。", "Lucky's Fair reference value already embeds its set-formation boost and strictly executes the standard 90%/85%/50% rates (verified across 2,414 on-chain buybacks); modeled over the full historical pool, not actual payouts.")
        : tr("回购情景按全渠道历史卡池与当前规则计算，不是实际到账，也不是币安渠道独立模型。", "Buyback scenarios use the full historical pool under current rules, not actual payouts and not a Binance-channel-only model.")}</p>
    </div>
  </details>`;
}

function rankRows(cards, listId) {
  return cards.map((card, i) => `<li class="rank-row${i >= 5 ? " extra-row" : ""}" ${i >= 5 ? "hidden" : ""}>
    <span class="rank-no">#${card.rank || i + 1}</span>
    <span class="rank-thumb">${card.image ? `<img src="./${text(card.image)}" alt="${text(displayName(card))}" width="48" height="48" loading="lazy" decoding="async">` : ""}</span>
    <span class="rank-copy"><strong>${text(displayName(card))}</strong><small>${text(gradeOf(card))} · ${text([card.identity?.series, card.identity?.card_number ? "#" + card.identity.card_number : "", card.identity?.year, String(card.identity?.language || "").toUpperCase()].filter(Boolean).join(" · "))}</small></span>
    <span class="rank-value"><strong>${usd(card.reference_value_median_usd)}</strong><small>${tr("参考中位", "ref. median")}</small></span>
  </li>`).join("");
}

function secondaryFolds(pack, data) {
  const hist = pack.historical;
  const dates = data.dates || {};
  const officialDate = pack.official_snapshot?.observed_on || dates.official_config_observed_on || "";
  const officialAt = pack.official_snapshot?.observed_at || dates.official_config_observed_at || "";
  const rankings = pack.rankings;
  const high = rankings.high_value.top10;
  const low = rankings.low_value.top10;
  const hist_dates = hist.dates || {};
  const histEdges = hist.histogram?.edges_usd || [];
  const histCounts = hist.histogram?.counts || [];
  const histTotal = histCounts.reduce((a, b) => a + b, 0);
  const histMax = Math.max(1, ...histCounts);
  const distributionRows = histCounts.map((count, i) => {
    const from = histEdges[i], to = histEdges[i + 1];
    const label = to == null || (to >= 100000 && i === histCounts.length - 1) ? `${usd(from)}+` : `${usd(from)}–${usd(to)}`;
    return `<li><span class="dist-label">${label}</span><span class="track" aria-hidden="true"><span style="width:${(count / histMax * 100).toFixed(2)}%"></span></span><strong>${num(count)} · ${pct(histTotal ? count / histTotal : 0)}</strong></li>`;
  }).join("");
  const quantiles = Object.entries(hist.quantiles || {}).filter(([k, v]) => Number.isFinite(Number(k)) && Number.isFinite(v)).sort((a, b) => Number(a[0]) - Number(b[0]))
    .map(([k, v]) => `<div><dt>P${Math.round(Number(k) * 100)}</dt><dd>${usd(v)}</dd></div>`).join("");
  const pokemon = pack.most_common_pokemon_top10 || [];
  const pokemonMax = Math.max(1, ...pokemon.map(p => p.historical_share || 0));
  const pokemonRows = pokemon.map(p => {
    const name = lang === "en" ? (p.en || p.zh) : (p.zh || p.en);
    const href = viewHref("pokemon", { pack: pack.key, dex: p.dex });
    return `<li><a href="${text(href)}">${text(name)}</a><span class="track" aria-hidden="true"><span style="width:${((p.historical_share || 0) / pokemonMax * 100).toFixed(2)}%"></span></span><span class="right-value">${pct(p.historical_share)}</span></li>`;
  }).join("");
  const officialTiers = pack.tiers.official_current_snapshot?.tiers || null;
  const officialTierRows = officialTiers ? Object.values(officialTiers).map(t => {
    const chance = t.chance === "UNDER-1-PERCENT" ? tr("低于 1%", "under 1%") : `${t.chance}%`;
    return `<div><dt>${text(t.tier)}</dt><dd>${chance}</dd></div>`;
  }).join("") : `<p class="fine">${tr("当前官方档位概率未公开（Lucky 公开接口需要 builder key，未绕过）。", "Current official tier odds are not public for Lucky without a builder key; we did not bypass it.")}</p>`;
  const snap = pack.official_snapshot;
  const snapFieldDefs = [
    [tr("观测日期", "Observed on"), snap.observed_on ? text(snap.observed_on) : null],
    [tr("预期价值（元数据）", "Expected value (metadata)"), snap.expected_value_metadata_usd != null ? usd(snap.expected_value_metadata_usd) : null],
    [tr("当前 active Set 平均卡值", "Active-set average value"), snap.active_set_expected_value_usd != null ? usd(snap.active_set_expected_value_usd) : null],
    [tr("当前卡池最高 BBBV", "Current live-pool max BBBV"), snap.current_live_pool_max_bbbv_usd != null ? usd(snap.current_live_pool_max_bbbv_usd) : null],
    [tr("当前卡池快照卡数", "Live-pool snapshot count"), snap.current_live_pool_snapshot_count ? num(snap.current_live_pool_snapshot_count) : null],
  ];
  const snapFields = snapFieldDefs.filter(([, value]) => value != null);
  const snapHtml = snapFields.length > 1 ? `<dl class="mini-metrics">${snapFields.map(([label, value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`).join("")}</dl>` : `<p class="fine">${tr("Lucky 当前公开页面/API 没有返回预期价值、active Set 平均卡值或卡池最高 BBBV，保持未知，不补零。", "The current public page/API does not return expected value, active-set average value or live-pool max BBBV for Lucky; they stay unknown and are not filled with zeros.")}</p>`;
  const tierMap = { "0": "C", "1": "B", "2": "A", "3": "S", "4": "legendary" };
  const poolTierRows = Object.entries(pack.tiers.historical_pool_counts || {}).sort((a, b) => Number(a[0]) - Number(b[0])).map(([tier, count]) =>
    `<div><dt>${text(tierMap[tier] || tier)}</dt><dd>${num(count)} <small>${pct(hist.slots ? count / hist.slots : 0)}</small></dd></div>`).join("");
  const sim100 = pack.draw_scenarios["100"].simulation;
  const methods = [
    ["historical_vs_official", "历史统计 vs 当前官方快照", "Historical vs current official snapshot"],
    ["observed_frequency", "历史出现比例", "Historical observed frequency"],
    ["binance_scope", "币安渠道 vs 全渠道", "Binance channel vs all channels"],
    ["buyback_model", "回购模型口径", "Buyback model basis"],
    ["reference_value", "参考卡值口径", "Reference value basis"],
    ["lucky", "Lucky 机制", "Lucky mechanics"],
    ["bbbv_matching_limitation", "BBBV 样本匹配限制", "BBBV sample matching limitation"],
    ["actual_buyback", "实际到账口径", "Actual payouts"],
    ["official_snapshot", "官方快照字段", "Official snapshot fields"],
  ];
  const methodologyEn = {
    historical_vs_official: `Historical statistics use Fair reference values from archived completed sets (Fair snapshot collected ${dates.fair_snapshot_collected_on || "—"}, completed sets archived ${String(dates.completed_sets_archived_at || "—").slice(0, 10)}). Current official snapshots are fields observed on the public page/API on ${officialDate || "—"}. Do not mix the two.`,
    observed_frequency: "Card frequency rankings are observed historical frequencies in completed-set slots, not live probabilities for the remaining pool.",
    binance_scope: "The Binance-channel scope only counts matched Binance-channel slots in completed sets. The all-channel scope uses every completed-set slot of the shared machine. Each ranking is sorted and denominated separately.",
    buyback_model: "First-hour / 1–24h / 24–72h figures are current-rule retrospective scenarios over the full all-channel historical pool, not historical payouts and not a Binance-channel-only model.",
    reference_value: "Card reference values are Fair valueInUsd with valuation date unknown; they are kept separate from modeled buyback amounts.",
    lucky: "Lucky's BBBV boost is already baked into Fair API valueInUsd at set formation. Verified across 2,414 Lucky and 14,357 other-core closed-loop on-chain BuybackSuccess events (0.90000 / 0.85000, 0 exceptions, 0.0000% error), post-draw buybacks apply the unified 90%/85%/50% schedule directly with no secondary boost. Lucky is included in the unified five-pack buyback scenario model.",
    bbbv_matching_limitation: "Public pull-history samples only expose tokenId, name, tier, BBBV and image URLs, without checkoutId or Set ID. A pull cannot be precisely linked to one draw or one historical set. The existing check keeps its documented model basis: a match is counted when the same NFT has the same Fair valueInUsd in any completed historical set. This is not an exact per-draw link; the limitation is recorded.",
    actual_buyback: "2,414 Lucky + 14,357 other-core on-chain BuybackSuccess closed-loop records verified the exact 90%/85% payout rule (0.0000% error), but retrospective pool scenario probabilities still do not equal actual cash settlement across all players.",
    official_snapshot: `Official snapshot fields (expectedValueInUsd metadata, activeSetExpectedValueInUsd, live-pool max BBBV, official tier odds) carry the observed date ${officialDate || "—"} (${officialAt || "—"}). Lucky's current EV, max value and odds are unknown and are not filled with zeros.`,
  };
  const methodologyRows = methods.map(([key, zhTitle, enTitle]) => {
    const body = lang === "en" ? (methodologyEn[key] || data.methodology[key]) : data.methodology[key];
    return `<div class="method-row"><dt>${tr(zhTitle, enTitle)}</dt><dd>${text(body)}</dd></div>`;
  }).join("");
  const sourceRows = (data.sources || []).map(src => {
    const urls = src.urls || (src.url ? [src.url] : []);
    const links = urls.filter(u => u.startsWith("https://") || u.startsWith("http://")).map(u => external(u, u.replace(/^https?:\/\//, "").slice(0, 55)) || "").join(" · ");
    return `<li><strong>${text(src.source)}</strong> <small>${text(src.published || src.commit || "")}</small><br>${links}${src.scope ? `<br><small>${text(src.scope)}</small>` : ""}</li>`;
  }).join("");
  const imageProv = data.image_provenance || {};

  return `
  <section class="secondary-title"><h2>${tr("更多统计与数据说明", "More stats and data notes")}</h2></section>
  <div class="secondary-grid">
    <details class="fold secondary" id="high-value"><summary><span>${tr("最高价值卡牌", "Highest-value cards")}</span><small>${tr("按同评级卡牌身份的历史参考卡值中位数排序", "Ranked by median reference value of the same graded identity")}</small></summary><div class="fold-body">
      <p class="scope-line">${tr("先看 TOP 5，可展开 TOP 10。这里按中位参考值排序；历史最高单次卡值（" + usd(hist.max_usd) + "）是另一个统计，不混用。", "TOP 5 first, expandable to TOP 10. Sorted by median reference value; the historical max single-card value (" + usd(hist.max_usd) + ") is a separate statistic and is not mixed in.")}</p>
      <ol class="rank-list" data-list="high-value">${rankRows(high, "high-value")}</ol>
      <button class="text-button" type="button" data-expand-list="high-value">${tr("展开 TOP 10", "Show TOP 10")}</button>
    </div></details>
    <details class="fold secondary" id="low-value"><summary><span>${tr("最低价值卡牌", "Lowest-value cards")}</span><small>${tr("按同评级卡牌身份的历史参考卡值中位数排序", "Ranked by median reference value of the same graded identity")}</small></summary><div class="fold-body">
      <p class="scope-line">${tr("先看 TOP 5，可展开 TOP 10。只是历史参考卡值中位数较低，不代表实际成交价。", "TOP 5 first, expandable to TOP 10. Low median reference value does not mean an actual sale price.")}</p>
      <ol class="rank-list" data-list="low-value">${rankRows(low, "low-value")}</ol>
      <button class="text-button" type="button" data-expand-list="low-value">${tr("展开 TOP 10", "Show TOP 10")}</button>
    </div></details>
    <details class="fold secondary" id="value-distribution"><summary><span>${tr("参考价值分布", "Reference value distribution")}</span><small>${tr("历史已完成 Set 卡位的 Fair 参考卡值", "Fair reference values across completed-set slots")}</small></summary><div class="fold-body">
      <dl class="mini-metrics"><div><dt>${tr("最低", "Lowest")}</dt><dd>${usd(hist.min_usd)}</dd></div><div><dt>${tr("中位", "Median")}</dt><dd>${usd(hist.median_usd)}</dd></div><div><dt>${tr("平均", "Average")}</dt><dd>${usd(hist.mean_usd)}</dd></div><div><dt>${tr("最高", "Highest")}</dt><dd>${usd(hist.max_usd)}</dd></div></dl>
      <ul class="dist-list">${distributionRows}</ul>
      <p class="fine">${tr("参考卡值以美元计，估价日期未知；分布把多个已完成 Set 合并展示，不是单一连续卡池。", "Reference values are in USD with valuation date unknown; this merges completed sets and is not one continuous pool.")}</p>
    </div></details>
    <details class="fold secondary" id="quantiles"><summary><span>${tr("分位数", "Reference value percentiles")}</span><small>${tr("历史参考卡值分位", "Historical reference value quantiles")}</small></summary><div class="fold-body">
      <dl class="mini-metrics quantiles">${quantiles}</dl>
      <p class="fine">${tr("例如 P90 表示从低到高排在约 90% 位置的卡值。", "For example, P90 is the value at roughly the 90th percentile from low to high.")}</p>
    </div></details>
    <details class="fold secondary" id="pokemon-frequency"><summary><span>${tr("宝可梦出现频率", "Pokémon appearance frequency")}</span><small>${tr("所选卡包的历史前 10 名", "Top 10 in this pack")}</small></summary><div class="fold-body">
      <ul class="freq-list">${pokemonRows}</ul>
      <p class="fine">${tr("按已完成历史 Set 卡位统计（全渠道，联名卡平分）。点名字可去宝可梦统计页看具体卡牌与参考价值。", "Based on completed-set historical slots (all channels, shared cards split). Select a name to see specific cards and reference values on the Pokémon page.")}</p>
      <a href="${text(viewHref("pokemon", { pack: pack.key }))}">${tr("查看这个卡包的宝可梦统计 →", "Open Pokémon stats for this pack →")}</a>
    </div></details>
    <details class="fold secondary" id="tiers"><summary><span>${tr("档位统计", "Tier statistics")}</span><small>${tr("当前官方档位概率与历史卡池档位数量分开", "Current official odds and historical pool counts kept separate")}</small></summary><div class="fold-body">
      <div class="tier-grid"><div><h3>${tr("当前官方档位概率", "Current official tier odds")} · ${text(pack.tiers.official_observed_on || officialDate)}</h3><dl class="mini-metrics ${officialTiers ? "" : "single"}">${officialTierRows}</dl></div>
      <div><h3>${tr("历史卡池档位数量", "Historical pool tier counts")}</h3><dl class="mini-metrics">${poolTierRows}</dl></div></div>
      <p class="fine">${tr("官方档位概率是当前公开快照；历史卡池档位数量来自已完成 Set 卡位，两者口径不同。", "Official tier odds are a current public snapshot; historical pool tier counts come from completed-set slots. They use different scopes.")}</p>
    </div></details>
    <details class="fold secondary" id="pdi"><summary><span>${tr("PDI 集中度", "PDI concentration")}</span><small>${tr("宝可梦出现是否均匀", "How evenly Pokémon appear")}</small></summary><div class="fold-body">
      <dl class="mini-metrics">
        <div><dt>${tr("只看出现过的种类", "Seen species only")}</dt><dd>${num(pack.pdi.observed_pdi, 1)}</dd></div>
        <div><dt>${tr("全图鉴口径", "Full Pokédex basis")}</dt><dd>${num(pack.pdi.fixed_pdi, 1)}</dd></div>
        <div><dt>${tr("前 10 种占比", "Top 10 share")}</dt><dd>${pct(pack.pdi.top10_share)}</dd></div>
        <div><dt>${tr("相当于多少种均匀出现", "Equivalent equally common species")}</dt><dd>${num(pack.pdi.effective_species, 1)}</dd></div>
        <div><dt>${tr("出现过的宝可梦种类", "Seen species")}</dt><dd>${num(pack.pdi.distinct_species)}</dd></div>
      </dl>
      <p class="fine">${tr("PDI 从 0 到 100：0 表示每种一样常见，100 表示只集中在一种。联名卡由卡上宝可梦平分。", "PDI runs from 0 to 100: 0 means every species is equally common, 100 means one species dominates. Shared cards split weight equally among their Pokémon.")}</p>
    </div></details>
    <details class="fold secondary" id="historical-sets"><summary><span>${tr("历史 Set 详情", "Historical set details")}</span><small>${num(hist.sets)} ${tr("个已完成 Set", "completed sets")}</small></summary><div class="fold-body">
      <dl class="mini-metrics">
        <div><dt>${tr("已完成 Set", "Completed sets")}</dt><dd>${num(hist.sets)}</dd></div>
        <div><dt>${tr("历史卡位", "Historical slots")}</dt><dd>${num(hist.slots)}</dd></div>
        <div><dt>${tr("独立 NFT", "Distinct NFTs")}</dt><dd>${num(hist.distinct_nfts)}</dd></div>
        <div><dt>${tr("评级卡牌身份", "Graded identities")}</dt><dd>${num(hist.distinct_graded_printings)}</dd></div>
        <div><dt>${tr("历史抽取日期", "Historical draw dates")}</dt><dd>${text(hist_dates.pool_draw_first_day || "—")} – ${text(hist_dates.pool_draw_last_day || "—")}</dd></div>
        <div><dt>${tr("Fair 快照采集", "Fair snapshot collected")}</dt><dd>${text(hist_dates.fair_snapshot_collected_on || "—")}</dd></div>
        <div><dt>${tr("已完成 Set 归档时间", "Completed sets archived at")}</dt><dd>${text(String(hist_dates.completed_sets_archived_at || dates.completed_sets_archived_at || "—").replace("T", " ").slice(0, 19))}</dd></div>
        <div><dt>${tr("链上事件覆盖", "On-chain events covered")}</dt><dd>${text(hist_dates.onchain_chain_head_day || dates.chain_event_covered_through_day || "—")} · ${num(hist_dates.onchain_chain_covered_through_block || dates.chain_event_covered_through_block)}</dd></div>
        <div><dt>${tr("估值日期", "Valuation date")}</dt><dd>${hist_dates.valuation_date === "unknown" ? tr("未知", "Unknown") : text(hist_dates.valuation_date)}</dd></div>
        <div><dt>${tr("100 抽有效 Set", "100-draw eligible sets")}</dt><dd>${num(sim100.sets_eligible)} / ${num(sim100.sets_total)}${sim100.sets_excluded ? ` <small>${tr("排除 ", "excluded ")}${num(sim100.sets_excluded)}</small>` : ""}</dd></div>
      </dl>
      <p class="fine">${tr("Fair API 不提供逐卡估值时间，因此估值日期保持未知；Set 形成时间不是估值时间。卡包机器名与 packId 仅保留在方法说明里：", "Fair API does not provide a per-card valuation timestamp, so the valuation date stays unknown; set genesis time is not a valuation timestamp. Machine name and packId are kept in the methods section only:")} <code>${text(pack.sources_short.machine_name)}</code> · <code class="break">${text(pack.pack_id)}</code></p>
    </div></details>
    <details class="fold secondary" id="official-snapshot"><summary><span>${tr("当前官方公开快照", "Current official public snapshot")}</span><small>${text(snap.observed_on)} ${tr("观测", "observed")}</small></summary><div class="fold-body">
      ${snapHtml}
      <p class="fine">${tr(`官方快照是 ${officialDate}（${officialAt}）的当前页面/API 字段，不是历史统计，也不是当前剩余卡池 EV。Lucky 的当前 EV、最高值和官方档位未公开，保持未知；没有数据的指标不展示。`, `The official snapshot is a point-in-time field read from the public page/API on ${officialDate} (${officialAt}); it is neither historical statistics nor remaining-pool EV. Lucky's current EV, max value and official odds are not public and stay unknown; empty metrics are not shown.`)}</p>
      ${pack.gacha_url ? `<p>${sourceLink(pack.gacha_url)}</p>` : ""}
    </div></details>
    <details class="fold secondary" id="methods"><summary><span>${tr("数据来源及统计方法", "Data sources and method notes")}</span><small>${tr("口径、限制和来源", "Scopes, limits and sources")}</small></summary><div class="fold-body">
      <dl class="method-list">${methodologyRows}</dl>
      <div class="method-row"><dt>${tr("回购规则", "Buyback rules")}</dt><dd>${text(tr("当前核心包公开规则：首小时 90%、1–24 小时 85%、24–72 小时 50%；72 小时后失效。窗口从抽中揭晓开始计算；应用当前规则到历史卡池是回算情景。", "Current public core-pack rules: first hour 90%, 1–24 hours 85%, 24–72 hours 50%; expires after 72 hours. The window starts when the draw resolves; applying current rules to historical pools is a retrospective scenario."))}</dd></div>
      <div class="method-row"><dt>${tr("卡面来源", "Card image provenance")}</dt><dd>${text(tr(`展示卡面为 Fair 同卡位真实评级卡渲染，不是替代宝可梦图或 AI 图。当前共 ${num(imageProv.unique_targets)} 张目标卡面：旧有 134 张中 ${num(imageProv.existing_catalogue_matched)} 张命中既有目录、${num(imageProv.existing_provisional)} 张为标题解析临时版别；币安渠道新增 ${num(imageProv.new_targets)} 张也沿用标题解析版别，本轮未宣称已独立确认全部官方目录版别。`, `Card faces are real Fair graded-slab renders from the same slot/identity, not substitute Pokémon art or AI images. There are ${num(imageProv.unique_targets)} target faces: of the original 134, ${num(imageProv.existing_catalogue_matched)} matched the existing catalogue and ${num(imageProv.existing_provisional)} are title-parsed provisional editions; the ${num(imageProv.new_targets)} added for Binance-channel rankings also remain title-parsed. We do not claim all official catalogue editions were independently confirmed in this round.`))}</dd></div>
      <div class="method-row"><dt>${tr("数据边界", "Data boundaries")}</dt><dd>${text(tr("链上闭环回购样本已核验五包统一 90%/85% 折扣规则，但回购情景模型仍不等同于全量玩家实际到账结算；历史参考卡值与回购模型金额分开显示；任意历史频率都不是当前剩余卡池实时概率。", "On-chain closed-loop buyback records verified the unified 90%/85% rule across all five core packs, but scenario models still do not equal actual cash settlement across all players. Historical reference values and modeled buyback amounts are kept separate. No historical frequency is a live remaining-pool probability."))}</dd></div>
      <div class="method-row"><dt>${tr("日期口径", "Date conventions")}</dt><dd>${text(tr(`链上事件覆盖至区块 ${num(dates.chain_event_covered_through_block)}（${dates.chain_event_covered_through_day || "—"}）；已完成 Set 归档时间 ${String(dates.completed_sets_archived_at || "—").replace("T", " ").slice(0, 19)}（最新抽取日 ${dates.completed_sets_latest_draw_day || "—"}）；Fair 快照采集日 ${dates.fair_snapshot_collected_on || "—"}；官方配置观测时间 ${officialDate}（${officialAt || "—"}）；聚合数据生成时间 ${String(dates.aggregate_generated_at || "—").replace("T", " ").slice(0, 19)}；网站发布时间仅在正式部署记录中写入；历史卡牌估值时间未知。`, `On-chain events covered through block ${num(dates.chain_event_covered_through_block)} (${dates.chain_event_covered_through_day || "—"}); completed sets archived at ${String(dates.completed_sets_archived_at || "—").replace("T", " ").slice(0, 19)} (latest draw day ${dates.completed_sets_latest_draw_day || "—"}); Fair snapshot collected ${dates.fair_snapshot_collected_on || "—"}; official config observed ${officialDate} (${officialAt || "—"}); aggregate generated ${String(dates.aggregate_generated_at || "—").replace("T", " ").slice(0, 19)}; site publication time is recorded only in a real deployment record; historical card valuation time is unknown.`))}</dd></div>
      <h3>${tr("来源", "Sources")}</h3>
      <ul class="source-list">${sourceRows}</ul>
    </div></details>
  </div>`;
}

function cardDialogContent(card, pack) {
  const name = displayName(card);
  const zh = card.names?.zh, en = card.names?.en, original = card.names?.original;
  const ident = card.identity || {};
  const grade = gradeOf(card);
  const scopeRows = `<div class="scope-counts">
    <div><b>${pct(card.binance_observed_share)}</b><small>${tr("币安历史抽取", "Binance historical")} · ${num(card.binance_observed_count)} / ${num(pack.rankings.denominators.binance_observed_slots)}</small></div>
    <div><b>${pct(card.historical_share)}</b><small>${tr("全部渠道历史卡池", "All-channel historical")} · ${num(card.historical_count)} / ${num(pack.rankings.denominators.historical_slots)}</small></div>
  </div>`;
  const buyback = card.buyback_first_hour ? `<div class="dialog-line"><span>${tr("首小时 90% 模型回购", "First-hour 90% modeled buyback")}</span><strong>${usd(card.buyback_first_hour.median_usd)}</strong><small>${tr("按历史参考卡值中位数 × 90% 测算，不是实际报价。", "Reference median × 90% model, not an actual quote.")}</small></div>` : "";
  return `<div class="dialog-card">
    <button type="button" class="dialog-close" data-close-dialog aria-label="${tr("关闭", "Close")}">×</button>
    <div class="dialog-image"><img src="./${text(card.image)}" alt="${text(name)}" width="320" height="320"></div>
    <div class="dialog-info">
      <p class="eyebrow">${tr("卡牌详情", "Card details")} · ${text(grade)}</p>
      <h2 id="dialog-title">${text(name)}</h2>
      <p class="dialog-sub">${[zh, en, original].filter((v, i, a) => v && a.indexOf(v) === i).map(text).join(" · ")}</p>
      <dl class="dialog-facts">
        <div><dt>${tr("评级", "Grade")}</dt><dd>${text(grade)}</dd></div>
        <div><dt>${tr("年份", "Year")}</dt><dd>${text(safe(ident.year))}</dd></div>
        <div><dt>${tr("语言", "Language")}</dt><dd>${text(ident.language ? String(ident.language).toUpperCase() : "—")}</dd></div>
        <div><dt>${tr("系列", "Series")}</dt><dd>${text(safe(ident.series))}</dd></div>
        <div><dt>${tr("卡号", "Card number")}</dt><dd>${text(safe(ident.card_number))}</dd></div>
        <div><dt>${tr("版别状态", "Edition status")}</dt><dd>${card.matched_catalogue ? tr("命中既有目录记录", "Matched existing catalogue") : tr("标题解析临时版别（未独立确认）", "Title-parsed provisional edition (not independently confirmed)")}</dd></div>
      </dl>
      ${scopeRows}
      <div class="dialog-line"><span>${tr("历史参考卡值中位数", "Historical reference median")}</span><strong>${usd(card.reference_value_median_usd)}</strong><small>${tr("范围", "Range")} ${usd(card.reference_value_min_usd)} – ${usd(card.reference_value_max_usd)} · Fair valueInUsd，估值日期未知</small></div>
      ${buyback}
      <p class="fine">${tr("历史出现比例不是当前剩余卡池实时抽取概率。参考卡值与模型回购金额口径不同。", "Historical observed frequency is not a live remaining-pool probability. Reference values and modeled buyback amounts use different bases.")}</p>
      ${card.image_source_url ? `<p class="fine">${sourceLink(card.image_source_url)}</p>` : ""}
    </div>
  </div>`;
}

function renderPack(data) {
  const packs = [...data.packs].sort((a, b) => a.price_usdt - b.price_usdt);
  const requestedPack = params.get("pack");
  const pack = packs.find(p => p.key === requestedPack) || packs[0];
  const observedDate = data.data_observed_on || data.snapshot_observed_on || pack.official_snapshot.observed_on;
  setupShell("pack", { date: observedDate, dateLabel: tr("数据观测 ", "Observed ") + observedDate });
  const scope = params.get("scope") === "all" ? "all" : "binance";
  const rankingKey = scope === "all" ? "historical" : "binance";
  const ranking = pack.rankings[rankingKey];
  const denominator = scope === "all" ? pack.rankings.denominators.historical_slots : pack.rankings.denominators.binance_observed_slots;
  const showTop10 = params.get("top") === "10";
  const cards = ranking.top10.slice(0, showTop10 ? 10 : 5);
  const allCards = new Map();
  for (const group of [pack.rankings.binance.top10, pack.rankings.historical.top10, pack.rankings.high_value.top10, pack.rankings.low_value.top10]) {
    for (const card of group) allCards.set(card.key, card);
  }
  const scopeNote = scope === "all"
    ? tr(`全部渠道历史卡池 · 该机器所有已完成 Set 卡位 · 分母 ${num(denominator)} · 历史出现比例，不是当前剩余卡池的实时抽取概率。`, `All-channel historical pool · every completed-set slot of this machine · denominator ${num(denominator)} · historical observed share, not a live remaining-pool probability.`)
    : tr(`币安历史抽取 · 已完成 Set 中匹配到 Binance Wallet 渠道的卡位 · 分母 ${num(denominator)} · 历史出现比例，不是当前剩余卡池的实时抽取概率。`, `Binance historical draws · Binance Wallet-matched slots in completed sets · denominator ${num(denominator)} · historical observed share, not a live remaining-pool probability.`);
  const topLinks = `<div class="scope-toggle" role="group" aria-label="${tr("历史卡牌排序范围", "Historical ranking scope")}">
    <a class="pill-button" href="${text(qs({ scope: "binance", top: showTop10 ? "10" : null }))}#most-common" ${scope === "binance" ? 'aria-current="true"' : ""}>${tr("币安历史抽取", "Binance historical")}</a>
    <a class="pill-button" href="${text(qs({ scope: "all", top: showTop10 ? "10" : null }))}#most-common" ${scope === "all" ? 'aria-current="true"' : ""}>${tr("全部渠道历史卡池", "All-channel pool")}</a>
  </div>`;
  const moreHref = qs({ top: showTop10 ? null : "10" }) + "#most-common";
  const page = `<div id="pack-top">
    <div class="page-heading"><div><h1>${tr("卡包统计", "Pack Stats")}</h1></div></div>
    ${packSelector(packs, pack.key)}
    <section class="hero-grid">
      <article class="core-panel top-cards" id="most-common">
        <div class="panel-head">
          <div><p class="eyebrow">${text(pack.binance_name)} · ${num(pack.price_usdt)} USDT</p><h2>${tr("最容易抽到什么？", "What are you most likely to pull?")}</h2></div>
          ${topLinks}
        </div>
        <p class="scope-line">${scopeNote}</p>
        <div class="card-row${showTop10 ? " ten" : ""}">${cards.map((card, index) => cardTile(card, index, scope, denominator)).join("")}</div>
        <div class="more-row"><a class="text-link" href="${text(moreHref)}">${showTop10 ? tr("收起 TOP 10 ↑", "Show top 5 ↑") : tr("进一步查看 TOP 10 ↓", "Show TOP 10 ↓")}</a><span class="fine">${tr("点卡面看大图和详情", "Tap a card for the large image and details")}</span></div>
      </article>
      ${returnPanel(pack)}
    </section>
    ${comparisonTable(data, pack.key)}
    ${drawStudy(pack)}
    ${secondaryFolds(pack, data)}
  </div>`;
  document.querySelector("#main").innerHTML = page;
  const dialog = document.querySelector("#card-dialog");
  const openCard = key => {
    const card = allCards.get(key);
    if (!card) return;
    dialog.innerHTML = cardDialogContent(card, pack);
    if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
    dialog.querySelector("[data-close-dialog]")?.addEventListener("click", () => dialog.close());
  };
  document.querySelectorAll("[data-card-key]").forEach(button => button.addEventListener("click", () => openCard(button.dataset.cardKey)));
  dialog.addEventListener("click", event => { if (event.target === dialog) dialog.close(); });
  document.querySelectorAll("[data-expand-list]").forEach(button => {
    button.addEventListener("click", () => {
      const list = document.querySelector(`[data-list="${button.dataset.expandList}"]`);
      if (!list) return;
      const extras = [...list.querySelectorAll(".extra-row")];
      const opening = extras.some(row => row.hidden);
      extras.forEach(row => { row.hidden = !opening; });
      button.textContent = opening ? tr("收起 TOP 10", "Show top 5") : tr("展开 TOP 10", "Show TOP 10");
    });
  });
  if (location.hash === "#most-common" || location.hash === "#draw-study") {
    document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }
}

function renderPokemon(data) {
  const pokemonObservedOn = data.data_observed_on || data.snapshot_observed_on;
  setupShell("pokemon", { date: pokemonObservedOn, dateLabel: tr("历史卡池 ", "Historical pool ") + pokemonObservedOn });
  const packs = data.packs;
  const requestedPack = params.get("pack");
  const selectedPack = packs.some(p => p.key === requestedPack) ? requestedPack : "all";
  const speciesMap = new Map(data.species.map(s => [String(s.dex), s]));
  const freq = data.frequency[selectedPack] || {};
  const requestedDex = params.get("dex");
  const dex = requestedDex && speciesMap.has(String(requestedDex)) ? String(requestedDex) : (data.frequency[selectedPack]?.["25"] ? "25" : (data.species[0] ? String(data.species[0].dex) : "25"));
  const current = speciesMap.get(dex);
  const selectedPackMeta = packs.find(p => p.key === selectedPack);
  const packLabel = selectedPack === "all" ? tr("全部五包", "All five packs") : selectedPackMeta.binance_name;
  const packLinks = [{ key: "all", label: tr("全部五包", "All five packs") }, ...packs.map(p => ({ key: p.key, label: p.binance_name }))]
    .map(item => `<a class="pill-button" href="${text(qs({ view: "pokemon", pack: item.key === "all" ? null : item.key, dex }))}#pokemon-list" ${selectedPack === item.key ? 'aria-current="true"' : ""}>${text(item.label)}</a>`).join("");
  const ranked = Object.entries(freq).map(([d, value]) => ({ ...speciesMap.get(d), dex: Number(d), ...value })).filter(row => row.en || row.zh).sort((a, b) => (b.sh || 0) - (a.sh || 0) || a.dex - b.dex);
  const maxShare = Math.max(0.0001, ...ranked.slice(0, 20).map(row => row.sh || 0));
  const topRows = ranked.slice(0, 20).map((row, index) => {
    const avatar = row.portrait ? `<img class="pokemon-avatar" src="./${text(row.portrait)}" alt="" width="38" height="38" loading="lazy" decoding="async">` : `<span class="pokemon-avatar avatar-fallback" aria-hidden="true">#${row.dex}</span>`;
    return `<li class="pokemon-rank-row"><span class="rank-no">${index + 1}</span>${avatar}<span class="pokemon-rank-copy"><strong><a href="${text(qs({ view: "pokemon", pack: selectedPack === "all" ? null : selectedPack, dex: row.dex }))}#species-detail">${text(speciesName(row))}</a></strong><small>#${row.dex} · ${num(row.c, 1)} ${tr("加权卡位", "weighted slots")}</small><span class="track" aria-hidden="true"><span style="width:${((row.sh || 0) / maxShare * 100).toFixed(2)}%"></span></span></span><span class="right-value">${pct(row.sh)}</span></li>`;
  }).join("");
  const myFreq = freq[dex] || { c: 0, sh: 0 };
  const cards = (data.cards[selectedPack]?.[dex] || []);
  const cardRows = cards.slice(0, 20).map((card, index) => `<li class="species-card-row">
    <span class="rank-no">${index + 1}</span>
    <span class="species-card-copy"><strong>${text(card.n)}</strong><small>${text(cleanGrade(card.g))} · ${text([card.s, card.no ? "#" + card.no : "", card.y, card.l ? String(card.l).toUpperCase() : ""].filter(Boolean).join(" · "))}</small><small>${card.mc ? tr("命中既有目录版别", "Matched existing catalogue") : tr("标题解析临时版别", "Title-parsed provisional edition")}</small></span>
    <span class="right-value"><strong>${usd(card.v)}</strong><small>${tr("参考中位", "ref. median")} · ${usd(card.vmin)}–${usd(card.vmax)}</small></span>
  </li>`).join("");
  const featured = [25, 6, 133, 150, 151, 249, 250, 384, 442, 919].map(d => speciesMap.get(String(d))).filter(Boolean);
  const featuredButtons = featured.map(row => `<a class="featured-species" href="${text(qs({ view: "pokemon", pack: selectedPack === "all" ? null : selectedPack, dex: row.dex }))}">${row.portrait ? `<img src="./${text(row.portrait)}" alt="" width="34" height="34" loading="lazy">` : ""}<span>${text(speciesName(row))}</span></a>`).join("");
  document.querySelector("#main").innerHTML = `<div class="page-heading"><div><h1>${tr("宝可梦统计", "Pokémon Stats")}</h1><p class="scope">${tr("按卡包筛选，看看哪只宝可梦常出现，以及它有哪些具体卡牌和参考价值。", "Filter by pack to see which Pokémon appear most often, plus specific cards and reference values.")}</p></div></div>
    <section class="panel filter-panel">
      <div class="control-row"><span class="control-label">${tr("看哪个卡包？", "Which pack?")}</span><div class="pill-group">${packLinks}</div></div>
      <div class="control-row"><label class="control-label" for="species-select">${tr("按图鉴选择", "Choose a Pokémon")}</label>
        <select id="species-select" class="select-input"><option value="">${tr("输入或选择宝可梦", "Choose a Pokédex entry")}</option>${[...data.species].sort((a, b) => a.dex - b.dex).map(row => `<option value="${row.dex}" ${String(row.dex) === dex ? "selected" : ""}>#${row.dex} ${text(speciesName(row))}</option>`).join("")}</select></div>
      <div class="featured-row">${featuredButtons}</div>
    </section>
    <div class="pokemon-layout">
      <section class="panel" id="pokemon-list">
        <div class="section-head"><div><p class="eyebrow">${text(packLabel)}</p><h2>${tr("历史出现频率", "Historical appearance frequency")}</h2></div></div>
        <p class="scope-line">${tr("按已完成历史 Set 全部渠道卡位统计，联名卡由卡上宝可梦平分；这是历史出现比例，不是当前剩余卡池概率。", "Based on completed-set all-channel slots, with shared cards split equally; historical observed share, not a live remaining-pool probability.")}</p>
        <ol class="pokemon-rank-list">${topRows}</ol>
        ${ranked.length > 20 ? `<p class="fine">${tr(`这里先列前 20 名，共 ${num(ranked.length)} 种出现的宝可梦；用上方图鉴选择可查看任意一种。`, `Top 20 shown here out of ${num(ranked.length)} seen species; use the Pokédex selector above for any species.`)}</p>` : ""}
      </section>
      <section class="panel" id="species-detail">
        <div class="species-heading">${current?.portrait ? `<img class="pokemon-avatar large" src="./${text(current.portrait)}" alt="" width="78" height="78" decoding="async">` : `<span class="pokemon-avatar avatar-fallback large" aria-hidden="true">#${dex}</span>`}
          <div><p class="eyebrow">#${dex} · ${text(packLabel)}</p><h2>${text(current ? speciesName(current) : "#" + dex)}</h2><p class="scope">${current && lang === "en" ? text([current.zh, current.ja].filter(Boolean).join(" · ")) : text(current ? [current.en, current.ja].filter(Boolean).join(" · ") : "")}</p></div>
        </div>
        <dl class="mini-metrics">
          <div><dt>${tr("历史出现次数（平分后）", "Weighted appearances")}</dt><dd>${num(myFreq.c, 1)}</dd></div>
          <div><dt>${tr("历史出现频率", "Historical frequency")}</dt><dd>${pct(myFreq.sh)}</dd></div>
          <div><dt>${tr("具体卡牌数量", "Specific cards")}</dt><dd>${num(cards.length)}</dd></div>
        </dl>
        <h3 class="subhead">${tr("具体卡牌与参考价值", "Specific cards and reference values")}</h3>
        ${cardRows ? `<ol class="species-card-list">${cardRows}</ol>` : `<p class="fine">${tr("这个筛选范围内暂无具体卡牌数据。", "No specific card rows for this filter.")}</p>`}
        ${cards.length > 20 ? `<p class="fine">${tr(`先展示前 20 张（按出现次数排序），共 ${num(cards.length)} 张。参考卡值中位数为 Fair valueInUsd，估价日期未知。`, `Showing the first 20 cards by appearance count, out of ${num(cards.length)}. Reference medians are Fair valueInUsd; valuation date unknown.`)}</p>` : `<p class="fine">${tr("参考卡值中位数为 Fair valueInUsd，估价日期未知；出现频率按历史卡位统计。", "Reference medians are Fair valueInUsd with valuation date unknown; frequency uses historical slots.")}</p>`}
      </section>
    </div>`;
  document.querySelector("#species-select")?.addEventListener("change", event => {
    if (!event.target.value) return;
    location.href = qs({ view: "pokemon", pack: selectedPack === "all" ? null : selectedPack, dex: event.target.value }) + "#species-detail";
  });
}

function renderWalletPnlOverview(overview) {
  if (!overview || !overview.views) return "";
  const pnlScope = ["all", "binance"].includes(params.get("pnlScope")) ? params.get("pnlScope") : "all";
  const pnlBasis = ["buyback_90pct", "book_fair"].includes(params.get("pnlBasis")) ? params.get("pnlBasis") : "buyback_90pct";
  const viewData = overview.views[pnlScope] || overview.views.all;
  if (!viewData) return "";
  const part = viewData.participation;
  const active = pnlBasis === "book_fair" ? viewData.book_fair : viewData.buyback_90pct;
  const otherBasis = pnlBasis === "book_fair" ? "buyback_90pct" : "book_fair";
  const other = otherBasis === "book_fair" ? viewData.book_fair : viewData.buyback_90pct;
  const buckets = pnlBasis === "book_fair" ? viewData.buckets_book_fair : viewData.buckets_buyback_90pct;
  const maxBucket = Math.max(1, ...buckets.map(b => b.wallets || 0));
  const scopeHref = next => qs({ view: "global", lang, pnlScope: next, pnlBasis }) + "#wallet-pnl-overview";
  const basisHref = next => qs({ view: "global", lang, pnlScope, pnlBasis: next }) + "#wallet-pnl-overview";
  const scopeButtons = [
    ["all", "全渠道", "All channels"],
    ["binance", "Binance Wallet", "Binance Wallet"],
  ].map(([id, zh, en]) => `<a class="pill-button" href="${text(scopeHref(id))}" ${pnlScope === id ? 'aria-current="true"' : ""}>${tr(zh, en)}</a>`).join("");
  const basisButtons = [
    ["buyback_90pct", "首小时 90% 回购情景", "First-hour 90% buyback"],
    ["book_fair", "当期 Fair 账面参考值（不折价）", "Book Fair value (0% disc.)"],
  ].map(([id, zh, en]) => `<a class="pill-button" href="${text(basisHref(id))}" ${pnlBasis === id ? 'aria-current="true"' : ""}>${tr(zh, en)}</a>`).join("");

  const activeLabel = pnlBasis === "buyback_90pct"
    ? tr("首小时 90% 回购情景", "First-hour 90% buyback scenario")
    : tr("当期 Fair 账面参考值", "Draw-time Fair book value");
  const otherLabel = otherBasis === "buyback_90pct"
    ? tr("首小时 90% 回购情景", "First-hour 90% buyback")
    : tr("当期 Fair 账面参考值", "Book Fair value");
  const winLoseLabel = active.even_wallets > 0
    ? tr(`盈利 ${num(active.win_wallets)} / 亏损 ${num(active.loss_wallets)} / 平 ${num(active.even_wallets)}`,
      `${num(active.win_wallets)} win / ${num(active.loss_wallets)} loss / ${num(active.even_wallets)} even`)
    : tr(`盈利 ${num(active.win_wallets)} / 亏损 ${num(active.loss_wallets)}`,
      `${num(active.win_wallets)} win / ${num(active.loss_wallets)} loss`);
  const bucketRows = buckets.map(b => {
    const tone = b.key.startsWith("gt_") || b.key.startsWith("pos_") ? "pos-bar" : (b.key === "zero" ? "zero-bar" : "neg-bar");
    return `<li>
      <span class="dist-label">${text(b.label)}</span>
      <span class="track" aria-hidden="true"><span class="${tone}" style="width:${((b.wallets || 0) / maxBucket * 100).toFixed(2)}%"></span></span>
      <strong>${num(b.wallets)} · ${pct(b.share)}</strong>
    </li>`;
  }).join("");

  const renderTierRow = (t, isSub = false) => `<tr class="${isSub ? "tier-sub-row" : ""}">
    <th scope="row">${isSub ? "↳ " : ""}${text(lang === "en" ? t.label_en : t.label_zh)}</th>
    <td class="nowrap">${num(t.wallets)} <small>${pct(t.wallet_share)}</small></td>
    <td class="nowrap">${pct(t.draw_share)}</td>
    <td class="nowrap ${pnlBasis === "buyback_90pct" ? "col-focus" : ""}">${pct(t.buyback_90pct.win_rate)} <small>${num(t.buyback_90pct.win_wallets)}</small></td>
    <td class="nowrap ${pnlBasis === "buyback_90pct" ? "col-focus" : ""} ${t.buyback_90pct.median_pnl_usd < 0 ? "neg" : "pos"}">${signedUsd(t.buyback_90pct.median_pnl_usd)}</td>
    <td class="nowrap ${pnlBasis === "book_fair" ? "col-focus" : ""}">${pct(t.book_fair.win_rate)} <small>${num(t.book_fair.win_wallets)}</small></td>
    <td class="nowrap ${pnlBasis === "book_fair" ? "col-focus" : ""} ${t.book_fair.median_pnl_usd < 0 ? "neg" : "pos"}">${signedUsd(t.book_fair.median_pnl_usd)}</td>
  </tr>`;
  const tierRows = [
    ...(viewData.draw_tiers.main || []).map(t => renderTierRow(t, false)),
    ...(viewData.draw_tiers.sub || []).map(t => renderTierRow(t, true)),
  ].join("");

  return `<section class="panel pnl-overview-panel" id="wallet-pnl-overview">
    <div class="panel-head">
      <div>
        <p class="eyebrow">${tr("纯聚合统计 · 零钱包地址 · 五核心包已归档抽次", "Pure aggregate · Zero addresses · Archived five-pack draws")}</p>
        <h2>${tr("钱包盈亏全景", "Wallet P&L Overview")}</h2>
      </div>
      <div class="pnl-controls">
        <div class="scope-toggle" role="group" aria-label="${tr("钱包盈亏视角", "Wallet P&L scope")}">${scopeButtons}</div>
      </div>
    </div>
    <div class="control-row pnl-basis-row">
      <span class="control-label">${tr("统计口径", "Valuation basis")}</span>
      <div class="pill-group" role="group" aria-label="${tr("盈亏口径切换", "P&L basis toggle")}">${basisButtons}</div>
    </div>
    <p class="scope-line">${tr(
      `总参与钱包 ${num(part.total_wallets)} 个（已有归档 ${num(part.archived_wallets)} 个，仅未归档 ${num(part.unarchived_only_wallets)} 个）· 归档抽次 ${num(part.archived_draws)} / ${num(part.total_draws)}（覆盖率 ${pct(part.archive_coverage_ratio)}）· 归档投入 ${usd(part.archived_spend_usd)} · 当期 Fair 参考总值 ${usd(part.archived_fair_value_usd)}。`,
      `${num(part.total_wallets)} participating wallets (${num(part.archived_wallets)} archived, ${num(part.unarchived_only_wallets)} unarchived only) · ${num(part.archived_draws)} / ${num(part.total_draws)} archived draws (${pct(part.archive_coverage_ratio)} coverage) · archived spend ${usd(part.archived_spend_usd)} · draw-time Fair total ${usd(part.archived_fair_value_usd)}.`
    )}</p>
    <dl class="metric-grid pnl-summary-grid">
      <div>
        <dt>${tr("已归档钱包 / 总参与", "Archived / total wallets")}</dt>
        <dd>${num(part.archived_wallets)} <small>/ ${num(part.total_wallets)}</small></dd>
      </div>
      <div>
        <dt>${tr("盈利钱包胜率", "Winning wallet rate")} · ${text(activeLabel)}</dt>
        <dd class="${active.win_rate < 0.5 ? "neg" : "pos"}">${pct(active.win_rate)} <small>${winLoseLabel}</small></dd>
      </div>
      <div>
        <dt>${tr("单钱包中位盈亏", "Median wallet P&L")}</dt>
        <dd class="${active.median_pnl_usd < 0 ? "neg" : "pos"}">${signedUsd(active.median_pnl_usd)} <small>${tr("均值", "Mean")} ${signedUsd(active.mean_pnl_usd)}</small></dd>
      </div>
      <div>
        <dt>${tr("全市场净盈亏", "Market net P&L")}</dt>
        <dd class="${active.net_pnl_usd < 0 ? "neg" : "pos"}">${signedUsd(active.net_pnl_usd)} <small>${tr("盈", "Gain")} ${usd(active.total_profit_usd)} · ${tr("亏", "Loss")} ${usd(active.total_loss_usd)}</small></dd>
      </div>
    </dl>
    <div class="pnl-ratio-wrap">
      ${ratioBar(active.win_rate, 1 - active.win_rate, tr(`盈利钱包 (${num(active.win_wallets)})`, `Winning wallets (${num(active.win_wallets)})`), tr(`亏损/持平 (${num(active.loss_wallets + active.even_wallets)})`, `Losing/even (${num(active.loss_wallets + active.even_wallets)})`))}
      <p class="pnl-basis-compare fine">${tr(
        `口径对照：${otherLabel}下胜率 ${pct(other.win_rate)}（盈利 ${num(other.win_wallets)} 个）、单钱包中位盈亏 ${signedUsd(other.median_pnl_usd)}、全市场净盈亏 ${signedUsd(other.net_pnl_usd)}；单钱包中位抽数 ${num(viewData.book_fair.median_draws, 1)} 抽（均值 ${num(viewData.book_fair.mean_draws, 1)}），中位投入 ${usd(viewData.book_fair.median_spend_usd)}。`,
        `Comparison (${otherLabel}): win rate ${pct(other.win_rate)} (${num(other.win_wallets)} winners), median P&L ${signedUsd(other.median_pnl_usd)}, net P&L ${signedUsd(other.net_pnl_usd)}; median ${num(viewData.book_fair.median_draws, 1)} draws (mean ${num(viewData.book_fair.mean_draws, 1)}), median spend ${usd(viewData.book_fair.median_spend_usd)}.`
      )}</p>
    </div>
    <div class="pnl-detail-grid">
      <div class="pnl-subpanel">
        <h3>${tr("盈亏幅度分布（7 档）", "P&L magnitude distribution (7 buckets)")} · <small>${text(activeLabel)}</small></h3>
        <ul class="dist-list pnl-bucket-list">${bucketRows}</ul>
      </div>
      <div class="pnl-subpanel">
        <h3>${tr("按归档抽数分层胜率与中位盈亏", "Win rate & median P&L by archived draw tier")}</h3>
        <div class="table-scroll" tabindex="0"><table class="evidence-table pnl-tier-table">
          <thead><tr>
            <th>${tr("抽数档位", "Draw tier")}</th>
            <th>${tr("钱包数", "Wallets")}</th>
            <th>${tr("抽数占比", "Draw share")}</th>
            <th class="${pnlBasis === "buyback_90pct" ? "col-focus" : ""}">${tr("90% 回购胜率", "90% win rate")}</th>
            <th class="${pnlBasis === "buyback_90pct" ? "col-focus" : ""}">${tr("90% 中位盈亏", "90% med. P&L")}</th>
            <th class="${pnlBasis === "book_fair" ? "col-focus" : ""}">${tr("Fair 账面胜率", "Fair win rate")}</th>
            <th class="${pnlBasis === "book_fair" ? "col-focus" : ""}">${tr("Fair 中位盈亏", "Fair med. P&L")}</th>
          </tr></thead>
          <tbody>${tierRows}</tbody>
        </table></div>
        <p class="fine">${tr("客观规律：按首小时 90% 即时回购模型，多抽钱包胜率明显低于单抽，且抽数越多、中位亏损越深。", "Empirical pattern: under the first-hour 90% buyback model, multi-draw wallets have much lower win rates than 1-draw wallets, and median losses deepen sharply with draw count.")}</p>
      </div>
    </div>
    <p class="fine accent-note">${tr(
      "口径说明：覆盖五个核心宝可梦卡包已归档抽次（纯汇总数字，不含任何单钱包地址）；90% 回购为经 2,414 笔 Lucky 与 14,357 笔其他包链上真实 BuybackSuccess 核验规则的情景模型，非全量链上实付现金流对账；支出金额取自 CheckoutSuccess 事件记录；Fair 参考卡值估值日期未知。",
      "Basis note: covers archived draws across the five core Pokémon packs (pure aggregates, zero wallet addresses). The 90% buyback figure is a rule-verified scenario model (validated on-chain across 2,414 Lucky + 14,357 other core BuybackSuccess events), not a full-population cash-flow reconciliation. Spend comes from CheckoutSuccess event records; Fair valuation date is unknown."
    )}</p>
  </section>`;
}

function renderGlobal(data) {
  setupShell("global", { date: data.observed_on, dateLabel: tr("事件观测 ", "Events observed ") + data.observed_on });
  const packs = data.packs;
  const maxDraws = Math.max(1, ...packs.map(p => p.binance_draws || 0));
  const packRows = packs.map(pack => `<li class="rank-row global-pack-row">
    <span class="rank-no">${text(pack.binance_name)}</span>
    <span class="track" aria-hidden="true"><span style="width:${((pack.binance_draws || 0) / maxDraws * 100).toFixed(2)}%"></span></span>
    <span class="right-value"><strong>${num(pack.binance_draws)}</strong><small>${tr("抽", "draws")} · ${pct(pack.share_of_core_binance_draws)}</small></span>
  </li>`).join("");
  const tableRows = packs.map(pack => `<tr>
    <th scope="row">${text(pack.binance_name)}</th>
    <td>${num(pack.binance_draws)}</td>
    <td>${num(pack.checkout_success_events)}</td>
    <td>${num(pack.event_recorded_usdt, 2)} USDT</td>
    <td>${pct(pack.share_of_core_binance_draws)}</td>
  </tr>`).join("");
  const days = data.daily || [];
  const maxDay = Math.max(1, ...days.map(d => d.total || 0));
  const colors = { bronze: "#6f8f73", silver: "#8aa5b8", gold: "#caa25d", lucky: "#91495d", storm: "#7c6f9c" };
  const incompleteDay = day => day.incomplete === true || day.complete === false;
  const incompleteNoteZh = "不完整当日（UTC 尚未结束）";
  const incompleteNoteEn = "Incomplete UTC day (not ended)";
  const bars = days.map(day => {
    const total = day.total || 0;
    const h = Math.max(total ? 2 : 0, total / maxDay * 100);
    const partial = incompleteDay(day);
    const partialNote = partial ? ` · ${tr(incompleteNoteZh, incompleteNoteEn)}` : "";
    const segments = packs.map(pack => `<span style="height:${total ? (day[pack.key] / total * h).toFixed(2) : 0}%;background:${colors[pack.key]}" title="${text(day.date)} · ${text(pack.binance_name)}: ${num(day[pack.key])}"></span>`).join("");
    return `<span class="day-bar${partial ? " incomplete-day" : ""}" title="${text(day.date)} · ${num(total)} ${tr("抽", "draws")} · ${num(day.event_recorded_usdt, 2)} USDT${partialNote}" aria-label="${text(day.date)} ${num(total)} ${tr("抽", "draws")}${partialNote}">${segments}</span>`;
  }).join("");
  const legend = packs.map(pack => `<span class="legend-item"><i style="background:${colors[pack.key]}"></i>${text(pack.binance_name)}</span>`).join("");
  const dayLabels = days.length ? `${days[0].date} → ${days[days.length - 1].date}` : "—";
  const hasIncompleteDay = days.some(incompleteDay);
  const incompleteScope = hasIncompleteDay ? ` · ${tr("最后一根柱为尚未结束的 UTC 日期（不完整当日），不代表完整日数据。", "The final bar is the ongoing UTC day (incomplete), not a full-day total.")}` : "";
  const dailyTable = days.map(day => {
    const partial = incompleteDay(day);
    const dateCell = `<th>${text(day.date)}${partial ? ` <span class="incomplete-tag">${tr(incompleteNoteZh, incompleteNoteEn)}</span>` : ""}</th>`;
    return `<tr${partial ? ' class="incomplete-row"' : ""}>${dateCell}${packs.map(pack => `<td>${num(day[pack.key])}</td>`).join("")}<td>${num(day.total)}</td><td>${num(day.event_recorded_usdt, 2)}</td></tr>`;
  }).join("");
  document.querySelector("#main").innerHTML = `<div class="page-heading"><div><h1>${tr("全局统计", "Global Stats")}</h1><p class="scope">${tr("五个核心宝可梦卡包 · Binance Wallet 渠道 · CheckoutSuccess 事件 · 观测 " + data.observed_on, "Five core Pokémon packs · Binance Wallet channel · CheckoutSuccess events · observed " + data.observed_on)}</p></div></div>
    <dl class="metric-grid global-metrics">
      <div><dt>${tr("币安渠道历史抽取", "Binance-channel historical draws")}</dt><dd>${num(data.totals.binance_draws)}</dd></div>
      <div><dt>${tr("CheckoutSuccess 事件", "CheckoutSuccess events")}</dt><dd>${num(data.totals.checkout_success_events)}</dd></div>
      <div><dt>${tr("事件记录金额", "Event-recorded amount")}</dt><dd>${num(data.totals.event_recorded_usdt, 2)} USDT</dd></div>
      <div><dt>${tr("覆盖核心卡包", "Core packs covered")}</dt><dd>${num(data.totals.packs)}</dd></div>
    </dl>
    <p class="fine accent-note">${tr("金额是 CheckoutSuccess 事件里记录的总价，未逐笔与 USDT Transfer 对账，不等同于已核验的实际付款到账。", "Amount is the total cost recorded in CheckoutSuccess events; it is not reconciled line-by-line against USDT Transfers and is not presented as verified actual payment receipt.")}</p>
    ${renderWalletPnlOverview(data.wallet_pnl_overview)}
    <div class="global-layout">
      <section class="panel">
        <div class="section-head"><div><p class="eyebrow">${tr("币安渠道历史事件", "Binance-channel historical events")}</p><h2>${tr("五个卡包的抽取数量与金额", "Draws and amounts across five packs")}</h2></div></div>
        <div class="table-scroll" tabindex="0"><table class="evidence-table global-table">
          <thead><tr><th>${tr("卡包", "Pack")}</th><th>${tr("抽取数量", "Draws")}</th><th>${tr("成功事件", "Events")}</th><th>${tr("事件记录金额", "Event-recorded amount")}</th><th>${tr("热度占比", "Share")}</th></tr></thead>
          <tbody>${tableRows}</tbody>
        </table></div>
        <p class="fine">${tr("区间：区块 " + num(data.scope.core_first_block) + " – " + num(data.scope.core_last_block) + "（日志扫描上限 " + num(data.scope.log_scan_hi_block) + "）。", "Range: blocks " + num(data.scope.core_first_block) + " – " + num(data.scope.core_last_block) + " (log scan hi block " + num(data.scope.log_scan_hi_block) + ").")}</p>
      </section>
      <section class="panel">
        <div class="section-head"><div><p class="eyebrow">${tr("热度分布", "Popularity distribution")}</p><h2>${tr("各卡包占比", "Share by pack")}</h2></div></div>
        <ol class="global-pack-list">${packRows}</ol>
        <p class="fine">${tr("按五个核心卡包的 Binance Wallet 渠道历史抽取数量占比计算；不是当前剩余卡池或销售额占比。", "Share of historical Binance Wallet draws across the five core packs; not remaining-pool share or revenue share.")}</p>
      </section>
    </div>
    <section class="panel daily-panel">
      <div class="section-head"><div><p class="eyebrow">${tr("每日抽取趋势", "Daily draw trend")}</p><h2>${tr("每天抽了多少？", "How many draws per day?")}</h2></div></div>
      <p class="scope-line">${dayLabels} · ${tr("按 UTC 日期汇总 CheckoutSuccess 事件里的抽取数量；悬浮或展开表格看具体数字。", "UTC daily totals of draws in CheckoutSuccess events; hover or open the table for exact numbers.")}${incompleteScope}</p>
      <div class="legend-row">${legend}</div>
      <div class="daily-chart" role="img" aria-label="${tr("每日抽取趋势图", "Daily draw trend chart")}">${bars}</div>
      <details class="fold secondary compact-fold"><summary><span>${tr("查看每日明细表", "Show daily table")}</span><small>${days.length} ${tr("天", "days")}</small></summary><div class="fold-body table-scroll" tabindex="0"><table class="evidence-table daily-table"><thead><tr><th>${tr("日期", "Date")}</th>${packs.map(p => `<th>${text(p.binance_name)}</th>`).join("")}<th>${tr("合计", "Total")}</th><th>${tr("事件金额", "Event amount")}</th></tr></thead><tbody>${dailyTable}</tbody></table></div></details>
    </section>
    <section class="panel scope-panel">
      <div class="section-head"><div><p class="eyebrow">${tr("数据范围", "Data scope")}</p><h2>${tr("共享合约口径", "Shared contract scope")}</h2></div></div>
      <dl class="mini-metrics">
        <div><dt>${tr("链", "Chain")}</dt><dd>${text(data.scope.chain)}</dd></div>
        <div><dt>${tr("事件", "Event")}</dt><dd>${text(data.scope.event)}</dd></div>
        <div><dt>${tr("渠道标签", "Channel tag")}</dt><dd class="break">${text(data.scope.channel_tag)}</dd></div>
        <div><dt>${tr("共享付款代理", "Shared payment proxy")}</dt><dd class="break">${text(data.scope.shared_proxy_contract)}</dd></div>
        <div><dt>${tr("区块范围", "Block range")}</dt><dd>${num(data.scope.core_first_block)} – ${num(data.scope.core_last_block)}</dd></div>
        <div><dt>${tr("扫描上限", "Scan hi block")}</dt><dd>${num(data.scope.log_scan_hi_block)}</dd></div>
      </dl>
      <p class="fine">${text(data.scope.data_basis)}</p>
      <ul class="note-list">${(data.notes || []).map(note => `<li>${text(note)}</li>`).join("")}</ul>
    </section>`;
}

function renderWallets(data) {
  const scope = ["all", "binance"].includes(params.get("scope")) ? params.get("scope") : "all";
  const board = ["holding_count", "holding_value", "profit", "loss"].includes(params.get("board")) ? params.get("board") : "holding_count";
  const isPnl = board === "profit" || board === "loss";
  const lucky = ["with_lucky", "ex_lucky"].includes(params.get("lucky")) ? params.get("lucky") : "with_lucky";
  const viewData = data.views[scope];
  const boards = viewData.boards;
  const rows = isPnl ? (boards[board][lucky] || []) : (boards[board] || []);
  const snap = data.snapshot;
  const captured = String(snap.captured_at || "");
  const snapshotDate = captured.slice(0, 10);
  setupShell("wallets", {
    date: snapshotDate,
    dateLabel: tr(`链上快照 #${num(snap.block_number)} · ${captured.replace("T", " ").slice(0, 16)} UTC`,
      `Snapshot #${num(snap.block_number)} · ${captured.replace("T", " ").slice(0, 16)} UTC`),
  });
  const walletHref = extra => qs({ view: "wallets", scope, board, lucky: isPnl ? lucky : null, ...extra });
  const scopeLinks = [["all", "全渠道", "All channels"], ["binance", "Binance Wallet", "Binance Wallet"]].map(([id, zh, en]) =>
    `<a class="pill-button" href="${text(walletHref({ scope: id }))}" ${scope === id ? 'aria-current="true"' : ""}>${tr(zh, en)}</a>`).join("");
  const boardDefs = [
    ["holding_count", "当前持卡数量", "Current cards"],
    ["holding_value", "当前持卡估值", "Holding value"],
    ["profit", "抽卡赚钱榜", "Draw profit"],
    ["loss", "抽卡亏钱榜（大冤种榜）", "Draw loss"],
  ];
  const boardLinks = boardDefs.map(([id, zh, en]) =>
    `<a class="pill-button" href="${text(walletHref({ board: id }))}" ${board === id ? 'aria-current="true"' : ""}>${tr(zh, en)}</a>`).join("");
  const luckyToggle = isPnl ? `<div class="wallet-lucky-toggle"><span class="control-label">${tr("口径", "Basis")}</span><div class="scope-toggle" role="group" aria-label="${tr("Lucky 口径切换", "Lucky basis toggle")}">
    <a class="pill-button" href="${text(walletHref({ lucky: "with_lucky" }))}" ${lucky === "with_lucky" ? 'aria-current="true"' : ""}>${tr("含 Lucky（五包）", "All five packs (incl. Lucky)")}</a>
    <a class="pill-button" href="${text(walletHref({ lucky: "ex_lucky" }))}" ${lucky === "ex_lucky" ? 'aria-current="true"' : ""}>${tr("仅四包", "Four packs only")}</a>
  </div></div>` : "";
  const boardMeta = {
    holding_count: tr("链上当前持卡数量 Top 10（已排除库存/零/销毁地址）", "Top 10 current on-chain card counts (inventory/zero/burn excluded)"),
    holding_value: tr("链上当前持卡参考估值 Top 10（最近归档 Fair 参考值，非实时市价）", "Top 10 current holding reference value (latest archived Fair value, not live price)"),
    profit: tr("抽卡赚钱榜 Top 10 · 账面参考盈亏降序 · ≥5 抽护栏", "Top 10 draw profit · paper P&L descending · ≥5-draw guard"),
    loss: tr("抽卡亏钱榜 / 大冤种榜 Top 10 · 账面参考盈亏升序（最亏第 1）· ≥5 抽护栏", "Top 10 draw loss · paper P&L ascending (biggest loss #1) · ≥5-draw guard"),
  }[board];
  const cards = rows.map(entry => {
    const reason = entry.reasons[lang] || entry.reasons.zh;
    const packName = lang === "en" ? entry.main_pack.name : (entry.main_pack.name_zh || entry.main_pack.name);
    const cardPack = lang === "en" ? entry.top_card.pack_name : (entry.top_card.pack_name_zh || entry.top_card.pack_name);
    const profitClass = entry.profit_usd < 0 ? "neg" : entry.profit_usd > 0 ? "pos" : "";
    const luckyBadge = entry.lucky_draws > 0 ? ` <small>${tr("Lucky", "Lucky")} ${num(entry.lucky_draws)}</small>` : "";
    const primaryMetrics = board === "holding_count" || board === "holding_value" ? `
      <div><dt>${tr("当前持卡", "Cards held")}</dt><dd>${num(entry.holdings_count)}</dd></div>
      <div><dt>${tr("持仓参考估值", "Holding ref. value")}</dt><dd>${usd(entry.holdings_value_usd)}</dd></div>
      <div><dt>${tr("主力卡包", "Main pack")}</dt><dd>${text(packName)} <small>${pct(entry.main_pack.share, 1)}</small></dd></div>
      <div><dt>${tr("归档抽数", "Archived draws")}</dt><dd>${num(entry.draws)}${luckyBadge}</dd></div>` : `
      <div><dt>${tr("账面参考盈亏", "Paper P&L")}</dt><dd class="${profitClass}">${signedUsd(entry.profit_usd)}</dd></div>
      <div><dt>${tr("归档抽数", "Archived draws")}</dt><dd>${num(entry.draws)}${luckyBadge}</dd></div>
      <div><dt>${tr("投入", "Cost")}</dt><dd>${usd(entry.spend_usd)}</dd></div>
      <div><dt>${tr("当期参考卡值", "Draw-time ref. value")}</dt><dd>${usd(entry.ref_value_usd)}</dd></div>`;
    const secondaryMetrics = board === "holding_count" || board === "holding_value" ? `
      <div><dt>${tr("投入", "Cost")}</dt><dd>${usd(entry.spend_usd)}</dd></div>
      <div><dt>${tr("抽卡参考卡值", "Draw ref. value")}</dt><dd>${usd(entry.ref_value_usd)}</dd></div>
      <div><dt>${tr("账面参考盈亏", "Paper P&L")}</dt><dd class="${profitClass}">${signedUsd(entry.profit_usd)}</dd></div>
      <div><dt>${tr("剔除最高单卡后", "Ex-top-card P&L")}</dt><dd class="${entry.profit_ex_top_card_usd < 0 ? "neg" : entry.profit_ex_top_card_usd > 0 ? "pos" : ""}">${signedUsd(entry.profit_ex_top_card_usd)}</dd></div>` : `
      <div><dt>${tr("剔除最高单卡后盈亏", "P&L ex-top-card")}</dt><dd class="${entry.profit_ex_top_card_usd < 0 ? "neg" : entry.profit_ex_top_card_usd > 0 ? "pos" : ""}">${signedUsd(entry.profit_ex_top_card_usd)}</dd></div>
      <div><dt>${tr("当前持卡 · 参考估值", "Cards held · ref. value")}</dt><dd>${num(entry.holdings_count)} <small>${usd(entry.holdings_value_usd)}</small></dd></div>
      <div><dt>${tr("主力卡包", "Main pack")}</dt><dd>${text(packName)} <small>${pct(entry.main_pack.share, 1)}</small></dd></div>
      <div><dt>${tr("代表卡", "Top card")}</dt><dd class="wallet-topcard-value">${usd(entry.top_card.value_usd)}</dd></div>`;
    return `<li class="wallet-card">
      <div class="wallet-card-head">
        <span class="wallet-rank">#${entry.rank}</span>
        <span class="wallet-address-wrap">
          <a class="wallet-address" href="${text(entry.bscscan_url)}" target="_blank" rel="noopener noreferrer">${text(entry.short)} ↗</a>
          ${entry.is_contract ? `<span class="wallet-contract-tag">${tr("智能钱包", "Smart Wallet")}</span>` : ""}
        </span>
      </div>
      <p class="wallet-tag">${text(reason.tag)}</p>
      <dl class="wallet-metrics">${primaryMetrics}</dl>
      <dl class="wallet-metrics secondary">${secondaryMetrics}</dl>
      <ul class="wallet-reasons">${reason.lines.map(line => `<li>${text(line)}</li>`).join("")}</ul>
      <p class="wallet-topcard"><span>${tr("代表卡", "Top card")}</span> <strong>${text(entry.top_card.name)}</strong> · ${text(entry.top_card.grade)} · ${text(cardPack)} · <b>${usd(entry.top_card.value_usd)}</b></p>
    </li>`;
  }).join("");
  document.querySelector("#main").innerHTML = `<div class="page-heading"><div><h1>${tr("钱包分析", "Wallet Analytics")}</h1><p class="scope">${tr("双视角四榜单 · 仅展示每榜 Top 10 公开聚合，不输出全量钱包地址。", "Dual-scope, four boards · public Top 10 per board only, never a full wallet list.")}</p></div></div>
    <section class="panel wallet-controls">
      <div class="wallet-toolbar">
        <div class="control-row"><span class="control-label">${tr("视角", "Scope")}</span><div class="scope-toggle" role="group" aria-label="${tr("钱包视角", "Wallet scope")}">${scopeLinks}</div></div>
        ${luckyToggle}
      </div>
      <div class="control-row"><span class="control-label">${tr("榜单", "Board")}</span><div class="pill-group" role="group" aria-label="${tr("钱包榜单", "Wallet boards")}">${boardLinks}</div></div>
      <p class="scope-line">${text(lang === "en" ? viewData.description.en : viewData.description.zh)}</p>
      <div class="wallet-disclaimer" role="note">
        <p><strong>${tr("口径说明", "Scope notes")}</strong> · ${tr("账面参考盈亏 ≠ 真实回购/二级成交；抽卡盈亏按每次抽中当期卡位 Fair 参考值计，持卡估值按每张卡最近归档 Fair 参考值计（非实时市价）；Lucky 的 Fair 参考值已含建池加成（经链上真实回购核验）；已排除官方库存与已确认托管合约、零地址与销毁地址。", "Paper P&L is not actual buyback or secondary-market proceeds; draw P&L uses draw-time slot Fair reference values while holding value uses each card's latest archived Fair reference value (not live market price); Lucky Fair reference values already include the set-formation boost (verified on-chain); official inventory/custody contracts, zero and burn addresses are excluded.")}</p>
        <p>${tr(`链上持仓快照区块 #${num(snap.block_number)} · 采集时间 ${captured.replace("T", " ").slice(0, 19)} UTC · 活跃非系统持有人 ${num(snap.active_non_system_holders)} · 活跃卡牌 ${num(snap.active_tokens)} / ${num(snap.total_core_tokens)}。`, `On-chain holdings snapshot block #${num(snap.block_number)} · captured ${captured.replace("T", " ").slice(0, 19)} UTC · ${num(snap.active_non_system_holders)} active non-system holders · ${num(snap.active_tokens)} / ${num(snap.total_core_tokens)} active cards.`)}</p>
      </div>
      <p class="scope-line"><strong>${text((lang === "en" ? VIEWS.wallets[1] : VIEWS.wallets[0]))}</strong> · ${text(boardMeta)}${isPnl && lucky === "ex_lucky" ? ` · ${tr("已剔除 Lucky", "Lucky excluded")}` : ""}</p>
    </section>
    ${rows.length ? `<ol class="wallet-grid">${cards}</ol>` : `<p class="panel fine">${tr("当前榜单暂无满足条件的钱包。", "No wallets currently meet this board's criteria.")}</p>`}
    <section class="panel wallet-method"><h2>${tr("方法口径", "Methodology")}</h2><dl class="method-list">
      <div class="method-row"><dt>${tr("持仓估值", "Holding value")}</dt><dd>${text(data.methodology.holding_value)}</dd></div>
      <div class="method-row"><dt>${tr("账面盈亏", "Paper P&L")}</dt><dd>${text(data.methodology.pnl)}</dd></div>
      <div class="method-row"><dt>${tr("Lucky 口径", "Lucky basis")}</dt><dd>${text(data.methodology.lucky_pre_bonus)}</dd></div>
      <div class="method-row"><dt>${tr("排除与合约标记", "Exclusions & contract flags")}</dt><dd>${text(data.methodology.exclusions)}</dd></div>
      <div class="method-row"><dt>${tr("免责声明", "Disclaimer")}</dt><dd>${text(data.methodology.disclaimer)}</dd></div>
    </dl></section>`;
}

async function boot() {
  try {
    if (view === "pack") {
      renderPack(await getJSON("./core-packs.json"));
    } else if (view === "pokemon") {
      renderPokemon(await getJSON("./core-species.json"));
    } else if (view === "wallets") {
      renderWallets(await getJSON("./core-wallets.json"));
    } else {
      renderGlobal(await getJSON("./core-global.json"));
    }
  } catch (error) {
    console.error(error);
    document.querySelector("#main").innerHTML = `<p class="panel" role="alert">${tr("暂时读不到卡牌数据，请稍后刷新。", "We couldn’t load the cards. Please refresh in a moment.")}</p>`;
  }
}

boot();
