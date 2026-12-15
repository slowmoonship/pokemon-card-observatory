import {periodRows, timeline} from "./history.mjs";
const params = new URLSearchParams(location.search);
const views = {pack: ["卡包", "Packs"], pokemon: ["宝可梦", "Pokémon"], global: ["全局统计", "Global stats"]};
const requested = params.get("view");
const view = Object.hasOwn(views, requested) ? requested : "pack";
const legacy = ["home", "rankings", "pools", "habitat", "card", "market", "gacha", "lifecycle", "archive"];
if (legacy.includes(requested)) location.replace("./archive.html" + location.search + location.hash);

const lang = params.get("lang") === "en" ? "en" : "zh";
const tr = (zh, en) => lang === "en" ? en : zh;
const loc = tr("zh-CN", "en-US");
document.documentElement.lang = loc;
const text = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
const num = (value, digits = 0) => value == null ? "—" : Number(value).toLocaleString(loc, {maximumFractionDigits: digits});
const pct = value => value == null ? "—" : num(value * 100, 2) + "%";
const usd = cents => cents == null ? "—" : (cents / 100).toLocaleString(loc, {style: "currency", currency: "USD"});
const pair = names => tr(names[1], names[0]);
const safeHref = href => {
  try {
    const url = new URL(href);
    return url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
};
const sourceLink = (href, label = tr("卡样来源", "Card source")) => {
  const url = safeHref(href);
  return url ? `<a href="${text(url)}" target="_blank" rel="noopener noreferrer">${text(label)} ↗</a>` : "";
};
const link = (target, extra = {}, language = lang) =>
  "?" + new URLSearchParams({view: target, lang: language, ...extra});
const archive = (target, extra = {}) => "./archive.html" + link(target, extra);
const main = document.querySelector("main");
const date = "2026-12-06";
const machineId = "0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611";
const artwork = new Set([6, 25, 94, 129, 130, 133, 134, 135, 136, 150, 151, 196, 197, 249, 250, 382, 383, 384, 470, 471, 700]);
const publication = tr("当前样本缺少可核验数据。", "No verified observations in this sample.");
const pendingImage = tr("版别待核", "Edition unresolved");
const historical = tr("已售罄历史样本，不代表当前在售池 · Set", "Sold-out sample, not the current offering · Sets");
const editionNote = tr("评级采用档案标签。点击卡样来源查看目录参考图，实物印次待核。并列按固定目录顺序选取。", "Grades use historical labels. Card source links show edition references. Physical print runs are unverified. Ties use fixed catalogue order.");

const note = (copy, extra = "") => `<p class="dashboard-note ${extra}">${copy}</p>`;
const section = (heading, body) => `<section class="dashboard-section"><h2>${heading}</h2>${body}</section>`;
const metrics = data => `<dl class="metric-grid">${data.map(([label, value, reason]) =>
  `<div><dt>${label}</dt><dd>${value ?? "—"}</dd>${reason ? `<small>${reason}</small>` : ""}</div>`).join("")}</dl>`;
const title = (heading, description, controls = "") => `<div class="overview-head"><div><h1>${heading}</h1>
  <p class="scope">${description}</p></div>${controls}</div>`;
const track = share => `<span class="track" aria-hidden="true"><span style="width:${Math.min(1, Math.max(0, share)) * 100}%"></span></span>`;
const chart = (rows, format = num, max = Math.max(1, ...rows.map(row => row[1]))) => {
  return `<ul class="chart">${rows.map(([label, count, annotation]) =>
    `<li><span>${label}</span>${track(count / max)}<strong>${format(count)}${annotation ? ` · ${annotation}` : ""}</strong></li>`).join("")}</ul>`;
};
let portraits = {};
const avatar = id => {
  const src = id === 80 ? "./assets/slowbro-mark.webp" : artwork.has(id) ? `./assets/species/${id}.webp` : portraits[id];
  return src ? `<img class="pokemon-avatar" width="41" height="41" loading="lazy" src="${src}" alt="">`
    : `<span class="pokemon-avatar avatar-fallback" aria-hidden="true">#${num(id)}</span>`;
};
const cardThumb = (source, key) => `<span class="card-placeholder"${key == null ? "" : ` data-key="${text(key)}"`}>${sourceLink(source, tr("卡样来源", "Card source")) || pendingImage}</span>`;
const list = (label, rows, render, empty = publication) =>
  `<section class="rank-panel"><h3>${label}</h3>${rows.length
    ? `<ol>${rows.map((row, index) => render(row, index + 1)).join("")}</ol>`
    : `<p class="rank-empty">${empty}</p>`}</section>`;
const paired = (a, b) => `<div class="rank-grid">${a}${b}</div>`;
const rowsSorted = (rows, value, ascending = false) => rows.filter(row => value(row) != null)
  .sort((a, b) => (ascending ? 1 : -1) * (value(a) - value(b)) || (a.key ?? a.id) - (b.key ?? b.id));

async function getJSON(file) {
  const response = await fetch(file);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function rankedSpecies(row, index, measure = "share", detail = false) {
  const value = measure === "share" ? pct(row.share) : measure === "appearance" ? pct(row.appearance) : usd(row.values?.[measure]);
  const linkParams = {set: selected, dex: row.id, ...(view === "pokemon" ? {value: valueMode} : {})};
  const href = link("pokemon", linkParams) + "#species-detail";
  const stats = detail ? ` · ${num(row.assets)} NFT · ${num(row.versions)} ${tr("个卡版", "editions")}` : "";
  return `<li class="rank-row"><span class="rank-no">${index}</span>${avatar(row.id)}
    <div><strong><a href="${text(href)}">${text(pair(row.names))}</a></strong>
    <small>${num(row.count)} ${tr("次出现", "appearances")}${stats}</small>
    ${!detail ? `<small>${tr("分摊占比 ","Weighted share ")}${pct(row.share)}</small>` : ""}
    ${detail && !row.versions ? `<small>${tr("仅物种，版别待核","Species only · edition unresolved")}</small>` : ""}
    ${["share", "appearance"].includes(measure) ? track(row[measure]) : ""}</div><strong class="right-value">${value}</strong></li>`;
}

function rankedCard(card, index, showValue = false) {
  const name = tr(card.names?.zh || card.name, card.names?.en || card.title || card.name);
  const cardName = text(name || card.species.map(pair).join(" · "));
  const grade = card.grade || tr("评级待核", "Grade unverified");
  const identity = [card.series, card.number, card.language?.toUpperCase(), card.year, grade, card.variant].filter(Boolean);
  return `<li class="rank-row"><span class="rank-no">${index}</span>${cardThumb(card.source, card.key)}
    <div><strong>${cardName}</strong><small>${identity.map(text).join(" · ")}</small>
    <small>${(card.species || []).map(names => text(pair(names))).join(" · ")}${card.rarity ? " · " + text(card.rarity) : ""}</small>
    ${showValue && card.range && card.range[0] !== card.range[1] ? `<small>${card.range.map(usd).join(" – ")}</small>` : ""}
    </div>
    <div class="right-value">${showValue ? `<strong>${usd(card.value)}</strong>` : ""}
    <small>${pct(card.share)} · ${num(card.count)} ${tr("次", "draws")}</small></div></li>`;
}

function profiles(catalogue, dex = null) {
  const cards = catalogue.cards.filter(card =>
    (dex == null || card.dex === dex || card.related?.some(row => row[2] === dex))
    && (selected === "all" || card.seenIn.includes(Number(selected))));
  const content = card => {
    const href = card.sources[0][2];
    const names = catalogue.species.find(row => row.id === card.dex)?.names;
    return `<li class="rank-row"><span></span>${cardThumb(href)}
      <div><strong><a href="${text(archive("card", {id: card.id}))}">${text(pair(card.names))}</a></strong>
      <small>${text([names && pair(names), pair(card.series), card.number, card.year, card.language.toUpperCase()].filter(Boolean).join(" · "))}</small>
      <small>${text(pair(card.form))}</small></div></li>`;
  };
  const empty = tr("此范围暂无公开卡牌档案。", "No cleared card profiles for this scope.");
  const split = Math.ceil(cards.length / 2);
  return dex == null && cards.length > 1
    ? paired(list(tr("卡版档案", "Card profiles"), cards.slice(0, split), content),
        list(tr("更多卡版", "More editions"), cards.slice(split), content))
    : list(tr("卡版档案", "Card profiles"), cards, content, empty);
}

function histogram(data, total) {
  return chart(data.map(row => [row.to == null ? `${usd(row.from)}+` : `${usd(row.from)}–<${usd(row.to)}`,
    row.count, pct(row.count / total)]));
}

function valueMetrics(values) {
  return [[tr("最低", "Min"), usd(values.min)], [tr("最高", "Max"), usd(values.max)],
    [tr("均值", "Mean"), usd(values.mean)], [tr("中位数", "Median"), usd(values.quantiles[50])],
    ...[10, 25, 75, 90, 95].map(n => [`P${n}`, usd(values.quantiles[n])])];
}

function setControls(pools) {
  return `<div class="controls"><label for="set-select">${tr("历史范围", "Historical scope")}</label>
    <select id="set-select">${[["all", tr("全部已核验 Set", "All verified Sets")], ...pools.map(pool => [pool.id, `Set ${pool.id}`])]
      .map(([id, label]) => `<option value="${id}" ${String(id) === selected ? "selected" : ""}>${label}</option>`).join("")}</select></div>`;
}
function scopeText(pools) {
  return `${historical} · ${pools.map(pool => pool.id).join(" / ")} · ${tr("归档", "Archived")} ${date} UTC`;
}

function scenario(pool, windows) {
  const w = windows[pool.id];
  const exp = w.experiments[draws];
  return `<article class="scenario"><h3>Set ${pool.id} · ${pct(exp.thresholdShare)} ${tr("账面回本","book break-even")}</h3>
    ${metrics([[tr("平均总参考值","Mean total"),usd(exp.mean)],[tr("未达标平均差额","Mean shortfall"),usd(exp.meanShortfall)]])}
    <details><summary>${tr("查看价值分布","See distribution")}</summary>${histogram(exp.histogram, exp.trials)}</details>
    <a href="${text(link("pack",{set:pool.id,draws}))}#draw-study">${tr("查看模拟区间","Simulation intervals")} ↗</a></article>`;
}

function study(pools, window, price, windows) {
  const costNote = window.book ? tr("假设 1 USDT = 1 USD，仅比较归档参考值与扣款本金，未计费用。参考值时点未核实。", "Assumes 1 USDT = 1 USD. Archived references vs principal only, before fees. Valuation times are unverified.") : tr("选择单个 Set 查看研究范围。", "Select one Set to study a single pool.");
  const cashNote = tr("缺少净回购与到账闭环，现金分布未知。", "Net buyback and settlement evidence is required for cash recovery.");
  const options = `<div class="controls" aria-label="${tr("研究次数", "Draw count")}">${[10, 100, 1000].map(n =>
    `<a class="button" ${draws === n ? 'aria-current="true"' : ""} href="${text(link("pack", {set: selected, draws: n}))}#draw-study">${n} ${tr("次", "draws")}</a>`).join("")}</div>`;
  let body;
  if (draws === 1000) {
    body = note(tr("已核验档案合计不足 1000 个卡位，且缺少连续跨 Set 的顺序、补池和续抽规则。", "The verified archive has fewer than 1,000 slots. Continuous draws also require evidence for Set order, replenishment, and carryover."));
  } else {
    const experiment = window.experiments?.[draws];
    const index = draws === 10 ? 0 : 1;
    body = note(tr(`按历史单价计算，${draws} 次合计扣款 ${num(draws * price)} USDT，额外费用待核。`, `At the historical unit price, ${draws} draws cost ${num(draws * price)} USDT before any additional charges.`));
    if (experiment && window.book) body += metrics([
      [tr("账面达标概率 · 情景", "Book break-even · scenario"), pct(window.book.probabilities[draws]), tr("总参考值 ≥ 扣款本金", "Total reference ≥ principal")],
      [tr("平均参考值 / 本金", "Mean reference / principal"), pct(window.book.ratio)]]);
    if (experiment?.mc95) body += metrics([
      [tr("模拟概率的 95% 区间", "95% simulation interval for probability"), experiment.mc95.map(pct).join(" – "),
        tr(`${num(experiment.trials)} 次模拟，仅计抽样误差`, `${num(experiment.trials)} trials · simulation error only`)],
      [tr("未达标时平均账面差额", "Mean shortfall below principal"), usd(experiment.meanShortfall)],
      [tr("总参考值标准差", "Total reference SD"), usd(experiment.sd), tr("有限总体解析值", "Finite-population formula")]]);
    if (!experiment) body += `<div class="scenarios">${pools.map(pool => scenario(pool, windows)).join("")}</div>`;
    body += experiment ? metrics([[tr("总参考值均值", "Mean total reference value"), usd(experiment.mean)],
        [tr("中位数", "Median"), usd(experiment.quantiles[50])],
        [tr("50% 预测区间", "50% prediction interval"), [25, 75].map(n => usd(experiment.quantiles[n])).join(" – ")],
        [tr("90% 预测区间", "90% prediction interval"), [5, 95].map(n => usd(experiment.quantiles[n])).join(" – ")]])
      + histogram(experiment.histogram, experiment.trials) : "";
    body += note(tr("各满池分别抽样，不放回。下图为至少一次抽中 A/S 档的取整概率。", "Each full Set is modeled separately without replacement. Bars show the rounded probability of at least one A/S pull."))
      + chart(pools.map(pool => [`Set ${pool.id}`, pool.upperTierPercent[index]]), count => `${count}%`, 100);
  }
  return `<section class="dashboard-section" id="draw-study"><h2>${tr("多次抽卡价值研究", "Multiple-draw value study")}</h2>
    ${options}${body}${note(`${costNote} ${cashNote}`, "accent-note")}</section>`;
}

function pack(catalogue, pools, window, price, windows) {
  const sample = pools.reduce((sum, pool) => sum + pool.slots, 0);
  const costs = tr("已核验历史扣款，另计费用待核", "Historical debit before any additional fees");
  const book = window.book ? tr("单抽情景 · 1 USDT 按 1 USD，未计费用，估值时点待核", "Scenario · 1 USDT at 1 USD, before fees, valuation dates unknown")
    : window.values ? tr("切换单个 Set 查看本金情景", "Select a Set for a principal-only scenario") : publication;
  const cash = tr("缺少净回购到账记录", "Net settlement evidence needed");
  const values = window.values;
  const overview = metrics([[tr("历史单抽", "Historical unit price"), price + " USDT", costs],
    [tr("已识别卡位","Identified slots"),num(window.identified)],
    [tr("未识别卡位","Unidentified slots"),num(window.unknown)],
    [tr("观察物种","Observed species"),num(window.observedK)],
    ["PDI", num(window?.fixedPdi, 1), window ? tr("固定图鉴范围", "Fixed Pokédex range") : publication],
    [tr("历史样本", "Historical sample"), num(sample), tr("复算抽取见证", "Replayed draw witnesses")]]);
  const species = window?.species || [];
  const cards = window?.cards || [];
  const ranks = (top, bottom, rows, value, render) => paired(
    list(top, rowsSorted(rows, value).slice(0, 10), render),
    list(bottom, rowsSorted(rows, value, true).slice(0, 10), render));
  const pdi = window ? metrics([
    [tr("固定范围 PDI", "Fixed-range PDI"), num(window.fixedPdi, 2), `K = ${num(window.fixedK)}`],
    [tr("观察范围 PDI", "Observed-range PDI"), num(window.observedPdi, 2), `K = ${num(window.observedK)}`],
    [tr("前 10 种集中度", "Top 10 concentration"), pct(window.top10Share)],
    [tr("覆盖物种", "Species observed"), num(window.observedK)],
    [tr("固定范围零产出", "Zero observed in fixed range"), num(window.fixedK - window.observedK)],
    [tr("有效物种数", "Effective species"), num(window.effectiveSpecies, 1)],
  ]) : note(publication);
  const showcase = rowsSorted(cards.filter(c => c.face), c => c.value).slice(0, 5);
  const album = `<div class="album"><div><h2>${tr("高价值精选","Featured references")}</h2>
    <p>${tr("点击卡面放大 · 目录参考图","Tap to enlarge · catalogue art")}</p>
    <a href="#draw-study">${tr("10 抽与 100 抽研究","10 & 100 draws")} ↓</a></div>
    <div class="covers">${showcase.map(c => `<div>${cardThumb(c.source,c.key)}<strong>${usd(c.value)}</strong></div>`).join("")}</div></div>`;
  return title("BW × Renaiss 128", scopeText(pools), setControls(catalogue.pools)) + overview + album
    + metrics([[tr("平均参考值","Mean reference"),usd(values.mean)],[tr("中位参考值","Median reference"),usd(values.quantiles[50])],
      [tr("均值 / 本金","Mean / cost"),pct(window.book.ratio)],[tr("单抽账面回本","Single draw · book break-even"),pct(window.book.probabilities[1])]])
    + note(values ? tr("Renaiss Fair 归档参考值并非现价，估值时点待核。假设 1 USDT 等于 1 USD，额外费用未知，账面达标不代表现金回本。","Renaiss Fair archive references are not current prices. Dates and fees are unknown. Assuming 1 USDT equals 1 USD does not establish cash recovery.")
      : tr("参考值、价值排名与账面回本待审，现金回本缺少净到账。","Values, rankings and book estimates await review. Net proceeds are unknown."))
    + (values ? "" : note(tr("公开榜仅在已披露条目中排序。","Public ranks use disclosed entries only.")))
    + section(tr("历史样本出现过哪些宝可梦？", "Which Pokémon appeared in the sample?"),
      note(tr(`按出现次数排序，出现比例除以全部 ${num(sample)} 位。联名各计一次，分摊占比则按物种平分卡位。未见不等于不可能。`,
        `Ranked by appearances across ${num(sample)} slots. Each species counts once per slot, while weights split equally. Unseen species may still be possible.`))
      + note(window ? tr(`按 ${num(window.identified)} 个已识别卡位分摊，${num(window.unknown)} 个尚未识别。稀有榜只取非零项。同次数按图鉴号排列。`,
        `Shares split ${num(window.identified)} identified slots across their species. ${num(window.unknown)} slots are unidentified. Only observed species qualify. Ties use Pokédex order.`)
        : tr("最常见与最稀有榜使用相同的历史样本。", "Most and least common ranks use the same historical sample."))
      + ranks(tr("最常见宝可梦 TOP 10", "Most common Pokémon · Top 10"), tr("最稀有宝可梦 TOP 10", "Rarest Pokémon · Top 10"), species.filter(r=>r.count>0), r => r.count, (r,i)=>rankedSpecies(r,i,"appearance")))
    + section(tr("已识别的历史卡版", "Identified historical editions"),
      note(editionNote + " " + tr("出现占比以全部卡位为分母，仅已匹配版别参与排名。", "Shares use all slots. Only matched editions enter the rankings.")) + (cards.length ? ranks(tr("最常见卡牌 TOP 10", "Most common cards · Top 10"), tr("最稀有卡牌 TOP 10", "Rarest cards · Top 10"), cards, r => r.count, rankedCard)
        : note(tr("单池的分级频次仍待审核，可在全部 Set 查看合并榜。", "Per-Set grade counts are under review. Select all Sets for pooled rankings.")))
      + `<div class="details-block"><details ${cards.length ? "" : "open"}><summary>${tr("查看已核验代表卡版", "View verified representative editions")}</summary><div>${profiles(catalogue)}</div></details></div>`)
    + `<details class="details-block"><summary>${tr("全部已识别卡版与评级组","All identified editions and grades")} · ${cards.length}</summary>
       ${list(tr("按出现次数排序","By frequency"), rowsSorted(cards,c=>c.count), (c,i)=>rankedCard(c,i,true))}</details>`
    + section(tr("卡池稀有度 · 历史档位","Historical pool tiers"),chart(Object.entries(window.tiers).map(([k,n])=>[k,n,pct(n/sample)])))
    + section(tr("宝可梦产出不平衡指数", "Pokémon Distribution Imbalance Index"),
      note(tr("以等概率为比较基准。0 表示均匀，100 表示全部集中于一个物种，用于衡量集中程度。", "Equal species probability defines the comparison. Zero is uniform and 100 is complete concentration in one species.")) + note(tr("PDI 使用已识别卡位的分摊权重。固定图鉴含零产出，观察范围只计出现过的物种。越高越集中，不能据此判断作弊概率或违规。","PDI uses split weights on identified slots. The fixed range includes unseen species. The observed range excludes them. Higher means more concentrated, without implying cheating odds or a rule violation.")) + pdi)
    + (values ? section(tr("卡牌价值排行", "Card value rankings"),
      note(tr("按同版同级冻结参考值中位数排序，保留组内范围。", "Ranks use the median frozen reference value for the same edition and grade, with the observed range."))
      + ranks(tr("最高参考价值 TOP 10", "Highest reference value · Top 10"), tr("最低参考价值 TOP 10", "Lowest reference value · Top 10"), cards, r => r.value, (row, i) => rankedCard(row, i, true)))
    + section(tr("参考价值分布", "Reference value distribution"),
      metrics(valueMetrics(values)) + histogram(values.histogram, values.count)
        + note(tr(`最高 8 个卡位贡献 ${pct(values.top8Share)} 的总参考值。`, `The 8 highest-value slots contribute ${pct(values.top8Share)} of total reference value.`)))
    + section(tr("回本与现金回收", "Break-even and cash recovery"),
      metrics([[tr("账面回本概率", "Book break-even"), window.book ? pct(window.book.probabilities[1]) : null, book], [tr("现金回本概率", "Cash break-even"), null, cash],
        ...(window.book?.meanShortfall != null ? [[tr("单抽未达标时平均账面差额", "Mean shortfall on below-cost draws"), usd(window.book.meanShortfall)]] : []),
        [tr("期望现金回收率", "Expected cash recovery"), null, tr("需要净到账和成本", "Net settlement and cost needed")]])
      + note(tr("前两项是抽到足以覆盖成本的概率。期望现金回收率用平均净到账除以实际成本。", "Break-even is the chance of covering cost. Expected cash recovery divides average net settlement by actual cost.")))
    : "")
    + study(pools, window, price, windows) + `<details class="details-block"><summary>${tr("机器与历史 Set 证据", "Machine and historical Set evidence")}</summary>
      <p class="scope" style="overflow-wrap:anywhere">${machineId}</p><p>${pools.map(pool =>
        `<a href="${text(archive("pools", {set: pool.id}))}">Set ${pool.id} ↗</a>`).join(" · ")}</p></details>`;
}

function pokemon(catalogue, pools, window) {
  const cutoff = text(window.asOf ?? "—");
  const period = "2026-12-03 – " + cutoff + " UTC";
  const species = window?.species || [];
  const occurrence = rowsSorted(species, r => r.count);
  const mode = valueMode === "median" ? 50 : "max";
  const market = valueMode === "sales" ? [] : rowsSorted(species, r => mode === 50 ? r.values?.quantiles[50] : r.values?.max);
  const values = `<div class="controls"><label for="value-mode">${tr("价值口径", "Value basis")}</label>
    <select id="value-mode">${[["max", tr("最高冻结参考值", "Highest frozen reference value")], ["median", tr("冻结参考值中位数", "Median frozen reference value")],
      ["sales", tr("同版同级成交", "Same-edition and same-grade sales")]]
      .map(([id, name]) => `<option value="${id}" ${id === valueMode ? "selected" : ""}>${name}</option>`).join("")}</select></div>`;
  const feature = catalogue.species.filter(row => row.id !== 80);
  const focus = feature.map(row => `<a class="button" href="${text(link("pokemon", {set: selected, dex: row.id}))}#species-detail">${text(pair(row.names))}</a>`).join("");
  const row = species.find(item => item.id === dex);
  const profile = catalogue.species.find(item => item.id === dex);
  const name = row || profile;
  const renderOccurrence = (r, i) => rankedSpecies(r, i, "appearance", true);
  let detail = "";
  if (name) {
    const cards = window.cards.filter(card => row?.cards
      ? row.cards.includes(card.key)
      : card.species.some(names => names[0] === name.names[0]));
    const sorters = {frequency: c => c.count, value: c => c.value, year: c => c.year, grade: c => c.score};
    const stats = metrics([
      [tr("已复算出现", "Replayed appearances"), row && num(row.count)],
      [tr("样本出现比例","Sample appearance"),row && pct(row.appearance)],
      [tr("身份精度","Identity"),row && (row.versions ? tr("含版别映射","Includes editions") : tr("物种级","Species only"))],
      [tr("独立 NFT", "Distinct NFTs"), row && num(row.assets)],
      [tr("已识别卡版", "Identified editions"), row && num(row.versions)],
      ...(row?.held != null ? [[tr("快照中仍持有", "Held at snapshot"), num(row.held), tr("全部地址 · 含未归类", "All addresses, including unknown")]] : []),
      ...(row?.requested != null ? [[tr("申请涉及 NFT", "NFTs requested"), num(row.requested), period]] : []),
      ...(row?.inventory != null ? [
        [tr("库存持有比例", "Inventory share"), pct(row.inventory / row.assets), `${row.inventory} / ${row.assets} NFT · ${cutoff} UTC`],
        [tr("申请后链上调拨", "Dispatched on chain"), num(row.dispatch), period]] : []),
      ...(row?.values ? valueMetrics(row.values).slice(0,4) : []),
      [tr("已确认回购", "Verified buybacks"), null, tr("到账关联待核", "Settlement link pending")],
      [tr("玩家持有", "Player-held"), null, tr("缺少地址归因", "Address coverage needed")],
      [tr("已确认兑换", "Confirmed redemptions"), null, tr("缺少履约证据", "Fulfillment evidence needed")],
    ]);
    detail = `<section class="dashboard-section" id="species-detail"><div class="controls">${avatar(dex)}<h2>${text(pair(name.names))}</h2></div>
      ${stats}${row?.values ? histogram(row.values.histogram, row.values.count) : note(publication)}
      ${cards.length && !window.values ? list(tr("合并频率榜收录卡版", "Editions in the pooled frequency rankings"), cards, rankedCard) : ""}
      ${cards.length && window.values ? `<div class="controls detail-toolbar"><label for="card-sort">${tr("卡牌排序", "Sort cards")}</label><select id="card-sort">
          ${[["frequency", tr("出现次数", "Frequency")], ["value", tr("价值", "Value")], ["year", tr("年份", "Year")], ["grade", tr("评级", "Grade")]]
            .map(([id, label]) => `<option value="${id}" ${id === cardSort ? "selected" : ""}>${label}</option>`).join("")}</select></div>
        ${list(tr("已识别卡牌", "Identified cards"), rowsSorted(cards, sorters[cardSort] || sorters.frequency), (c,i) => rankedCard(c,i,true))}` : ""}
      <div class="details-block">${profiles(catalogue, dex)}</div></section>`;
  }
  return title(tr("宝可梦", "Pokémon"), scopeText(pools), setControls(catalogue.pools))
    + `<div class="controls dex-picker"><label for="species-select">${tr("查找宝可梦","Find a Pokémon")}</label>
       <select id="species-select"><option value="">${tr("选择图鉴编号","Choose Pokédex entry")}</option>${rowsSorted(species,r=>r.id,true).map(r=>`<option value="${r.id}" ${dex===r.id?"selected":""}>#${r.id} ${text(pair(r.names))}</option>`).join("")}</select></div>` + detail
    + section(tr("物种出现与版别证据", "Species appearances and editions"),
      note(tr(`出现比例以全部 ${num(window.identified+window.unknown)} 个卡位为分母。物种记录含标题识别，版别数只计已匹配项。`,
        `Shares use all ${num(window.identified+window.unknown)} slots. Species may be title-based. Only matched editions count.`))
      + (window.values ? note(tr("历史参考值非现价，估值日期未核。物种级参考值不保证已定版。","Historical references are undated, not current prices. Edition matches may be missing."))
        : note(tr("仅列获审榜单条目。价值及逐物种兑换数据未开放。","Reviewed ranking entries only. Values and species redemption records withheld.")))
      +
      note(tr("产出榜按含该物种的抽取次数排序。联名卡可同时计入多种宝可梦。", "Species are ranked by draws that contain them. A multi-species card can appear in more than one total."))
      + (window.values ? values : "") + paired(list(tr("产出最多 TOP 10", "Most pulled · Top 10"), occurrence.slice(0, 10), renderOccurrence),
        !window.values ? list(tr("其他已披露物种","Other disclosed species"),occurrence.slice(10),renderOccurrence)
        : list(mode === 50 ? tr("历史样本参考值中位数","Sample median reference") : tr("历史样本最高参考价值 TOP 10", "Highest historical sample reference · Top 10"), market.slice(0, 10),
          (r, i) => rankedSpecies(mode === 50 ? {...r, values: {median: r.values.quantiles[50]}} : r, i, mode === 50 ? "median" : "max", true),
          valueMode === "sales" ? tr("暂无足够的同版同级成交序列。", "Insufficient same-edition and same-grade sales series.") : publication))
      + (window.values && occurrence.length > 10 ? `<details class="details-block"><summary>${tr("展开完整产出榜", "Expand full appearance ranking")}</summary>
        <div>${list(tr("完整产出榜", "Full appearance ranking"), occurrence, renderOccurrence)}</div></details>` : ""))
    + (window.requested ? section(tr("历史资产 · 兑换申请榜", "Historical assets · Redemption requests"),
      note(tr(`${period}，共 ${window.requested} / ${window.assets} 枚独立 NFT 有申请。占比按该物种独立 NFT 计算。联名卡分列，申请人可能已变更，签收待核。`,
        `${period} · ${window.requested} of ${window.assets} distinct NFTs had requests. Shares use distinct NFTs per species. Shared cards count for each species. Applicants may differ from payers. Delivery unverified.`))
      + chart(rowsSorted(species.filter(r=>r.requested),r=>r.requested).map(r => [text(pair(r.names)),r.requested,pct(r.requested/r.assets)]))) : "")
    + (species.some(r=>r.dispatch) ? section(tr("同订单链上调拨榜", "Matched on-chain dispatches"),
      note(period + tr(" · 按订单与 NFT 匹配，未确认实物签收。", " · Matched by order and NFT. Physical receipt unverified."))
      + chart(rowsSorted(species.filter(r=>r.dispatch),r=>r.dispatch).map(r=>[text(pair(r.names)),r.dispatch]))) : "")
    + (window.values ? section(tr("持有与收藏趋势", "Holdings and collecting trends"), metrics([
      ...(window.repeatTokens != null ? [
        [tr("重复抽到的 NFT", "NFTs drawn repeatedly"), num(window.repeatTokens)],
        [tr("多物种卡位", "Multi-species slots"), num(window.multiSlots)],
        [tr("已验证库存回流比例", "Verified return share"), null, tr("缺少外部分发与回流闭环", "External delivery and return evidence needed")]] : []),
      [tr("回购榜", "Buyback ranks"), null, tr("待关联 NFT 与净到账", "NFT and payout links needed")],
      [tr("兑换榜", "Redemption ranks"), null, tr("待核验订单完成", "Completed orders needed")],
      [tr("同版同级价格变化", "Same-edition price change"), null, tr("可比成交稀疏，池内印次待核", "Sparse comparables · pool variants unverified")]]))
    : note(tr("回购净到账、实体签收与涨跌趋势尚无充分证据。","Net buybacks, delivery and price trends lack sufficient evidence.")))
    + (window.comparables || []).map(series => section(tr("独立成交 · 日版 CP6 #11 初版全息 PSA 10", "Independent sales · Japanese CP6 #11 First Edition holo PSA 10"),
        chart(series.sales.map(s=>[sourceLink(s.url, text(s.date)), s.minor]), usd)
        + note(tr("Fanatics Collect 拍卖。池内同编号卡的印次待核，成交样本不足以判定趋势。",
                  "Fanatics Collect auctions. The pack copy’s printing is unverified. Too few sales to establish a trend.")))).join("")
    + (window.repeatTokens != null ? section(tr("库存持有 · 按独立 NFT 数排序", "Inventory holdings by distinct NFT count"),
        note(cutoff + tr(" UTC 末快照。库存持有无法单独证明回流或现金回购。点击产出榜物种查看详情。", " UTC close. Inventory alone cannot establish a return or a buyback. Select a species in the appearance ranking for details."))
        + chart(rowsSorted(species, r=>r.assets).slice(0,10).map(r=>[text(pair(r.names)),r.inventory/r.assets,`${r.inventory}/${r.assets}`]),pct,1)) : "")
    + section(tr("已核验卡版档案", "Verified card profiles"), `<div class="controls">${focus}</div>`);
}

function dailyLedger(days) {
  const headers = [tr("日期", "Date"), tr("付款", "Payments"), tr("批量", "Batch"), tr("付款账户", "Payers"),
    tr("抽 / 笔", "Draws / tx"), tr("扣款 USDT", "Debit USDT"), tr("每抽 Gas · BNB", "Gas / draw · BNB")];
  return `<details class="details-block"><summary>${tr("展开每日付款明细", "Daily payment breakdown")}</summary>
    <div class="daily-scroll" tabindex="0"><table><thead><tr>${headers.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>
    ${days.map(d => `<tr><th>${d.date}</th>${[num(d.transactions), num(d.transactions - (d.batches["1"] || 0)),
      num(d.buyers), num(d.transactions ? d.draws/d.transactions : null,2), num(d.debitUSDT), num(d.draws ? Number(d.gasWei)/1e18/d.draws : null,10)]
      .map(v => `<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`;
}

function paymentCoverage(history, days, totalIds) {
  const {operations} = history;
  const sum = key => operations.reduce((n,d) => n + (d[key] ?? 0), 0);
  const paid = sum("draws");

  const missing = sum("missing");
  const gas = operations.reduce((n,d) => n + BigInt(d.gasWei ?? "0"), 0n);
  const gaps = operations.filter(d => d.missing);
  const window = days[0].date + " – " + days.at(-1).date + " UTC";
  return section(tr("历史付款证据", "Historical payment evidence"),
    metrics([
      [tr("累计机器编号增量", "Machine ID growth"), num(totalIds)],
      [tr("尚缺付款证据的编号", "IDs without payment evidence"), num(missing)],
      [tr("运营期已核抽取", "Verified operating draws"), num(paid), num(sum("transactions")) + tr(" 笔付款", " payments")],
      [tr("运营期已核扣款", "Verified operating debits"), num(sum("debitUSDT")), "USDT"],
      [tr("运营期网络 Gas", "Operating network gas"), num(Number(gas)/1e18, 8), "BNB"]
    ]) + note(tr("连续完整窗口 ", "Continuous complete window ") + window)
    + `<details class="details-block"><summary>${tr("全历史逐日付款与批量交易","Historical daily payments and batches")}</summary>
       <div class="table-wrap"><table class="evidence-table" id="history-ledger"><thead><tr>
       <th>UTC</th><th>${tr("已核抽取","Draws")}</th><th>${tr("付款","Payments")}</th><th>${tr("批量","Batches")}</th><th>USDT</th><th>${tr("缺口","Missing")}</th>
       </tr></thead><tbody>${[history.preAnnouncement,...operations].map(d=>`<tr><th>${d.date}</th>${[d.draws,d.transactions,d.batches,d.debitUSDT,d.missing].map(n=>`<td>${num(n)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`
    + (gaps.length ? note(tr("下列日期只列尚缺证据的编号数，已核数量是下限。", "Bars show missing IDs only. Verified counts are lower bounds."))
      + chart(gaps.map(d => [d.date, d.missing, d.draws == null ? tr("待核", "Pending") : tr("已核 ", "Verified ") + num(d.draws)])) : ""));
}

function globalStats(pools, {days, ownership, counters, sharedBuybacks: buys, redemption: vault, history, lifecycle}, fx, flows) {
  if (!days.length || !history.operations.length) return title(tr("全局统计","Global stats"),tr("暂无数据","No data"));
  const sample = pools.reduce((sum, pool) => sum + pool.slots, 0);
  const range = `${days[0].date} – ${days.at(-1).date} UTC`;
  const count = days.reduce((sum, day) => sum + day.draws, 0);
  const transactions = days.reduce((sum, day) => sum + day.transactions, 0);
  const batches = days.reduce((sum, d) => sum + d.transactions - (d.batches["1"] || 0), 0);
  const gasTotal = Number(days.reduce((sum, d) => sum + BigInt(d.gasWei), 0n)) / 1e18;
  const gas = day => Number(day.gasWei) / 1e18;
  const inventory = ownership.time.slice(0, 16).replace("T", " ") + " UTC";
  const debits = days.reduce((sum,d) => sum + d.debitUSDT, 0);
  const totalIds = counters.reduce((n,d) => n + d.delta,0);
  const stale = Date.now() - Date.parse(days.at(-1).date) >= 2 * 86400000;
  const converted = fx?.length === days.length && fx.every((d,i) => d.date === days[i].date && d.gasUSD != null);
  const early = history.preAnnouncement;
  const rows = [early, ...history.operations];
  const sum = key => rows.reduce((a,d) => a + (d[key] ?? 0), 0);
  const latest = periodRows(history.operations, "window").at(-1);
  const paid = sum("draws");
  const cutoff = rows.at(-1).date;
  const fees = rows.reduce((a,d) => a + BigInt(d.gasWei ?? 0), 0n);
  return title(tr("全局统计", "Global stats"), tr("付款截至 ", "Payments through ") + cutoff + " UTC · NFT " + inventory
    + tr(" · 卡池归档 ", " · Sets archived ") + date + " · V1-" + cutoff + "-" + paid)
    + metrics([
      [tr("历史已核付费抽取","Verified paid draws"), num(paid), tr("全部历史","All history")],
      [tr("历史实际扣款","Historical debits"),num(sum("debitUSDT")), "USDT"],
      [tr("付款编号核验覆盖率","Payment coverage"),totalIds ? num(100*paid/totalIds,3)+"%" : null, num(paid)+" / "+num(totalIds)],
      [tr("最近完整日抽取","Last complete day"),num(latest?.draws),latest?.date],
      [tr("累计付款交易","Payments"),num(sum("transactions")),tr("批量 ","Batches ")+num(sum("batches"))],
      [tr("累计网络 Gas","Network gas"),num(Number(fees)/1e18,6),"BNB"]
    ])
    + note(tr("含公告前 ", "Includes pre-announcement payments · ") + early.date + " · " + num(early.transactions) + tr(" 笔，用途未知 · "," payments, purpose unknown · ") + num(early.debitUSDT) + " USDT")
    + section(tr("每日付款趋势","Daily payment trends"), `<div id="timeline">
      <div class="controls"><select id="period" aria-label="${tr("范围","Period")}">
        <option value="all">${tr("全部历史","All history")}</option>
        <option value="window">${tr("最近连续完整窗口","Latest complete run")}</option>
        <option value="seven">${tr("最近 7 个完整 UTC 日","Last 7 complete UTC days")}</option></select>
      <select id="measure" aria-label="${tr("指标","Metric")}">
        <option value="draws">${tr("已核验付费抽取","Daily verified draws")}</option>
        <option value="debitUSDT">${tr("实际扣款","Debits")} · USDT</option>
        <option value="transactions">${tr("付款交易","Payments")}</option>
        <option value="gasWei">Gas · BNB</option></select></div>
      <output id="reading"></output><div class="bars"></div></div>`)
    + note(tr("绿色为已核验值，斜纹为未解释编号。仅抽取图按数量显示缺口，其余图只标记日期。问号表示未知。","Green shows verified values. Hatching counts unexplained IDs on the draw chart and flags gaps elsewhere. ? means unknown."))
    + note(tr("付款按原始回执或区块交易字段重放。平台费、玩家持有和实物签收待核。","Payments replayed from receipts or block transaction fields. Platform fees, player holdings and delivery remain unverified."))
    + (stale ? note(tr("归档已滞后。","Archive is behind."),"accent-note") : "")
    + section(tr("共享合约快照 · 非 Binance 独占","Shared contract · across channels"),metrics([
      [tr("有效 NFT","Active NFTs"),num(ownership.supply)],
      [tr("已确认库存","Inventory"),num(ownership.inventory)],
      [tr("兑换合约持有","Redemption custody"),num(ownership.vaultAssets)],
      [tr("其他持有","Other holdings"),num(ownership.supply-ownership.inventory-ownership.vaultAssets)],
      [tr("BW 样本 NFT","BW sample NFTs"),num(ownership.sample)],
      [tr("BW 同单调拨","BW dispatches"),num(lifecycle.dispatch),tr("未证实签收","Delivery unverified")]
    ]))
    + section(tr("连续完整窗口","Complete window"),metrics([
      [tr("窗口内付费抽取","Paid draws in window"),num(count),range],
      [tr("实际扣款","Debited"),num(debits),"USDT"],
      [tr("网络 Gas","Network gas"),num(gasTotal,8),"BNB"]]))
    + section(tr("每日付费抽取", "Daily paid draws"),
      note(tr(`${num(transactions)} 笔付款，其中 ${num(batches)} 笔批量。每次抽取扣款 ${days[0].unitUSDT} USDT。右侧为付款笔数。`,
        `${num(transactions)} payments including ${num(batches)} batches at ${days[0].unitUSDT} USDT per draw. Payment counts appear alongside draw counts.`))
      + chart(days.map(day => [day.date, day.draws, num(day.transactions) + tr(" 笔", " tx")]))
      + note(tr(`其中 ${num(sample)} 次与已售罄 Set 156–158 的抽取见证逐条匹配。其他编号只计入付款口径。`,
        `${num(sample)} of these draws match replayed witnesses from sold-out Sets 156–158. Other IDs have payment evidence only.`)))
    + paymentCoverage(history, days, totalIds)
    + `<details class="details-block"><summary>${tr("历史机器编号增量", "Historical machine ID increments")} · ${num(totalIds)}</summary>
        ${note(tr("首日含上线公告前的 5 个编号。按每日链上计数器差值统计，与上方已核验付款重叠。不可据此推算扣款。", "Includes five IDs before the announcement. Counter changes overlap the verified window. They do not establish historical debits."))}
        ${note(tr(`完整付款窗口覆盖编号增量的 ${pct(count/totalIds)}，窗口外 ${num(totalIds-count)} 个编号单独统计。`, `The complete payment window covers ${pct(count/totalIds)} of ID growth. ${num(totalIds-count)} IDs outside the window are counted separately.`))}
        ${chart(counters.map(d => [d.date, d.delta]))}</details>`
    + section(tr("每日实际扣款", "Daily debits"),
      chart(days.map(day => [day.date, day.debitUSDT]), amount => num(amount) + " USDT")
      + note(tr("同笔 USDT 转账与 Checkout 付款人和金额一致。仅核验该机器成功付款，退款及后续资金逆转待核。",
        "USDT transfers match Checkout payers and amounts within each successful payment. Later refunds or reversals remain unverified."))
      + dailyLedger(days))
    + section(tr("每日付款交易网络 Gas", "Daily network gas for payments"),
      chart(days.map(day => [day.date, gas(day)]), amount => num(amount, 8) + " BNB",
        Math.max(...days.map(gas)))
      + (converted ? note(tr(`按 Coinbase BNB/USD 每日 UTC 收盘价折合约 ${usd(fx.reduce((v,d)=>v+Number(d.gasUSD),0)*100)}。`,
        `Approximately ${usd(fx.reduce((v,d)=>v+Number(d.gasUSD),0)*100)} at daily Coinbase BNB/USD UTC closes.`)) : "")
      + note(tr("12 月 4 日 06:00 UTC 起，活动期内符合条件的币安钱包购买免用户 Gas。链上仍有网络成本。", "From Dec 4 at 06:00 UTC, eligible Binance Wallet purchases during the promotion waive user gas. Network costs still accrue."))
      + note(tr(`窗口合计 ${num(gasTotal, 8)} BNB，按付款交易去重。交易发送方与 USDT 扣款方不同，最终承担人待核。BW 开包服务费待核。`,
        `Window total ${num(gasTotal, 8)} BNB. Each transaction counts once. Transaction senders differ from USDT payers. Final cost allocation and BW opening fees are unverified.`)))
    + section(tr("历史抽取的 NFT 现在在哪？", "Who holds the sampled NFTs?"),
      note(tr(`Set 156–158 去重后，统计区块 ${num(ownership.height)} · ${inventory}`,
        `Distinct NFTs from Sets 156–158 at block ${num(ownership.height)} · ${inventory}`))
      + metrics([[tr("独立 NFT", "Distinct NFTs"), num(ownership.sample)],
        [tr("持有地址", "Holder addresses"), num(ownership.holders)],
        [tr("库存合约", "Inventory contract"), num(ownership.sampleInventory)],
        [tr("库存持有比例", "Inventory share"), pct(ownership.sampleInventory/ownership.sample), tr("快照持仓", "Snapshot balance")],
        [tr("观察离库后已回流", "Observed returns after exit"), lifecycle.exits ? pct(lifecycle.returns/lifecycle.exits) : null, lifecycle.returns+" / "+lifecycle.exits+tr(" · 不证明回购", " · no buyback inference")],
        [tr("兑换合约", "Redemption contract"), num(ownership.sampleVault)],
        [tr("调拨销毁", "Dispatch burns"), num(lifecycle.burned)],
        [tr("其他未归类", "Other unclassified"), num(ownership.sample - lifecycle.burned - ownership.sampleInventory - ownership.sampleVault)]])
      + note(tr("库存按机器指定的合约地址识别。其余地址尚不能归为玩家或托管方。", "Inventory uses the contract designated by the machine. Player and custody roles remain unresolved.")))
    + section(tr("NFT 合约的发行与销毁", "Issuance and burns across the NFT contract"),
      note(tr(`合约覆盖多个渠道。窗口供应量从 ${num(days[0].openSupply)} 变为 ${num(days.at(-1).closeSupply)}，每日变动均与发行减销毁一致。${inventory} 快照总供应量为 ${num(ownership.supply)}，以下按 UTC 日统计零地址转移。`,
        `Across channels, supply changed from ${num(days[0].openSupply)} to ${num(days.at(-1).closeSupply)}. Each daily change matches mints less burns. Supply at ${inventory} is ${num(ownership.supply)}. Daily zero-address transfers use UTC.`))
      + metrics([[tr("共享合约有效量","Shared supply"),num(ownership.supply)],
        [tr("库存合约","Inventory contract"),num(ownership.inventory)],
        [tr("兑换合约","Redemption contract"),num(ownership.vaultAssets)],
        [tr("其他未归类","Other unclassified"),num(ownership.supply-ownership.inventory-ownership.vaultAssets)],
        [tr("持有地址","Holder addresses"),num(ownership.sharedHolders)],
        [tr("窗口内发行","Window mints"),num(days.reduce((a,d)=>a+d.mint,0))],
        [tr("窗口内销毁","Window burns"),num(days.reduce((a,d)=>a+d.burn,0))]])
      + (flows?.unknownTop10 != null ? note(tr(
        `未归类持仓前十地址共持有 ${num(flows.unknownTop10)} 枚，其中 ${num(flows.codedTop10)} 枚所在地址有代码。窗口内 ${num(flows.sharedExits)} 枚独立 NFT 离开库存，其中 ${num(flows.sharedReturns)} 枚随后转回。涵盖多个渠道，无法据此确认玩家回购。`,
        `The ten largest unclassified holders held ${num(flows.unknownTop10)} NFTs, including ${num(flows.codedTop10)} at addresses with code. Of ${num(flows.sharedExits)} distinct NFTs leaving inventory, ${num(flows.sharedReturns)} returned within the window. These cross-channel transfers cannot establish player buybacks.`)) : "")
      + paired(list(tr("新增发行", "Minted"), days, day => `<li class="rank-row"><span></span><span>${day.date}</span>${track(day.mint / Math.max(1, ...days.map(d => d.mint)))}<strong>${num(day.mint)}</strong></li>`),
        list(tr("销毁", "Burned"), days, day => `<li class="rank-row"><span></span><span>${day.date}</span>${track(day.burn / Math.max(1, ...days.map(d => d.burn)))}<strong>${num(day.burn)}</strong></li>`))
    )
    + section(tr("共享合约 · 实体兑换申请", "Shared contract · Physical redemption requests"),
      note(tr("每日申请按 NFT 枚数统计，右侧另列当日链上调拨。调拨可来自早期申请，实体签收未知。",
        "Daily requests count NFTs. Dispatches can include earlier orders. Physical delivery is unverified."))
      + chart(days.filter(d=>d.requests!=null).map(d=>[d.date,d.requests,tr("调拨 ","dispatched ")+num(d.dispatch)]))
      + metrics([[tr("申请枚数","Requested"),num(vault.requests),num(vault.requestTransactions)+tr(" 笔申请"," transactions")],
        [tr("同订单已调拨","Matched dispatches"),num(vault.matchedDispatch)],
        [tr("同订单已取消","Matched cancellations"),num(vault.matchedCancel)],
        [tr("窗口内未见结果","Outcome unobserved"),num(vault.pendingInWindow)],
        [tr("BW 样本申请", "BW sample requests"),num(lifecycle.requests),tr("同订单调拨 ", "Matched dispatches ")+num(lifecycle.dispatch)],
        [tr("兑换费用合计","Redemption fees"),num(Number(vault.feeWei)/1e18,2),"USDT"]]))
    + section(tr("多渠道回购样本", "Cross-channel buyback sample"),
      note(tr(`区块 ${num(buys.firstBlock)}–${num(buys.lastBlock)} · 共享代理出款，未归属 BW 机器。`,
        `Blocks ${num(buys.firstBlock)}–${num(buys.lastBlock)} · Shared proxy payouts, unattributed to BW.`))
      + metrics([[tr("回购成功交易","Buyback transactions"),num(buys.transactions)],
        [tr("实际出款","Paid out"),num(buys.milliUSDT/1000,3),"USDT"],
        [tr("多标识交易","Multi-ID transactions"),num(buys.multi)]]));
}

const selectedParam = params.get("set");
let selected = "all";
const draws = [10, 100, 1000].includes(Number(params.get("draws"))) ? Number(params.get("draws")) : 10;
const dex = Number(params.get("dex")) || null;
const valueMode = ["max", "median", "sales"].includes(params.get("value")) ? params.get("value") : "max";
const cardSort = ["frequency", "value", "year", "grade"].includes(params.get("sort")) ? params.get("sort") : "frequency";

async function render() {
  const privatePreview = document.body.dataset.research === "local";
  const [catalogue, statistics, local] = await Promise.all([
    getJSON("./collection-catalogue.json"), getJSON("./binance-statistics.json"),
    privatePreview ? getJSON("./binance-research.json") : null
  ]);
  if (catalogue.pools.some(pool => String(pool.id) === selectedParam)) selected = selectedParam;
  portraits = statistics.portraits;
  const research = local ? {...statistics, fx:local.fx, flows:local.flows} : statistics;
  if (local && local.windows[selected].asOf !== statistics.windows[selected].asOf) throw Error("Snapshot mismatch");
  const projected = statistics.windows[selected];
  const window = local ? {...projected,...local.windows[selected],cards:projected.cards} : projected;
  const pools = catalogue.pools.filter(pool => selected === "all" || String(pool.id) === selected);
  const sharedNav = selected !== "all" ? {set: selected} : {};
  document.querySelector("#binance-nav").innerHTML = Object.entries(views).map(([id, names]) =>
    `<a href="${text(link(id, id === "global" ? {} : sharedNav))}" ${id === view ? 'aria-current="page"' : ""}>${tr(...names)}</a>`).join("");
  document.querySelector("#binance-nav").ariaLabel = tr("主要导航", "Main navigation");
  document.querySelector("#site-name").textContent = tr("呆河马的卡牌研究所", "Pokémon Card Observatory");
  document.querySelector("#skip").textContent = tr("跳至正文", "Skip to content");
  document.querySelector("#brand").href = link("pack");
  const lastUpdate = document.querySelector("#data-date");
  lastUpdate.dateTime = view === "global" ? statistics.days.at(-1)?.date ?? "" : date;
  lastUpdate.textContent = (view === "global" ? tr("付款 ", "Paid ") : tr("归档 ", "Sets ")) + lastUpdate.dateTime;
  const toggle = document.querySelector("#language");
  const otherLang = tr("en", "zh");
  toggle.href = "?" + new URLSearchParams({...Object.fromEntries(params), lang: otherLang}) + location.hash;
  toggle.lang = otherLang;
  toggle.textContent = tr("English", "中文");
  document.querySelector("#binance-footer").innerHTML = `<a href="${text(archive("home"))}">${tr("历史档案", "Research archive")}</a>
    <a href="./methodology.html">${tr("历史数据方法", "Archive methodology")}</a>
    <a href="./BINANCE-METHODS.md">${tr("Binance 指标口径", "Binance metric definitions")}</a>
    <a href="${text(archive("archive"))}">${tr("历史数据下载", "Archive data downloads")}</a>
    <p>${tr("本站由宝可梦爱好者独立维护，是非商业粉丝项目，旨在分享卡牌收藏乐趣及历史数据观察。本站与 Pokémon、Nintendo、Binance Wallet、Renaiss 不存在官方隶属关系。相关作品及素材权利归各自权利人所有。如有疑问，请联系", "An independent, noncommercial fan project sharing the joy of Pokémon card collecting and historical observations. Unaffiliated with Pokémon, Nintendo, Binance Wallet or Renaiss. All works belong to their respective rights holders. For review or removal, contact")}
    <a href="https://github.com/slowmoonship">slowmoonship</a> · ${tr("本站呆河马与物种同人插画 · 图鉴","Original fan art · Pokédex")}
    <a href="https://github.com/PokeAPI/sprites">PokéAPI / The Pokémon Company</a> · ${tr("卡面来源与画师见放大图","Card sources and illustrator credits in zoom")} · TCGdex / Limitless / Pokémon TCG API / PennySleeve / DexiCards</p>`;
  const renderer = {pack, pokemon, global: () => globalStats(catalogue.pools, statistics, research.fx, research.flows)};
  main.innerHTML = (privatePreview ? note(tr("本地研究预览 · 与公开版共享统计", "Local research preview · shared statistics"), "accent-note") : "")
    + renderer[view](catalogue, pools, window, statistics.days[0].unitUSDT, statistics.windows);
  if (view === "global") timeline(statistics.history, tr, num);
  if (window?.cards?.length && view !== "global") {
    const {attachFaces} = await import("./bw_faces.js");
    attachFaces(main, window.cards, tr);
  }
  for (const [id, key, anchor] of [["species-select","dex","#species-detail"],["set-select", "set", ""], ["value-mode", "value", ""], ["card-sort", "sort", "#species-detail"]]) {
    document.querySelector("#" + id)?.addEventListener("change", event => {
      const next = new URLSearchParams(params);
      next.set("view", view);
      next.set("lang", lang);
      next.set(key, event.target.value);
      location.href = "?" + next + anchor;
    });
  }
  if (["#species-detail", "#draw-study"].includes(location.hash)) {
    document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }
}

if (!legacy.includes(requested)) {
  render().catch(() => {
    main.textContent = tr("无法读取历史统计，请刷新页面。", "Historical statistics failed to load. Reload the page to retry.");
  });
}
