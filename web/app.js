import { collectionLink, loadCollection, renderCollection } from "./collection.js";
import { poster, posterOptions } from "./social.js";
import { profiles } from "./species.js";
import { illustrations } from "./illustrations.js";
import { datasets, saveLifecycleCsv } from "./datasets.js";
import { activityArchive, activityEconomics, activityHome, activityLife, activityMarket, cohortArchive, cohortEconomics, cohortHome, cohortLife, cohortSelector } from "./cohort.js";

const contractNames = ["overview", "daily_market_metrics", "machine_metrics", "latest_events",
  "species_market_metrics", "card_lifecycle_metrics", "data_status"];
const views = {
  home: ["Home", "首页", "home"],
  rankings: ["Pokédex", "宝可梦图鉴", "book"],
  pools: ["Historical pools", "历史卡池", "card"],
  market: ["Market notes", "市场观察", "chart"],
  gacha: ["Pack economics", "抽卡经济", "card"],
  lifecycle: ["Card journeys", "卡牌循环", "route"],
  archive: ["Data archive", "数据下载", "archive"],
};
const symbols = {
  home: '<path d="m3 10 9-7 9 7M5 9v11h14V9M10 20v-6h4v6"/>',
  chart: '<path d="M4 3v17h17M8 15v-3m5 3V8m5 7V5"/>',
  book: '<path d="M12 5v15M3 4h5a4 4 0 0 1 4 2 4 4 0 0 1 4-2h5v14h-5a4 4 0 0 0-4 2 4 4 0 0 0-4-2H3z"/>',
  card: '<rect x="6" y="2.5" width="12" height="19" rx="2"/><path d="M9 17h6m-3-11 2 3-2 3-2-3z"/>',
  route: '<circle cx="6" cy="5" r="2"/><circle cx="18" cy="19" r="2"/><path d="M6 7v7a5 5 0 0 0 5 5h5m-3-8 5-4 3 3m-3-3v7"/>',
  archive: '<path d="M4 8v12h16V8M3 4h18v4H3zm7 8h4"/>',
  payment: '<circle cx="12" cy="12" r="8"/><path d="M14.5 8.5H11a1.75 1.75 0 0 0 0 3.5h2a1.75 1.75 0 0 1 0 3.5H9.5M12 7v10"/>',
  buyback: '<path d="M9 7H4m0 0 3-3M4 7l3 3m-3 7h9a5 5 0 0 0 0-10h-2"/>',
  hold: '<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 2"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M5 16v4h14v-4"/>',
  leaf: '<path d="M4 20c4-7 8-9 12-11M5 16C4 8 10 4 20 4c0 8-4 15-13 14"/>',
};
const icon = (key) => `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">${symbols[key]}</svg>`;
const params = new URLSearchParams(location.search);
const collectionRoutes = ["habitat", "card", "pools"];
const requestedView = params.get("view");
const view = Object.hasOwn(views, requestedView) || collectionRoutes.includes(requestedView) ? requestedView : "home";
const languages = ["en", "zh"];
const storedLanguage = localStorage.getItem("pco-language");
let language = languages.find((lang) => lang === params.get("lang") || !params.has("lang") && lang === storedLanguage) || "en";
let filter = "all";
let collection;
let collectionFailed = false;
let archiveOnly = false;
let contracts;
let model;
let cohort = null;
let activity = null;
let selectedNft = "featured";
let loadFailed = false;
const main = document.querySelector("#main");
const dialog = document.querySelector("#export-dialog");
const t = (en, zh) => language === "zh" ? zh : en;
const st = (pair) => t(...pair);
const txt = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
const money = (atoms) => atoms == null ? "—" : (atoms / 1e6).toLocaleString(t("en-US", "zh-CN"), {
  maximumFractionDigits: 6,
});
const signed = (atoms) => atoms > 0 ? "+" + money(atoms) : money(atoms);
const instant = (value) => new Date(typeof value === "number" ? value * 1000 : value).toISOString();
const utc = (value, seconds = false) => value ? instant(value).slice(0, seconds ? 19 : 16).replace("T", " ") + " UTC" : "—";
const time = (value, seconds) => value ? `<time datetime="${instant(value)}">${utc(value, seconds)}</time>` : "—";
const detailUrl = (signature) => `https://explorer.solana.com/tx/${encodeURIComponent(signature)}`;
const external = (href, label) => `<a href="${href}" target="_blank" rel="noopener noreferrer">${txt(label)} ↗</a>`;
const explorer = (signature, label) => external(detailUrl(signature), label);
const url = (next) => `?view=${next}&amp;lang=${language}`;
const role = (kind) => ({
  payment: t("Opening payment", "开包付款"),
  award: t("Card issued", "卡牌发出"),
  buyback: t("Buyback settled", "回购到账"),
  hold: t("Player holding interval", "玩家持有"),
})[kind];
const eventSymbol = (kind) => `<span class="event-icon ${kind}">${icon(kind === "award" ? "card" : kind)}</span>`;
const shareButton = () => `<button type="button" class="button" data-export>${icon("download")}${t("Export PNG", "导出 PNG")}</button>`;
const badge = (key, label) => `<span class="eyebrow">${icon(key)}${txt(label)}</span>`;
const title = (theme, scene, key, label, name, description) => `<section class="banner ${theme}">
  <div class="banner-copy">${badge(key, label)}<h1>${txt(name)}</h1><p>${txt(description)}</p></div>
  ${illustrations[scene] ? `<figure class="banner-media">${art(scene, theme === "home")}</figure>` : ""}
</section>`;
const note = (label) => `<p class="note">${txt(label)}</p>`;
const empty = (label) => `<div class="empty">${art("fishing")}${txt(label)}</div>`;
const stat = (name, value, unit = "") => `<div class="stat"><small>${txt(name)}</small><b>${txt(value)}</b>${unit ? `<small>${txt(unit)}</small>` : ""}</div>`;
const heading = (label, detail, share = false) => `<div class="heading"><div><h2>${txt(label)}</h2>${detail ? `<p>${txt(detail)}</p>` : ""}</div>${share ? shareButton() : ""}</div>`;

function art(scene, eager = false) {
  const source = illustrations[scene];
  return source ? `<img class="illustration" src="./assets/${txt(source)}" alt="" ${eager ? 'fetchpriority="high"' : 'loading="lazy"'} decoding="async">` : "";
}

function duration(seconds) {
  if (seconds == null) return "—";
  const parts = [];
  for (const [span, en, zh] of [[86400, "d", "天"], [3600, "h", "小时"], [60, "min", "分"], [1, "s", "秒"]]) {
    const value = Math.floor(seconds / span);
    if (value || span === 1 && !parts.length) parts.push(t(`${value} ${en}`, `${value} ${zh}`));
    seconds %= span;
  }
  return parts.join(" ");
}

function status() {
  const state = model.data_status;
  const checked = state.recent_collection_time;
  const lag = checked ? Math.max(0, Math.floor((Date.now() - Date.parse(checked)) / 60000)) : null;
  const stale = state.health === "retained" || lag !== null && lag > 45;
  const label = stale ? t("Update delayed · Slowbro is sorting the latest notes", "更新延迟 · 呆河马还在整理最新数据") :
    checked ? t("The lab is observing", "研究所正在持续观察") : t("Verified historical archive", "已核验的历史档案");
  const reason = state.health === "retained" ? t("The latest source check failed. Showing the last verified observations.", "最近一次来源检查失败，当前显示最近一次已核验的观察结果。") :
    stale ? t("The last successful check was more than 45 minutes ago.", "距上次成功检查已超过 45 分钟。") :
    checked ? t("The source check and the most recent verified event are tracked separately.", "来源检查和最近一次已核验事件分别计时。") :
    t("This snapshot contains the verified historical archive.", "此快照包含已核验的历史档案。");
  return `<details class="statusbar"><summary>
    <span class="status-label ${stale ? "stale" : ""}" data-health>${txt(label)}</span>
    <span>${t("Last successful check", "最近成功检查")} · ${time(checked)}</span>
  </summary><div class="status-expanded">${stale ? art("sleep") : ""}
    <div><p>${txt(reason)}</p>
    <p>${t("Evidence window · one tracked NFT", "证据窗口 · 单枚追踪 NFT")} · ${time(state.observed_from)} → ${time(state.recent_valid_data_time)}</p>
    <p>${t("Last attempt", "最近检查尝试")} · ${time(state.last_attempt)} · ${t("Snapshot built", "快照生成")} · ${time(contracts.data_status.generated_at)}</p>
    </div></div></details>`;
}

function chart(rows, description, color = "", unit = "", reference = 0, scale = 1) {
  if (!rows.length) return empty(t("No verified observations yet.", "暂无已核验观察记录。"));
  const max = Math.max(...rows.map((row) => Math.abs(row.value)), reference, scale);
  return `<div class="data-chart" role="img" aria-label="${txt(`${description}. ${rows.map((r) => `${r.label}: ${r.display ?? r.value}${unit}`).join(", ")}`)}">
    ${rows.map((row) => `<div class="bar-row"><span>${txt(row.label)}</span>
    <div class="bar-track ${color}" ${reference ? `style="--reference: ${100 * reference / max}%"` : ""}><i class="${row.value < 0 ? "negative" : ""}" style="width:${100 * Math.abs(row.value) / max}%"></i></div>
    <b>${txt(row.display ?? row.value)}${txt(unit)}</b></div>`).join("")}</div>`;
}

function events(limit) {
  const rows = model.latest_events.slice(0, limit);
  return rows.length ? `<ul class="events">${rows.map((event) => `<li>${eventSymbol(event.kind)}
    <span><b>${role(event.kind)}</b>${time(event.timestamp)}</span>${explorer(event.signature, t("Verify", "核验"))}</li>`).join("")}</ul>` :
    empty(t("No verified events yet.", "暂无已核验事件。"));
}

function viewApi() {
  return {
    t, txt, stat, heading, note, chart, time, money, icon, url, external, status, title, badge, language, utc,
    mintLink: (mint) => external(`https://explorer.solana.com/address/${encodeURIComponent(mint)}`, `${mint.slice(0, 9)}…${mint.slice(-5)}`),
  };
}

function collectionHome() {
  if (!collection) return "";
  const focus = collection.catalogue.species.filter(({id}) => id !== 80);
  return `${title("home", "pond", "book", t("Slowbro’s Card Lab", "呆河马的卡牌研究所"),
    t("Pokémon card collection archive", "宝可梦卡牌收藏档案"),
    t("Start with a Pokémon. Compare its card versions and discover where they appeared.",
      "从喜欢的宝可梦出发，认识不同卡牌版本，看看它们曾在哪些卡池出现。"))}
    <div class="section collection-grid">${focus.map(({id,names}) => `<a class="collection-feature panel"
      href="${collectionLink("habitat", language, {dex:id})}">
      <span class="collection-index">#${String(id).padStart(3, "0")}</span>
      <strong>${txt(st(names))}</strong><span aria-hidden="true"> →</span></a>`).join("")}</div>
    <div class="labels section"><a class="button primary" href="${url("rankings")}">${t("Open Pokédex", "翻开图鉴")}</a>
      <a class="button" href="${url("pools")}">${t("Browse historical pools", "浏览历史卡池")}</a>
      <a class="button" href="${collectionLink("habitat", language, {dex:80})}">${t("Slowbro’s record", "呆河马档案")}</a></div>`;
}

function home(includeBanner = true) {
  const api = viewApi();
  if (!includeBanner) api.title = () => "";
  if (cohort) return cohortHome(api, model, cohort) + activityHome(api, activity);
  const overview = model.overview;
  const latest = model.card_lifecycle_metrics.cycles.at(-1);
  return `${api.title("home", "pond", "leaf", t("A SlowMoonShip field station", "SlowMoonShip 的卡牌观察站"),
    t("Slowbro’s Card Lab", "呆河马的卡牌研究所"),
    t("A little field station for Pokémon cards. Browse the Pokédex, open the research notebook, and follow a card on its travels.", "欢迎来到宝可梦卡牌观察站。翻开图鉴，读读研究手记，一起追踪一张卡牌的旅程。"))}
  ${status()}
  <div class="home-grid">
    <section class="panel feature">
      ${badge("book", t("Research finding", "今日研究发现"))}
      ${heading(t(`One NFT, ${overview.cycles} verified journeys`, `同一枚 NFT，${overview.cycles} 轮已核验循环`),
        t("The same tracked NFT was issued and bought back repeatedly. One specimen, one partial history.",
          "同一枚追踪 NFT 被反复发出并回购。以下数据仅覆盖这枚 NFT 的部分历史。"), true)}
      <div class="stat-grid">
        ${stat(t("Verified cycles", "已核验循环"), overview.cycles)}
        ${stat(t("Linked payments", "累计关联付款"), money(overview.paid_atoms), "USDC")}
        ${stat(t("Buyback payouts", "累计回购到账"), money(overview.recovered_atoms), "USDC")}
        ${stat(t("Last hold", "最近一次持有"), latest ? duration(latest.buyback.timestamp - latest.award.timestamp) : "—")}
      </div>
      <a class="feature-link" href="${url("lifecycle")}">${icon("route")}${t("Read the card’s travel journal", "翻阅卡牌旅行日志")} →</a>
    </section>
    <section class="panel"><h3>${t("Latest verified events", "最新已核验事件")}</h3>
      <p class="sub">${t("One tracked specimen · finalized Solana records", "单枚追踪样本 · Solana 已最终确认")}</p>${events(3)}</section>
  </div>
  <div class="section grid">
    <section class="panel">${heading(t("Market notes", "市场观察"), t("Observed activity and opening prices for this specimen.", "查看追踪样本的活动和开包金额。"))}
      <a class="feature-link" href="${url("market")}">${icon("chart")}${t("Browse observations", "查看观察记录")} →</a></section>
    <section class="panel">${heading(t("Browse the Pokédex", "翻阅宝可梦图鉴"), t("Compare the Eevee family and browse the focus species.", "比较伊布家族，浏览重点研究物种。"))}
      <a class="feature-link" href="${url("rankings")}">${icon("book")}${t("Open the registry", "打开图鉴")} →</a></section>
  </div>`;
}

function market() {
  const snapshot = model.data_status;
  const hourly = new Map();
  for (const cycle of model.card_lifecycle_metrics.cycles) {
    const hour = instant(cycle.award.timestamp).slice(0, 13);
    hourly.set(hour, (hourly.get(hour) || 0) + 1);
  }
  const recentHours = [...hourly].sort().slice(-6).map(([hour, value]) => ({
    label: hour.slice(5).replace("T", " ") + ":00", value,
  }));
  const daily = model.daily_market_metrics.map((row) => ({label: row.date, value: row.cycles}));
  return `${title("", "desk", "chart", t("Observation notebook", "观察手记"), t("Market notes", "市场观察"),
    t("A record of observed activity and verified events for the tracked specimen.", "记录持续观察样本的活动与已核验事件。"))}
    ${status()}
    ${cohort ? note(t("This page follows the continuously updated single-NFT case. The frozen 50-NFT sample is a separate notebook and is not market volume.",
      "这一页只跟踪持续更新的那枚 NFT。冻结的 50 枚研究样本记在另一本笔记里，这里的数字不是整个市场的交易量。")) : ""}
    <section class="section panel">${heading(t("Activity by UTC day", "按 UTC 日观察的活动"),
      t("Matched awards for one tracked NFT. The chart shows days with observations.", "统计单枚追踪 NFT 的已配对发卡，仅显示有观测的日期。"), true)}
      ${chart(daily, t("Daily observed awards", "每日已观察发卡"))}
      ${note(t(`Evidence window ${utc(snapshot.observed_from)} → ${utc(snapshot.recent_valid_data_time)}.`,
        `证据窗口为 ${utc(snapshot.observed_from)} 至 ${utc(snapshot.recent_valid_data_time)}。`))}
    </section>
    <div class="section grid">
      <section class="panel"><h3>${t("Opening price tiers", "开包金额档位")}</h3>
        ${chart(priceRows(), t("Matched cycles by opening payment", "按开包付款统计循环数"))}
        <h3 class="section">${t("Recent observed hours · UTC", "近期有观测的时段 · UTC")}</h3>
        <p class="sub">${t("Most recent six hours with a matched award.", "最近六个有已配对发卡的小时。")}</p>
        ${chart(recentHours, t("Observed awards by UTC hour", "按 UTC 小时统计的已观察发卡"), "blue")}
      </section>
      <section class="panel"><h3>${t("Latest verified events", "最新已核验事件")}</h3>${events(5)}</section>
    </div>
    ${activityMarket(viewApi(), activity)}
    ${note(t("Platform-wide volume, winners, and inventory are outside the monitored scope.", "全平台交易量、获奖及库存情况超出本研究的监测范围。"))}`;
}

const typeNames = {
  normal: ["Normal", "一般"], flying: ["Flying", "飞行"], poison: ["Poison", "毒"],
  ground: ["Ground", "地面"], ghost: ["Ghost", "幽灵"], fire: ["Fire", "火"],
  water: ["Water", "水"], grass: ["Grass", "草"], electric: ["Electric", "电"],
  psychic: ["Psychic", "超能力"], ice: ["Ice", "冰"], dragon: ["Dragon", "龙"],
  dark: ["Dark", "恶"], fairy: ["Fairy", "妖精"],
};
const groupNames = {ordinary: ["Ordinary", "普通"], legendary: ["Legendary", "传说"], mythical: ["Mythical", "幻之"]};
const gen = (row) => t("Gen. ", "第 ") + row.generation.split("-").at(-1).toUpperCase() + t("", " 世代");

function speciesCard(row) {
  const [ja, ...types] = profiles[row.id] || [];
  const profile = collection?.catalogue.species.find(({id}) => id === row.id);
  const name = txt(t(row.en, row.zh));
  const label = profile ? t("Card collection archive", "卡牌收藏档案") : t("Research pending", "待研究");
  return `<article class="specimen ${types.length ? "type-" + types[0] : ""}">
    <img class="species-art" src="./assets/species/${row.id}.webp" alt="${txt(t(row.en, row.zh))}">
    <span class="number">#${String(row.id).padStart(3, "0")} · ${txt(gen(row))}</span>
    <h3>${profile ? `<a href="${collectionLink("habitat",language,{dex:row.id})}">${name}</a>` : name}</h3>
    <p class="collection-species-status">${label}</p>
    <p>${txt(t(row.zh, row.en))}${ja ? ` · <span lang="ja">${txt(ja)}</span>` : ""}</p>
    <div class="tags">${types.map((key) => `<span class="tag type-${key}">${st(typeNames[key])}</span>`).join("")}
    <span class="tag">${st(groupNames[row.group])}</span></div></article>`;
}

function rankings() {
  const rows = model.species_market_metrics.registry;
  const count = (predicate) => rows.filter(predicate).length;
  const isInitial = (row) => row.generation === "generation-i";
  const family = rows.filter((row) => row.eevee_family);
  const filters = [
    ["all", t("All species", "全部物种"), () => true],
    ["family", t("Eevee family", "伊布家族"), (row) => row.eevee_family],
    ["initial", t("Generation I", "初代"), isInitial],
    ["legendary", t("Legendary", "传说"), (row) => row.group === "legendary"],
    ["mythical", t("Mythical", "幻之"), (row) => row.group === "mythical"],
  ];
  const chosen = rows.filter(filters.find(([key]) => key === filter)[2]);
  return `${title("dex", "album", "book", t("The lab’s species registry", "研究所物种档案"), t("Pokémon Pokédex", "宝可梦图鉴"),
    t(`A field guide to ${rows.length} focus species, including the Eevee family.`, `翻阅 ${rows.length} 种重点研究物种的档案，包括伊布家族。`))}
    ${status()}
    <section class="panel dex-panel">${heading(t("Field guide", "物种档案"), t("Names and types from PokéAPI. Portraits are original fan illustrations.", "名称和属性来自 PokéAPI。头像是为本站绘制的原创粉丝插画。"), true)}
      <div class="labels">${filters.map(([key, label]) => `<button type="button" class="button" data-filter="${key}" aria-pressed="${filter === key}">${label}</button>`).join("")}</div>
      <p class="sub" aria-live="polite">${t(`${chosen.length} species`, `${chosen.length} 种物种`)}</p>
      <div class="species section">${chosen.map(speciesCard).join("")}</div>
      ${collection && ["all", "initial"].includes(filter) ? `<div class="labels section"><a class="button" href="${collectionLink("habitat", language, {dex:80})}">${t("Slowbro’s record", "呆河马档案")}</a></div>` : ""}
    </section>
    <section class="section panel">${heading(t("Eevee family study", "伊布家族专题"),
      t("Compare Eevee and its eight evolutions by type and generation.", "并列比较伊布及八种进化型的属性和世代。"))}
      <div class="species">${family.map(speciesCard).join("")}</div></section>
    <div class="section grid">
      <section class="panel"><h3>${t("Generation coverage", "世代覆盖")}</h3>
        ${chart([{label: t("Generation I", "初代"), value: count(isInitial)}, {label: t("Later generations", "其他世代"), value: count((r) => !isInitial(r))}], t("Registry by generation", "名录世代分布"))}
      </section>
      <section class="panel"><h3>${t("Research groups", "研究分组")}</h3>
        ${chart(Object.entries(groupNames).map(([key, names]) => ({label: st(names), value: count((r) => r.group === key)})), t("Registry by group", "名录物种分类"), "blue")}
      </section>
    </div>
    <div class="section">${empty(t("Verified card counts, market rankings and prices are unavailable. They require publishable card-to-species evidence.",
      "已核验卡牌数量、市场排名和价格暂缺，需等到卡牌与物种的映射证据具备公开条件。"))}</div>`;
}

function priceRows() {
  return model.machine_metrics.map((row) => ({label: money(row.price_atoms) + " USDC", value: row.cycles}));
}

function economics() {
  const sample = cohort ? cohortEconomics(viewApi(), cohort) : "";
  const life = model.card_lifecycle_metrics;
  const direct = life.cycles.flatMap((row, index) => row.payment.funding === "direct" ? [{row, index}] : []);
  const paid = direct.reduce((sum, {row}) => sum + row.payment.atoms, 0);
  const recovered = direct.reduce((sum, {row}) => sum + row.buyback.atoms, 0);
  const pct = (value) => Number((value * 100).toFixed(1));
  const ratios = direct.map(({row, index}) => ({
    label: t("Cycle ", "循环 ") + (index + 1), value: pct(row.buyback.atoms / row.payment.atoms),
  }));
  const diffs = direct.map(({row, index}) => {
    const delta = row.buyback.atoms - row.payment.atoms;
    return {label: t("Cycle ", "循环 ") + (index + 1), value: delta, display: signed(delta)};
  });
  const atBreakEven = direct.filter(({row}) => row.buyback.atoms >= row.payment.atoms).length;
  return `${title("economy", "desk", "card", t("Card collection notebook", "卡牌收藏笔记"), t("Pack economics", "抽卡经济"),
    t("Follow opening payments and settled buybacks. The fifty-NFT sample is separate from the original card.", "查看开包付款和已结算回购。五十枚样本与原来的那张卡分开计算。"))}
    ${status()}
    ${sample}
    ${cohort ? heading(t("Featured single NFT", "特色案例 · 原单枚 NFT"), t("The figures below still describe only the original tracked NFT.", "下面的图仍然只描述原来那枚追踪 NFT。")) : ""}
    <section class="panel">${heading(t("Confirmed cash recovery", "已确认现金回收"),
      t("Direct payments only. Values are before fees.", "只统计直接支付，金额未扣除费用。"), true)}
      <div class="stat-grid">${stat(t("Direct samples", "直接支付样本"), direct.length, t(`of ${life.cycles.length} matched cycles`, `共 ${life.cycles.length} 轮已配对`))}
      ${stat(t("Cash recovery", "现金回收率"), paid ? pct(recovered / paid) + "%" : "—", t("Total payout / total payment", "回购到账合计 ÷ 付款合计"))}
      ${stat(t("Realized cash difference", "已实现现金差额"), paid ? signed(recovered - paid) : "—", "USDC")}
      ${stat(t("At or above break-even", "样本达到回本"), direct.length ? `${atBreakEven} / ${direct.length}` : "—", t("Observed direct cycles", "已观察的直接支付循环"))}</div>
      <div class="cash-legend"><div><b>${t("Settled buyback", "已结算回购")}</b>${t("USDC amount confirmed in the verified transfer.", "根据已核验转账记录取得的 USDC 金额。")}</div>
      <div><b>${t("Reference valuation · unavailable", "参考估值 · 暂缺")}</b>${t("A valuation would describe an estimate. Publication clearance is pending.", "参考估值反映估算，来源仍待确认发布权限。")}</div></div>
    </section>
    <div class="section grid">
      <section class="panel"><h3>${t("Opening price tiers", "开包金额档位")}</h3><p class="sub">${t("Matched cycle counts include routed payments.", "已配对循环数包含中转入金。")}</p>
        ${chart(priceRows(), t("Matched cycles by opening payment", "按开包付款统计循环数"))}</section>
      <section class="panel"><h3>${t("Cash recovery by cycle", "逐轮现金回收率")}</h3>
        <p class="sub">${t("Marked line at 100% · settled payout / direct payment", "标线为 100% · 回购到账 ÷ 直接付款")}</p>
        ${chart(ratios, t("Direct cash recovery", "直接现金回收"), "blue", "%", 100)}</section>
    </div>
    <section class="section panel"><h3>${t("Realized difference · USDC", "已实现差额 · USDC")}</h3>
      <p class="sub">${t("Buyback payout minus direct payment. Bar length shows the size of each difference.", "回购到账减去直接付款。条形长度表示差额大小，标签保留正负号。")}</p>
      ${chart(diffs, t("Realized USDC difference", "已实现 USDC 差额"), "pink")}
      ${note(t("Population break-even probability is unavailable. Matched cycles come from one tracked NFT and are a non-random sample.",
        "总体回本概率暂缺。已配对循环来自同一枚追踪 NFT，样本未经随机抽取。"))}</section>
    ${activityEconomics(viewApi(), activity)}`;
}

function lifecycleNode(kind, data, extra = "") {
  const amount = data.atoms == null ? "" : `<small>${money(data.atoms)} USDC</small>`;
  return `<details class="node"><summary>${eventSymbol(kind)}<b>${role(kind)}</b>${amount}</summary>
    <div class="node-body">${time(data.timestamp, true)}
    ${extra ? `<span>${txt(extra)}</span>` : ""}
    <code>${txt(data.signature)}</code>${explorer(data.signature, t("Verify on Solana", "在 Solana 上核验"))}</div></details>`;
}

function lifecycle() {
  const picked = activityLife(activity, selectedNft) || cohortLife(cohort, selectedNft);
  const life = picked || model.card_lifecycle_metrics;
  const archive = new Set(life.archive_awards || []);
  const cycles = life.cycles.map((cycle, index) => ({cycle, index}))
    .filter(({cycle}) => picked || !archiveOnly || archive.has(cycle.award.signature));
  return `${title("", "desk", "route", t("A specimen’s travel journal", "一张卡牌的旅行日志"), t("Card journeys", "卡牌循环"),
    t("Follow one tracked NFT through verified payments, awards, and returns.", "沿着已核验的付款、发卡与回购记录，追踪同一枚 NFT 的往返旅程。"))}
    ${status()}
    <div class="journal">
      <aside class="panel journal-aside">
        <h2>${t("Field summary", "旅程概况")}</h2>
        <div class="stat-grid">
          ${stat(t("Matched cycles", "已配对循环"), life.cycles.length)}
          ${stat(t("Coverage", "证据覆盖"), t("Partial", "部分"))}
          ${stat(t("Opening payments", "累计开包付款"), money(life.paid_atoms), "USDC")}
          ${stat(t("Buyback payouts", "累计回购到账"), money(life.recovered_atoms), "USDC")}
        </div>
        ${note(t("Amounts include routed funding. Gaps measure time between recorded events. Inventory movements require separate evidence.",
          "合计金额包含中转入金。间隔按两笔已记录事件计算，库存变动需有独立证据。"))}
        <p class="sub">${t("Tracked mint", "追踪 mint")} · ${external(`https://explorer.solana.com/address/${encodeURIComponent(life.mint)}`, `${life.mint.slice(0, 9)}…${life.mint.slice(-5)}`)}</p>
        ${picked ? "" : shareButton()}
      </aside>
      <section>
        ${heading(t("Verified travel log", "已核验旅行记录"), t("Open a node to see its timestamp and transaction proof.", "展开节点可查看 UTC 时间与链上交易证据。"))}
        ${cohort ? cohortSelector(viewApi(), cohort, selectedNft, activity) : ""}
        ${picked?.window ? note(t("This journal is one 15-minute account window. The species is not identified. It is not part of the frozen 50-NFT sample.",
          "这本笔记来自 15 分钟账户窗口。物种尚未确定。它不属于冻结的 50 枚样本。")) : ""}
        ${picked && !picked.window ? note(picked.truncated_page
          ? t("This journal is one 12-signature page. Earlier history can be missing.", "这份记录只有最近 12 条签名。更早的历史可能不在页内。")
          : t("This journal uses the same page rule as the rest of the fifty-NFT sample.", "这份记录使用与另外 49 枚相同的签名页规则。")) : ""}
        ${picked ? "" : `<div class="labels" aria-label="${t("Select travel log scope", "选择旅行记录范围")}">
          <button type="button" class="button" data-archive="all" aria-pressed="${!archiveOnly}">${t("All verified cycles", "所有已核验循环")}</button>
          <button type="button" class="button" data-archive="seed" aria-pressed="${archiveOnly}">${t("Original five cycles", "最初五轮")}</button>
        </div>`}
        ${life.cycles.length ? "" : empty(t("No matched cycle was found in this signature page.", "这页签名里没有配到完整循环。"))}
        <ol class="timeline">${cycles.map(({cycle, index}, position) => {
          const next = cycles[position + 1];
          const holding = duration(cycle.buyback.timestamp - cycle.award.timestamp);
          const wait = next && next.index === index + 1 && next.cycle.award.timestamp >= cycle.buyback.timestamp ?
            duration(next.cycle.award.timestamp - cycle.buyback.timestamp) : "";
          return `<li class="round"><article class="panel">
            <div class="round-title"><h3>${t("Cycle ", "循环 ")}${index + 1}</h3>${time(cycle.award.timestamp, true)}</div>
            ${lifecycleNode("payment", cycle.payment, cycle.payment.funding === "routed" ? t("Routed funding", "中转入金") : t("Direct funding", "直接支付"))}
            ${lifecycleNode("award", cycle.award)}
            <details class="node"><summary>${eventSymbol("hold")}<b>${role("hold")}</b><small>${holding}</small></summary>
              <div class="node-body"><span>${t("Measured from the award to its matching buyback.", "按发卡至对应回购的时间差计算。")}</span>
              <span>${time(cycle.award.timestamp, true)} → ${time(cycle.buyback.timestamp, true)}</span></div></details>
            ${lifecycleNode("buyback", cycle.buyback, wait ? t(`To next observed award: ${wait}`, `至下一次观察到的发卡：${wait}`) : "")}
            ${wait ? `<span class="gap-note">${t("To next observed award", "距下一次观察到的发卡")} · ${wait}</span>` : ""}
          </article></li>`;
        }).join("")}</ol>
      </section>
    </div>`;
}

function downloads() {
  const source = "https://github.com/slowmoonship/pokemon-card-observatory";
  const docs = "./methodology.html";
  return `${title("archive", "archive", "archive", t("The lab’s public collections", "研究所公开资料"), t("Data archive", "数据档案室"),
    t("Browse evidence, reference records, and methods cleared for this public release.", "查阅已审核公开的研究证据、参考名录及统计方法。"))}
    ${status()}
    <section>${heading(t("Dataset catalog", "数据集目录"), t("Times are in UTC. Each entry states its coverage and publication basis.", "时间均为 UTC。每项数据都列有覆盖范围和公开依据。"))}
    <div class="catalog">${datasets.map((dataset) => {
      const contract = contracts[dataset.key];
      const metadata = dataset.columns.map(([label, value]) => [st(label), value(contract, t, utc)]);
      return `<article class="panel dataset">
        <div class="heading"><h3>${st(dataset.title)}</h3><span class="tag">${t("Available", "已公开")}</span></div>
        <p class="sub">${st(dataset.description)}</p>
        <dl class="metadata">${metadata.map(([label, value]) => `<dt>${txt(label)}</dt><dd>${txt(value)}</dd>`).join("")}</dl>
        <div class="actions">
          <a class="button" href="./data/${dataset.key}.json" download>${icon("download")}JSON</a>
          ${dataset.csv ? `<button type="button" class="button" data-csv>${icon("download")}CSV</button>` : ""}
          ${external(docs + dataset.docs, t("Data dictionary", "数据字典"))}
          ${dataset.key === "species_market_metrics" ? `<a href="./POKEAPI-LICENSE.md">${t("License notice", "许可声明")}</a>` : ""}
          ${external(source, t("Source code", "源代码"))}
        </div></article>`;
    }).join("")}</div></section>
    <section class="section panel"><h2>${t("Publication status", "公开状态")}</h2>
      <dl class="metadata">
        <dt>Parquet / Notebook</dt><dd>${cohort ? t("The reviewed 50-NFT tables include Parquet. The seven live JSON contracts above stay separate.", "已审核的 50 枚样本表包含 Parquet。上面七份实时 JSON 仍单独发布。") : t("Pending preparation and review.", "待制作与审核。")}</dd>
        <dt>${t("Vendor data", "供应商数据")}</dt><dd>${t("Restricted. Vendor records, estimates, and third-party card images are withheld.", "受限。供应商记录、估值与第三方卡图暂不公开。")}</dd>
        <dt>${t("Species metrics", "物种市场指标")}</dt><dd>${t("Pending publishable card-to-species evidence.", "等待具备公开资格的卡牌与物种映射证据。")}</dd>
      </dl>
      ${note(t("The public evidence covers a bounded sample. Check the methodology before reusing it.",
        "公开证据只覆盖限定样本，复用前请查阅统计口径。"))}
    </section>
    ${cohort ? cohortArchive(viewApi(), cohort) : ""}
    ${activityArchive(viewApi(), activity)}`;
}

function openExport() {
  const defaults = {home: "finding", market: "daily", rankings: filter === "family" ? "family" : "species",
    gacha: "recovery", lifecycle: "lifecycle"};
  dialog.innerHTML = `<div class="heading"><h2 id="export-title">${t("Export a research graphic", "导出研究图片")}</h2>
    <form method="dialog"><button class="button" aria-label="${t("Close", "关闭")}">×</button></form></div>
    <label>${t("Graphic", "图表")}<select id="poster-kind">${posterOptions.map(([key, en, zh]) =>
      `<option value="${key}">${t(en, zh)}</option>`).join("")}</select></label>
    <label>${t("Aspect ratio", "尺寸比例")}<select id="poster-ratio"><option>4:5</option><option>16:9</option><option>1:1</option></select></label>
    <img class="poster-preview" alt="${t("Research graphic preview", "研究图片预览")}" hidden>
    <p role="status" id="poster-status"></p><a id="save-poster" class="button primary" download hidden>${t("Download PNG", "下载 PNG")}</a>`;
  const select = dialog.querySelector("#poster-kind");
  select.value = defaults[view];
  const ratio = dialog.querySelector("#poster-ratio");
  const preview = dialog.querySelector("img");
  const save = dialog.querySelector("#save-poster");
  const message = dialog.querySelector("#poster-status");
  let revision = 0;
  const update = async () => {
    const current = ++revision;
    save.hidden = true;
    preview.hidden = true;
    message.textContent = t("Preparing PNG…", "正在生成 PNG…");
    try {
      const category = select.value;
      const dimensions = ratio.value;
      const image = await poster(contracts, category, dimensions, language, illustrations, view === "lifecycle" && archiveOnly);
      if (current !== revision || !dialog.open) return;
      preview.src = save.href = image;
      save.download = `pco-${category}-${dimensions.replace(":", "x")}.png`;
      preview.hidden = save.hidden = true;
      await preview.decode();
      if (current !== revision || !dialog.open) return;
      preview.hidden = save.hidden = false;
      message.textContent = "";
    } catch (error) {
      if (current === revision) message.textContent = t("PNG export failed. Choose a format to retry.", "PNG 导出失败，请重新选择格式。");
      console.error(error);
    }
  };
  dialog.onchange = update;
  dialog.showModal();
  update();
}

function render() {
  document.documentElement.lang = t("en", "zh-Hans");
  document.title = t("Pokémon Card Observatory | SlowMoonShip", "宝可梦卡牌观察站 | SlowMoonShip");
  document.querySelector(".brand").href = url("home").replaceAll("&amp;", "&");
  document.querySelector(".skip").textContent = t("Skip to content", "跳至主要内容");
  const nav = document.querySelector("#nav");
  nav.setAttribute("aria-label", t("Main navigation", "主导航"));
  nav.innerHTML = Object.entries(views).map(([key, [en, zh]]) =>
    `<a href="${url(key)}" ${key === (["habitat","card"].includes(view) ? "rankings" : view) ? 'aria-current="page"' : ""}>${t(en, zh)}</a>`).join("");
  document.querySelector("#lang").textContent = t("中文", "English");
  document.querySelector("#footer").innerHTML = `<strong>SlowMoonShip</strong>
    <p>${t("An unofficial, noncommercial fan research project. Pokémon and related marks belong to Nintendo, The Pokémon Company, Creatures, and GAME FREAK.", "非官方、非商业的爱好者研究项目。Pokémon 及相关标识归 Nintendo、The Pokémon Company、Creatures 与 GAME FREAK 所有。")}</p>
    <p>${t("Slowbro and the species portraits are original fan illustrations made for this station, not official artwork.", "呆河马和物种头像是为本站绘制的原创粉丝插画，不是官方美术。")}</p>
    <p><a href="./methodology.html">${t("Methods and limits", "方法与边界")}</a>
    · <a href="./data/data_status.json">${t("Data status", "数据状态")}</a></p>`;
  if (collectionRoutes.includes(view)) {
    main.innerHTML = collection ? renderCollection(viewApi(), collection, view, params) :
      `<p class="panel" role="${collectionFailed ? "alert" : "status"}">${collectionFailed ?
        t("Collection archive unavailable.", "暂时无法读取收藏档案。") :
        t("Opening the collection archive…", "正在打开收藏档案…")}</p>`;
  } else if (view === "home" && collection) {
    const earlier = model && !loadFailed ? `<section class="section collection-legacy" aria-label="${t("Earlier research journals", "既有研究手记")}">${home(false)}</section>` : "";
    main.innerHTML = collectionHome() + earlier;
  } else if (model && !loadFailed) {
    main.innerHTML = {home, market, rankings, gacha: economics, lifecycle, archive: downloads}[view]();
  } else {
    main.innerHTML = `<div class="panel" role="${loadFailed ? "alert" : "status"}">${art("fishing")}${loadFailed ?
      t("The verified snapshot could not be loaded. Refresh to try again.", "暂时无法读取已核验快照。请刷新重试。") :
      t("Loading verified observations…", "正在读取已核验观察记录…")}</div>`;
  }
}

document.querySelector("#lang").addEventListener("click", () => {
  language = t("zh", "en");
  localStorage.setItem("pco-language", language);
  params.set("view", view);
  params.set("lang", language);
  history.replaceState(null, "", `?${params}`);
  render();
});
main.addEventListener("change", (event) => {
  if (!event.target.matches("[data-nft]")) return;
  selectedNft = event.target.value;
  render();
  const picker = main.querySelector("[data-nft]");
  if (picker) picker.focus();
});
main.addEventListener("click", (event) => {
  if (event.target.closest("[data-export]") && model) openExport();
  if (event.target.closest("[data-csv]")) saveLifecycleCsv(model.card_lifecycle_metrics);
  const archiveOption = event.target.closest("[data-archive]");
  if (archiveOption) {
    archiveOnly = archiveOption.dataset.archive === "seed";
    render();
    main.querySelector(`[data-archive="${archiveOption.dataset.archive}"]`).focus();
  }
  const option = event.target.closest("[data-filter]");
  if (option) {
    filter = option.dataset.filter;
    render();
    main.querySelector(`[data-filter="${filter}"]`).focus();
  }
});
render();
loadCollection().then((value) => {
  collection = value;
  if (["home", "rankings", ...collectionRoutes].includes(view)) render();
}).catch((error) => {
  collectionFailed = true;
  console.error("Collection catalogue unavailable", error);
  if (collectionRoutes.includes(view)) render();
});
try {
  const entries = await Promise.all(contractNames.map(async (name) => {
    const response = await fetch(`./data/${name}.json`, {cache: "no-cache"});
    if (!response.ok) throw new Error("Data unavailable: " + name);
    const body = await response.json();
    if (body.schema_version !== "0.2.0" || body.data == null) throw new Error("Unsupported data: " + name);
    return [name, body];
  }));
  contracts = Object.fromEntries(entries);
  model = Object.fromEntries(entries.map(([name, contract]) => [name, contract.data]));
  try {
    const names = ["overview", "nfts", "tiers", "activity", "manifest"];
    const cohortEntries = await Promise.all(names.map(async (name) => {
      const response = await fetch(`./cohort/${name}.json`, {cache: "no-cache"});
      if (!response.ok) throw new Error("Cohort data unavailable: " + name);
      const body = await response.json();
      if (body.schema_version !== "0.4.1") throw new Error("Unsupported cohort data: " + name);
      return [name, body];
    }));
    cohort = Object.fromEntries(cohortEntries);
  } catch (error) {
    console.error("Cohort snapshot unavailable", error);
    cohort = null;
  }
  try {
    const names = ["overview", "nfts", "manifest"];
    const activityEntries = await Promise.all(names.map(async (name) => {
      const response = await fetch(`./activity/${name}.json`, {cache: "no-cache"});
      if (!response.ok) throw new Error("Activity data unavailable: " + name);
      const body = await response.json();
      if (body.schema_version !== "0.5.0") throw new Error("Unsupported activity data: " + name);
      return [name, body];
    }));
    activity = Object.fromEntries(activityEntries);
  } catch (error) {
    console.error("Activity window unavailable", error);
    activity = null;
  }
  render();
} catch (error) {
  console.error("Snapshot rendering failed", error);
  loadFailed = true;
  render();
}
