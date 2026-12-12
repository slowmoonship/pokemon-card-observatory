/* Run against a prepared preview with Playwright and Chromium installed. */
const assert = require("node:assert/strict");
const { mkdir } = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.PREVIEW_URL || "http://127.0.0.1:8768";
const output = process.env.SCREENSHOT_DIR;
const local = process.env.LOCAL_RESEARCH === "true";

async function verify() {
  if (output) await mkdir(output, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    for (const width of [1440, 390]) {
      for (const lang of ["zh", "en"]) {
        const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 1000 } });
        const errors = [];
        const load = [];
        page.on("pageerror", error => errors.push(error.message));
        page.on("requestfailed", request => errors.push(request.url()));
        page.on("response", response => {
          if (response.status() >= 400) errors.push(response.url());
          if (response.url().endsWith("binance-research.json")) load.push(response.url());
        });
        const opening = Date.now();
        await page.goto(`${base}/?lang=${lang}`);
        await page.getByRole("heading", { level: 1, name: "BW × Renaiss 128" }).waitFor();
        const initialMs = Date.now() - opening;
        async function check(view) {
          assert.equal(await page.locator("h1").count(), 1);
          assert.equal(await page.locator("#binance-nav a").count(), 3);
          assert.equal(await page.locator("#binance-nav [aria-current=page]").count(), 1);
          assert.equal(await page.locator("#data-date").getAttribute("datetime"), view === "global" ? "2026-12-12" : "2026-12-06");
          assert.equal(await page.locator(".banner").count(), 0);
          assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), view);
          if (output) {
            await page.evaluate(async () => {
              for (const img of document.images) img.loading = "eager";
              await Promise.allSettled([...document.images].map(img => img.decode()));
            });
            await page.screenshot({ path: path.join(output, `${view}-${lang}-${width}.png`), fullPage: true });
          }
        }
        await check("pack");
        assert.equal(await page.locator(".rank-grid").first().locator("li").count(), 20);
        assert.equal(await page.locator(".rank-grid").nth(1).locator(".card-placeholder a").count(), 20);
        await page.getByText("128 USDT", {exact:true}).waitFor();
        if (!local) assert.equal(await page.locator(".chart").first().locator("li").count(), 4);
        await page.locator("#set-select").selectOption("158");
        await page.waitForURL(/set=158/);
        await page.locator("#main").getByText("287", { exact: true }).first().waitFor();
        assert.equal(await page.locator("#set-select").inputValue(), "158");
        await page.locator('a[href*="draws=1000"]').click();
        await page.locator("#draw-study").getByText(lang === "zh" ? /不足 1000/ : /fewer than 1,000/).waitFor();
        await page.locator('a[href*="draws=100#"]').click();
        await page.locator("#draw-study").getByText("95%", { exact: true }).waitFor();
        if (local) {
          assert(await page.locator("#draw-study .metric-grid dd").first().isVisible());
          const anchor = page.locator(".rank-panel ol .rank-row a").first();
          assert(await anchor.getAttribute("href"));
        }
        const source = page.locator(".card-placeholder a").first();
        assert.match(await source.getAttribute("href"), /^https:\/\//);
        await page.locator("#binance-nav a").nth(1).click();
        const heading = lang === "zh" ? "宝可梦" : "Pokémon";
        await page.getByRole("heading", { name: heading, exact: true, level: 1 }).waitFor();
        await page.locator("#set-select").selectOption("all");
        await page.waitForURL(/set=all/);
        await page.locator("#value-mode").selectOption("sales");
        await page.getByText(lang === "zh" ? /暂无可公开的同版/ : /No cleared same-edition/).waitFor();
        await page.locator("#value-mode").selectOption("max");
        await page.locator('a[href*="dex=25"]').last().click();
        await page.locator("#species-detail").getByRole("heading", { name: lang === "zh" ? "皮卡丘" : "Pikachu", exact: true }).waitFor();
        if (local) {
          await page.locator("#card-sort").selectOption("year");
          await page.waitForURL(/sort=year/);
          await page.locator("#card-sort").waitFor();
        }
        await page.evaluate(() => scrollTo(0, 0));
        await check("pokemon");
        await page.locator("#binance-nav a").nth(2).click();
        await page.getByRole("heading", { level: 1, name: lang === "zh" ? "全局统计" : "Global stats" }).waitFor();
        await page.locator(".metric-grid dd").getByText("4,284", { exact: true }).waitFor();
        assert.equal(await page.locator(".chart").first().locator("li").count(), 7);
        await page.getByText("941", {exact:true}).waitFor();
        await check("global");
        await page.locator("#language").click();
        await page.getByRole("heading", { level: 1, name: lang === "en" ? "全局统计" : "Global stats" }).waitFor();
        await page.goto(`${base}/?view=card&id=mewtwo-armored&lang=en`);
        await page.waitForURL(/archive.html/);
        await page.getByRole("heading", { level: 1, name: "Armored Mewtwo" }).waitFor();
        assert.deepEqual(errors, []);
        assert.equal(load.length > 0, local);
        console.log(`${width}px ${lang} ${local ? "local" : "public"}: passed, pack rendered in ${initialMs}ms`);
        await page.close();
      }
    }
  } finally {
    await browser.close();
  }
}
verify().catch(error => { console.error(error); process.exitCode = 1; });
