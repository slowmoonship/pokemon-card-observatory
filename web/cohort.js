const titles = {
  verified_gacha_payments: ["Verified opening payments", "已核验开包付款"],
  verified_card_rewards: ["Verified card awards", "已核验发卡"],
  verified_buybacks: ["Verified buybacks", "已核验回购"],
  verified_nft_cycles: ["Paid openings with buybacks", "已付款并回购的记录"],
  daily_verified_activity: ["Verified activity by day", "按日汇总的已核验活动"],
  tracked_nft_registry: ["Tracked NFT registry", "有链接发卡的 NFT 名录"],
  account_registry: ["Account list", "账户列表"],
  coverage_windows: ["Dates covered", "记录范围"],
  collection_runs: ["Collection runs", "采集记录"],
  unmatched_events: ["Unmatched events", "未能配对的事件"],
  unknown_ip_events: ["Unknown-IP events", "IP 未确认的事件"],
};

function moneyLabel(atoms) {
  return `${(atoms / 1e6).toLocaleString(undefined, {maximumFractionDigits: 6})} USDC`;
}

function smallSampleNote(api, rows) {
  const tiny = rows.filter((row) => row.direct_cycles > 0 && row.direct_cycles < 3);
  if (!tiny.length) return "";
  const labels = tiny.map((row) => `${moneyLabel(row.paid_atoms)} · n=${row.direct_cycles}`).join(api.language === "zh" ? "、" : ", ");
  return api.note(api.t(
    `Tiers with one or two direct buybacks (${labels}) only describe this page. They are not a usual recovery rate.`,
    `只有 1 笔或 2 笔直接回购的档位（${labels}）只说明这一页里的记录，不能当成通常的回收率。`,
  ));
}

export function cohortHome(api, model, cohort) {
  const sample = cohort.overview;
  const hold = sample.hold_seconds;
  const featured = model.card_lifecycle_metrics;
  const holdValue = hold && hold.n ? String(hold.p50) : "—";
  return `${api.title("home", "pond", "leaf", api.t("SlowMoonShip field station", "SlowMoonShip 的卡牌观察站"),
    api.t("Slowbro’s Card Lab", "呆河马的卡牌研究所"),
    api.t("Explore 50 NFTs, follow one card over time or browse 15 minutes of activity. Each collection is counted separately.",
      "看看 50 枚 NFT 的故事，跟着一张卡去旅行，或翻翻 15 分钟的活动记录。三组数据分开统计。"))}
    ${api.status()}
    <section class="panel feature specimen-plate">
      ${api.badge("book", api.t("Past records", "历史记录"))}
      ${api.heading(api.t("A look at 50 NFTs", "50 枚 NFT 的故事"),
        api.t(`Snapshot ${api.utc(sample.generated_at)}. One newest page of 12 finalized signatures per NFT. Not a live market total.`,
          `快照 ${api.utc(sample.generated_at)}。每枚只取最近 12 条最终确认签名。这不是实时市场合计。`))}
      <div class="stat-grid">
        ${api.stat(api.t("NFTs tracked", "追踪数量"), sample.tracked_nfts, api.t("NFTs", "枚 NFT"))}
        ${api.stat(api.t("Linked payments", "关联付款"), sample.linked_payments)}
        ${api.stat(api.t("Linked awards", "关联发卡"), sample.linked_rewards)}
        ${api.stat(api.t("Openings with a buyback", "开包后回购次数"), sample.closed_cycles)}
      </div>
      <p class="hold-callout"><span>${api.t("Time held before buyback", "回购前持有了多久")}</span>
        <b>${api.txt(holdValue)}</b><small>${hold && hold.n ? api.t(`seconds · median · n=${hold.n}`, `秒 · 中位数 · n=${hold.n}`) : ""}</small></p>
      ${api.note(api.language === "zh" ? sample.statements.hold_zh : sample.statements.hold_en)}
      ${api.note(api.language === "zh" ? sample.statements.coverage_zh : sample.statements.coverage_en)}
    </section>
    <section class="section panel live-case">
      ${api.badge("route", api.t("Continuously observed case", "持续追踪"))}
      ${api.heading(api.t(`The original NFT, ${model.overview.cycles} verified journeys`, `这枚 NFT 的旅程 · ${model.overview.cycles} 次开包和回购`),
        api.t("This journal keeps updating with the public site. Its events are not added to the frozen sample above, even where the same NFT appears in both.",
          "这本笔记随公开站继续更新。即使同一枚 NFT 也出现在这组记录里，两边的事件也不相加。"))}
      <div class="stat-grid">
        ${api.stat(api.t("Verified cycles", "开包后回购次数"), model.overview.cycles)}
        ${api.stat(api.t("Linked payments", "累计关联付款"), api.money(model.overview.paid_atoms), "USDC")}
        ${api.stat(api.t("Buyback payouts", "累计回购到账"), api.money(model.overview.recovered_atoms), "USDC")}
      </div>
      <a class="feature-link" href="${api.url("lifecycle")}">${api.icon("route")}${api.t("Open the featured journal", "打开特色案例")} →</a>
      <p class="sub">${api.t("Featured mint", "特色案例 mint")} · ${api.mintLink(featured.mint)}</p>
    </section>`;
}

export function cohortEconomics(api, cohort) {
  const sample = cohort.overview;
  const payments = cohort.tiers.rows.map((row) => ({
    label: moneyLabel(row.paid_atoms), value: row.linked_payments,
  }));
  const recovery = cohort.tiers.rows.filter((row) => row.direct_cycles).map((row) => ({
    label: `${moneyLabel(row.paid_atoms)} · n=${row.direct_cycles}`,
    value: Math.round(row.direct_recovery_median * 1000) / 10,
  }));
  const missingPayment = sample.linked_rewards + sample.rewards_missing_payment;
  return `<section class="panel">${api.heading(api.t("Fifty-NFT sample", "五十枚 NFT 样本"),
      api.t("Payments are counted whether or not a buyback was matched. Recovery uses direct payments that already have a buyback.",
        "付款按关联发卡计数，不论后来有没有回购。回收率只使用已经回购的直接付款。"))}
      <div class="stat-grid">
        ${api.stat(api.t("Linked payments", "关联付款"), sample.linked_payments)}
        ${api.stat(api.t("Linked awards", "关联发卡"), sample.linked_rewards)}
        ${api.stat(api.t("Awards missing payment", "发卡缺付款"), missingPayment ? `${sample.rewards_missing_payment} / ${missingPayment}` : "—")}
        ${api.stat(api.t("Awards missing buyback", "发卡缺回购"), sample.linked_rewards ? `${sample.rewards_missing_buyback} / ${sample.linked_rewards}` : "—")}
        ${api.stat(api.t("Repeated linked awards", "重复链接发卡"), sample.repeated_linked_rewards)}
        ${api.stat(api.t("Pages capped at 12", "首页达到 12 条"), `${sample.truncated_initial_pages} / ${sample.tracked_nfts}`)}
      </div>
      <div class="section grid">
        <div><h3>${api.t("Linked payments by opening amount", "按开包实付统计的关联付款")}</h3>
          ${api.chart(payments, api.t("Linked payments by opening amount", "按开包实付统计的关联付款"))}</div>
        <div><h3>${api.t("Median cash recovery where a direct buyback exists", "已有直接回购时的回收率中位数")}</h3>
          <p class="sub">${api.t("Line at 100%. Fees are not deducted.", "标线为 100%。未扣除费用。")}</p>
          ${api.chart(recovery, api.t("Median direct cash recovery", "直接付款回收率中位数"), "blue", "%", 100)}</div>
      </div>
      ${smallSampleNote(api, cohort.tiers.rows)}
      ${api.note(api.language === "zh" ? sample.statements.hold_zh : sample.statements.hold_en)}
    </section>`;
}

export function cohortSelector(api, cohort, selected, activity) {
  const options = [`<option value="featured"${selected === "featured" ? " selected" : ""}>${api.t("Featured single NFT", "特色案例 · 原单枚 NFT")}</option>`];
  for (const nft of cohort.nfts.nfts) {
    const prefix = nft.pilot_prefix ? api.t(" · pilot", " · 试点") : "";
    const label = api.t(
      `Sample ${String(nft.position).padStart(2, "0")} · ${nft.closed_cycles} matched${prefix}`,
      `样本 ${String(nft.position).padStart(2, "0")} · ${nft.closed_cycles} 轮已配对${prefix}`,
    );
    options.push(`<option value="${nft.position}"${String(nft.position) === selected ? " selected" : ""}>${api.txt(label)}</option>`);
  }
  for (const nft of activity?.nfts.nfts.filter((item) => item.closed_cycles) || []) {
    const value = `w:${nft.position}`;
    const label = api.t(
      `15-minute window · ${nft.closed_cycles} matched · species unknown`,
      `15 分钟窗口 · ${nft.closed_cycles} 轮已配对 · 物种未定`,
    );
    options.push(`<option value="${value}"${value === selected ? " selected" : ""}>${api.txt(label)}</option>`);
  }
  return `<label class="sub">${api.t("Choose a verified NFT", "切换已核验 NFT")}<select data-nft class="nft-select">${options.join("")}</select></label>`;
}

export function cohortLife(cohort, selected) {
  if (!cohort || selected === "featured") return null;
  const nft = cohort.nfts.nfts.find((item) => String(item.position) === selected);
  if (!nft) return null;
  const paid = nft.cycles.reduce((sum, cycle) => sum + cycle.payment.atoms, 0);
  const recovered = nft.cycles.reduce((sum, cycle) => sum + cycle.buyback.atoms, 0);
  return {
    mint: nft.mint, cycles: nft.cycles, paid_atoms: paid, recovered_atoms: recovered,
    archive_awards: [], position: nft.position, linked_rewards: nft.linked_rewards,
    truncated_page: nft.truncated_page, pilot_prefix: nft.pilot_prefix, closed_cycles: nft.closed_cycles,
  };
}

export function cohortArchive(api, cohort) {
  const manifest = cohort.manifest;
  const cards = manifest.datasets.map((dataset) => `<article class="panel dataset">
      <div class="heading"><h3>${api.txt(api.t(...titles[dataset.key]))}</h3><span class="tag">${api.t("Reviewed", "已审核")}</span></div>
      <p class="sub">${api.t(`${dataset.rows} rows · chain facts or a projection of those facts`, `${dataset.rows} 行 · 链上事实或其投影`)}</p>
      <div class="actions">
        <a class="button" href="./cohort/${dataset.files.csv}" download>${api.icon("download")}CSV</a>
        <a class="button" href="./cohort/${dataset.files.parquet}" download>${api.icon("download")}Parquet</a>
        <a class="button" href="./cohort/${dataset.files.json}" download>${api.icon("download")}JSON</a>
      </div></article>`).join("");
  return `<section class="section">${api.heading(api.t("Records for 50 NFTs", "50 枚 NFT 的记录"),
      api.t("CSV, Parquet and JSON for the same six projections. Hint prices, wallets, memos and valuations are not in the files.",
        "六张投影同时提供 CSV、Parquet 和 JSON。候选价、钱包、memo 和估值不在文件里。"))}
    <div class="catalog">${cards}</div>
    <div class="actions section">
      ${api.external("https://github.com/slowmoonship/pokemon-card-observatory/releases/tag/v0.4.1-cohort50", api.t("Frozen release v0.4.1-cohort50", "冻结版本 v0.4.1-cohort50"))}
      ${api.external("./cohort/" + manifest.dictionary, api.t("Data dictionary", "数据字典"))}
      ${api.external("./cohort/" + manifest.quality, api.t("Quality report", "质量报告"))}
      ${api.external("./cohort/" + manifest.coverage, api.t("Time coverage", "时间覆盖"))}
      ${api.external("./cohort/" + manifest.license_path, api.t("License and sources", "许可与来源"))}
      ${api.external("./cohort/" + manifest.checksums, "SHA256")}
    </div>
    ${cohort.overview.statements.discovery_zh ? api.note(api.language === "zh" ? cohort.overview.statements.discovery_zh : cohort.overview.statements.discovery_en) : ""}
  </section>`;
}

export function activityHome(api, activity) {
  if (!activity) return "";
  const sample = activity.overview;
  const hold = sample.hold_seconds;
  return `<section class="section panel">
    ${api.badge("chart", api.t("Account activity", "账户记录"))}
    ${api.heading(api.t("15 minutes of activity", "15 分钟里发生了什么？"),
      api.t(`${sample.start_utc} → ${sample.end_utc}. These counts stay in their own notebook.`,
        `${sample.start_utc} 至 ${sample.end_utc}。单独统计这段时间的记录。`))}
    <div class="stat-grid">
      ${api.stat(api.t("Verified payments", "已核验付款"), sample.payments)}
      ${api.stat(api.t("Verified awards", "已核验发卡"), sample.rewards)}
      ${api.stat(api.t("Verified buybacks", "已核验回购"), sample.buybacks)}
      ${api.stat(api.t("Openings with a buyback", "开包后回购次数"), sample.closed_cycles)}
    </div>
    <p class="hold-callout"><span>${api.t("Time held before buyback in this period", "这段时间内回购前的持有时长")}</span>
      <b>${api.txt(hold.median)}</b><small>${api.t(`seconds · median · n=${hold.n}`, `秒 · 中位数 · n=${hold.n}`)}</small></p>
    ${api.note(api.language === "zh" ? sample.statements.scope_zh : sample.statements.scope_en)}
    <a class="feature-link" href="${api.url("market")}">${api.icon("chart")}${api.t("Open this window", "查看这个窗口")} →</a>
  </section>`;
}

export function activityMarket(api, activity) {
  if (!activity) return "";
  const sample = activity.overview;
  const tiers = sample.tiers.map((row) => ({
    label: `${row.usdc_atoms / 1e6} USDC · n=${row.cycles}`,
    value: row.cycles,
  }));
  return `<section class="section panel">${api.heading(api.t("Fifteen-minute account window", "十五分钟账户窗口"),
      api.t("Payments, awards and buybacks found from the payment account and observed inventories. Not platform volume.",
        "这些付款、发卡和回购来自付款账户和本窗口观察到的库存账户，不是全平台交易量。"))}
    <div class="stat-grid">
      ${api.stat(api.t("Verified payments", "已核验付款"), sample.payments)}
      ${api.stat(api.t("Verified awards", "已核验发卡"), sample.rewards)}
      ${api.stat(api.t("Verified buybacks", "已核验回购"), sample.buybacks)}
      ${api.stat(api.t("New Pokémon NFTs", "新发现的宝可梦 NFT"), sample.distinct_mints)}
      ${api.stat(api.t("Signature pages", "签名页"), sample.pages)}
      ${api.stat(api.t("Missing transactions", "缺失交易"), sample.missing_transactions)}
    </div>
    <h3>${api.t("Buybacks by opening price", "各价格的开包和回购次数")}</h3>
    ${api.chart(tiers, api.t("Buybacks by opening price", "各价格的开包和回购次数"))}
    <details><summary>${api.t("How we checked these records", "这些记录是怎么核对的？")}</summary>
    ${api.note(api.t(`HTTP attempts ${sample.requests}, timeouts ${sample.timeouts}, HTTP 429 ${sample.rate_limits}. Coverage ${sample.complete ? "complete for the paged accounts" : "incomplete"}.`,
      `HTTP 尝试 ${sample.requests} 次，超时 ${sample.timeouts} 次，429 为 ${sample.rate_limits} 次。已翻页账户的覆盖${sample.complete ? "完整" : "不完整"}。`))}</details>
    ${api.note(api.language === "zh" ? sample.statements.scope_zh : sample.statements.scope_en)}
  </section>`;
}

export function activityEconomics(api, activity) {
  if (!activity) return "";
  const sample = activity.overview;
  const recovery = sample.tiers.map((row) => ({
    label: `${row.usdc_atoms / 1e6} USDC · n=${row.cycles}`,
    value: Math.round(row.median_recovery * 1000) / 10,
  }));
  return `<section class="section panel">${api.heading(api.t("Buybacks over 15 minutes", "15 分钟内的开包和回购"),
      api.t("Median cash recovery where a direct buyback was matched. The summed ratio is shown separately.",
        "回收率中位数只看直接付款后回购的记录。合计比率另外列出。"))}
    <div class="stat-grid">
      ${api.stat(api.t("Closed direct cycles", "直接付款后回购次数"), sample.direct_cycles)}
      ${api.stat(api.t("Median recovery", "回收率中位数"), sample.median_recovery == null ? "—" : `${Math.round(sample.median_recovery * 1000) / 10}%`)}
      ${api.stat(api.t("Summed payout / payment", "回购合计 ÷ 付款合计"), sample.sum_recovery == null ? "—" : `${Math.round(sample.sum_recovery * 1000) / 10}%`)}
      ${api.stat(api.t("Realized difference", "已实现差额"), api.money(sample.recovered_atoms - sample.paid_atoms), "USDC")}
    </div>
    ${api.chart(recovery, api.t("Median direct recovery by opening amount", "按开包金额的直接回收率中位数"), "blue", "%", 100)}
    ${api.note(api.language === "zh" ? sample.statements.recovery_zh : sample.statements.recovery_en)}
  </section>`;
}

export function activityLife(activity, selected) {
  if (!activity || !String(selected).startsWith("w:")) return null;
  const nft = activity.nfts.nfts.find((item) => `w:${item.position}` === selected);
  if (!nft) return null;
  const paid = nft.cycles.reduce((sum, cycle) => sum + cycle.payment.atoms, 0);
  const recovered = nft.cycles.reduce((sum, cycle) => sum + cycle.buyback.atoms, 0);
  return {
    mint: nft.mint, cycles: nft.cycles, paid_atoms: paid, recovered_atoms: recovered,
    archive_awards: [], window: true, identity: nft.identity, closed_cycles: nft.closed_cycles,
  };
}

export function activityArchive(api, activity) {
  if (!activity) return "";
  const manifest = activity.manifest;
  const cards = manifest.datasets.map((dataset) => `<article class="panel dataset">
      <div class="heading"><h3>${api.txt(api.t(...(titles[dataset.key] || [dataset.key, dataset.key])))}</h3><span class="tag">${api.t("Reviewed window", "已审核窗口")}</span></div>
      <p class="sub">${api.t(`${dataset.rows} rows · 15-minute account window`, `${dataset.rows} 行 · 15 分钟账户窗口`)}</p>
      <div class="actions">
        <a class="button" href="./activity/${dataset.files.csv}" download>${api.icon("download")}CSV</a>
        ${dataset.files.parquet ? `<a class="button" href="./activity/${dataset.files.parquet}" download>${api.icon("download")}Parquet</a>` : ""}
        <a class="button" href="./activity/${dataset.files.json}" download>${api.icon("download")}JSON</a>
      </div></article>`).join("");
  return `<section class="section">${api.heading(api.t("15 minutes of activity", "15 分钟的活动记录"),
      api.t("Chain facts from one finalized account window. Restricted platform metadata is not included.",
        "来自一个最终确认账户窗口的链上事实。受限平台元数据没有放进来。"))}
    <div class="catalog">${cards}</div>
    <div class="actions section">
      ${api.external("https://github.com/slowmoonship/pokemon-card-observatory/releases/tag/v0.5.0-window15m", api.t("Window release v0.5.0-window15m", "窗口版本 v0.5.0-window15m"))}
      ${api.external("./activity/" + manifest.dictionary, api.t("Data dictionary", "数据字典"))}
      ${api.external("./activity/" + manifest.quality, api.t("Quality report", "质量报告"))}
      ${api.external("./activity/" + manifest.coverage, api.t("Time coverage", "时间覆盖"))}
      ${api.external("./activity/" + manifest.license_path, api.t("License and sources", "许可与来源"))}
      ${api.external("./activity/" + manifest.checksums, "SHA256")}
    </div>
  </section>`;
}
