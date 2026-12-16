/* V1.1.0 PRODUCT-CORE real-Chromium acceptance checks.
 * Usage: PREVIEW_URL=http://127.0.0.1:8769 PLAYWRIGHT_MODULE=... CHROMIUM=... node tests/browser_core.cjs
 * Optional SCREENSHOT_DIR writes full-page screenshots for the matrix.
 */
const assert = require("node:assert/strict");
const { mkdir } = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.PREVIEW_URL || "http://127.0.0.1:8769";
const out = process.env.SCREENSHOT_DIR;
const WIDTHS = [390, 768, 1280, 1440, 1920];
const LANG = ["zh", "en"];
const PACKS = [
  ["bronze", "Bronze", "28 USDT"],
  ["silver", "Silver", "48 USDT"],
  ["gold", "Gold", "88 USDT"],
  ["lucky", "Lucky", "128 USDT"],
  ["storm", "Storm", "184 USDT"],
];

function inspect() {
  const issues = [];
  if (document.documentElement.scrollWidth > innerWidth + 1) issues.push(`page overflow ${document.documentElement.scrollWidth}>${innerWidth}`);
  const visible = selector => [...document.querySelectorAll(selector)].filter(el => {
    if (!el.offsetWidth || !el.offsetHeight) return false;
    const details = el.closest("details");
    if (details && !details.open) return false;
    return getComputedStyle(el).visibility !== "hidden";
  });
  for (const el of visible(".big-prob strong, .metric-grid dd, .key-metrics dd, .mini-metrics dd, .compare-table td, .card-share b, .card-ref b, .rank-value strong, .right-value, .evidence-table td")) {
    if (el.closest(".scope-panel")) continue;
    if (/^(—|NaN|undefined|Infinity)$/.test(el.innerText.trim())) {
      if (!el.closest(".compare-table") || !/^Lucky$/.test(el.closest("tr")?.querySelector("th")?.innerText || "")) {
        issues.push("placeholder " + el.innerText.trim());
      }
    }
    const tree = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (tree.nextNode()) {
      const node = tree.currentNode;
      for (const match of node.data.matchAll(/[+\-]?\$?\d[\d,.]*%?|USDT/g)) {
        const range = document.createRange();
        range.setStart(node, match.index);
        range.setEnd(node, match.index + match[0].length);
        if (range.getClientRects().length > 1) issues.push("split " + match[0]);
      }
    }
  }
  for (const el of visible(".big-prob strong, .key-metrics dd, .card-share b, .card-ref b, .right-value, .rank-value strong")) {
    if (el.scrollWidth > el.clientWidth + 1) issues.push("clipped " + el.innerText.trim());
  }
  for (const link of visible(".author-links a")) {
    const rect = link.getBoundingClientRect();
    const main = document.querySelector("main").getBoundingClientRect();
    if (rect.width < 44 || rect.height < 44 || rect.right > innerWidth || rect.top < main.bottom - 1) {
      issues.push("author link overlap/size " + link.getAttribute("href"));
    }
  }
  return [...new Set(issues)];
}

async function settle(page) {
  return page.evaluate(async () => {
    for (const img of document.images) img.loading = "eager";
    const states = await Promise.all([...document.images].map(img => Promise.race([
      img.decode().then(() => ({ src: img.getAttribute("src"), ok: true }), () => ({ src: img.getAttribute("src"), ok: false })),
      new Promise(resolve => setTimeout(() => resolve({ src: img.getAttribute("src"), ok: false, timeout: true }), 15000)),
    ])));
    return {
      total: states.length,
      failed: states.filter(x => !x.ok).slice(0, 12),
      hiddenBroken: [...document.images].filter(i => !i.complete || !i.naturalWidth).map(i => i.getAttribute("src")).slice(0, 12),
    };
  });
}

async function main() {
  if (out) await mkdir(out, { recursive: true });
  const errors = [];
  const catalog = await (await fetch(`${base}/core-packs.json`)).json();
  const observedOn = catalog.data_observed_on;
  const bronzeHistSlots = catalog.packs.find(p => p.key === "bronze").rankings.denominators.historical_slots.toLocaleString("en-US");
  const goldSim100 = catalog.packs.find(p => p.key === "gold").draw_scenarios["100"].simulation;
  const goldSetLabel = `${goldSim100.sets_eligible} / ${goldSim100.sets_total}`;
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM, args: ["--no-sandbox"] });
  try {
    for (const width of WIDTHS) {
      for (const lang of LANG) {
        const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 1000 } });
        page.on("pageerror", e => errors.push(`${width}-${lang} pageerror: ${e.message}`));
        page.on("console", m => { if (m.type() === "error") errors.push(`${width}-${lang} console: ${m.text()}`); });
        page.on("requestfailed", r => errors.push(`${width}-${lang} requestfailed: ${r.url()} ${r.failure()?.errorText}`));

        for (const [key, name, price] of PACKS) {
          const tag = `pack-${key}-${lang}-${width}`;
          await page.goto(`${base}/?view=pack&lang=${lang}&pack=${key}`);
          await page.waitForSelector("h1");
          assert.equal(await page.locator("h1").innerText(), lang === "zh" ? "卡包统计" : "Pack Stats", tag);
          assert.equal(await page.locator("#core-nav a").count(), 3, tag);
          assert.equal(await page.locator("#core-nav a[aria-current=page]").count(), 1, tag);
          assert.deepEqual(await page.locator(".pack-chip .pack-name").allTextContents(), PACKS.map(p => p[1]), tag);
          assert.deepEqual(await page.locator(".pack-chip .pack-price").allTextContents(), PACKS.map(p => p[2]), tag);
          assert.equal(await page.locator(".pack-chip.current .pack-name").innerText(), name, tag);
          assert.equal(await page.locator(".pack-chip").count(), 5, tag);
          assert.equal(await page.locator(".card-tile").count(), 5, tag);
          assert.equal(await page.locator("details[open]").count(), 0, `${tag} details must start folded`);
          assert.equal(await page.locator(".top-cards .card-tile img").count(), 5, tag);
          // Header date is derived from the current data and matches the catalog cutoff.
          assert.equal(await page.locator("#data-date").getAttribute("datetime"), observedOn, tag);
          const scopeLine = await page.locator(".top-cards .scope-line").innerText();
          assert.match(scopeLine, lang === "zh" ? /不是当前剩余卡池/ : /not a live remaining-pool probability/, tag);
          // First-screen answer must be non-empty and specific to the pack.
          const big = (await page.locator("#return-panel .big-prob strong").innerText()).trim();
          assert.match(big, /^\d+(\.\d+)?%$/, `${tag} big prob ${big}`);
          const keyMetrics = await page.locator("#return-panel .key-metrics dd").allTextContents();
          assert.equal(keyMetrics.length, 3, tag);
          assert(keyMetrics.every(v => v.trim() && !/^—$/.test(v.trim())), `${tag} blank metric ${keyMetrics}`);
          if (key === "lucky") {
            assert.match(await page.locator("#return-panel").innerText(), lang === "zh" ? /尚未核实/ : /not yet verified/i);
            assert.equal(await page.locator("#return-panel").innerText().then(t => /首小时回购回本概率|First-hour buyback break-even probability/.test(t)), false);
          } else {
            const fh = await page.locator("#return-panel").innerText();
            assert.match(fh, lang === "zh" ? /首小时回购回本概率/ : /First-hour buyback break-even probability/, tag);
            assert.match(fh, lang === "zh" ? /不代表实际到账/ : /not the amount you will actually receive/, tag);
            assert.match(fh, lang === "zh" ? /全渠道历史卡池模型/ : /all-channel historical-pool model/, tag);
          }
          // Comparison table has all five packs; Lucky has no buyback ranking.
          const compare = await page.locator("#compare").innerText();
          assert.match(compare, /Lucky/);
          assert.equal(await page.locator("#compare tbody tr").count(), 5, tag);
          assert.equal(await page.locator("#compare thead th").count(), 7, tag);
          assert.match(compare, lang === "zh" ? /首小时平均收益率/ : /First-hour average return/, tag);
          assert.equal(await page.locator("#compare .rank-badge").count(), 0, tag);
          assert.equal(/#[1-4]\b/.test(await page.locator("#compare tbody").innerText()), false, `${tag} rank marker still present`);
          assert.match(compare, lang === "zh" ? /首小时平均收益率 = 平均盈亏/ : /First-hour average return = average P&L/, tag);
          if (key === "lucky") assert.match(compare, lang === "zh" ? /不展示回购概率|未核实/ : /not shown|unverified/i, tag);
          // Complementary ratio labels must always add up to 100.00%, never 100.01%.
          const ratioPairs = await page.locator(".ratio-labels").evaluateAll(els => els.map(el => [...el.querySelectorAll("b")].map(b => parseFloat(b.innerText.replace(/[^0-9.]/g, "")))));
          for (const pair of ratioPairs) {
            assert.equal(pair.length, 2, tag);
            assert.ok(Math.abs(pair[0] + pair[1] - 100) < 0.005, `${tag} complementary probabilities sum ${pair[0] + pair[1]}`);
          }
          if (width === 390) {
            const scrollInfo = await page.locator(".top-cards .card-row").evaluate(row => {
              const card = row.querySelector(".card-tile");
              return { scrollWidth: row.scrollWidth, clientWidth: row.clientWidth, cardWidth: card.getBoundingClientRect().width, visible: row.clientWidth / card.getBoundingClientRect().width };
            });
            assert.ok(scrollInfo.scrollWidth > scrollInfo.clientWidth + 20, `${tag} local horizontal card scroll expected ${JSON.stringify(scrollInfo)}`);
            assert.ok(scrollInfo.visible >= 2.8 && scrollInfo.visible <= 3.8, `${tag} expected ~3-3.5 cards visible, got ${scrollInfo.visible}`);
            assert.ok(scrollInfo.cardWidth >= 85, `${tag} mobile card too narrow ${scrollInfo.cardWidth}`);
            const compareHeight = await page.locator("#compare").evaluate(el => el.getBoundingClientRect().height);
            assert.ok(compareHeight < 560, `${tag} mobile compare too tall ${compareHeight}`);
          }
          // No broken images and no layout overflow.
          const settled = await settle(page);
          assert.equal(settled.failed.length, 0, `${tag} images ${JSON.stringify(settled.failed)}`);
          assert.equal(settled.hiddenBroken.length, 0, `${tag} broken ${JSON.stringify(settled.hiddenBroken)}`);
          const issues = await page.evaluate(inspect);
          assert.deepEqual(issues, [], `${tag} layout ${JSON.stringify(issues)}`);
          if (out) {
            await page.screenshot({ path: path.join(out, `${tag}.png`), fullPage: true });
          }
        }

        // Secondary pages checked across every width and language (screenshots only key desktop/mobile).
        for (const [view, url] of [
          ["pokemon", `${base}/?view=pokemon&lang=${lang}&pack=storm&dex=25`],
          ["global", `${base}/?view=global&lang=${lang}`],
        ]) {
          const tag = `${view}-${lang}-${width}`;
          await page.goto(url);
          await page.waitForSelector("h1");
          assert.equal(await page.locator("h1").innerText(), view === "pokemon"
            ? (lang === "zh" ? "宝可梦统计" : "Pokémon Stats")
            : (lang === "zh" ? "全局统计" : "Global Stats"), tag);
          const settled = await settle(page);
          assert.equal(settled.failed.length, 0, `${tag} images ${JSON.stringify(settled.failed)}`);
          assert.equal(settled.hiddenBroken.length, 0, `${tag} broken ${JSON.stringify(settled.hiddenBroken)}`);
          const issues = await page.evaluate(inspect);
          assert.deepEqual(issues, [], `${tag} layout ${JSON.stringify(issues)}`);
          if (view === "global") {
            assert.match(await page.locator(".accent-note").innerText(), lang === "zh" ? /不等同于已核验的实际付款到账/ : /not presented as verified actual payment receipt/);
            assert.equal(await page.locator(".global-table tbody tr").count(), 5, tag);
            assert.equal(await page.locator(".daily-table tbody tr").count() > 30, true, tag);
            assert.equal(await page.locator(".big-prob").count(), 0, tag);
          } else {
            assert.equal(await page.locator(".pill-button[aria-current=true]").filter({ hasText: "Storm" }).count(), 1, tag);
            assert.match(await page.locator("#species-detail h2").innerText(), lang === "zh" ? /皮卡丘/ : /Pikachu/, tag);
            assert(await page.locator(".species-card-row").count() > 5, tag);
          }
          if (out && [390, 1440].includes(width)) {
            await page.screenshot({ path: path.join(out, `${tag}.png`), fullPage: true });
          }
        }

        // Interaction checks once per language at desktop width.
        if (width === 1440) {
          await page.goto(`${base}/?view=pack&lang=${lang}&pack=bronze`);
          await page.waitForSelector("h1");
          const before = await page.locator(".card-tile").first().innerText();
          await page.locator(".scope-toggle a").nth(1).click();
          await page.waitForURL(/scope=all/);
          await page.waitForSelector(".card-tile");
          const after = await page.locator(".card-tile").first().innerText();
          assert.notEqual(before, after, `${lang} scope toggle must change data`);
          assert.ok(after.includes(bronzeHistSlots), `${lang} all-channel denominator ${bronzeHistSlots} missing from ${after}`);
          await page.getByRole("link", { name: lang === "zh" ? /TOP 10/ : /TOP 10/ }).first().click();
          await page.waitForURL(/top=10/);
          assert.equal(await page.locator(".card-tile").count(), 10);
          await page.locator(".card-tile").first().click();
          await page.waitForSelector("dialog[open]");
          const dialogText = await page.locator("dialog[open]").innerText();
          assert.match(dialogText, lang === "zh" ? /历史参考卡值中位数/ : /Historical reference median/);
          assert.match(dialogText, lang === "zh" ? /首小时 90% 模型回购/ : /First-hour 90% modeled buyback/);
          await page.keyboard.press("Escape");
          assert.equal(await page.locator("dialog[open]").count(), 0);
          // Physical pack selector link restores selection after reload.
          await page.goto(`${base}/?view=pack&lang=${lang}&pack=storm`);
          await page.waitForSelector("h1");
          assert.equal(await page.locator(".pack-chip.current .pack-name").innerText(), "Storm");
          await page.reload();
          await page.waitForSelector("h1");
          assert.equal(await page.locator(".pack-chip.current .pack-name").innerText(), "Storm");
          // Multi-draw 100 research scenario and 1-24h rule.
          await page.goto(`${base}/?view=pack&lang=${lang}&pack=gold&draws=100&rule=hours_1_24`);
          await page.waitForSelector("#draw-study");
          assert.equal(await page.locator("#draw-study").evaluate(el => el.open), true);
          const drawText = await page.locator("#draw-study").innerText();
          assert.ok(drawText.includes(goldSetLabel), `${lang} gold 100-draw scope ${goldSetLabel} missing`);
          assert.match(drawText, lang === "zh" ? /研究情景/ : /research only/);
          assert.equal(await page.locator("#draw-study .metric-grid dd").count(), 4);
          // Lucky multi-draw offers reference-value simulation only.
          await page.goto(`${base}/?view=pack&lang=${lang}&pack=lucky&draws=10`);
          await page.waitForSelector("#draw-study");
          assert.equal(await page.locator("#draw-study .pill-group").count(), 1);
          assert.equal(await page.locator("#draw-study .pill-group a").count(), 3);
          // Secondary high/low starts with TOP 5 and expands to TOP 10.
          await page.goto(`${base}/?view=pack&lang=${lang}&pack=bronze`);
          await page.waitForSelector("h1");
          assert.equal(await page.locator("details[open]").count(), 0);
          const high = page.locator("#high-value");
          await high.locator("summary").click();
          assert.equal(await high.locator(".rank-row:visible").count(), 5);
          await high.locator("[data-expand-list]").click();
          assert.equal(await high.locator(".rank-row:visible").count(), 10);
          // All five pack direct selection URLs.
          for (const [key, name] of PACKS) {
            await page.goto(`${base}/?view=pack&lang=${lang}&pack=${key}`);
            await page.waitForSelector("h1");
            assert.equal(await page.locator(".pack-chip.current .pack-name").innerText(), name);
            assert.equal(await page.locator(".big-prob strong").count(), 1);
          }
        }
        await page.close();
      }
    }
    // Old archive still works.
    const archive = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    archive.on("pageerror", e => errors.push("archive pageerror: " + e.message));
    await archive.goto(`${base}/archive.html`);
    await archive.waitForSelector("h1");
    assert.match(await archive.locator("h1").innerText(), /Pokémon card collection archive|宝可梦卡牌收藏档案/);
    await archive.close();
    assert.deepEqual(errors, [], JSON.stringify(errors.slice(0, 10), null, 1));
    console.log("V1.1.0 PRODUCT-CORE Chromium checks passed:", WIDTHS.length * LANG.length * (PACKS.length + 2), "page checks");
  } finally {
    await browser.close().catch(() => {});
  }
}

main().catch(error => { console.error(error); process.exit(1); });
