import {periodRows, timeline} from "./history.mjs";
const params = new URLSearchParams(location.search);
const views = {pack: ["卡包统计", "Pack Stats"], pokemon: ["宝可梦统计", "Pokémon Stats"], global: ["全局统计", "Global Stats"]};
const requested = params.get("view");
const view = Object.hasOwn(views, requested) ? requested : "pack";
const legacy = ["home", "rankings", "pools", "habitat", "card", "market", "gacha", "lifecycle", "archive"];
if (legacy.includes(requested)) location.replace("./archive.html" + location.search + location.hash);

const lang = params.get("lang") === "en" ? "en" : "zh";
const tr = (zh, en) => lang === "en" ? en : zh;
const loc = tr("zh-CN", "en-US");
document.documentElement.lang = loc;
const authorLabels = [tr("关注我的 X", "Follow me on X"), tr("查看项目源码", "View on GitHub")];
document.querySelectorAll(".author-links a").forEach((link, index) => {
  link.title = authorLabels[index];
  link.setAttribute("aria-label", link.title);
});
const pageName = tr(...views[view]);
document.title = pageName + tr(" · 呆河马的卡牌研究所", " · Pokémon Card Observatory");
const description = tr("看看已售罄卡池里有哪些宝可梦，比较卡值和抽卡记录。", "Explore Pokémon, card values and daily draws from sold-out Binance Wallet × Renaiss packs.");
document.querySelectorAll('meta[name="description"], meta[property="og:description"]').forEach(meta => meta.content = description);
document.querySelector('meta[property="og:title"]').content = document.title;
const text = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
const num = (value, digits = 0) => !Number.isFinite(value) ? "—" : Number(value).toLocaleString(loc, {maximumFractionDigits: digits});
const pct = value => !Number.isFinite(value) ? "—" : num(value * 100, 2) + "%";
const usd = cents => !Number.isFinite(cents) ? "—" : (cents / 100).toLocaleString("en-US", {style: "currency", currency: "USD"});
const pair = names => tr(names[1], names[0]);
const safeHref = href => {
  try {
    const url = new URL(href);
    return url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
};
const sourceLink = (href, label = tr("来源", "Source")) => {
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
const pendingImage = tr("版本待确认", "Edition unknown");
const historical = tr("已售罄卡池", "Sold-out packs");
const editionNote = tr("评级来自卡池记录。点开卡图可查看来源，实物印次还不能确定。", "Grades come from the pack records. Open a card for its source. Exact print runs are unknown.");

const note = (copy, extra = "") => !copy ? "" : `<p class="dashboard-note ${extra}">${copy}</p>`;
const section = (heading, body, extra = "") => !body ? "" : `<section class="dashboard-section ${extra}"><h2>${heading}</h2>${body}</section>`;

const hasValue = value => Number.isFinite(value) ||
  (typeof value === "string" && value.trim() !== "" && value !== "—");

function metrics(data) {
  const items = data.filter(([, value]) => hasValue(value));
  if (!items.length) return "";
  return `<dl class="metric-grid">${items.map(([label, value, reason]) =>
    `<div><dt>${label}</dt><dd>${value}</dd>${reason ? `<small>${reason}</small>` : ""}</div>`).join("")}</dl>`;
}
const title = (heading, description, controls = "") => `<div class="overview-head"><div><h1>${heading}</h1>
  <p class="scope">${description}</p></div>${controls}</div>`;
const track = share => `<span class="track" aria-hidden="true"><span style="width:${Math.min(1, Math.max(0, share)) * 100}%"></span></span>`;
function chart(rows, format = num, scale) {
  const items = rows.filter(([, count]) => Number.isFinite(count));
  if (!items.length) return "";
  const max = scale || Math.max(1, ...items.map(([, count]) => count));
  return `<ul class="chart">${items.map(([label, count, annotation, url]) =>
    `<li><span>${url ? sourceLink(url, label) : text(label)}</span>${track(count / max)}<strong>${format(count)}${annotation ? ` · ${annotation}` : ""}</strong></li>`).join("")}</ul>`;
}
let portraits = {};
const avatar = id => {
  const src = id === 80 ? "./assets/slowbro-mark.webp" : artwork.has(id) ? `./assets/species/${id}.webp` : portraits[id];
  return src ? `<img class="pokemon-avatar" width="41" height="41" loading="lazy" src="${src}" alt="">`
    : `<span class="pokemon-avatar avatar-fallback" aria-hidden="true">#${num(id)}</span>`;
};
const cardThumb = (source, key) => `<span class="card-placeholder"${key == null ? "" : ` data-key="${text(key)}"`}>${sourceLink(source, tr("来源", "Source")) || pendingImage}</span>`;
const list = (label, rows, render) => !rows.length ? "" :
  `<section class="rank-panel"><h3>${label}</h3><ol>${rows.map((row, index) => render(row, index + 1)).join("")}</ol></section>`;
const paired = (a, b) => a && b ? `<div class="rank-grid">${a}${b}</div>` : a || b;
const rowsSorted = (rows, value, ascending = false) => rows.filter(row => Number.isFinite(value(row)))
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
  const stats = detail ? ` · ${num(row.assets)} ${tr("枚 NFT", row.assets === 1 ? "NFT" : "NFTs")} · ${num(row.versions)} ${tr("种卡牌", row.versions === 1 ? "edition" : "editions")}` : "";
  return `<li class="rank-row"><span class="rank-no">${index}</span>${avatar(row.id)}
    <div><strong><a href="${text(href)}">${text(pair(row.names))}</a></strong>
    <small>${num(row.count)} ${tr("次", row.count === 1 ? "appearance" : "appearances")}${stats}</small>
    ${!detail ? `<small>${tr("平分后占比 ","Split share ")}${pct(row.share)}</small>` : ""}
    ${detail && !row.versions ? `<small>${tr("暂未确认具体版本","Edition unknown")}</small>` : ""}
    ${["share", "appearance"].includes(measure) ? track(row[measure]) : ""}</div><strong class="right-value">${value}</strong></li>`;
}

function rankedCard(card, index, showValue = false) {
  const name = tr(card.names?.zh || card.name, card.names?.en || card.title || card.name);
  const cardName = text(name || card.species.map(pair).join(" · "));
  const grade = card.grade || tr("评级未知", "Grade unknown");
  const identity = [card.series, card.number, card.language?.toUpperCase(), card.year, grade, card.variant].filter(Boolean);
  return `<li class="rank-row"><span class="rank-no">${index}</span>${cardThumb(card.source, card.key)}
    <div><strong>${cardName}</strong><small>${identity.map(text).join(" · ")}</small>
    <small>${(card.species || []).map(names => text(pair(names))).join(" · ")}${card.rarity ? " · " + text(card.rarity) : ""}</small>
    ${showValue && card.range && card.range[0] !== card.range[1] ? `<small>${card.range.map(usd).join(" – ")}</small>` : ""}
    </div>
    <div class="right-value">${showValue ? `<strong>${usd(card.value)}</strong>` : ""}
    <small>${pct(card.share)} · ${num(card.count)} ${tr("次", card.count === 1 ? "draw" : "draws")}</small></div></li>`;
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
  const split = Math.ceil(cards.length / 2);
  return dex == null && cards.length > 1
    ? paired(list(tr("卡牌图鉴", "Card guide"), cards.slice(0, split), content),
        list(tr("更多卡牌", "More cards"), cards.slice(split), content))
    : list(tr("卡牌图鉴", "Card guide"), cards, content);
}

function histogram(data, total) {
  if (!Array.isArray(data) || !Number.isFinite(total) || total <= 0) return "";
  const dollars = cents => num(cents / 100, 2);
  const rows = data.filter(row => Number.isFinite(row.from) && (row.to == null || Number.isFinite(row.to)) && Number.isFinite(row.count));
  if (!rows.length) return "";
  return note(tr("美元区间含起点、不含终点。右侧是次数和占比，最长的柱子代表次数最多的区间。",
    "USD ranges include the lower bound only. Figures show counts and shares. The most common range fills the bar."))
    + chart(rows.map(row => [row.to == null ? `$${dollars(row.from)}+` : `$${dollars(row.from)}–${dollars(row.to)}`,
      row.count, pct(row.count / total)]));
}

function valueMetrics(values) {
  return [[tr("最低卡值", "Lowest Card Value"), usd(values.min)], [tr("最高卡值", "Highest Card Value"), usd(values.max)],
    [tr("平均卡值", "Average Card Value"), usd(values.mean)], [tr("中位卡值", "Median Card Value"), usd(values.quantiles[50])]];
}

function setControls(pools) {
  return `<div class="controls"><label for="set-select">${tr("选择卡池", "Choose a pack")}</label>
    <select id="set-select">${[["all", tr("全部卡池", "All packs")], ...pools.map(pool => [pool.id, `Set ${pool.id}`])]
      .map(([id, label]) => `<option value="${id}" ${String(id) === selected ? "selected" : ""}>${label}</option>`).join("")}</select></div>`;
}
function scopeText(pools) {
  return `${historical} ${pools.map(pool => pool.id).join(" / ")} · ${tr("记录于", "Recorded")} ${date} UTC`;
}

function scenario(pool, windows) {
  const w = windows[pool.id];
  const exp = w?.experiments?.[draws];
  if (!exp) return "";
  return `<article class="scenario"><h3>Set ${pool.id} · ${pct(exp.thresholdShare)} ${tr("回本概率","estimated break-even rate")}</h3>
    ${metrics([[tr("平均总卡值","Average total value"),usd(exp.mean)],[tr("没回本时平均差额","Average shortfall below cost"),usd(exp.meanShortfall)]])}
    <details><summary>${tr("查看总卡值分布","See total card values")}</summary>${histogram(exp.histogram, exp.trials)}</details>
    <a href="${text(link("pack",{set:pool.id,draws}))}#draw-study">${tr("查看模拟详情","Explore results")} ↗</a></article>`;
}

function study(pools, window, price, windows) {
  const costNote = window.book ? tr("按 1 USDT = 1 美元计算，不含额外费用。", "Assumes 1 USDT = $1 before fees.") : tr("选择卡池查看模拟结果。", "Choose a pack to see its results.");
  const cashNote = tr("卡值达到花费就算回本，不代表能卖到这个价。", "Breaking even means the cards’ estimated value covers the cost. Resale prices can differ.");
  const choices = [10, 100].filter(n => pools.some(p => windows[p.id]?.experiments?.[n]));
  if (!choices.length) return "";
  const options = `<div class="controls" aria-label="${tr("连抽次数", "Draws per simulation")}">${choices.map(n =>
    `<a class="button" ${draws === n ? 'aria-current="true"' : ""} href="${text(link("pack", {set: selected, draws: n}))}#draw-study">${n} ${tr("抽", "draws")}</a>`).join("")}</div>`;
  const experiment = window.experiments?.[draws];
  const index = draws === 10 ? 0 : 1;
  let body = note(tr(`按当时的价格，${draws} 抽共 ${num(draws * price)} USDT。`, `At the original price, ${draws} draws cost ${num(draws * price)} USDT.`));
  if (experiment && window.book) body += metrics([
    [tr("按卡值回本的概率", "Estimated break-even rate"), pct(window.book.probabilities[draws]), tr("总卡值达到抽卡金额", "Total card value covers the cost")],
    [tr("平均卡值 ÷ 单抽价格", "Average value / price per draw"), pct(window.book.ratio)]]);
  if (experiment?.mc95) body += metrics([
    [tr("回本概率的 95% 置信区间", "95% confidence interval for break-even"), experiment.mc95.map(pct).join(" – "),
      tr(`模拟 ${num(experiment.trials)} 次，仅计抽样误差`, `${num(experiment.trials)} trials · simulation error only`)],
    [tr("没回本时平均差额", "Average shortfall below cost"), usd(experiment.meanShortfall)],
    [tr("总卡值波动（标准差）", "Total value spread (standard deviation)"), usd(experiment.sd), tr("按整池卡牌计算", "Calculated from the full pack")]]);
  if (!experiment) body += `<div class="scenarios">${pools.map(pool => scenario(pool, windows)).join("")}</div>`;
  body += experiment ? metrics([[tr("平均总卡值", "Average total value"), usd(experiment.mean)],
      [tr("总卡值中位数", "Median total value"), usd(experiment.quantiles[50])],
      [tr("居中 50% 的总卡值", "Middle 50% of totals"), [25, 75].map(n => usd(experiment.quantiles[n])).join(" – ")],
      [tr("居中 90% 的总卡值", "Middle 90% of totals"), [5, 95].map(n => usd(experiment.quantiles[n])).join(" – ")]])
    + histogram(experiment.histogram, experiment.trials) : "";
  body += note(tr("每个卡池从满池开始单独模拟，抽过的卡不放回。下图是至少抽到一张 A 或 S 档卡的概率，取整显示。", "Each simulation starts with a full pack and sets drawn cards aside. Bars show the rounded chance of at least one A or S card."))
    + chart(pools.map(pool => [`Set ${pool.id}`, pool.upperTierPercent[index]]), count => `${count}%`, 100);
  return `<section class="dashboard-section" id="draw-study"><h2>${tr("连抽会怎么样？", "What happens over multiple draws?")}</h2>
    ${options}${body}${note(`${costNote} ${cashNote}`, "accent-note")}</section>`;
}

function pack(catalogue, pools, window, price, windows) {
  const sample = pools.reduce((sum, pool) => sum + pool.slots, 0);
  const costs = tr("不含额外费用", "Before fees");
  const book = tr("参考卡值达到单抽价格", "Estimated value covers the draw price");
  const values = window.values;
  const overview = metrics([[tr("单抽价格", "Price per Draw"), price + " USDT", costs],
    [tr("已识别抽数","Identified draws"),num(window.identified)],
    [tr("未识别抽数","Unidentified draws"),num(window.unknown)],
    [tr("宝可梦种类","Pokémon species"),num(window.observedK)],
    [tr("出现集中度", "Concentration"), num(window?.fixedPdi, 1), tr("越高，越集中在少数宝可梦身上", "Higher means fewer species dominate")],
    [tr("统计抽数", "Total draws"), num(sample), tr("按抽卡记录统计", "Includes repeat pulls")]]);
  const species = window?.species || [];
  const cards = window?.cards || [];
  const featured = profiles(catalogue);
  const ranks = (top, bottom, rows, value, render) => paired(
    list(top, rowsSorted(rows, value).slice(0, 10), render),
    list(bottom, rowsSorted(rows, value, true).slice(0, 10), render));
  const pdi = metrics([
    [tr("全部图鉴的集中度", "Full Pokédex score"), num(window.fixedPdi, 2), `${num(window.fixedK)} ${tr("种宝可梦","species")}`],
    [tr("只看出现过的宝可梦", "Seen species only"), num(window.observedPdi, 2), `${num(window.observedK)} ${tr("种宝可梦","species")}`],
    [tr("前 10 种的占比", "Top 10 share"), pct(window.top10Share)],
    [tr("宝可梦种类", "Pokémon species"), num(window.observedK)],
    [tr("没出现的宝可梦种类", "Species not seen"), num(window.fixedK - window.observedK)],
    [tr("相当于均匀出现的种类数", "Equivalent equally common species"), num(window.effectiveSpecies, 1)],
  ]);
  const showcase = rowsSorted(cards.filter(c => c.face), c => c.value).slice(0, 5);
  const simulation = study(pools, window, price, windows);
  const album = !showcase.length ? "" : `<div class="album"><div><h2>${tr("哪些卡最值钱？","Highest-Value Cards")}</h2>
    <p>${tr("点卡图看大图和来源","Tap a card for art and credits")}</p>
    ${simulation ? `<a href="#draw-study">${tr("看看 10 抽和 100 抽","Compare 10 and 100 draws")} ↓</a>` : ""}</div>
    <div class="covers">${showcase.map(c => `<div>${cardThumb(c.source,c.key)}<strong>${usd(c.value)}</strong></div>`).join("")}</div></div>`;
  return title(pageName, scopeText(pools), setControls(catalogue.pools)) + overview + album
    + (values ? metrics([[tr("平均卡值","Average Card Value"),usd(values.mean)],[tr("中位卡值","Median Card Value"),usd(values.quantiles[50])],
      [tr("平均卡值 ÷ 单抽价格","Average value / price per draw"),pct(window.book?.ratio)],[tr("单抽回本概率","Estimated break-even rate per draw"),pct(window.book?.probabilities?.[1])]]) : "")
    + note(values ? tr("卡值来自 Renaiss Fair，以美元显示，估价日期未知。按 1 USDT = 1 美元、不计额外费用计算。回本只看参考卡值，实际售价可能不同。","Card values are undated Renaiss Fair estimates in USD. Break-even compares those values with the draw price at 1 USDT = $1 before fees. Resale prices can differ.")
      : "")
    + section(tr("能开出哪些宝可梦？", "Which Pokémon were in these packs?"),
      note(tr(`出现率按全部 ${num(sample)} 抽计算。联名卡上的每种宝可梦都算出现一次。`,
        `Appearance rates use all ${num(sample)} draws. Each Pokémon on a shared card counts once.`))
      + note(tr(`认出了 ${num(window.identified)} 抽中的宝可梦，还有 ${num(window.unknown)} 抽待确认。算占比时，联名卡由上面的宝可梦平分。只排出现过的宝可梦，次数相同按图鉴编号排序。`,
        `We identified Pokémon in ${num(window.identified)} draws, with ${num(window.unknown)} still unknown. Shared cards split their weight equally. Only Pokémon seen here count, with ties in Pokédex order.`))
      + ranks(tr("最常见的宝可梦", "Most Common Pokémon"), tr("最少见的宝可梦", "Least Common Pokémon"), species.filter(r=>r.count>0), r => r.count, (r,i)=>rankedSpecies(r,i,"appearance")))
    + section(tr("哪些卡经常出现？", "Which cards came up most?"),
      note(editionNote + " " + tr("出现率按全部抽数算。这里只排能确认版本的卡，同次数按目录顺序排列。", "Rates use all draws. Only identified editions are ranked, with ties in catalogue order.")) + (cards.length ? ranks(tr("最常见的卡", "Most Common Cards"), tr("最少见的卡", "Least Common Cards"), cards, r => r.count, rankedCard)
        : "")
      + (featured ? `<div class="details-block"><details ${cards.length ? "" : "open"}><summary>${tr("查看代表卡牌", "Browse featured cards")}</summary><div>${featured}</div></details></div>` : ""))
    + (cards.length ? `<details class="details-block"><summary>${tr("全部卡牌版本和评级","All editions and grades")} · ${cards.length}</summary>
       ${list(tr("按出现次数排序","By frequency"), rowsSorted(cards,c=>c.count), (c,i)=>rankedCard(c,i,true))}</details>` : "")
    + section(tr("各档卡牌有多少？","Cards by tier"),chart(Object.entries(window.tiers).map(([k,n])=>[k,n,pct(n/sample)])))
    + section(tr("宝可梦出现得均匀吗？", "How evenly did Pokémon appear?"),
      note(tr("集中度从 0 到 100。0 表示每种一样常见，100 表示只出现了一种。", "A score of 0 means every species was equally common. At 100, only one species appeared.")) + note(tr("集中度（PDI）只看已识别的抽卡记录，联名卡平分。两种算法的区别在于是否算上没出现的宝可梦。","The concentration score (PDI) splits each identified draw equally among the Pokémon on the card. The full Pokédex score includes unseen species.")) + pdi)
    + (values ? (cards.length ? section(tr("卡牌价值排行", "Card Value Rankings"),
      note(tr("同版本、同评级的卡按参考卡值中位数排名，同时列出最低和最高值。", "Cards are ranked by median value for each edition and grade. Ranges show the lowest and highest estimates."))
      + ranks(tr("卡值最高", "Highest-Value Cards"), tr("卡值最低", "Lowest-Value Cards"), cards, r => r.value, (row, i) => rankedCard(row, i, true))) : "")
    + section(tr("卡牌值多少钱？", "Card Value Distribution"),
      metrics(valueMetrics(values))
      + `<details class="details-block"><summary>${tr("更多统计：卡值分位数", "More stats: value percentiles")}</summary>
        ${note(tr("例如，P90 是从低到高排在约 90% 位置的卡值。", "For example, P90 marks the 90% point when values are sorted from low to high."))}
        ${metrics([10, 25, 75, 90, 95].map(n => [`P${n}`, usd(values.quantiles[n])]))}</details>`
      + histogram(values.histogram, values.count)
        + note(tr(`最值钱的 8 抽占总卡值的 ${pct(values.top8Share)}。`, `The top 8 draws account for ${pct(values.top8Share)} of total value.`)), "distribution")
    + section(tr("抽卡能回本吗？", "How often did one draw break even?"),
      metrics([
        [tr("单抽回本概率", "Estimated break-even rate per draw"), pct(window.book?.probabilities?.[1]), book],
        [tr("没回本时平均差多少？", "Average shortfall below cost"), usd(window.book?.meanShortfall),
          tr("只看没回本的抽卡，计算单抽价格与卡值的平均差额", "Average gap between price and value for draws below cost")]
      ]))
    : "")
    + simulation + `<details class="details-block"><summary>${tr("查看卡池编号和记录", "Pack ID and records")}</summary>
      <p class="scope" style="overflow-wrap:anywhere">${machineId}</p><p>${pools.map(pool =>
        `<a href="${text(archive("pools", {set: pool.id}))}">Set ${pool.id} ↗</a>`).join(" · ")}</p></details>`;
}

function pokemon(catalogue, pools, window) {
  const cutoff = text(window.asOf ?? "—");
  const period = "2026-12-03 – " + cutoff + " UTC";
  const species = window?.species || [];
  const transfers = species.filter(r => Number.isFinite(r.dispatch));
  const occurrence = rowsSorted(species, r => r.count);
  const mode = valueMode === "median" ? 50 : "max";
  const market = rowsSorted(species, r => mode === 50 ? r.values?.quantiles[50] : r.values?.max);
  const values = `<div class="controls"><label for="value-mode">${tr("按卡值排名", "Rank by")}</label>
    <select id="value-mode">${[["max", tr("最高卡值", "Highest card value")], ["median", tr("中位卡值", "Median card value")]]
      .map(([id, name]) => `<option value="${id}" ${id === valueMode ? "selected" : ""}>${name}</option>`).join("")}</select></div>`;
  const feature = catalogue.species.filter(row => row.id !== 80 && (species.some(s => s.id === row.id) || profiles(catalogue, row.id)));
  const focus = feature.map(row => `<a class="button" href="${text(link("pokemon", {set: selected, dex: row.id}))}#species-detail">${text(pair(row.names))}</a>`).join("");
  const row = species.find(item => item.id === dex);
  const profile = catalogue.species.find(item => item.id === dex);
  const name = row || profile;
  const renderOccurrence = (r, i) => rankedSpecies(r, i, "appearance", true);
  let detail = "";
  if (name && (row || profiles(catalogue, dex))) {
    const cards = window.cards.filter(card => row?.cards
      ? row.cards.includes(card.key)
      : card.species.some(names => names[0] === name.names[0]));
    const sorters = {frequency: c => c.count, value: c => c.value, year: c => c.year, grade: c => c.score};
    const stats = metrics([
      [tr("出现次数", "Appearances"), row && num(row.count)],
      [tr("出现率","Appearance rate"),row && pct(row.appearance)],
      [tr("认出了什么？","Identified"),row && (row.versions ? tr("宝可梦和卡牌版本","Pokémon and edition") : tr("宝可梦，版本待确认","Pokémon only"))],
      [tr("独立 NFT", "Distinct NFTs"), row && num(row.assets)],
      [tr("已确认的卡牌版本", "Known editions"), row && num(row.versions)],
      ...(row?.held != null ? [[tr("仍在持有的 NFT", "NFTs still held"), num(row.held), tr("包括所有钱包和合约", "Across wallets and contracts")]] : []),
      ...(row?.requested != null ? [[tr("申请兑换的 NFT", "NFTs submitted for redemption"), num(row.requested), period]] : []),
      ...(row?.inventory != null ? [
        [tr("库存占比", "Share in inventory"), pct(row.inventory / row.assets), `${row.inventory} / ${row.assets} NFT · ${cutoff} UTC`],
        [tr("申请后已转出", "Transferred after request"), num(row.dispatch), period]] : []),
      ...(row?.values ? valueMetrics(row.values).slice(0,4) : []),
    ]);
    detail = `<section class="dashboard-section" id="species-detail"><div class="controls">${avatar(dex)}<h2>${text(pair(name.names))}</h2></div>
      ${stats}${row?.values ? histogram(row.values.histogram, row.values.count) : ""}
      ${cards.length && !window.values ? list(tr("合并频率榜收录卡版", "Editions in the pooled frequency rankings"), cards, rankedCard) : ""}
      ${cards.length && window.values ? `<div class="controls detail-toolbar"><label for="card-sort">${tr("卡牌排序", "Sort cards")}</label><select id="card-sort">
          ${[["frequency", tr("出现次数", "Frequency")], ["value", tr("价值", "Value")], ["year", tr("年份", "Year")], ["grade", tr("评级", "Grade")]]
            .map(([id, label]) => `<option value="${id}" ${id === cardSort ? "selected" : ""}>${label}</option>`).join("")}</select></div>
        ${list(tr("相关卡牌", "Cards featuring this Pokémon"), rowsSorted(cards, sorters[cardSort] || sorters.frequency), (c,i) => rankedCard(c,i,true))}` : ""}
      ${profiles(catalogue, dex)}</section>`;
  }
  return title(tr("宝可梦统计", "Pokémon Stats"), scopeText(pools), setControls(catalogue.pools))
    + `<div class="controls dex-picker"><label for="species-select">${tr("查找宝可梦","Find a Pokémon")}</label>
       <select id="species-select"><option value="">${tr("按图鉴编号选择","Choose a Pokédex entry")}</option>${rowsSorted(species,r=>r.id,true).map(r=>`<option value="${r.id}" ${dex===r.id?"selected":""}>#${r.id} ${text(pair(r.names))}</option>`).join("")}</select></div>` + detail
    + section(tr("宝可梦排行榜", "Pokémon Rankings"),
      note(tr(`出现率按全部 ${num(window.identified+window.unknown)} 抽计算。卡名能帮我们认出宝可梦，版本数只算能确认的卡。`,
        `Rates use all ${num(window.identified+window.unknown)} draws. Card names can identify Pokémon even when the exact edition is unknown. Only confirmed editions count.`))
      + (window.values ? note(tr("参考卡值以美元显示，估价日期未知，可能包括版本待确认的卡。","Values are undated USD estimates and may include cards with unknown editions."))
        : "")
      + note(tr("联名卡上的每种宝可梦都算一次。点名字看卡牌和兑换记录。", "Each Pokémon on a shared card counts once. Select a name to see cards and redemption requests."))
      + (window.values ? values : "") + paired(list(tr("最常见的宝可梦", "Most Common Pokémon"), occurrence.slice(0, 10), renderOccurrence),
        !window.values ? list(tr("其他已披露物种","Other disclosed species"),occurrence.slice(10),renderOccurrence)
        : list(mode === 50 ? tr("按中位卡值排名","Highest Median Card Values") : tr("按最高卡值排名", "Highest Card Values"), market.slice(0, 10),
          (r, i) => rankedSpecies(mode === 50 ? {...r, values: {median: r.values.quantiles[50]}} : r, i, mode === 50 ? "median" : "max", true)))
      + (window.values && occurrence.length > 10 ? `<details class="details-block"><summary>${tr("查看全部宝可梦", "See all Pokémon")}</summary>
        <div>${list(tr("按出现次数排名", "Ranked by appearances"), occurrence, renderOccurrence)}</div></details>` : ""))
    + (window.requested != null ? section(tr("哪些宝可梦有人申请兑换？", "Redemption requests by Pokémon"),
      note(tr(`${period}，${window.requested} / ${window.assets} 枚不同的 NFT 有兑换申请。比例按每种宝可梦的 NFT 数计算，联名卡分开计数。申请人和付款人可能不同。`,
        `${period} · ${window.requested} of ${window.assets} distinct NFTs had requests. Rates use each Pokémon’s NFT count. Shared cards count for each species. Applicants may differ from buyers.`))
      + chart(rowsSorted(species.filter(r=>r.requested),r=>r.requested).map(r => [pair(r.names),r.requested,pct(r.requested/r.assets)]))) : "")
    + (transfers.length ? section(tr("申请后已转出的 NFT", "NFTs transferred after a request"),
      note(period + tr(" · 按订单和 NFT 核对。链上转出不能证明实物已签收。", " · Matched by order and NFT. On-chain transfers don’t confirm physical delivery."))
      + chart(rowsSorted(species.filter(r=>r.dispatch),r=>r.dispatch).map(r=>[pair(r.names),r.dispatch ]))
      + (transfers.every(r => r.dispatch === 0) ? note(tr("转出数量：", "NFTs transferred: ") + num(0)) : "")) : "")
    + section(tr("重复抽到的卡和联名卡", "Repeat pulls and shared cards"), metrics([
        [tr("重复抽到的 NFT", "NFTs drawn repeatedly"), num(window.repeatTokens)],
        [tr("抽到联名卡的次数", "Draws with multiple Pokémon"), num(window.multiSlots)]
      ]))
    + (window.comparables || []).filter(series => series.sales?.length).map(series => section(tr("独立成交 · 日版 CP6 #11 初版全息 PSA 10", "Independent sales · Japanese CP6 #11 First Edition holo PSA 10"),
        chart(series.sales.map(s=>[s.date, s.minor, null, s.url]), usd)
        + note(tr("来自 Fanatics Collect 拍卖。池中同编号卡的印次还不能确定，这几笔成交也不足以判断涨跌。",
                  "Fanatics Collect auctions. The pack card’s print run is unknown, and these sales alone can’t establish a price trend.")))).join("")
    + (window.repeatTokens != null ? section(tr("NFT 数量前十的宝可梦有多少还在库存？", "Inventory share for the ten Pokémon with the most NFTs"),
        note(cutoff + tr(" UTC。库存里的卡不一定是回购来的。", " UTC. Cards in inventory may have arrived in other ways besides buybacks."))
        + chart(rowsSorted(species, r=>r.assets).slice(0,10).map(r=>[pair(r.names),r.inventory/r.assets,`${r.inventory}/${r.assets}`]),pct,1)) : "")
    + section(tr("翻看卡牌图鉴", "Explore the card guide"), !focus ? "" : `<div class="controls">${focus}</div>`);
}

function dailyLedger(days) {
  const headers = [tr("日期", "Date"), tr("付款笔数", "Payments"), tr("多抽付款笔数", "Multi-draw payments"), tr("付款账户数", "Paying accounts"),
    tr("平均每笔抽数", "Draws per payment"), tr("抽卡金额（USDT）", "Spent (USDT)"), tr("每抽 Gas · BNB", "Gas / draw · BNB")];
  return `<details class="details-block"><summary>${tr("查看每天的付款和账户数", "See daily payments and paying accounts")}</summary>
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
  return section(tr("还有多少记录待确认？", "How many records are still unconfirmed?"),
    metrics([
      [tr("抽卡机新增编号", "New machine IDs"), num(totalIds)],
      [tr("待确认付款的编号", "IDs without confirmed payment"), num(missing)],
      [tr("公告后付费抽数", "Paid draws after announcement"), num(paid), num(sum("transactions")) + tr(" 笔付款", " payments")],
      [tr("公告后抽卡金额", "Spent after announcement"), num(sum("debitUSDT")), "USDT"],
      [tr("公告后网络 Gas", "Network gas after announcement"), num(Number(gas)/1e18, 8), "BNB"]
    ]) + note(tr("付款记录完整的连续日期：", "Complete payment records: ") + window)
    + `<details class="details-block"><summary>${tr("查看每日抽卡和付款记录","See daily draws and payments")}</summary>
       <div class="table-wrap"><table class="evidence-table" id="history-ledger"><thead><tr>
       <th>UTC</th><th>${tr("付费抽数","Paid draws")}</th><th>${tr("付款笔数","Payments")}</th><th>${tr("多抽付款笔数","Multi-draw payments")}</th><th>USDT</th><th>${tr("待确认编号","Unconfirmed IDs")}</th>
       </tr></thead><tbody>${[history.preAnnouncement,...operations].map(d=>`<tr><th>${d.date}</th>${[d.draws,d.transactions,d.batches,d.debitUSDT,d.missing].map(n=>`<td>${num(n)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`
    + (gaps.length ? note(tr("柱子表示还没找到付款记录的编号数。这些天的实际抽数可能更多。", "Bars count IDs without a matching payment. Actual draws on these days may be higher."))
      + chart(gaps.map(d => [d.date, d.missing, d.draws == null ? tr("待确认", "Unknown") : tr("已确认 ", "Draws: ") + num(d.draws)])) : ""));
}

function globalStats(pools, {days, ownership, counters, sharedBuybacks: buys, redemption: vault, history, lifecycle}, fx, flows) {
  if (!days.length || !history.operations.length) return title(tr("全局统计","Global Stats"),tr("暂时读不到统计数据，请稍后刷新。","Stats are unavailable. Please refresh later."));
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
  return title(tr("全局统计", "Global Stats"), tr("付款更新至 ", "Payments through ") + cutoff + " UTC · NFT " + inventory
    + tr(" · 卡池记录于 ", " · Packs recorded ") + date)
    + metrics([
      [tr("累计付费抽数","Total paid draws"), num(paid), tr("只算已确认付款","Confirmed payments only")],
      [tr("累计抽卡金额","Total amount spent"),num(sum("debitUSDT")), "USDT"],
      [tr("已确认付款的编号占比","IDs with confirmed payments"),totalIds ? num(100*paid/totalIds,3)+"%" : null, num(paid)+" / "+num(totalIds)],
      [tr("最近完整日的抽数","Draws on the last complete day"),num(latest?.draws),latest?.date],
      [tr("累计付款笔数","Total payments"),num(sum("transactions")),tr("其中多抽 ","Multi-draw: ")+num(sum("batches"))],
      [tr("付款产生的网络 Gas","Network gas for payments"),num(Number(fees)/1e18,6),"BNB"]
    ])
    + note(tr(`含公告前（${early.date}）的 ${num(early.transactions)} 笔付款，共 ${num(early.debitUSDT)} USDT，用途未知。`, `Includes ${num(early.transactions)} payments totaling ${num(early.debitUSDT)} USDT before the announcement (${early.date}). Their purpose is unknown.`))
    + section(tr("每天抽了多少？","Daily draws and spending"), `<div id="timeline">
      <div class="controls"><select id="period" aria-label="${tr("范围","Period")}">
        <option value="all">${tr("全部历史","All history")}</option>
        <option value="window">${tr("最近一段连续完整记录","Latest complete stretch")}</option>
        <option value="seven">${tr("最近 7 个完整日（UTC）","Last 7 complete days (UTC)")}</option></select>
      <select id="measure" aria-label="${tr("指标","Metric")}">
        <option value="draws">${tr("付费抽数","Paid draws")}</option>
        <option value="debitUSDT">${tr("抽卡金额","Amount spent")} · USDT</option>
        <option value="transactions">${tr("付款笔数","Payments")}</option>
        <option value="gasWei">Gas · BNB</option></select></div>
      <output id="reading"></output><div class="bars"></div></div>`)
    + note(tr("绿色是已确认的数据，问号表示未知。斜纹表示付款待确认的编号，只有抽数图按编号数量显示斜纹高度。","Green shows confirmed totals. A question mark means unknown. Stripes flag IDs awaiting payment checks. Only the draws chart scales stripes by count."))
    + note(tr("一笔付款可以抽多次。付款账户数也不等于玩家人数。","One payment can cover multiple draws. Account counts don’t tell us how many people played."))
    + (stale ? note(tr("最新一天的数据还没核对完，先显示上次确认的记录。","Newer records are still being checked. You’re seeing the last confirmed totals."),"accent-note") : "")
    + section(tr("各渠道共用的 NFT 合约","NFTs across all channels"),metrics([
      [tr("现有 NFT 总数","NFTs in circulation"),num(ownership.supply)],
      [tr("库存中的 NFT","NFTs in inventory"),num(ownership.inventory)],
      [tr("兑换合约中的 NFT","NFTs in the redemption contract"),num(ownership.vaultAssets)],
      [tr("其他地址持有","Held elsewhere"),num(ownership.supply-ownership.inventory-ownership.vaultAssets)],
      [tr("三个卡池的 NFT","NFTs in the three packs"),num(ownership.sample)],
      [tr("其中已按订单转出","Transferred for redemption"),num(lifecycle.dispatch),tr("不代表实物已签收","Delivery unconfirmed")]
    ]))
    + section(tr("付款记录完整的这段时间","Complete daily records"),metrics([
      [tr("付费抽数","Paid draws"),num(count),range],
      [tr("抽卡金额","Amount spent"),num(debits),"USDT"],
      [tr("网络 Gas","Network gas"),num(gasTotal,8),"BNB"]]))
    + section(tr("每日抽卡次数", "Daily draws"),
      note(tr(`共 ${num(transactions)} 笔付款，其中 ${num(batches)} 笔一次买了多抽。每抽 ${days[0].unitUSDT} USDT。右侧显示抽数和付款笔数。`,
        `Of ${num(transactions)} payments, ${num(batches)} covered multiple draws at ${days[0].unitUSDT} USDT each. The figures show draws and payments.`))
      + chart(days.map(day => [day.date, day.draws, num(day.transactions) + tr(" 笔", " tx")]))
      + note(tr(`其中 ${num(sample)} 抽能对应到 156–158 号卡池，其余只确认了付款。`,
        `We matched ${num(sample)} draws to packs 156–158. For the rest, only payment is confirmed.`)))
    + paymentCoverage(history, days, totalIds)
    + `<details class="details-block"><summary>${tr("每天新增多少抽卡机编号？", "New machine IDs by day")} · ${num(totalIds)}</summary>
        ${note(tr("按抽卡机计数器每天的变化统计，含公告前 5 个编号。编号与付款记录有重叠，不能相加或直接换算成金额。", "Daily counter changes include five IDs before the announcement. IDs overlap with payments, so don’t add them together or infer spending from IDs."))}
        ${note(tr(`这段连续记录占所有新增编号的 ${pct(count/totalIds)}，另有 ${num(totalIds-count)} 个编号在这段时间以外。`, `This period covers ${pct(count/totalIds)} of new IDs. Another ${num(totalIds-count)} fall outside it.`))}
        ${chart(counters.map(d => [d.date, d.delta]))}</details>`
    + section(tr("每日抽卡金额", "Daily spending"),
      chart(days.map(day => [day.date, day.debitUSDT]), amount => num(amount) + " USDT")
      + note(tr("只算付款账户和金额都对得上的 USDT 付款，未扣除可能的后续退款。",
        "Only USDT payments matching both buyer and amount count. Later refunds aren’t deducted."))
      + dailyLedger(days))
    + section(tr("每日付款的网络 Gas", "Daily network gas for payments"),
      chart(days.map(day => [day.date, gas(day)]), amount => num(amount, 8) + " BNB",
        Math.max(...days.map(gas)))
      + (converted ? note(tr(`按 Coinbase BNB/USD 每日 UTC 收盘价折合约 ${usd(fx.reduce((v,d)=>v+Number(d.gasUSD),0)*100)}。`,
        `Approximately ${usd(fx.reduce((v,d)=>v+Number(d.gasUSD),0)*100)} at daily Coinbase BNB/USD UTC closes.`)) : "")
      + note(tr("12 月 4 日 06:00 UTC 起，活动期间符合条件的币安钱包用户可免付 Gas，网络仍会产生费用。", "From Dec 4 at 06:00 UTC, eligible Binance Wallet purchases had gas covered during the promotion. The network still charged gas."))
      + note(tr(`每笔付款只算一次，共 ${num(gasTotal, 8)} BNB。发起交易和支付 USDT 的账户不同，不能把这些费用都算到玩家头上。`,
        `Each payment counts once, totaling ${num(gasTotal, 8)} BNB. Different accounts sent the transactions and paid USDT, so this isn’t a measure of player fees.`)))
    + section(tr("三个卡池里的 NFT 去了哪里？", "Where are the NFTs from these packs?"),
      note(tr(`156–158 号卡池，同一枚 NFT 只算一次。区块 ${num(ownership.height)} · ${inventory}`,
        `Packs 156–158, counting each NFT once. Block ${num(ownership.height)} · ${inventory}`))
      + metrics([[tr("独立 NFT", "Distinct NFTs"), num(ownership.sample)],
        [tr("持有地址", "Holder addresses"), num(ownership.holders)],
        [tr("库存中的 NFT", "NFTs in inventory"), num(ownership.sampleInventory)],
        [tr("库存占比", "Share in inventory"), pct(ownership.sampleInventory/ownership.sample), tr("按当时持有量计算", "At the time shown above")],
        [tr("出库后又回到库存的比例", "Share returned after leaving inventory"), lifecycle.exits ? pct(lifecycle.returns/lifecycle.exits) : null, lifecycle.returns+" / "+lifecycle.exits+tr(" · 回库不一定是回购", " · Returns may have other causes")],
        [tr("兑换合约中的 NFT", "NFTs in the redemption contract"), num(ownership.sampleVault)],
        [tr("转出后销毁", "Burned after transfer"), num(lifecycle.burned)],
        [tr("其他地址持有", "Held elsewhere"), num(ownership.sample - lifecycle.burned - ownership.sampleInventory - ownership.sampleVault)]])
      + note(tr("库存以抽卡机指定的合约为准。其他地址可能属于玩家或托管方。", "Inventory uses the contract named by the pack machine. Other addresses may belong to players or custodians.")))
    + section(tr("各渠道每天新增和销毁的 NFT", "Daily NFT mints and burns across channels"),
      note(tr(`各渠道合计从 ${num(days[0].openSupply)} 枚变为 ${num(days.at(-1).closeSupply)} 枚。每天的变化等于新增减去销毁，按 UTC 统计。${inventory} 共 ${num(ownership.supply)} 枚。`,
        `Supply across channels went from ${num(days[0].openSupply)} to ${num(days.at(-1).closeSupply)}. Daily changes equal mints minus burns (UTC). At ${inventory}, supply stood at ${num(ownership.supply)}.`))
      + metrics([[tr("现有 NFT 总数","NFTs in circulation"),num(ownership.supply)],
        [tr("库存中的 NFT","NFTs in inventory"),num(ownership.inventory)],
        [tr("兑换合约中的 NFT","NFTs in the redemption contract"),num(ownership.vaultAssets)],
        [tr("其他地址持有","Held elsewhere"),num(ownership.supply-ownership.inventory-ownership.vaultAssets)],
        [tr("持有地址","Holder addresses"),num(ownership.sharedHolders)],
        [tr("这段时间新增","Minted in this period"),num(days.reduce((a,d)=>a+d.mint,0))],
        [tr("这段时间销毁","Burned in this period"),num(days.reduce((a,d)=>a+d.burn,0))]])
      + (flows?.unknownTop10 != null ? note(tr(
        `其他地址中，持有最多的十个地址共有 ${num(flows.unknownTop10)} 枚，其中 ${num(flows.codedTop10)} 枚在带有合约代码的地址。这段时间有 ${num(flows.sharedExits)} 枚不同的 NFT 出库，${num(flows.sharedReturns)} 枚又回到库存。回库不一定是回购。`,
        `The ten largest other addresses held ${num(flows.unknownTop10)} NFTs, including ${num(flows.codedTop10)} at addresses with contract code. Of ${num(flows.sharedExits)} distinct NFTs that left inventory, ${num(flows.sharedReturns)} came back. A return alone doesn’t prove a buyback.`)) : "")
      + paired(list(tr("新增发行", "Minted"), days, day => `<li class="rank-row daily-count"><span>${day.date}</span>${track(day.mint / Math.max(1, ...days.map(d => d.mint)))}<strong>${num(day.mint)}</strong></li>`),
        list(tr("销毁", "Burned"), days, day => `<li class="rank-row daily-count"><span>${day.date}</span>${track(day.burn / Math.max(1, ...days.map(d => d.burn)))}<strong>${num(day.burn)}</strong></li>`))
    )
    + section(tr("各渠道的实体卡兑换申请", "Physical card requests across channels"),
      note(tr("按每天申请兑换的 NFT 数量统计。当天转出的 NFT 可能来自更早的订单，链上记录不能证明实物已签收。",
        "Bars count NFTs submitted for redemption. Transfers may relate to older requests and don’t confirm physical delivery."))
      + chart(days.filter(d=>d.requests!=null).map(d=>[d.date,d.requests,tr("转出 ","transferred ")+num(d.dispatch)]))
      + metrics([[tr("申请兑换的 NFT","NFTs requested"),num(vault.requests),num(vault.requestTransactions)+tr(" 笔申请"," transactions")],
        [tr("已按订单转出","Transferred"),num(vault.matchedDispatch)],
        [tr("已取消","Canceled"),num(vault.matchedCancel)],
        [tr("尚未看到处理结果","Outcome unknown"),num(vault.pendingInWindow)],
        [tr("三个卡池的申请", "Requests from these packs"),num(lifecycle.requests),tr("已按订单转出 ", "Transferred: ")+num(lifecycle.dispatch)],
        [tr("兑换费用合计","Redemption fees"),num(Number(vault.feeWei)/1e18,2),"USDT"]]))
    + section(tr("各渠道的回购记录", "Buybacks across channels"),
      note(tr(`区块 ${num(buys.firstBlock)}–${num(buys.lastBlock)}。多个渠道共用付款合约，无法单独算出币安钱包的回购。`,
        `Blocks ${num(buys.firstBlock)}–${num(buys.lastBlock)}. Several channels share one payment contract, so we can’t isolate Binance Wallet buybacks.`))
      + metrics([[tr("回购笔数","Buyback payments"),num(buys.transactions)],
        [tr("回购金额","Amount paid out"),num(buys.milliUSDT/1000,3),"USDT"],
        [tr("涉及多个编号的交易","Payments with multiple IDs"),num(buys.multi)]]));
}

const selectedParam = params.get("set");
let selected = "all";
const draws = [10, 100].includes(Number(params.get("draws"))) ? Number(params.get("draws")) : 10;
const dex = Number(params.get("dex")) || null;
const valueMode = ["max", "median"].includes(params.get("value")) ? params.get("value") : "max";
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
  lastUpdate.textContent = (view === "global" ? tr("付款截至 ", "Paid through ") : tr("卡池记录 ", "Packs recorded ")) + lastUpdate.dateTime;
  const toggle = document.querySelector("#language");
  const otherLang = tr("en", "zh");
  toggle.href = "?" + new URLSearchParams({...Object.fromEntries(params), lang: otherLang}) + location.hash;
  toggle.lang = otherLang;
  toggle.textContent = tr("English", "中文");
  document.querySelector("#binance-footer").innerHTML = `<a href="${text(archive("home"))}">${tr("收藏档案", "Collection archive")}</a>
    <a href="./methodology.html">${tr("档案数据说明", "Archive guide")}</a>
    <a href="./BINANCE-METHODS.md">${tr("统计怎么算？", "How we count")}</a>
    <a href="${text(archive("archive"))}">${tr("下载历史数据", "Download archive data")}</a>
    <p>${tr("这是宝可梦玩家一起看卡、聊卡的非商业粉丝站，与 Pokémon、Nintendo、Binance Wallet 和 Renaiss 无官方关联。作品和商标归各自权利人所有。如需联系，请找", "A noncommercial fan site for Pokémon card collectors. Unaffiliated with Pokémon, Nintendo, Binance Wallet or Renaiss. Art and trademarks belong to their owners. Contact")}
    <a href="https://github.com/slowmoonship/pokemon-card-observatory" target="_blank" rel="noopener noreferrer">slowmoonship</a> · ${tr("呆河马和部分宝可梦为同人插画 · 图鉴素材","Fan art of Slowbro and friends · Pokédex art")}
    <a href="https://github.com/PokeAPI/sprites">PokéAPI / The Pokémon Company</a> · ${tr("点开卡图查看来源和画师","Open a card for its source and artist")} · TCGdex / Limitless / Pokémon TCG API / PennySleeve / DexiCards</p>`;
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
    main.textContent = tr("暂时读不到卡牌数据，请稍后刷新。", "We couldn’t load the cards. Please refresh in a moment.");
  });
}
