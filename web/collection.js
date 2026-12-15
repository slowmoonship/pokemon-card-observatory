const FAIR = "https://fair.renaiss.xyz/behind-the-rip";
const VERIFIER = "https://github.com/Renaiss-Protocol/renaiss-fair/tree/2693a0a178b1d48a1946f4699c0d969c71bf90b4";
const ANCHOR = 137682311;
const PSA_POP = "https://www.psacard.com/pop";
const SALE_GRADES = {
  "pikachu-nagaba": ["CGC 9", "PSA 10"],
  "mewtwo-armored": ["PSA 10"],
  "charizard-cp6": ["PSA 10"],
};

export async function loadCollection() {
  const response = await fetch("./collection-catalogue.json");
  if (!response.ok) throw new Error("Collection catalogue unavailable");
  return {catalogue: await response.json()};
}

export function collectionLink(view, language, fields = {}) {
  return `?${new URLSearchParams({view, lang:language, ...fields})}`.replaceAll("&", "&amp;");
}

export function renderCollection(api, {catalogue}, view, params) {
  const {t, txt, external, chart, note, time, language} = api;
  const both = (pair) => t(...pair);
  const label = (pair) => txt(both(pair));
  const {species, cards, pools} = catalogue;
  const link = (route, fields) => collectionLink(route, language, fields);
  const choice = (text, route, fields, current = false) =>
    `<a class="button${current ? " primary" : ""}" href="${link(route, fields)}"${current ? ' aria-current="page"' : ""}>${txt(text)}</a>`;
  const links = (items) => `<ul class="collection-sources">${items.map(([en, zh, href]) =>
    `<li>${external(txt(href), t(en, zh))}</li>`).join("")}</ul>`;
  const poolNav = (ids, current) => `<div class="labels">${ids.map(id => choice(`Set ${id}`, "pools", {set:id}, id === current)).join("")}</div>`;
  const facts = (rows) => `<dl class="collection-facts">${rows.map(([name, value]) =>
    `<div><dt>${txt(name)}</dt><dd>${value}</dd></div>`).join("")}</dl>`;
  const title = (heading, subtitle, description, short = "") => `<section class="panel collection-profile">
    ${short ? `<div class="collection-sleeve" aria-hidden="true"><span>${txt(short)}</span></div>` : ""}
    <div><p class="collection-kicker">${txt(subtitle)}</p><h1>${txt(heading)}</h1><p>${txt(description)}</p></div></section>`;
  const panel = (heading, content) => `<section class="panel section"><h2>${txt(heading)}</h2>${content}</section>`;
  const dexBack = () => choice(t("Back to Pokédex", "返回图鉴"), "rankings");
  const langLabel = (code) => code === "ja" ? t("Japanese", "日语") : t("English", "英语");
  const unresolved = t("Printing unresolved", "具体印次待确认");
  const packLabel = t("Sold-out historical pool", "已售罄历史卡池");
  const observed = t("Recorded December 6, 2026 (UTC)", "记录于 2026 年 12 月 6 日（UTC）");
  const missing = (message, route, button) => `<section class="panel"><h1>${txt(message)}</h1><p class="section">${choice(button, route)}</p></section>`;
  const cardEntry = (card) => `<article class="collection-entry"><span class="tag">${txt(card.code)} · ${txt(card.number)}</span>
    <h3><a href="${link("card", {id:card.id})}">${label(card.names)}</a></h3>
    <p>${langLabel(card.language)} · ${card.year}${card.id === "charizard-cp6" ? ` · ${unresolved}` : ""}</p></article>`;
  const publication = t("These examples come from sold-out packs.", "这里的例卡来自已售罄的卡池。");

  if (view === "habitat") {
    const profile = species.find(({id}) => String(id) === params.get("dex"));
    if (!profile) return missing(t("Species profile unavailable", "暂缺此物种档案"), "rankings", t("Open Pokédex", "打开图鉴"));
    const own = cards.filter(card => card.dex === profile.id);
    const selector = (key, caption, options) => `<label>${caption}<select name="${key}">
      <option value="">${t("All", "全部")}</option>${options.map(([value, text]) =>
        `<option value="${txt(value)}"${params.get(key) === value ? " selected" : ""}>${txt(text)}</option>`).join("")}</select></label>`;
    const id = `#${String(profile.id).padStart(3, "0")}`;
    const fit = (card) => ["series", "language", "year", "grade"].every(key => {
      const selected = params.get(key);
      if (!selected) return true;
      if (key === "grade") return (SALE_GRADES[card.id] || []).includes(selected);
      return selected === String(key === "series" ? card.code : card[key]);
    });
    const visible = own.filter(fit);
    const filters = `<form class="collection-filters" method="get">
      <input type="hidden" name="view" value="habitat"><input type="hidden" name="lang" value="${language}">
      <input type="hidden" name="dex" value="${profile.id}">
      ${selector("series", t("Series", "系列"), [...new Set(own.map(card => card.code))].map(code => [code,code]))}
      ${selector("language", t("Card language", "卡牌语言"), [...new Set(own.map(card => card.language))].map(code => [code,langLabel(code)]))}
      ${selector("year", t("Issue year", "发行年份"), [...new Set(own.map(card => card.year))].sort().map(year => [String(year),year]))}
      ${own.some(card => SALE_GRADES[card.id]) ? selector("grade", t("Auction comparison grade", "成交对照评级"),
        [...new Set(own.flatMap(card => SALE_GRADES[card.id] || []))].map(grade => [grade,grade])) : ""}
      <button class="button primary" type="submit">${t("Apply filters", "应用筛选")}</button>
      ${choice(t("Clear", "清除"), "habitat", {dex:profile.id})}</form>`;
    return `${title(both(profile.names), t("Collection archive", "收藏档案"), both(profile.story), id)}
      <div class="labels section">${dexBack()}${choice(t("Historical pools", "历史卡池"), "pools")}</div>
      ${panel(t("Species", "物种"), facts([[t("National Pokédex", "全国图鉴"), id],
        [t("Japanese name", "日文名"), `<span lang="ja">${txt(profile.ja)}</span>`], [t("Type", "属性"), label(profile.type)]]))}
      ${own.length ? panel(t("Card versions", "卡牌版本"), filters + `<p class="sub">${visible.length} / ${own.length} ${t("cards", "张卡牌")}</p>` +
        (visible.length ? `<div class="collection-grid">${visible.map(cardEntry).join("")}</div>` : note(t("No cards match these filters.", "没有符合筛选条件的卡牌。")))) :
        panel(t("Historical observation", "历史观察"), note(t("The archive covers three sold-out sets. Slowbro’s TCG printing history extends beyond this sample.", "档案只覆盖三个售罄池。呆河马的实体卡发行历史超出这段样本。")))}
      ${panel(t("Sources", "来源"), links([["Pokémon Pokédex", "宝可梦官方图鉴", `https://www.pokemon.com/us/pokedex/${profile.names[0].toLowerCase()}`]]))}`;
  }

  if (view === "card") {
    const card = cards.find(({id}) => id === params.get("id"));
    if (!card) return missing(t("Card profile unavailable", "暂缺此卡牌档案"), "rankings", t("Open Pokédex", "打开图鉴"));
    const profile = species.find(({id}) => id === card.dex);
    const market = {
      "pikachu-nagaba": ["The linked CGC 9 and PSA 10 auctions took place in different years. The two results vary with grade, grading company and sale date, so they cannot isolate the price effect of an extra grade point.",
        "两笔拍卖分别是 CGC 9 与 PSA 10，成交年份也不同。评级、评级机构和成交日期同时变化，单凭这两笔无法估计提高一分的价格影响。"],
      "mewtwo-armored": ["Fanatics Collect reported two sold lots of the Japanese SM-P #365 at PSA 10 on June 1 and July 6, 2026. They have distinct grading records and different reported prices. Both results include the buyer’s premium. They are comparable sales of the edition, with no verified match to the historical pool copy.",
        "Fanatics Collect 在 2026 年 6 月 1 日和 7 月 6 日公布了两笔日版 SM-P #365、PSA 10 的已售拍卖。两件拍品各有独立评级记录，公布成交价不同，且均含买方费用。它们可作为同版同级成交对照，与历史池内样本的实物关联尚未核实。"],
      "charizard-cp6": ["The linked sales are PSA 10 first-edition comparisons. A grading label can describe the grade without settling the printing. Look for a legible first-edition stamp on the physical card and verify that it belongs to the pool specimen before comparing like for like.",
        "所附拍卖为 PSA 10 首印对照。评级标签能说明品相分数，印次仍需另行核对。比较前需看清实物首印戳，并确认相关实物与历史池样本一致。"],
    }[card.id];
    const sales = card.sources.filter(row => new URL(row[2]).hostname === "www.fanaticscollect.com");
    const issue = [
      [t("Series", "系列"), label(card.series)], [t("Card number", "卡号"), txt(card.number)],
      [t("Card language", "发行语种"), langLabel(card.language)],
      [t("Release", "发行时间"), card.date ? `<time datetime="${txt(card.date)}">${txt(card.date)}</time>` : card.year],
      [t("Card form", "卡牌形态"), label(card.form)],
      [t("Publisher rarity", "官方稀有度"), txt(card.rarity || t("Label unconfirmed", "标签未确认"))],
      [t("Species", "物种"), `${label(profile.names)} #${profile.id}${(card.related || []).map(([en,zh,dex]) => ` · ${txt(t(en,zh))} #${dex}`).join("")}`],
    ];
    if (card.ja) issue.push([t("Japanese name", "日文名"), `<span lang="ja">${txt(card.ja)}</span>`]);
    const compare = card.id === "mewtwo-armored" ? `<p>${t("The 151 illustration card came from an expansion pack. The theatrical card pairs its artwork with a specific movie event. Their sales cannot tell us what share of the price difference came from the release alone.",
      "151 插画卡出自扩张包，影院卡的插画与电影活动相连。两者成交差异无法单独量化发行渠道带来的溢价。")}</p>
      <p>${choice(t("Compare the Japanese 151 Mewtwo", "对照日版 151 超梦"), "card", {id:"mewtwo-151"})}</p>` : "";
    return `${title(both(card.names), `${card.code} · ${card.number}`, both(card.form), card.code)}
      <div class="labels section">${choice(t(`Back to ${profile.names[0]}`, `返回${profile.names[1]}`), "habitat", {dex:card.dex})}${dexBack()}</div>
      ${panel(t("Which edition is this?", "这张卡是什么版本？"), (card.id === "charizard-cp6" ? note(unresolved) : "") + facts(issue))}
      ${panel(t("Issue story", "发行故事"), `<p>${label(card.story)}</p>${compare}`)}
      ${panel(t("Packs featuring this card", "在哪些卡池出现过？"), `<p>${observed} · ${packLabel}</p>${poolNav(card.seenIn)}
        <p class="sub">${t("Selected catalogue matches. A pool slot, a token and a grading record count different things.",
          "这里按卡牌版本列出。抽到的次数、不同 NFT 的数量和送评次数要分开看。")}</p>`)}
      ${market ? panel(t("Auction sales", "拍卖成交记录"), `<p>${label(market)}</p>${links(sales)}`) : ""}
      ${panel(t("Look up this card’s grade", "查查这张卡的评级"), `<p>${t("Estimated values, asking prices, sale prices and buyback proceeds can differ.",
        "参考卡值、挂牌价、成交价和回购到账金额可能不同。")}</p>
        <p>${t("Match the language, number, print run and grade. One card can be submitted more than once.",
          "查询时请核对语言、卡号、印次和评级。同一张卡可能多次送评。")}</p>
        ${links([["PSA Population Report (may require sign-in)", "PSA 评级存量查询（可能需要登录）", PSA_POP]])}`)}
      ${panel(t("Publisher sources", "发行方来源"), links(card.sources.filter(row => !sales.includes(row))))}`;
  }

  const selected = params.get("set");
  const pool = pools.find(({id}) => String(id) === selected);
  const rarity = panel(t("Why can two AR cards appear so often?", "为什么两种 AR 卡会大量出现？"), `<p>${t(
    "Nymble M2 #082 and Spiritomb M1L #071 are Japanese illustration rares from different expansions. The publisher assigns AR in the original booster releases. Both were grouped under platform tier C in these three historical samples. A platform tier describes the value grouping used for the pool.",
    "豆蟋蟀 M2 #082 和花岩怪 M1L #071 来自不同的日版扩张包，官方均标记为 AR。两种卡在三个历史样本中均归于平台 C 档。平台档位用于组织卡池的参考价值。")}</p>
    ${chart((pool ? [pool] : pools).map(row => ({label:`Set ${row.id}`, value:row.pairedArPercent, display:`≈${row.pairedArPercent}`})),
      t("Combined share of all historical card slots for these two versions", "两种版别合计占全部历史卡位的比例"), "blue", "%", 0, 100)}
    <p class="sub">${t("The two versions combined as a share of all card slots, rounded to whole percentages.", "两种版别合计占全部卡位的比例，取整到百分点。")}</p>
    <p>${t("Original booster distribution, grading submissions, custody and selection for a particular pool each take place at different stages. A pool can include many copies of a single version. A recorded sale helps price a particular card and grade. None of these pool shares establishes the original print run, worldwide supply or the current lineup.",
      "原始卡包发行、送评、托管入库和最终选入卡池发生在不同阶段。同一具体版别可以重复进入许多卡位。实际成交只能作为同版同级的价格对照。这段历史的卡位比例无法确定原始印量、全球存量或当前在售卡池。")}</p>
    ${links([["Nymble · Inferno X #082", "豆蟋蟀 · Inferno X #082", "https://www.pokemon-card.com/card-search/details.php/card/48488/regu/all"],
      ["Spiritomb · Mega Brave #071", "花岩怪 · Mega Brave #071", "https://www.pokemon-card.com/card-search/details.php/card/48428"]])}`);
  const probability = panel(t("10 and 100 draws from a full historical pool", "从历史满池抽 10 次和 100 次"), `<p>${t(
    "Each draw removes one slot. To find the chance of at least one A or S, start with the chance that all sampled slots come from the other tiers and subtract it from 100%.",
    "每抽一次移除一个卡位。要算至少一个 A／S 档卡位的概率，先算所有抽取都来自其他档位的概率，再用 100% 减去它。")}</p>
    ${chart((pool ? [pool] : pools).flatMap(({id, upperTierPercent}) => upperTierPercent.map((value, index) => ({
      label:`${pool ? "" : `Set ${id} · `}${index ? 100 : 10} ${t("draws", "次")}`, value, display:`≈${value}`,
    }))), t("Chance of at least one A or S tier slot", "至少一个 A／S 档卡位的概率"), "", "%", 0, 100)}
    <p class="sub">${t("Rounded percentages for separate full-pool experiments. These probabilities describe at least one qualifying slot.",
      "取整百分比，分别从完整历史池开始。概率对应至少抽到一个符合条件的卡位。")}</p>
    <details class="collection-note"><summary>${t("Formula and assumptions", "公式及假设")}</summary>
      <p><code>P(X ≥ 1) = 1 − C(N − K, n) / C(N, n)</code></p>
      <p>${t("N is the total number of slots, K is the number in the target tiers, n is the number drawn and C counts combinations. The model assigns equal odds to each slot still in the pool. The initial chance of drawing from those tiers once is K ÷ N.",
        "N 是总卡位数，K 是目标档位卡位数，n 是抽取次数，C 表示组合数。模型为每个尚未抽出的卡位分配相同概率。第一次抽中目标档位的概率为 K ÷ N。")}</p></details>`);
  const value = panel(t("Why the mean can sit above a typical result", "为什么均值会高于典型结果"), `<p>${t(
    "Across these samples, the average single-slot reference was close across sets. Set 158 had the lowest median and the strongest concentration of reference value in its highest-valued slots. A small number of high references can pull the mean up even when half the slots cluster much lower.",
    "三个样本的单卡位平均参考值接近。Set 158 的中位数最低，高参考值卡位贡献也最集中。即使一半卡位分布在较低区间，少数高参考值卡位也能抬高均值。")}</p>
    `);
  if (selected && !pool) return missing(t("Historical set unavailable", "暂缺此历史卡池"), "pools", t("Browse historical pools", "浏览历史卡池"));
  if (!pool) return `${title(t("Past Renaiss packs", "Renaiss 历史卡池"), packLabel,
    t("Three sold-out pools from the Binance Wallet channel. Explore their card versions and compare how the original lineup shaped the odds.",
      "三份 Binance Wallet 渠道的已售罄卡池档案。查看具体卡牌版本，比较最初的卡池构成如何影响历史概率。"))}
    <p class="sub section">${observed}</p><div class="collection-grid section">${pools.map(({id,slots}) =>
      `<article class="collection-entry"><h2><a href="${link("pools",{set:id})}">Set ${id}</a></h2><p>${slots} ${t("card slots", "个卡位")}</p></article>`).join("")}</div>
    ${rarity}${probability}${value}
    ${panel(t("Pack sources", "卡池来源"), `<p>${publication}</p>${links([["Renaiss Fair history", "Renaiss Fair 历史入口", FAIR]])}`)}`;
  const examples = cards.filter(card => card.seenIn.includes(pool.id));
  const proofText = pool.id === 156 ? t("Full set formation was also reproduced for this set.", "这个卡池最初的组成也核对过了。") :
    t("The full formation inputs for this set were unavailable for independent replay.", "还不能核对这个卡池最初是怎么组成的。");
  return `${title(`BW × Renaiss · Set ${pool.id}`, packLabel,
    t("This archived pool belongs to the Binance Wallet channel. Counts refer to individual positions in its original lineup.",
      "本档案对应 Binance Wallet 渠道。统计单位是成池时名单中的单个卡位。"), `Set ${pool.id}`)}
    <div class="labels section">${choice(t("Compare historical pools", "比较历史卡池"), "pools")}</div>${poolNav(pools.map(({id}) => id), pool.id)}
    ${panel(t("Pack overview", "卡池一览"), facts([
      [t("Card slots", "卡位数"), pool.slots], [t("Formation triggered", "成池触发时间"), time(pool.formed, true)],
      [t("Recorded", "记录日期"), observed],
      [t("Initial composition", "初始档位构成"), t("About 6 in 10 C · about 1 in 3 B · about 2–3% A and S combined", "约六成为 C 档 · 约三分之一为 B 档 · A／S 合计约 2–3%")],
    ]))}
    ${panel(t("Selected card versions from this set", "本池精选卡牌版本"), `<div class="collection-grid">${examples.map(cardEntry).join("")}</div>
      <p class="sub">${t("Selection from the three researched species.", "这些例卡来自三种宝可梦。")}</p>`)}
    ${rarity}${probability}${value}
    <details class="section collection-note"><summary>${t("How were the draws checked?", "如何核对抽卡记录？")}</summary>
      <p>${t("The recomputed lineup commitment matched the independently read BNB Chain root. Every published draw witness in this set replayed successfully.",
        "重算名单承诺根与独立从 BNB Chain 读取的根一致。本池已公开的抽取见证全部通过重放。")}</p>
      ${facts([[t("Chain commitment", "链上承诺根"), `<code>${txt(pool.root)}</code>`],
        [t("Draws checked", "可复查的抽卡记录"), `${pool.slots} / ${pool.slots}`],
        [t("Chain anchor", "区块锚点"), external(`https://bscscan.com/block/${ANCHOR}`, `BNB Chain #${ANCHOR}`)]])}
      <p>${proofText} ${t("Individual key rotations were outside the chain checks.", "逐抽密钥轮转超出本次链上核验范围。")}</p>
      ${links([["Renaiss Fair history", "Renaiss Fair 历史入口", FAIR], ["Pinned verifier source", "固定版本核验源码", VERIFIER]])}
    </details><p class="sub section">${publication}</p>`;
}
