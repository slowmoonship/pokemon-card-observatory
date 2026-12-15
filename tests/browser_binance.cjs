/* Run against a prepared preview with Playwright and Chromium installed.
 * Round-8 hardening: every operation is bounded. The round-7 local run hung
 * forever because img.decode() never settles while an external image request
 * is stalled and page.evaluate has no built-in timeout. This runner keeps
 * every assertion but adds:
 *   - bounded in-page image waits (decode raced against a timer)
 *   - operation-level timeouts around each evaluate/navigation block
 *   - a per-viewport/lang combo timeout and a total process watchdog
 *   - in-flight request tracking, console capture, failure screenshots and
 *     a diagnostic dump that names the pending operation
 *   - guaranteed browser cleanup on exit
 */
const assert = require("node:assert/strict");
const { mkdir, writeFile } = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.PREVIEW_URL || "http://127.0.0.1:8768";
const output = process.env.SCREENSHOT_DIR;
const local = process.env.LOCAL_RESEARCH === "true";

const IMAGE_WAIT_MS = Number(process.env.IMAGE_WAIT_MS || 15000);
const OP_TIMEOUT_MS = Number(process.env.OP_TIMEOUT_MS || 60000);
const COMBO_TIMEOUT_MS = Number(process.env.COMBO_TIMEOUT_MS || 240000);
const TOTAL_TIMEOUT_MS = Number(process.env.TOTAL_TIMEOUT_MS || 900000);

class OpTimeout extends Error {
  constructor(label, ms) {
    super(`operation timed out after ${ms}ms: ${label}`);
    this.label = label;
  }
}

/* Race an awaitable against a timer; on timeout reject with OpTimeout. */
function bounded(awaitable, ms, label) {
  let timer;
  return Promise.race([
    Promise.resolve(awaitable),
    new Promise((_, reject) => { timer = setTimeout(() => reject(new OpTimeout(label, ms)), ms); }),
  ]).finally(() => clearTimeout(timer));
}

/* Bounded in-page image settle: decode each image but give up per image after
 * `ms`, so a stalled external request can no longer hang the evaluate. */
function settleImages(page, ms, label) {
  return bounded(page.evaluate(async waitMs => {
    for (const img of document.images) img.loading = "eager";
    const one = img => Promise.race([
      img.decode().then(() => "ok", () => "failed"),
      new Promise(resolve => setTimeout(() => resolve("timeout"), waitMs)),
    ]);
    const states = await Promise.all([...document.images].map(one));
    return {
      total: states.length,
      ok: states.filter(s => s === "ok").length,
      failed: states.filter(s => s === "failed").length,
      timeout: states.filter(s => s === "timeout").length,
      pending: [...document.images].filter(i => !i.complete).map(i => i.src),
    };
  }, ms), ms + OP_TIMEOUT_MS, label);
}

async function verify() {
  if (output) await mkdir(output, { recursive: true });
  const watchdog = setTimeout(() => {
    console.error(`FATAL: total watchdog ${TOTAL_TIMEOUT_MS}ms exceeded; aborting process`);
    process.exit(3);
  }, TOTAL_TIMEOUT_MS);
  watchdog.unref();

  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    for (const width of [1440, 390]) {
      for (const lang of ["zh", "en"]) {
        const tag = `${width}px-${lang}-${local ? "local" : "public"}`;
        await bounded(runCombo(width, lang, tag, browser), COMBO_TIMEOUT_MS, `combo ${tag}`);
      }
    }
  } finally {
    clearTimeout(watchdog);
    await browser.close().catch(() => {});
  }
}

async function runCombo(width, lang, tag, browser) {
  const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 1000 } });
  page.setDefaultTimeout(OP_TIMEOUT_MS);
  page.setDefaultNavigationTimeout(OP_TIMEOUT_MS);
  const errors = [];
  const consoleLog = [];
  const aborted = new Set();
  const load = [];
  const inflight = new Map();
  const externalImageFailures = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", msg => { if (["error", "warning"].includes(msg.type())) consoleLog.push([msg.type(), msg.text()]); });
  page.on("request", request => inflight.set(request.url(), Date.now()));
  page.on("requestfinished", request => inflight.delete(request.url()));
  page.on("requestfailed", request => {
    inflight.delete(request.url());
    // External card faces in the local research build have a designed
    // placeholder fallback (strictly asserted in browser_bw_faces.cjs), so
    // an unreachable image host must not fail first-party assertions; the
    // failures are still recorded and reported.
    if (local && request.url().startsWith("https://assets.tcgdex.net/")) {
      externalImageFailures.push([request.url(), request.failure()?.errorText]);
      return;
    }
    if (request.failure()?.errorText.includes("ABORTED")) {
      if (request.url().startsWith(base + "/")) return aborted.add(request.url());
    }
    errors.push([request.url(), request.failure()?.errorText]);
  });
  page.on("response", response => {
    if (response.status() >= 400) errors.push([response.url(), response.status()]);
    if (response.url().endsWith("binance-research.json")) load.push(response.url());
  });

  /* Optional fault injection for failure drills (never set in normal runs):
   *   FAULT_INJECT=stall      external image requests never answered
   *   FAULT_INJECT=slow       external images delayed beyond IMAGE_WAIT_MS
   *   FAULT_INJECT=abort-all  every external image request aborted
   *   FAULT_INJECT=abort-half every second external image request aborted
   * Only https://assets.tcgdex.net/ is ever intercepted. */
  const fault = process.env.FAULT_INJECT || "";
  const cache = process.env.FACES_IMAGE_CACHE;
  if (local && cache) await page.route("https://assets.tcgdex.net/**", require("./face_cache.cjs")(cache));
  if (fault && local) {
    let seen = 0;
    await page.route("https://assets.tcgdex.net/**", route => {
      seen += 1;
      if (fault === "stall") return; // never respond: worst-case hang drill
      if (fault === "abort-all") return route.abort();
      if (fault === "abort-half" && seen % 2 === 0) return route.abort();
      if (fault === "slow") return setTimeout(() => route.fallback().catch(() => {}), IMAGE_WAIT_MS + 500);
      return route.fallback();
    });
    console.log(`${tag} fault injection active: ${fault}`);
  }

  async function diagnose(failingOp) {
    const pending = [...inflight.entries()].map(([url, since]) => `${url} (open ${Date.now() - since}ms)`);
    const report = {
      tag, failingOp,
      pendingRequests: pending,
      console: consoleLog.slice(-20),
      errors: errors.slice(0, 20),
      url: page.url(),
    };
    console.error("DIAGNOSTICS " + JSON.stringify(report, null, 1));
    if (output) {
      await page.screenshot({ path: path.join(output, `FAILURE-${tag}.png`), fullPage: true }).catch(() => {});
      await writeFile(path.join(output, `FAILURE-${tag}.json`), JSON.stringify(report, null, 1)).catch(() => {});
    }
  }

  const opening = Date.now();
  try {
    const stats = await (await page.request.get(base + "/binance-statistics.json")).json();
    await page.goto(`${base}/?lang=${lang}`);
    await page.getByRole("heading", { level: 1, name: "BW × Renaiss 128" }).waitFor();
    const initialMs = Date.now() - opening;
    async function check(view) {
      assert.equal(await page.locator("h1").count(), 1);
      assert.equal(await page.locator("#binance-nav a").count(), 3);
      assert.equal(await page.locator("#binance-nav [aria-current=page]").count(), 1);
      assert.equal(await page.locator("#data-date").getAttribute("datetime"), view === "global" ? stats.days.at(-1).date : "2026-12-06");
      assert.equal(await page.locator(".banner").count(), 0);
      assert(await bounded(page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), OP_TIMEOUT_MS, `${tag} ${view} overflow check`), view);
      if (output) {
        const settle = await settleImages(page, IMAGE_WAIT_MS, `${tag} ${view} image settle`);
        console.log(`${tag} ${view} images:`, JSON.stringify({ total: settle.total, ok: settle.ok, failed: settle.failed, timeout: settle.timeout }));
        if (settle.timeout > 0) console.log(`${tag} ${view} still-pending images:`, JSON.stringify(settle.pending.slice(0, 10)));
        await bounded(page.screenshot({ path: path.join(output, `${view}-${lang}-${width}.png`), fullPage: true }), OP_TIMEOUT_MS, `${tag} ${view} screenshot`);
      }
    }
    if (local && fault.startsWith("abort-")) {
      await page.locator(".card-placeholder").first().waitFor();
      await page.locator(".card-reference img").evaluateAll(images => images.forEach(i => { i.loading = "eager"; }));
      const fallback = page.locator(".card-placeholder[title] a");
      await fallback.first().waitFor();
      assert.match(await fallback.first().getAttribute("href"), /^https:\/\//);
      if (fault === "abort-all") await page.locator(".card-reference").first().waitFor({state:"detached"});
      else await page.locator(".card-reference img").first().waitFor();
    } else if (local) await page.locator(".card-reference").first().waitFor();
    await check("pack");
    assert.equal(await page.locator(".rank-grid").first().locator("li").count(), 20);
    assert.equal(await page.locator(".rank-grid").nth(1).locator(".card-placeholder a").count(), 20);
    await page.getByText("128 USDT", {exact:true}).waitFor();
    if (!local) {
      // The four historical bins remain in the reviewed input only.
      const source = require("../web/binance-statistics.json");
      for (const [id,w] of Object.entries(stats.windows)) {
        assert.equal(source.windows[id].relativeValuePercent.length, 4);
        assert(!("relativeValuePercent" in w || "values" in w));
      }
      assert.equal(await page.locator(".rank-empty,.card-reference").count(),0);
    }
    const counts = await page.locator(".rank-grid").first().locator("ol").evaluateAll(lists =>
      lists.map(list => [...list.querySelectorAll("li")].map(li=>parseInt(li.querySelector("small").textContent))));
    counts.forEach((rows,i)=>assert(rows.every((n,j)=>n>0 && (!j || (i ? n>=rows[j-1] : n<=rows[j-1])))));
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
    if (local) {
      await page.locator("#value-mode").selectOption("sales");
      await page.getByText(lang === "zh" ? /暂无可公开的同版/ : /No cleared same-edition/).waitFor();
      await page.locator("#value-mode").selectOption("max");
    } else {
      assert.equal(await page.locator("#value-mode,.rank-empty").count(),0);
      assert.equal(await page.locator(".rank-grid li").count(),stats.windows.all.species.length);
    }
    await page.locator('a[href*="dex=25"]').last().click();
    await page.locator("#species-detail").getByRole("heading", { name: lang === "zh" ? "皮卡丘" : "Pikachu", exact: true }).waitFor();
    if (local) {
      await page.locator("#card-sort").selectOption("year");
      await page.waitForURL(/sort=year/);
      await page.locator("#card-sort").waitFor();
    }
    await page.evaluate(() => scrollTo(0, 0));
    assert.equal(await page.getByText(lang === "zh" ? "重复抽到的 NFT" : "NFTs drawn repeatedly").count(), local ? 1 : 0);
    if (local) await page.getByText(lang==="zh" ? "同订单链上调拨榜" : "Matched on-chain dispatches",{exact:true}).waitFor();
    await check("pokemon");
    await page.locator("#binance-nav a").nth(2).click();
    await page.getByRole("heading", { level: 1, name: lang === "zh" ? "全局统计" : "Global stats" }).waitFor();
    const count = stats.days.reduce((sum, d) => sum+d.draws,0);
    await page.locator(".metric-grid dd").getByText(count.toLocaleString("en-US"), { exact: true }).waitFor();
    assert.equal(await page.locator(".daily-scroll tbody tr").count(), stats.days.length);
    assert.equal(await page.locator(".daily-scroll tbody tr").first().locator("td").nth(4).textContent(), stats.days[0].debitUSDT.toLocaleString("en-US"));
    assert.equal(await page.locator(".chart").first().locator("li").count(), stats.days.length);
    await page.getByText("941", {exact:true}).first().waitFor();
    const paid = stats.history.operations.reduce((n,d)=>n+(d.draws||0),stats.history.preAnnouncement.draws);
    await page.locator(".metric-grid dd").getByText(paid.toLocaleString("en-US"), {exact:true}).waitFor();
    assert.equal(await page.getByText(lang==="zh" ? "历史已核付费抽取" : "Verified paid draws", {exact:true}).count(),1);
    await page.getByText(`V1-${stats.days.at(-1).date}-${paid}`, {exact:false}).first().waitFor();
    const records = [stats.history.preAnnouncement,...stats.history.operations];
    const expected = [paid.toLocaleString("en-US"),
      records.reduce((a,d)=>a+d.debitUSDT,0).toLocaleString("en-US"),
      (100*paid/stats.counters.reduce((a,d)=>a+d.delta,0)).toFixed(3)+"%",
      stats.days.at(-1).draws.toLocaleString("en-US"),
      records.reduce((a,d)=>a+d.transactions,0).toLocaleString("en-US"),
      (Number(records.reduce((a,d)=>a+BigInt(d.gasWei),0n))/1e18).toFixed(6)];
    assert.deepEqual(await page.locator(".metric-grid").first().locator("dd").allTextContents(),expected);
    assert.equal(await page.locator(".bars i").count(),records.filter(d=>d.missing).length);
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
    if (externalImageFailures.length) {
      console.log(`${tag} tolerated external image failures: ${externalImageFailures.length} (fallback covered by browser_bw_faces.cjs)`);
    }
    console.log(`${width}px ${lang} ${local ? "local" : "public"}: passed, pack rendered in ${initialMs}ms`);
  } catch (error) {
    await diagnose(error instanceof OpTimeout ? error.label : String(error && error.message || error));
    throw error;
  } finally {
    await page.close().catch(() => {});
  }
}
verify().catch(error => { console.error(error); process.exitCode = 1; });
