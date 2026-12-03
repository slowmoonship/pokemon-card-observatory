import { profiles } from "./species.js";

export const posterOptions = [
  ["finding", "Research finding", "研究发现"],
  ["lifecycle", "One card’s travel journal", "一张卡牌的旅行日志"],
  ["family", "Eevee family comparison", "伊布家族比较"],
  ["species", "Species registry coverage", "图鉴物种覆盖"],
  ["recovery", "Confirmed cash recovery", "已确认现金回收率"],
  ["daily", "Recent observed activity", "近期已观察活动"],
  ["price", "Opening price tiers", "开包金额档位"],
];

const dimensions = {"16:9": [1600, 900], "1:1": [1200, 1200], "4:5": [1080, 1350]};
const artFor = {lifecycle: "pond", finding: "pond", family: "album", species: "album", recovery: "desk", daily: "desk", price: "desk"};
const typeLabel = {
  normal: ["Normal", "一般"], water: ["Water", "水"], electric: ["Electric", "电"], fire: ["Fire", "火"],
  psychic: ["Psychic", "超能力"], dark: ["Dark", "恶"], grass: ["Grass", "草"], ice: ["Ice", "冰"], fairy: ["Fairy", "妖精"],
};
const timestamp = (seconds) => new Date(seconds * 1000).toISOString().slice(0, 19).replace("T", " ");
const cash = (atoms) => (atoms / 1e6).toLocaleString("en-US", {maximumFractionDigits: 6});
const timeLabel = (seconds, zh) => {
  const minutes = Math.floor(seconds / 60);
  return minutes ? `${minutes}${zh ? " 分 " : "m "}${seconds % 60}${zh ? " 秒" : "s"}` : `${seconds}${zh ? " 秒" : "s"}`;
};

async function imageFor(category, illustrations) {
  const file = illustrations[artFor[category]];
  if (!file) return null;
  const image = new Image();
  image.src = "./assets/" + file;
  try {
    await image.decode();
    return image;
  } catch {
    return null;
  }
}

export async function poster(contracts, category, ratio, locale, illustrations, archiveOnly) {
  const image = await imageFor(category, illustrations);
  const zh = locale === "zh";
  const t = (en, cn) => zh ? cn : en;
  const title = posterOptions.find((entry) => entry[0] === category)[zh ? 2 : 1];
  const [width, height] = dimensions[ratio];
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  const pad = Math.round(width * .065);
  const span = width - 2 * pad;
  const styles = getComputedStyle(document.documentElement);
  const token = (name) => styles.getPropertyValue("--" + name).trim();
  const theme = ["green", "blue", "pink", "yellow"].map(token);
  const ink = token("ink");
  const muted = token("muted");
  const paper = token("paper");
  const label = (value, x, y, size, options = {}) => {
    const {color = ink, maxWidth = span, serif = false, weight = 650} = options;
    ctx.font = `${weight} ${size}px ${token(serif ? "display" : "sans")}`;
    ctx.fillStyle = color;
    ctx.fillText(String(value), x, y, maxWidth);
  };
  const box = (x, y, w, h, color, radius = 18) => {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, radius);
    ctx.fill();
  };
  ctx.fillStyle = token("cream");
  ctx.fillRect(0, 0, width, height);
  const top = Math.round(Math.min(width * .205, height * .23));
  const bottom = height - 125;
  box(pad - 20, 25, span + 40, top - 42, theme[0]);
  label("SlowMoonShip  /  Pokémon Card Observatory", pad, 65, 24, {color: muted, maxWidth: image ? span * .71 : span});
  label(title, pad, top - 48, Math.min(66, width * .065), {serif: true, maxWidth: image ? span * .72 : span});
  if (image) {
    const w = Math.round(span * .23), h = top - 42, x = width - pad + 20 - w, y = 25;
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, [0, 18, 18, 0]);
    ctx.clip();
    const scale = Math.max(w / image.width, h / image.height);
    ctx.drawImage(image, x + (w - image.width * scale) / 2, y + (h - image.height * scale) / 2, image.width * scale, image.height * scale);
    ctx.restore();
  }

  const life = contracts.card_lifecycle_metrics.data;
  const fullRegistry = contracts.species_market_metrics.data.registry;
  const fullCycles = life.cycles;
  const direct = fullCycles.map((row, index) => ({row, number: index + 1})).filter(({row}) => row.payment.funding === "direct");
  const registryView = ["species", "family"].includes(category);
  let sample = registryView ? fullRegistry.length : fullCycles.length;
  let summary = "";
  let bars = [];
  let cycles = [];
  let family = [];
  let range = null;
  if (category === "lifecycle") {
    const archives = new Set(life.archive_awards);
    const eligible = fullCycles.map((row, index) => ({row, number: index + 1}))
      .filter(({row}) => !archiveOnly || archives.has(row.award.signature));
    cycles = eligible.slice(ratio === "16:9" ? -4 : -6);
    sample = eligible.length;
    range = cycles.length ? [timestamp(cycles[0].row.payment.timestamp), timestamp(cycles.at(-1).row.buyback.timestamp)] : null;
    summary = t(`One NFT · ${cycles.length} of ${sample} verified cycles · UTC · amounts in USDC`,
      `单枚 NFT · 展示 ${sample} 轮已核验循环中的 ${cycles.length} 轮 · UTC · 金额单位 USDC`);
  } else if (category === "family") {
    family = fullRegistry.filter((row) => row.eevee_family);
    sample = family.length;
    summary = t("Eevee and its evolutions by type and generation", "按属性与世代比较伊布及其进化型");
  } else if (category === "species") {
    bars = [["ordinary", "Ordinary", "普通"], ["legendary", "Legendary", "传说"], ["mythical", "Mythical", "幻之"]]
      .map(([key, en, cn]) => [t(en, cn), fullRegistry.filter((row) => row.group === key).length]);
    summary = t("Registered focus species by research group", "按研究分组统计重点物种名录");
  } else if (category === "recovery") {
    bars = direct.slice(-8).map(({row, number}) => [
      t(`Cycle ${number}`, `循环 ${number}`), Number((100 * row.buyback.atoms / row.payment.atoms).toFixed(1)), "%",
    ]);
    sample = direct.length;
    summary = t(`Payout / direct payment before fees · ${bars.length} of ${sample} cycles`,
      `回购到账 ÷ 直接付款，未扣费用 · 展示 ${sample} 轮中的 ${bars.length} 轮`);
  } else if (category === "daily") {
    bars = contracts.daily_market_metrics.data.slice(-8).map((row) => [row.date, row.cycles]);
    summary = t(`Matched awards · ${bars.length} most recent observed UTC days · one NFT`,
      `单枚 NFT 已配对发卡 · 有观测的最近 ${bars.length} 个 UTC 日`);
  } else if (category === "price") {
    const rows = contracts.machine_metrics.data;
    bars = rows.slice(0, 8).map((row) => [cash(row.price_atoms) + " USDC", row.cycles]);
    summary = t(`First ${bars.length} of ${rows.length} observed price tiers · matched cycle counts`,
      `按金额升序展示 ${rows.length} 个已观察档位中的前 ${bars.length} 个 · 配对循环数`);
  } else {
    bars = [[t("Opening payments", "累计关联付款"), life.paid_atoms / 1e6, " USDC", cash(life.paid_atoms)],
      [t("Buyback payouts", "累计回购到账"), life.recovered_atoms / 1e6, " USDC", cash(life.recovered_atoms)]];
    summary = t(`One NFT · ${sample} verified cycles · includes routed funding`, `单枚 NFT · ${sample} 轮已核验循环 · 包含中转入金`);
  }

  label(summary, pad, top + 25, 27, {color: muted, weight: 600});
  const contentTop = top + 50;
  const available = bottom - contentTop;
  if (cycles.length) {
    const line = available / cycles.length;
    const part = span / 3;
    cycles.forEach(({number, row}, i) => {
      const y = contentTop + line * i;
      box(pad, y, span, line - 7, paper);
      label(t(`Cycle ${number} · Hold `, `循环 ${number} · 持有 `) + timeLabel(row.buyback.timestamp - row.award.timestamp, zh),
        pad + 16, y + 24, 21);
      [
        [row.payment, t("Opening payment", "开包付款"), cash(row.payment.atoms), theme[3]],
        [row.award, t("Card issued", "卡牌发出"), "", theme[1]],
        [row.buyback, t("Buyback settled", "回购到账"), cash(row.buyback.atoms), theme[2]],
      ].forEach(([event, name, amount, color], col) => {
        const x = pad + col * part + 12;
        const details = amount ? `${name} · ${amount}` : name;
        box(x, y + 33, part - 24, line - 48, color, 8);
        const textSize = Math.min(25, (line - 47) * .33);
        const center = y + 33 + (line - 48) / 2;
        label(details, x + 10, center - 3, textSize, {maxWidth: part - 42});
        label(timestamp(event.timestamp), x + 10, center + textSize + 2, textSize, {color: muted, maxWidth: part - 42});
      });
    });
  } else if (family.length) {
    const gap = 10;
    const col = (span - 2 * gap) / 3;
    const rowHeight = Math.min(available / Math.ceil(family.length / 3) - gap, 168);
    family.forEach((entry, i) => {
      const x = pad + (i % 3) * (col + gap);
      const y = contentTop + Math.floor(i / 3) * (rowHeight + gap);
      box(x, y, col, rowHeight, theme[i % theme.length]);
      label("#" + String(entry.id).padStart(3, "0"), x + 16, y + 26, 21, {color: muted});
      label(t(entry.en, entry.zh), x + 16, y + rowHeight * .56, 32, {maxWidth: col - 32});
      const type = typeLabel[profiles[entry.id]?.[1]];
      const generation = entry.generation.split("-").at(-1).toUpperCase();
      label((type ? t(...type) + " · " : "") + t("Gen. " + generation, "第 " + generation + " 世代"),
        x + 16, y + rowHeight - 17, 23, {maxWidth: col - 32});
    });
  } else {
    const line = Math.min(available / Math.max(1, bars.length), 200);
    const chartTop = contentTop + (available - line * bars.length) * .36;
    const max = Math.max(1, ...bars.map((r) => r[1]));
    const barLeft = pad + span * .33, barWidth = span * .44;
    bars.forEach(([name, value, unit = "", display = value], i) => {
      const y = chartTop + line * (i + .6);
      const textSize = Math.min(38, line * .48);
      const barHeight = Math.min(23, line * .33);
      label(name, pad, y, textSize, {maxWidth: span * .31});
      box(barLeft, y - barHeight + 2, barWidth, barHeight, paper, 6);
      if (value > 0) box(barLeft, y - barHeight + 2, barWidth * value / max, barHeight, theme[i % theme.length], 6);
      label(display + unit, barLeft + barWidth + 16, y, textSize, {maxWidth: span * .20});
    });
    if (!bars.length) label(t("No verified observations available", "暂无已核验观察记录"), pad, contentTop + 65, 33);
  }
  const status = contracts.data_status;
  const start = range?.[0] ?? status.observation_start.slice(0, 16).replace("T", " ");
  const end = range?.[1] ?? status.observation_end.slice(0, 16).replace("T", " ");
  box(pad - 20, bottom + 4, span + 40, 92, paper);
  const source = registryView ? t("PokéAPI · focus-species registry", "PokéAPI · 重点物种名录") : t("Solana mainnet · finalized", "Solana 主网 · 已最终确认");
  label(t(`Source: ${source}  /  n = ${sample}`, `来源：${source}  /  样本量 ${sample}`), pad, bottom + 40, 23);
  label(registryView ? t(`Snapshot: ${status.generated_at.slice(0, 10)} UTC`, `快照日期：${status.generated_at.slice(0, 10)} UTC`) :
    `${start} → ${end} UTC`, pad, bottom + 72, 22, {color: muted});
  return canvas.toDataURL("image/png");
}
