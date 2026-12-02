import { poster, posterOptions } from "./social.js";

const names = ["overview","daily_market_metrics","machine_metrics","latest_events","species_market_metrics","card_lifecycle_metrics","data_status"];
const views = {
  market: ["Market","市场"], rankings: ["Rankings","物种研究"], gacha: ["Gacha Economics","抽卡经济"], lifecycle: ["Card Lifecycle","卡牌循环"],
};
const params = new URLSearchParams(location.search);
let view = Object.hasOwn(views, params.get("view")) ? params.get("view") : "market";
let language = ["en","zh"].includes(params.get("lang")) ? params.get("lang") : localStorage.getItem("pco-language") || "en";
let filter = "all", archiveOnly = false, model, snapshotBuiltAt;
const main = document.querySelector("#main");
const dialog = document.querySelector("#export-dialog");
const t = (en, zh) => language === "zh" ? zh : en;
const txt = (value) => String(value ?? "").replace(/[&<>"']/g,(ch)=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const money = (value) => value == null ? "—" : (value/1e6).toLocaleString(language === "zh"?"zh-CN":"en-US",{maximumFractionDigits:2});
const absolute = (value, seconds=false) => !value ? "—" : new Intl.DateTimeFormat(language === "zh"?"zh-CN":"en-GB", {
  timeZone:"UTC", month:"short",day:"numeric", hour:"2-digit",minute:"2-digit",hourCycle:"h23", ...(seconds?{second:"2-digit"}:{}),
}).format(new Date(typeof value==="number"?value*1000:value)) + " UTC";
const role = (kind) => ({
  payment:t("Opening payment","开包入金"),award:t("NFT awarded","NFT 发卡"),buyback:t("Buyback settled","回购已结算"),
}[kind] || kind);
const explorer = (signature,label) => `<a href="https://explorer.solana.com/tx/${encodeURIComponent(signature)}" target="_blank" rel="noopener noreferrer">${txt(label)} ↗</a>`;
const url = (next) => `?view=${next}&amp;lang=${language}`;
const title = (en, zh, de, dz) => `<div class="intro"><h1>${t(en,zh)}</h1><p>${t(de,dz)}</p></div>`;
const note = (en, zh) => `<p class="note">${t(en,zh)}</p>`;
const noData = (en, zh) => `<div class="unavailable">${t(en,zh)}</div>`;
const shareButton = () => `<button type="button" class="button" data-export>${t("Export PNG","导出 PNG")}</button>`;
const stat = (name,value,hint) => `<article class="panel stat"><small>${txt(name)}</small><strong>${txt(value)}</strong><p>${txt(hint)}</p></article>`;
const heading = (label,detail="") => `<div class="heading"><div><h2>${txt(label)}</h2>${detail?`<p>${txt(detail)}</p>`:""}</div>${shareButton()}</div>`;

function status() {
  const snapshot = model.data_status;
  const checked = snapshot.recent_collection_time;
  const lag = checked ? Math.max(0, Math.floor((Date.now() - Date.parse(checked))/60000)) : null;
  const stale = snapshot.health === "retained" || lag !== null && lag > 45;
  const label = stale ? t("Delayed · last verified data","更新延迟 · 最近已核验数据") :
    checked ? t("Source checked","来源已核验") : t("Verified archive","已核验的历史档案");
  return `<div class="statusbar"><span data-health class="status-label ${stale?"stale":""}">${label}</span>
  <span>${t("Latest verified event","最新已核验事件")} · ${absolute(snapshot.recent_valid_data_time)}</span>
  <span>${t("Last successful check","最近成功检查")} · ${absolute(checked)}${lag !== null?` · ${lag} ${t("min ago","分钟前")}`:""}</span>
  <span>${t("Snapshot built","快照生成")} · ${absolute(snapshotBuiltAt)}</span></div>`;
}

function chart(rows, description, gold=false) {
  if(!rows.length) return noData("No verified observations.", "暂无可核验观察。");
  const max = Math.max(...rows.map(row=>row.value),1);
  return `<div class="data-chart" role="img" aria-label="${txt(`${description}. ${rows.map(r=>`${r.label}: ${r.value}`).join(", ")}`)}">
  ${rows.map(row=>`<div class="bar-row"><span>${txt(row.label)}</span><div class="bar-prism ${gold?"gold":""}"><i style="width:${100*row.value/max}%"></i></div><b>${txt(row.value)}</b></div>`).join("")}</div>`;
}

function market() {
  const overview = model.overview;
  const snapshot = model.data_status;
  const priceRows = model.machine_metrics.map(row=>({label:money(row.price_atoms)+" USDC",value:row.cycles}));
  const daily = model.daily_market_metrics.map(row=>({label:row.date,value:row.cycles}));
  const events = model.latest_events.slice(0,5);
  const hourly = new Map();
  for (const cycle of model.card_lifecycle_metrics.cycles) {
    const hour = new Date(cycle.award.timestamp * 1000).toISOString().slice(0,13);
    hourly.set(hour, (hourly.get(hour) || 0) + 1);
  }
  const recentHours = [...hourly.entries()].sort().slice(-6).map(([hour,value])=>({
    label:hour.slice(5).replace("T"," ") + ":00", value,
  }));
  return `<div class="hero"><img class="hero-media" src="./assets/collector-slab.webp" alt="" fetchpriority="high" width="1536" height="1024">
   <div class="hero-copy"><div class="eyebrow">${t("Pokémon card research","宝可梦卡牌研究")}</div>
   <h1>${t("Pokémon Card<br>Observatory","宝可梦卡牌<br>观察站")}</h1><p>${t("Follow physical card collectibles on-chain, one verified transaction at a time.","从可核对的链上交易出发，观察宝可梦实体卡牌的流转。")}</p>
   <div class="hero-actions"><a class="button primary" href="${url("lifecycle")}">${t("Explore the lifecycle","查看卡牌循环")} ↗</a>${shareButton()}</div></div></div>
   ${status()}
   <section class="section"><div class="heading"><div><h2>${t("One NFT, " + overview.cycles + " verified rounds","一枚 NFT，" + overview.cycles + " 轮已核验循环")}</h2><p>${t("A Collector Crypt specimen tracked on Solana.","一个在 Solana 上追踪的 Collector Crypt 样本。")}</p></div></div>
   <div class="cards">${stat(t("Verified rounds","已核验循环"),overview.cycles,t("Payment, award and return","入金、发卡与回购三笔配对"))}
   ${stat(t("Opening payments","开包入金"),money(overview.paid_atoms)+" USDC",t("Observed across matched rounds","已配对循环的链上累计入金"))}
   ${stat(t("Buyback payouts","回购实付"),money(overview.recovered_atoms)+" USDC",t("Settled on Solana","已在 Solana 结算"))}
   ${stat(t("Matched, latest 24h","近 24 小时配对"),overview.matched_24h??"—",overview.matched_24h==null?t("Waiting for cohort coverage","等待样本观察窗口"):t("Tracked NFT only","范围为所追踪的 NFT"))}</div></section>
   <section class="section grid"><article class="panel"><div class="panel-head"><h3>${t("Opening price distribution","开包金额分布")}</h3><p class="sub">${t("Count of matched rounds by on-chain payment","按链上入金金额统计的已配对循环")}</p></div>${chart(priceRows,t("Rounds by opening payment","按开包金额的循环数"))}
   <div class="subchart"><h3>${t("Recent observed hours · UTC","近期有观测的时段 · UTC")}</h3>
   <p class="sub">${t("Most recent six occupied hourly bins","有配对发卡的最近六个小时区间")}</p>
   ${chart(recentHours,t("Observed awards by UTC hour","按 UTC 小时统计的已观察发卡"),true)}</div></article>
   <article class="panel"><div class="panel-head"><h3>${t("Latest verified events","最近已核验事件")}</h3><p class="sub">${t("Finalized Solana · tracked specimen","Solana 已定稿 · 追踪样本")}</p></div>
   <ul class="events">${events.map(e=>`<li><span class="dot ${txt(e.kind)}"></span><span><b>${txt(role(e.kind))}</b><time>${absolute(e.timestamp)}</time></span>${explorer(e.signature,t("Verify","验证"))}</li>`).join("")}</ul></article></section>
   <section class="section panel"><h3>${t("Observed activity by UTC day","按 UTC 日观察到的活动")}</h3><p class="sub">${t("Matched awards in the tracked cohort; days outside it are omitted.","仅显示追踪样本内已匹配的发卡日。")}</p>${chart(daily,t("Daily observed awards","每日已观察发卡"),true)}
   ${note(`Evidence window ${absolute(snapshot.observed_from)} – ${absolute(snapshot.recent_valid_data_time)}. Platform-wide winners and inventory metrics are unavailable.`,
   `证据窗口为 ${absolute(snapshot.observed_from)} 至 ${absolute(snapshot.recent_valid_data_time)}。全平台获奖与库存指标暂缺。`)}</section>`;
}

function rankings() {
  const rows = model.species_market_metrics.registry;
  const filters = [["all",t("All species","全部物种")],["family",t("Eevee family","伊布家族")],["initial",t("Generation I","初代")],
    ["legendary",t("Legendary","传说")],["mythical",t("Mythical","幻之")]];
  const chosen = rows.filter(row=>filter==="all" || filter==="family"&&row.eevee_family || filter==="initial"&&row.generation==="generation-i" || row.group===filter);
  const count = (fn) => rows.filter(fn).length;
  return `${title("Pokémon Rankings","宝可梦物种研究","Explore the focus-species registry. The available comparison describes the research list.","探索研究物种名录。当前比较范围为研究名单。")}
  ${status()}
  <div class="grid"><section class="panel"><h3>${t("Generation coverage","世代覆盖")}</h3><p class="sub">${t("Species in the research registry","研究名录内物种")}</p>
  ${chart([{label:t("Generation I","初代"),value:count(r=>r.generation==="generation-i")},{label:t("Later generations","其他世代"),value:count(r=>r.generation!=="generation-i")}],t("Registry by generation","名录世代分布"))}</section>
  <section class="panel"><h3>${t("Research groups","研究分组")}</h3><p class="sub">${t("Number of species in the registry","研究名录内物种数")}</p>
  ${chart(["ordinary","legendary","mythical"].map((g,i)=>({label:[t("Ordinary","普通"),t("Legendary","传说"),t("Mythical","幻之")][i],value:count(r=>r.group===g)})),t("Registry by group","名录物种分类"),true)}</section></div>
  <section class="section panel">${heading(t("Species in focus","重点研究物种"),t("PokéAPI · research list","PokéAPI · 研究名单"))}
  <div class="labels">${filters.map(([k,label])=>`<button type="button" class="button" data-filter="${k}" aria-pressed="${filter===k}">${label}</button>`).join("")}</div>
  <div class="species">${chosen.map(r=>`<article><b>${txt(t(r.en,r.zh))}</b><small>#${String(r.id).padStart(3,"0")} · ${t(r.generation.replace("generation-","Gen. ").toUpperCase(),r.generation.replace("generation-","世代 ").toUpperCase())}</small></article>`).join("")}</div></section>
  <section class="section">${noData("Market rankings, per-species card counts and reference values require publishable card-to-species evidence. No verified secondary-market prices are available.","市场排名、各物种卡牌样本量与参考估值仍缺具备发布资格的映射数据。当前没有可公开的二级成交价格。")}</section>`;
}

function economics() {
  const rows = model.machine_metrics;
  const cohort = model.card_lifecycle_metrics;
  const direct = cohort.cycles.filter(r=>r.payment.funding==="direct");
  const ratios = direct.map(r=>r.buyback.atoms/r.payment.atoms);
  const over = ratios.filter(r=>r>=1).length;
  return `${title("Gacha Economics","抽卡经济学","Inspect observed opening payments and settled buybacks in the tracked NFT sample.","查看追踪 NFT 样本的实测开包入金和已结算回购。")}
  ${status()}
  <section class="section">${heading(t("Verified cash flows","已核验现金流"),t("Direct funding is distinguishable from routed funding","区分直接支付与中转入金"))}
  <div class="cards">${stat(t("Directly funded rounds","直接支付循环"),direct.length,t("Routed funding excluded","排除中转入金"))}
   ${stat(t("Matched total","已配对循环"),cohort.cycles.length,t("Includes routed funding","包含中转入金"))}
   ${stat(t("Direct samples at break-even","直接支付样本达到回本"),`${over} / ${direct.length}`,t("Observed only · fees excluded","仅限已观察样本 · 不含费用"))}
   ${stat(t("Population break-even chance","总体回本概率"),"—",t("Non-random cohort","样本未经随机抽取"))}</div></section>
  <div class="section grid"><section class="panel"><h3>${t("Rounds by opening payment","按开包入金分组")}</h3>${chart(rows.map(r=>({label:money(r.price_atoms)+" USDC",value:r.cycles})),t("Matched rounds","已匹配循环"))}</section>
  <section class="panel"><h3>${t("Direct payout / opening payment","直接支付样本的回购／入金比")}</h3><p class="sub">${t("Percentage before fees, in event order","按事件顺序展示扣费前的百分比")}</p>
  ${chart(ratios.map((x,i)=>({label:t("Round ","样本 ")+(i+1),value:Math.round(x*100)})),t("Direct cash recovery percent","直接现金回收百分比"),true)}</section></div>
  <div class="section">${noData("Reference values, nominal recovery and simulated cash returns are withheld pending source clearance.","参考估值、名义回收率与模拟现金回收率的来源尚待许可确认。")}</div>`;
}

function lifecycle() {
  const data = model.card_lifecycle_metrics;
  const archive = new Set(data.archive_awards);
  const cycles = archiveOnly ? data.cycles.filter(c=>archive.has(c.award.signature)) : data.cycles;
  return `${title("Card Lifecycle","卡牌生命周期","Follow the same NFT from each award to its matching return. The ledger captures a partial lifetime.","逐轮追踪同一 NFT 的发卡和对应回购，记录可见范围内的生命周期。")}
  ${status()}
  <section class="section">${heading(t("One mint, matched awards and returns","同一 mint 的发卡与回购"),t("Finalized Solana evidence","Solana 已定稿证据"))}
  <div class="cards">${stat(t("Matched rounds","已配对循环"),data.cycles.length,t("Single NFT","同一 NFT"))}
  ${stat(t("Opening payments","开包入金"),money(data.paid_atoms)+" USDC",t("Includes routed funding","包含中转入金"))}
  ${stat(t("Buyback payouts","回购实付"),money(data.recovered_atoms)+" USDC",t("Observed return settlement","已观察回购结算"))}
  ${stat(t("Coverage","覆盖"),t("Partial","部分"),t("One Core NFT","一枚 Core NFT"))}</div></section>
  <div class="labels section" aria-label="${t("Lifecycle scope","生命周期范围")}">
  <button type="button" class="button" data-archive="all" aria-pressed="${!archiveOnly}">${t("All verified rounds","所有已核验循环")}</button>
  <button type="button" class="button" data-archive="seed" aria-pressed="${archiveOnly}">${t("Original five rounds","最初五轮")}</button></div>
  <ol class="timeline section">${cycles.map(c=>`<li><div><time datetime="${new Date(c.award.timestamp*1000).toISOString()}">${absolute(c.award.timestamp,true)}</time></div>
   <article><div class="pair"><div><small>${t("Opening payment","开包入金")}</small><b>${money(c.payment.atoms)} USDC</b></div>
   <div><small>${t("Buyback payout","回购实付")}</small><b>${money(c.buyback.atoms)} USDC</b></div></div>
   <p class="sub">${t("Award to buyback","发卡至回购")} · ${c.buyback.timestamp-c.award.timestamp} ${t("sec","秒")}${c.payment.funding==="routed"?" · "+t("Routed funding","中转入金"):""}</p>
   ${explorer(c.payment.signature,t("Payment","入金"))}${explorer(c.award.signature,t("Award","发卡"))}${explorer(c.buyback.signature,t("Buyback","回购"))}</article></li>`).join("")}</ol>
  ${note("The documented cash amounts are tied to these transactions. The sequence covers one Core NFT with no cross-mint identity claim.","金额与公开交易对应。时间线覆盖同一枚 Core NFT，实体卡的跨 mint 身份仍待核验。")}
  <p class="manifest">${t("Tracked mint","追踪 mint")} · <a href="https://explorer.solana.com/address/${encodeURIComponent(data.mint)}" target="_blank" rel="noopener noreferrer">${txt(data.mint.slice(0,9))}…${txt(data.mint.slice(-5))} ↗</a></p>`;
}

function openExport() {
  const defaults = {market:"daily",rankings:"species",gacha:"recovery",lifecycle:"lifecycle"};
  dialog.innerHTML = `<div class="heading"><h2 id="export-title">${t("Export a research graphic","导出研究图片")}</h2><form method="dialog"><button class="button" aria-label="${t("Close","关闭")}">×</button></form></div>
  <label>${t("Graphic","图表")}<select id="poster-kind">${posterOptions.map(([key,en,zh])=>`<option value="${key}">${t(en,zh)}</option>`).join("")}</select></label>
  <label>${t("Aspect ratio","尺寸比例")}<select id="poster-ratio"><option value="4:5">4:5</option><option value="16:9">16:9</option></select></label>
  <img class="poster-preview" alt="${t("Research graphic preview","研究图片预览")}"><a id="save-poster" class="button primary" download>${t("Download PNG","下载 PNG")}</a>`;
  const select = dialog.querySelector("#poster-kind");
  select.value = defaults[view];
  const ratio = dialog.querySelector("#poster-ratio");
  const preview = dialog.querySelector("img");
  const save = dialog.querySelector("#save-poster");
  const update = () => {
    const image = poster(model,select.value,ratio.value,language);
    preview.src = image;
    save.href = image;
    save.download = `pco-${select.value}-${ratio.value.replace(":","x")}.png`;
  };
  dialog.addEventListener("change",update,{once:false});
  dialog.onclose = () => { dialog.removeEventListener("change",update); };
  update();
  dialog.showModal();
}

function render() {
  document.documentElement.lang = language === "zh"?"zh-Hans":"en";
  document.title = t("Pokémon Card Observatory | SlowMoonShip","宝可梦卡牌观察站 | SlowMoonShip");
  document.querySelector(".brand").href = url("market").replaceAll("&amp;","&");
  document.querySelector("#nav").innerHTML = Object.entries(views).map(([key,[en,zh]])=>
    `<a href="${url(key)}" ${key===view?'aria-current="page"':""}>${t(en,zh)}</a>`).join("");
  document.querySelector("#lang").textContent = t("中文","English");
  document.querySelector("#footer").innerHTML = `<strong>SlowMoonShip</strong>
   <p>${t("Independent research. No affiliation with Nintendo, The Pokémon Company, or Collector Crypt.","独立研究项目，与任天堂、The Pokémon Company 或 Collector Crypt 无从属关系。")}</p>
   <p><a href="https://github.com/slowmoonship/pokemon-card-observatory/blob/main/docs/methodology.md">${t("Data method and limits","方法与边界")}</a> · <a href="./data/data_status.json">${t("Data status JSON","数据状态 JSON")}</a></p>`;
  if (model) main.innerHTML = {market,rankings,gacha:economics,lifecycle}[view]();
}

document.querySelector("#lang").addEventListener("click",()=>{
  language = language === "zh"?"en":"zh";
  localStorage.setItem("pco-language",language);
  history.replaceState(null,"",`?view=${view}&lang=${language}`);
  render();
});
main.addEventListener("click",event=>{
  if (event.target.closest("[data-export]") && model) openExport();
  const archiveOption = event.target.closest("[data-archive]");
  if (archiveOption) {
    archiveOnly = archiveOption.dataset.archive === "seed";
    render();
    main.querySelector(`[data-archive="${archiveOption.dataset.archive}"]`)?.focus();
  }
  const option = event.target.closest("[data-filter]");
  if(option){filter=option.dataset.filter;render(); main.querySelector(`[data-filter="${filter}"]`)?.focus();}
});
render();
try {
  const contracts = await Promise.all(names.map(async (name)=>{
    const response = await fetch(`./data/${name}.json`,{cache:"no-cache"});
    if(!response.ok) throw new Error("data unavailable");
    const body = await response.json();
    if(body.schema_version !== "0.2.0" || body.data == null) throw new Error("unsupported data");
    if(name === "data_status") snapshotBuiltAt = body.generated_at;
    return [name,body.data];
  }));
  model = Object.fromEntries(contracts);
  render();
} catch (error) {
  console.error("Snapshot rendering failed",error);
  main.innerHTML = `<div class="section" role="alert">${noData("The verified snapshot could not be loaded. Refresh to try again.","暂时无法读取已核验快照。请刷新重试。")}</div>`;
}
