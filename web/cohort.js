const titles = {
  verified_gacha_payments: ["Verified opening payments", "已核验开包付款"],
  verified_card_rewards: ["Verified card awards", "已核验发卡"],
  verified_buybacks: ["Verified buybacks", "已核验回购"],
  verified_nft_cycles: ["Verified cash cycles", "已核验现金闭环"],
  daily_verified_activity: ["Verified activity by day", "按日汇总的已核验活动"],
  tracked_nft_registry: ["Tracked NFT registry", "有链接发卡的 NFT 名录"],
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
    api.t("A small Pokémon card field station. The frozen sample and the live card are kept in separate notebooks.",
      "一座小小的宝可梦卡牌观察站。冻结研究样本和持续观察的那张卡，记在两本不同的笔记里。"))}
    ${api.status()}
    <section class="panel feature specimen-plate">
      ${api.badge("book", api.t("Frozen research sample", "冻结研究样本"))}
      ${api.heading(api.t("Fifty-NFT signature pages", "五十枚 NFT 的签名页"),
        api.t(`Snapshot ${api.utc(sample.generated_at)}. One newest page of 12 finalized signatures per NFT. Not a live market total.`,
          `快照 ${api.utc(sample.generated_at)}。每枚只取最近 12 条最终确认签名。这不是实时市场合计。`))}
      <div class="stat-grid">
        ${api.stat(api.t("Frozen queue", "冻结队列"), sample.tracked_nfts, api.t("NFTs", "枚 NFT"))}
        ${api.stat(api.t("Linked payments", "已链接付款"), sample.linked_payments)}
        ${api.stat(api.t("Linked awards", "已链接发卡"), sample.linked_rewards)}
        ${api.stat(api.t("Closed buyback loops", "完整回购闭环"), sample.closed_cycles)}
      </div>
      <p class="hold-callout"><span>${api.t("Conditional hold, matched buybacks only", "条件性持有时间 · 只含已配对回购")}</span>
        <b>${api.txt(holdValue)}</b><small>${hold && hold.n ? api.t(`seconds · median · n=${hold.n}`, `秒 · 中位数 · n=${hold.n}`) : ""}</small></p>
      ${api.note(api.language === "zh" ? sample.statements.hold_zh : sample.statements.hold_en)}
      ${api.note(api.language === "zh" ? sample.statements.coverage_zh : sample.statements.coverage_en)}
    </section>
    <section class="section panel live-case">
      ${api.badge("route", api.t("Continuously observed case", "持续更新的链上观察案例"))}
      ${api.heading(api.t(`The original NFT, ${model.overview.cycles} verified journeys`, `原来的那枚 NFT，${model.overview.cycles} 轮已核验循环`),
        api.t("This journal keeps updating with the public site. Its events are not added to the frozen sample above, even where the same NFT appears in both.",
          "这本笔记随公开站继续更新。即使同一枚 NFT 也出现在冻结样本里，两边的事件也不相加。"))}
      <div class="stat-grid">
        ${api.stat(api.t("Verified cycles", "已核验循环"), model.overview.cycles)}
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
        "付款按已链接发卡计数，不论后来有没有回购。回收率只使用已经回购的直接付款。"))}
      <div class="stat-grid">
        ${api.stat(api.t("Linked payments", "已链接付款"), sample.linked_payments)}
        ${api.stat(api.t("Linked awards", "已链接发卡"), sample.linked_rewards)}
        ${api.stat(api.t("Awards missing payment", "发卡缺付款"), missingPayment ? `${sample.rewards_missing_payment} / ${missingPayment}` : "—")}
        ${api.stat(api.t("Awards missing buyback", "发卡缺回购"), sample.linked_rewards ? `${sample.rewards_missing_buyback} / ${sample.linked_rewards}` : "—")}
        ${api.stat(api.t("Repeated linked awards", "重复链接发卡"), sample.repeated_linked_rewards)}
        ${api.stat(api.t("Pages capped at 12", "首页达到 12 条"), `${sample.truncated_initial_pages} / ${sample.tracked_nfts}`)}
      </div>
      <div class="section grid">
        <div><h3>${api.t("Linked payments by opening amount", "按开包实付统计的已链接付款")}</h3>
          ${api.chart(payments, api.t("Linked payments by opening amount", "按开包实付统计的已链接付款"))}</div>
        <div><h3>${api.t("Median cash recovery where a direct buyback exists", "已有直接回购时的回收率中位数")}</h3>
          <p class="sub">${api.t("Line at 100%. Fees are not deducted.", "标线为 100%。未扣除费用。")}</p>
          ${api.chart(recovery, api.t("Median direct cash recovery", "直接付款回收率中位数"), "blue", "%", 100)}</div>
      </div>
      ${smallSampleNote(api, cohort.tiers.rows)}
      ${api.note(api.language === "zh" ? sample.statements.hold_zh : sample.statements.hold_en)}
    </section>`;
}

export function cohortSelector(api, cohort, selected) {
  const options = [`<option value="featured"${selected === "featured" ? " selected" : ""}>${api.t("Featured single NFT", "特色案例 · 原单枚 NFT")}</option>`];
  for (const nft of cohort.nfts.nfts) {
    const prefix = nft.pilot_prefix ? api.t(" · pilot", " · 试点") : "";
    const label = api.t(
      `Sample ${String(nft.position).padStart(2, "0")} · ${nft.closed_cycles} matched${prefix}`,
      `样本 ${String(nft.position).padStart(2, "0")} · ${nft.closed_cycles} 轮已配对${prefix}`,
    );
    options.push(`<option value="${nft.position}"${String(nft.position) === selected ? " selected" : ""}>${api.txt(label)}</option>`);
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
  return `<section class="section">${api.heading(api.t("Reviewed 50-NFT tables", "已审核的 50 枚样本表"),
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
