const source = [["Source", "来源"], (c) => c.source.join(" · ")];
const updated = [["Snapshot built", "快照生成"], (c, t, utc) => utc(c.generated_at, true)];
const window = [["Coverage", "时间覆盖"], (c, t, utc) => `${utc(c.observation_start)} → ${utc(c.observation_end)}`];
const rows = (get) => [["Rows", "行数"], (c) => String(get(c.data))];
const grain = (en, zh) => [["Granularity", "数据粒度"], (c, t) => t(en, zh)];
const facts = [["Publication basis", "公开依据"], (c, t) =>
  t("Independently verified facts · bounded projection", "独立核验事实 · 限定字段投影")];
const registry = [["License", "使用许可"], () => "BSD-3-Clause"];

export const datasets = [
  {
    key: "card_lifecycle_metrics", title: ["Verified card cycles", "已核验卡牌循环"],
    description: ["Matched opening payment, award, and buyback transactions for one tracked NFT.", "同一枚追踪 NFT 的付款、发卡和回购配对记录。"],
    docs: "#verified-card-cycles", csv: true,
    columns: [grain("One matched cycle", "每行一轮已配对循环"), rows((d) => d.cycles.length), window, updated, source, facts],
  },
  {
    key: "species_market_metrics", title: ["Focus-species registry", "重点物种名录"],
    description: ["Pokédex IDs, names, generations, and research groups.", "图鉴编号、名称、世代与研究分组。"],
    docs: "#focus-species-registry",
    columns: [grain("One species", "每行一个物种"), rows((d) => d.registry.length),
      [["Coverage", "时间覆盖"], (c, t) => t("Static reference", "静态参考名录")], updated, source, registry],
  },
  {
    key: "daily_market_metrics", title: ["Observed daily activity", "已观察的每日活动"],
    description: ["Matched award counts for tracked UTC days with observations.", "按有观测的 UTC 日统计追踪样本的已配对发卡。"],
    docs: "#daily-activity-and-price-tiers",
    columns: [grain("One observed UTC day", "每行一个有观测的 UTC 日"), rows((d) => d.length), window, updated, source, facts],
  },
  {
    key: "machine_metrics", title: ["Opening price tiers", "开包金额档位"],
    description: ["Cycle counts and linked USDC totals by opening payment.", "按开包付款金额汇总循环数和相关 USDC 金额。"],
    docs: "#daily-activity-and-price-tiers",
    columns: [grain("One observed price tier", "每行一个已观察金额档位"), rows((d) => d.length), window, updated, source, facts],
  },
  {
    key: "latest_events", title: ["Latest verified events", "最新已核验事件"],
    description: ["Most recent normalized event records in the tracked cohort.", "追踪样本中最近的标准化事件记录。"],
    docs: "#current-events-overview-and-freshness",
    columns: [grain("One verified transaction", "每行一笔已核验交易"), rows((d) => d.length),
      [["Coverage", "时间覆盖"], ({data}, t, utc) => data.length ?
        `${utc(data.at(-1).timestamp)} → ${utc(data[0].timestamp)}` : "—"], updated, source, facts],
  },
  {
    key: "overview", title: ["Cohort overview", "样本概况"],
    description: ["Published totals, coverage, and the scoped 24-hour count when available.", "公开合计值、覆盖范围，以及可用时的样本近 24 小时计数。"],
    docs: "#current-events-overview-and-freshness",
    columns: [grain("One cohort summary", "每行一项样本汇总"), rows(() => 1), window, updated, source, facts],
  },
  {
    key: "data_status", title: ["Collection status", "采集状态"],
    description: ["Check timestamps, source health, and evidence coverage.", "检查时点、来源健康状态与证据覆盖。"],
    docs: "#current-events-overview-and-freshness",
    columns: [grain("One snapshot status", "每行一项快照状态"), rows(() => 1), window, updated, source, facts],
  },
];

export function saveLifecycleCsv(life) {
  const columns = ["mint", "payment_utc", "award_utc", "buyback_utc", "payment_usdc_atoms", "buyback_usdc_atoms",
    "funding", "payment_signature", "award_signature", "buyback_signature"];
  const iso = ({timestamp}) => new Date(timestamp * 1000).toISOString();
  const table = [columns, ...life.cycles.map(({payment, award, buyback}) => [
    life.mint, iso(payment), iso(award), iso(buyback), payment.atoms, buyback.atoms,
    payment.funding, payment.signature, award.signature, buyback.signature,
  ])];
  const csv = table.map((row) => row.map((value) => '"' + String(value).replaceAll('"', '""') + '"').join(",")).join("\r\n") + "\r\n";
  const url = URL.createObjectURL(new Blob([csv], {type: "text/csv;charset=utf-8"}));
  const download = document.createElement("a");
  download.href = url;
  download.download = "pco-verified-card-cycles.csv";
  download.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
