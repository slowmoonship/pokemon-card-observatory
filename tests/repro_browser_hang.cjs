/* Round-8 minimal reproduction for the round-7 local browser hang.
 * Simulates a stalled external image host (request accepted, never answered)
 * and runs the same "decode every image" page.evaluate used by
 * browser_binance.cjs check(). A watchdog dumps diagnostics instead of
 * hanging forever. Exits 0 when the hang is reproduced (evaluate never
 * settles within the watchdog window), 2 when it settles, 1 on error.
 */
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.PREVIEW_URL || "http://127.0.0.1:8793";
const WATCHDOG_MS = Number(process.env.WATCHDOG_MS || 45000);

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const stalled = [];
  try {
    // Simulate a stalled image host: keep the request open forever.
    await page.route("https://assets.tcgdex.net/**", route => {
      stalled.push(route.request().url());
      // never fulfill, never abort -> request stays pending
    });
    await page.goto(base + "/?lang=en");
    await page.getByRole("heading", { level: 1 }).first().waitFor();
    console.log("page loaded, stalled image requests so far:", stalled.length);

    let settled = false;
    const evaluation = page.evaluate(async () => {
      for (const img of document.images) img.loading = "eager";
      await Promise.allSettled([...document.images].map(img => img.decode()));
      return [...document.images].map(i => [i.src, i.complete, i.naturalWidth]);
    }).then(r => { settled = true; return r; });

    const watchdog = new Promise(resolve => setTimeout(() => resolve("WATCHDOG"), WATCHDOG_MS));
    const result = await Promise.race([evaluation, watchdog]);
    if (result === "WATCHDOG") {
      console.log("REPRODUCED: page.evaluate still pending after", WATCHDOG_MS, "ms");
      console.log("settled flag:", settled);
      const pending = await page.evaluate(() =>
        [...document.images].filter(i => !i.complete).map(i => i.src)).catch(e => "evaluate2 failed: " + e);
      console.log("images with complete=false:", JSON.stringify(pending));
      console.log("stalled urls:", JSON.stringify(stalled.slice(0, 5)), "total", stalled.length);
      await page.screenshot({ path: process.env.REPRO_SHOT || "/tmp/repro-hang.png" }).catch(() => {});
      process.exitCode = 0; // hang reproduced = hypothesis confirmed
    } else {
      console.log("NOT REPRODUCED: evaluate settled:", JSON.stringify(result).slice(0, 400));
      process.exitCode = 2;
    }
  } finally {
    await browser.close();
  }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
