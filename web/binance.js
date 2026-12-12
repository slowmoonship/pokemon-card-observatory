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
const publication = tr("精确数据尚未取得公开使用资格。", "Exact figures are awaiting publication clearance.");
const pendingImage = tr("卡样待授权", "Image pending");
const historical = tr("已售罄的历史 Set", "Sold-out historical Sets");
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
const avatar = id => {
  const src = id === 80 ? "./assets/slowbro-mark.webp" : artwork.has(id) ? `./assets/species/${id}.webp` : null;
  return src ? `<img class="pokemon-avatar" width="41" height="41" loading="lazy" src="${src}" alt="">`
    : `<span class="pokemon-avatar avatar-fallback" aria-hidden="true">#${num(id)}</span>`;
};
const cardThumb = source => `<span class="card-placeholder">${sourceLink(source, tr("卡样来源", "Card source")) || pendingImage}</span>`;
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
    ${["share", "appearance"].includes(measure) ? track(row[measure]) : ""}</div><strong class="right-value">${value}</strong></li>`;
}

function rankedCard(card, index, showValue = false) {
  const name = tr(card.names?.zh || card.name, card.names?.en || card.title || card.name);
  const cardName = text(name || card.species.map(pair).join(" · "));
  const grade = card.grade || tr("评级待核", "Grade unverified");
  const identity = [card.series, card.number, card.language?.toUpperCase(), card.year, grade, card.variant].filter(Boolean);
  return `<li class="rank-row"><span class="rank-no">${index}</span>${cardThumb(card.source)}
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

function study(pools, window, price) {
  const costNote = tr("缺少可核验单次总成本。总投入与回本概率暂无法计算。", "Verified all-in draw cost is required to calculate spend and break-even.");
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

function pack(catalogue, pools, window, price) {
  const sample = pools.reduce((sum, pool) => sum + pool.slots, 0);
  const costs = tr("已核验历史扣款，另计费用待核", "Historical debit before any additional fees");
  const book = tr("缺少玩家费用及 USD 换算依据", "Player fees and USD conversion needed");
  const cash = tr("缺少净回购到账记录", "Net settlement evidence needed");
  const values = window.values;
  const overview = metrics([[tr("历史单抽", "Historical unit price"), price + " USDT", costs], [tr("平均参考卡值", "Mean reference value"), values && usd(values.mean), values ? "USD" : publication],
    [tr("中位参考卡值", "Median reference value"), values && usd(values.quantiles[50]), values ? "USD" : publication],
    [tr("账面回本概率", "Book break-even"), null, book], [tr("现金回本概率", "Cash break-even"), null, cash],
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
  return title("BW × Renaiss 128", scopeText(pools), setControls(catalogue.pools)) + overview
    + section(tr("会开出哪些宝可梦？", "Which Pokémon appear?"),
      note(window ? tr(`按 ${num(window.identified)} 个已识别卡位分摊，${num(window.unknown)} 个尚未识别。稀有榜取非零产出。`,
        `Shares split ${num(window.identified)} identified slots across their species. ${num(window.unknown)} slots are unidentified. Rare ranks start at nonzero shares.`)
        : tr("最常见与最稀有榜使用相同的历史样本。", "Most and least common ranks use the same historical sample."))
      + ranks(tr("最常见宝可梦 TOP 10", "Most common Pokémon · Top 10"), tr("最稀有宝可梦 TOP 10", "Rarest Pokémon · Top 10"), species, r => r.share, rankedSpecies))
    + section(tr("会开出哪些具体卡牌？", "Which card editions appear?"),
      note(editionNote + " " + tr("出现占比以全部卡位为分母，仅已匹配版别参与排名。", "Shares use all slots. Only matched editions enter the rankings.")) + (cards.length ? ranks(tr("最常见卡牌 TOP 10", "Most common cards · Top 10"), tr("最稀有卡牌 TOP 10", "Rarest cards · Top 10"), cards, r => r.count, rankedCard)
        : note(tr("单池的分级频次仍待审核，可在全部 Set 查看合并榜。", "Per-Set grade counts are under review. Select all Sets for pooled rankings.")))
      + `<div class="details-block"><details ${cards.length ? "" : "open"}><summary>${tr("查看已核验代表卡版", "View verified representative editions")}</summary><div>${profiles(catalogue)}</div></details></div>`)
    + section(tr("宝可梦产出不平衡指数", "Pokémon Distribution Imbalance Index"),
      note(tr("以等概率为比较基准。0 表示均匀，100 表示全部集中于一个物种，用于衡量集中程度。", "Equal species probability defines the comparison. Zero is uniform and 100 is complete concentration in one species.")) + pdi)
    + section(tr("卡牌价值排行", "Card value rankings"),
      note(tr("按同版同级冻结参考值中位数排序，保留组内范围。", "Ranks use the median frozen reference value for the same edition and grade, with the observed range."))
      + ranks(tr("最高参考价值 TOP 10", "Highest reference value · Top 10"), tr("最低参考价值 TOP 10", "Lowest reference value · Top 10"), cards, r => r.value, (row, i) => rankedCard(row, i, true)))
    + section(tr("参考价值分布", "Reference value distribution"),
      values ? metrics(valueMetrics(values)) + histogram(values.histogram, values.count)
        + note(tr(`最高 8 个卡位贡献 ${pct(values.top8Share)} 的总参考值。`, `The 8 highest-value slots contribute ${pct(values.top8Share)} of total reference value.`))
        : note(tr("以所选范围的平均冻结参考值为 1 倍。各档占比四舍五入到整数，金额待授权。", "Values are relative to the mean frozen reference in this scope. Shares are rounded to whole percentages. Amounts await clearance."))
          + chart(window.relativeValuePercent.map((value, i) => [["< 0.75×", "0.75–<1×", "1–<1.5×", "≥ 1.5×"][i], value]), value => `${value}%`, 100))
    + section(tr("回本与现金回收", "Break-even and cash recovery"),
      metrics([[tr("账面回本概率", "Book break-even"), null, book], [tr("现金回本概率", "Cash break-even"), null, cash],
        [tr("期望现金回收率", "Expected cash recovery"), null, tr("需要净到账和成本", "Net settlement and cost needed")]])
      + note(tr("前两项是抽到足以覆盖成本的概率。期望现金回收率用平均净到账除以实际成本。", "Break-even is the chance of covering cost. Expected cash recovery divides average net settlement by actual cost.")))
    + study(pools, window, price) + `<details class="details-block"><summary>${tr("机器与历史 Set 证据", "Machine and historical Set evidence")}</summary>
      <p class="scope" style="overflow-wrap:anywhere">${machineId}</p><p>${pools.map(pool =>
        `<a href="${text(archive("pools", {set: pool.id}))}">Set ${pool.id} ↗</a>`).join(" · ")}</p></details>`;
}

function pokemon(catalogue, pools, window) {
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
      [tr("独立 NFT", "Distinct NFTs"), row && num(row.assets)],
      [tr("已识别卡版", "Identified editions"), row && num(row.versions)],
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
    + section(tr("产出与价值排行", "Appearance and value rankings"),
      note(tr("产出榜按含该物种的抽取次数排序。联名卡可同时计入多种宝可梦。", "Species are ranked by draws that contain them. A multi-species card can appear in more than one total."))
      + values + paired(list(tr("产出最多 TOP 10", "Most pulled · Top 10"), occurrence.slice(0, 10), renderOccurrence),
        list(tr("最高价值 TOP 10", "Highest value · Top 10"), market.slice(0, 10),
          (r, i) => rankedSpecies(mode === 50 ? {...r, values: {median: r.values.quantiles[50]}} : r, i, mode === 50 ? "median" : "max", true),
          valueMode === "sales" ? tr("暂无可公开的同版同级成交序列。", "No cleared same-edition and same-grade sales series.") : publication))
      + (window.values && occurrence.length > 10 ? `<details class="details-block"><summary>${tr("展开完整产出榜", "Expand full appearance ranking")}</summary>
        <div>${list(tr("完整产出榜", "Full appearance ranking"), occurrence, renderOccurrence)}</div></details>` : ""))
    + section(tr("已核验卡版档案", "Verified card profiles"), `<div class="controls">${focus}</div>`) + detail;
}

function globalStats(pools, {days, ownership}) {
  const sample = pools.reduce((sum, pool) => sum + pool.slots, 0);
  const range = `${days[0].date} – ${days.at(-1).date} UTC`;
  const count = days.reduce((sum, day) => sum + day.draws, 0);
  const transactions = days.reduce((sum, day) => sum + day.transactions, 0);
  const batches = days.reduce((sum, d) => sum + d.transactions - d.batches["1"], 0);
  const gasTotal = Number(days.reduce((sum, d) => sum + BigInt(d.gasWei), 0n)) / 1e18;
  const gas = day => Number(day.gasWei) / 1e18;
  const inventory = ownership.time.slice(0, 16).replace("T", " ") + " UTC";
  return title(tr("全局统计", "Global stats"), `BW × Renaiss 128 · ${range}`)
    + metrics([[tr("窗口内付费抽取", "Paid draws in window"), num(count), tr("按链上抽取编号", "By on-chain draw ID")],
      [tr("今日已核验手续费", "Verified fees today"), null, tr("缺少当日完整回执", "Today’s receipts unavailable")],
      [tr("当前玩家钱包持有", "Currently player-held NFTs"), null, tr("缺少钱包角色归因", "Wallet roles unverified")],
      [tr("累计确认实体兑换", "Confirmed physical redemptions"), null, tr("缺少独立订单记录", "Order records needed")]])
    + section(tr("每日付费抽取", "Daily paid draws"),
      note(tr(`${num(transactions)} 笔付款，其中 ${num(batches)} 笔批量。每次抽取扣款 ${days[0].unitUSDT} USDT。右侧为付款笔数。`,
        `${num(transactions)} payments including ${num(batches)} batches at ${days[0].unitUSDT} USDT per draw. Payment counts appear alongside draw counts.`))
      + chart(days.map(day => [day.date, day.draws, num(day.transactions) + tr(" 笔", " tx")]))
      + note(tr(`其中 ${num(sample)} 次与已售罄 Set 156–158 的抽取见证逐条匹配。其他编号只计入付款口径。`,
        `${num(sample)} of these draws match replayed witnesses from sold-out Sets 156–158. Other IDs have payment evidence only.`)))
    + section(tr("每日付款交易网络 Gas", "Daily network gas for payments"),
      chart(days.map(day => [day.date, gas(day)]), amount => num(amount, 8) + " BNB",
        Math.max(...days.map(gas)))
      + note(tr(`窗口合计 ${num(gasTotal, 8)} BNB，按付款交易去重。交易发送方与 USDT 扣款方不同，最终承担人待核。平台费、开包服务费和兑换费缺少独立记录。`,
        `Window total ${num(gasTotal, 8)} BNB. Each transaction counts once. Transaction senders differ from USDT payers. Final cost allocation and separate platform, draw and redemption fees are unverified.`)))
    + section(tr("历史抽取的 NFT 现在在哪？", "Who holds the sampled NFTs?"),
      note(tr(`Set 156–158 去重后，按区块 ${num(ownership.height)} 的持有人地址代码分类 · ${inventory}`,
        `Distinct NFTs from Sets 156–158, classified by holder code at block ${num(ownership.height)} · ${inventory}`))
      + metrics([[tr("独立 NFT", "Distinct NFTs"), num(ownership.sample)],
        [tr("持有地址", "Holder addresses"), num(ownership.holders)],
        [tr("最大单一地址持有", "Largest holder"), num(ownership.largest)]])
      + chart([[tr("有代码地址", "With code"), ownership.contractHeld], [tr("无代码地址", "No code"), ownership.noCodeHeld]])
      + note(tr("地址代码只能说明链上账户特征。库存、托管、回购或个人玩家身份仍待核验。",
        "Code presence describes an account. Inventory, custody, buyback and individual player roles remain unverified.")))
    + section(tr("NFT 合约的发行与销毁", "Issuance and burns across the NFT contract"),
      note(tr(`合约覆盖多个渠道。窗口供应量从 ${num(days[0].openSupply)} 变为 ${num(days.at(-1).closeSupply)}，每日变动均与发行减销毁一致。${inventory} 快照总供应量为 ${num(ownership.supply)}，以下按 UTC 日统计零地址转移。`,
        `Across channels, supply changed from ${num(days[0].openSupply)} to ${num(days.at(-1).closeSupply)}. Each daily change matches mints less burns. Supply at ${inventory} is ${num(ownership.supply)}. Daily zero-address transfers use UTC.`))
      + paired(list(tr("新增发行", "Minted"), days, day => `<li class="rank-row"><span></span><span>${day.date}</span>${track(day.mint / Math.max(1, ...days.map(d => d.mint)))}<strong>${num(day.mint)}</strong></li>`),
        list(tr("销毁", "Burned"), days, day => `<li class="rank-row"><span></span><span>${day.date}</span>${track(day.burn / Math.max(1, ...days.map(d => d.burn)))}<strong>${num(day.burn)}</strong></li>`))
      + note(tr("销毁记录仅证明链上资产转入零地址。确认实体兑换须另有可关联订单和完成状态。",
        "Burns show transfers to the zero address. Confirmed physical redemption requires an associated order and completion status.")));
}

const selectedParam = params.get("set");
let selected = "all";
const draws = [10, 100, 1000].includes(Number(params.get("draws"))) ? Number(params.get("draws")) : 10;
const dex = Number(params.get("dex")) || null;
const valueMode = ["max", "median", "sales"].includes(params.get("value")) ? params.get("value") : "max";
const cardSort = ["frequency", "value", "year", "grade"].includes(params.get("sort")) ? params.get("sort") : "frequency";

async function render() {
  const catalogue = await getJSON("./collection-catalogue.json");
  if (catalogue.pools.some(pool => String(pool.id) === selectedParam)) selected = selectedParam;
  const privatePreview = document.body.dataset.research === "local";
  const statistics = await getJSON("./binance-statistics.json");
  const research = privatePreview ? await getJSON("./binance-research.json") : statistics;
  const window = research?.windows[selected];
  const pools = catalogue.pools.filter(pool => selected === "all" || String(pool.id) === selected);
  const sharedNav = selected !== "all" ? {set: selected} : {};
  document.querySelector("#binance-nav").innerHTML = Object.entries(views).map(([id, names]) =>
    `<a href="${text(link(id, id === "global" ? {} : sharedNav))}" ${id === view ? 'aria-current="page"' : ""}>${tr(...names)}</a>`).join("");
  document.querySelector("#binance-nav").ariaLabel = tr("主要导航", "Main navigation");
  document.querySelector("#site-name").textContent = tr("呆河马的卡牌研究所", "Pokémon Card Observatory");
  document.querySelector("#skip").textContent = tr("跳至正文", "Skip to content");
  document.querySelector("#brand").href = link("pack");
  const lastUpdate = document.querySelector("#data-date");
  lastUpdate.dateTime = view === "global" ? statistics.ownership.time.slice(0, 10) : date;
  lastUpdate.textContent = tr("更新 ", "Updated ") + lastUpdate.dateTime;
  const toggle = document.querySelector("#language");
  const otherLang = tr("en", "zh");
  toggle.href = "?" + new URLSearchParams({...Object.fromEntries(params), lang: otherLang}) + location.hash;
  toggle.lang = otherLang;
  toggle.textContent = tr("English", "中文");
  document.querySelector("#binance-footer").innerHTML = `<a href="${text(archive("home"))}">${tr("历史档案", "Research archive")}</a>
    <a href="./methodology.html">${tr("历史数据方法", "Archive methodology")}</a>
    <a href="./BINANCE-METHODS.md">${tr("Binance 指标口径", "Binance metric definitions")}</a>
    <a href="${text(archive("archive"))}">${tr("历史数据下载", "Archive data downloads")}</a>`;
  const renderer = {pack, pokemon, global: () => globalStats(catalogue.pools, statistics)};
  main.innerHTML = (privatePreview ? note(tr("本地研究预览 · 含待审字段", "Local research preview · contains fields awaiting clearance"), "accent-note") : "")
    + renderer[view](catalogue, pools, window, statistics.days[0].unitUSDT);
  for (const [id, key, anchor] of [["set-select", "set", ""], ["value-mode", "value", ""], ["card-sort", "sort", "#species-detail"]]) {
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
