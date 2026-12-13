/* Verify private local card image display and failover using the real preview files. */
const assert = require("node:assert/strict");
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const path = require("node:path");

async function verify() {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM});
  const dir = process.argv[2];
  const base = "http://127.0.0.1:8793";
  try {
    const page = await browser.newPage({ viewport: {width: 390, height: 844} });
    const errors = [];
    page.on("pageerror", err => errors.push(err.message));
    if (dir) {
      await page.route(base + "/**", route => {
        const name = new URL(route.request().url()).pathname.slice(1) || "index.html";
        return route.fulfill({path: path.join(dir, name)});
      });
    }
    const unique = new Set();
    for (const selection of ["156", "157", "158", "all"]) {
      await page.goto(base + "/?set=" + selection);
      const faces = page.locator(".card-reference img");
      await faces.first().waitFor({timeout: 5000});
      const result = await faces.evaluateAll(async imgs => {
        for (const img of imgs) img.loading = "eager";
        return Promise.all(imgs.map(async img => {
          try { await img.decode(); } catch { return null; }
          return img.naturalWidth === 600 && img.naturalHeight === 825 ? img.src : null;
        }));
      });
      console.log("Rankings", selection, "valid thumbnails", result.filter(Boolean).length, "/", result.length);
      for (const url of result.filter(Boolean)) unique.add(url);
    }
    console.log("Distinct images", unique.size);
    assert.equal(unique.size, 29);
    const faces = page.locator(".card-reference img");
    await faces.first().click();
    const dialog = page.locator("dialog.card-zoom");
    await dialog.waitFor();
    await dialog.locator("img").evaluate(img => img.decode());
    assert(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth));
    await page.keyboard.press("Escape");
    await dialog.waitFor({state: "hidden"});
    const frame = page.locator(".with-face").first();
    const key = await frame.getAttribute("data-key");
    await page.route("**/forced-missing.webp", route => route.abort());
    await frame.locator("img").evaluate(img => { img.src = "./forced-missing.webp"; });
    const fallback = page.locator(`.card-placeholder[data-key="${key}"]`).first();
    await fallback.locator("button").waitFor({state: "detached"});
    assert.match(await fallback.locator("a").getAttribute("href"), /^https:\/\//);
    assert.deepEqual(errors, []);
    console.log("390px zoom, Escape and loading failure recovery passed");
  } finally {
    await browser.close();
  }
}
verify().catch(err => {console.error(err);process.exitCode=1;});
