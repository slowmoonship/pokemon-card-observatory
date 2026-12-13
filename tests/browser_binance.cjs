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
        const aborted = new Set();
        const load = [];
        page.on("pageerror", error => errors.push(error.message));
        page.on("requestfailed", request => {
          if (request.failure()?.errorText.includes("ABORTED")) {
            if (local && request.url().startsWith("https://assets.tcgdex.net/")) return;
            if (request.url().startsWith(base + "/")) return aborted.add(request.url());
          }
          errors.push([request.url(), request.failure()?.errorText]);
        });
        page.on("response", response => {
          if (response.status() >= 400) errors.push([response.url(), response.status()]);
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
        if (local) await page.locator(".card-reference").first().waitFor();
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
          assert.match(await page.locator("#draw-study").innerText(), lang === "zh" ? /仅计抽样误差/ : /simulation error only/);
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
        assert.equal(await page.getByText(lang === "zh" ? "重复抽到的 NFT" : "NFTs drawn repeatedly").count(), local ? 1 : 0);
        await check("pokemon");
        await page.locator("#binance-nav a").nth(2).click();
        await page.getByRole("heading", { level: 1, name: lang === "zh" ? "全局统计" : "Global stats" }).waitFor();
        const stats = await (await page.request.get(base + "/binance-statistics.json")).json();
        const count = stats.days.reduce((sum, d) => sum+d.draws,0);
        await page.locator(".metric-grid dd").getByText(count.toLocaleString("en-US"), { exact: true }).waitFor();
        assert.equal(await page.locator(".daily-scroll tbody tr").count(), stats.days.length);
        assert.equal(await page.locator(".daily-scroll tbody tr").first().locator("td").nth(4).textContent(), stats.days[0].debitUSDT.toLocaleString("en-US"));
        assert.equal(await page.locator(".chart").first().locator("li").count(), stats.days.length);
        await page.getByText("941", {exact:true}).first().waitFor();
        if (local) {
          const data = await (await page.request.get(base + "/binance-research.json")).json();
          if (data.history) {
            const {draws, missing, delta} = data.history.total;
            assert.equal(draws + missing, delta);
            await page.locator(".metric-grid dd").getByText(draws.toLocaleString("en-US"), {exact:true}).waitFor();
          }
        } else {
          assert.equal(await page.getByText(lang==="zh" ? "历史已核付费抽取" : "Verified paid draws", {exact:true}).count(),0);
        }
        await check("global");
        await page.locator("#language").click();
        await page.getByRole("heading", { level: 1, name: lang === "en" ? "全局统计" : "Global stats" }).waitFor();
        await page.goto(`${base}/?view=card&id=mewtwo-armored&lang=en`);
        await page.waitForURL(/archive.html/);
        await page.getByRole("heading", { level: 1, name: "Armored Mewtwo" }).waitFor();
        await page.waitForLoadState("networkidle");
        if (width === 1440 && lang === "zh") {
          for (const [view,selector,ext] of [["archive","[data-csv]","csv"],["lifecycle","#save-poster","png"]]) {
            await page.goto(base + "/archive.html?view=" + view);
            if (ext === "png") await page.locator("[data-export]").first().click();
            await page.waitForLoadState("networkidle");
            const [file] = await Promise.all([page.waitForEvent("download"),page.locator(selector).first().click()]);
            const bytes = await require("node:fs/promises").readFile(await file.path());
            assert(file.suggestedFilename().endsWith("." + ext));
            if (ext === "png") assert.equal(bytes.subarray(0,8).toString("hex"), "89504e470d0a1a0a");
            else assert(bytes.toString().split("\n").length > 2);
            console.log("archive export",ext,bytes.length);
          }
        }
        // Route changes can cancel in-flight images and archive manifests.
        for (const url of aborted) assert((await page.request.get(url)).ok(), url);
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
