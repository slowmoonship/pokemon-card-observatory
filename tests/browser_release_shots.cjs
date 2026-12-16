/* Capture focused desktop/mobile screenshots for V1.1.0 RELEASE-READY evidence.
 * Usage: PREVIEW_URL=... PLAYWRIGHT_MODULE=... CHROMIUM=... SCREENSHOT_DIR=... node tests/browser_release_shots.cjs
 */
const { mkdir } = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.PREVIEW_URL || "http://127.0.0.1:8771";
const out = process.env.SCREENSHOT_DIR || "/tmp/opencode/screenshots";

async function settle(page) {
  await page.locator("h1").waitFor();
  await page.evaluate(async () => {
    for (const img of document.images) img.loading = "eager";
    await Promise.all([...document.images].map(img => img.decode().catch(() => {})));
  });
  await page.waitForTimeout(150);
}

async function main() {
  await mkdir(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM, args: ["--no-sandbox"] });
  try {
    for (const width of [390, 1440]) {
      const height = width === 390 ? 844 : 1000;
      for (const lang of ["zh", "en"]) {
        const page = await browser.newPage({ viewport: { width, height } });
        const tag = `${lang}-${width}`;
        await page.goto(`${base}/?view=pack&lang=${lang}&pack=bronze`);
        await settle(page);
        await page.screenshot({ path: path.join(out, `firstscreen-bronze-${tag}.png`) });
        await page.screenshot({ path: path.join(out, `fullpage-bronze-${tag}.png`), fullPage: true });
        await page.locator("#compare").screenshot({ path: path.join(out, `compare-${tag}.png`) });
        await page.goto(`${base}/?view=pack&lang=${lang}&pack=lucky`);
        await settle(page);
        await page.screenshot({ path: path.join(out, `firstscreen-lucky-${tag}.png`) });
        await page.goto(`${base}/?view=pack&lang=${lang}&pack=gold&draws=100&rule=hours_1_24`);
        await settle(page);
        await page.locator("#draw-study").scrollIntoViewIfNeeded();
        await page.waitForTimeout(100);
        await page.screenshot({ path: path.join(out, `drawstudy-gold-${tag}.png`) });
        await page.goto(`${base}/?view=pokemon&lang=${lang}&pack=storm&dex=25`);
        await settle(page);
        await page.screenshot({ path: path.join(out, `pokemon-${tag}.png`) });
        await page.goto(`${base}/?view=global&lang=${lang}`);
        await settle(page);
        await page.screenshot({ path: path.join(out, `global-${tag}.png`) });
        await page.close();
      }
    }
    console.log("screenshots written to", out);
  } finally {
    await browser.close().catch(() => {});
  }
}
main().catch(err => { console.error(err); process.exit(1); });
