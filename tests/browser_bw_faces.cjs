/* Verify private local card image display and failover using the real preview files.
 * Round-8 hardening: bounded image waits (img.decode raced against a timer),
 * operation timeouts, in-flight request tracking, failure diagnostics with
 * screenshot, a total process watchdog and guaranteed cleanup. Same
 * assertions as before: 29 distinct valid faces, zoom dialog, Escape close
 * and the loading-failure fallback link.
 */
const assert = require("node:assert/strict");
const { writeFile, mkdir } = require("node:fs/promises");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const path = require("node:path");

const IMAGE_WAIT_MS = Number(process.env.IMAGE_WAIT_MS || 15000);
const OP_TIMEOUT_MS = Number(process.env.OP_TIMEOUT_MS || 60000);
const TOTAL_TIMEOUT_MS = Number(process.env.TOTAL_TIMEOUT_MS || 600000);

class OpTimeout extends Error {
  constructor(label, ms) {
    super(`operation timed out after ${ms}ms: ${label}`);
    this.label = label;
  }
}
function bounded(awaitable, ms, label) {
  let timer;
  return Promise.race([
    Promise.resolve(awaitable),
    new Promise((_, reject) => { timer = setTimeout(() => reject(new OpTimeout(label, ms)), ms); }),
  ]).finally(() => clearTimeout(timer));
}

async function verify() {
  const watchdog = setTimeout(() => {
    console.error(`FATAL: total watchdog ${TOTAL_TIMEOUT_MS}ms exceeded; aborting process`);
    process.exit(3);
  }, TOTAL_TIMEOUT_MS);
  watchdog.unref();

  const extraArgs = (process.env.CHROMIUM_ARGS || "").split(" ").filter(Boolean);
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM, args: extraArgs });
  const dir = process.argv[2];
  const base = "http://127.0.0.1:8793";
  const output = process.env.SCREENSHOT_DIR;
  if (output) await mkdir(output, { recursive: true });
  const page = await browser.newPage({ viewport: { width: Number(process.env.FACES_WIDTH || 390), height: 844 } });
  page.setDefaultTimeout(OP_TIMEOUT_MS);
  const errors = [];
  const consoleLog = [];
  const inflight = new Map();
  page.on("pageerror", err => errors.push(err.message));
  page.on("console", msg => { if (["error", "warning"].includes(msg.type())) consoleLog.push([msg.type(), msg.text()]); });
  page.on("request", req => inflight.set(req.url(), Date.now()));
  page.on("requestfinished", req => inflight.delete(req.url()));
  page.on("requestfailed", req => inflight.delete(req.url()));
  try {
    if (dir) {
      await page.route(base + "/**", route => {
        const name = new URL(route.request().url()).pathname.slice(1) || "index.html";
        return route.fulfill({ path: path.join(dir, name) });
      });
    }
    /* Deterministic image mode (opt-in via FACES_IMAGE_CACHE): fulfill
     * tcgdex image routes from a prefetch cache whose index.json proves
     * every byte came from the recorded URL with HTTP 200 (see
     * round8/faces_prefetch.py). Used when the external host is degraded;
     * the live path above stays the default. */
    const cache = process.env.FACES_IMAGE_CACHE;
    if (cache) {
      const crypto = require("node:crypto");
      const index = JSON.parse(require("node:fs").readFileSync(path.join(cache, "index.json"), "utf8"));
      await page.route("https://assets.tcgdex.net/**", route => {
        const url = route.request().url();
        const entry = index[url];
        if (entry && (entry.status === "ok" || entry.status === "cached")) {
          const body = require("node:fs").readFileSync(path.join(cache, path.basename(entry.file)));
          assert.equal(crypto.createHash("sha256").update(body).digest("hex"), entry.sha256);
          assert.equal(body.toString("ascii", 8, 12), "WEBP");
          return route.fulfill({ body, contentType: "image/webp" });
        }
        return route.abort();
      });
      console.log("image cache mode:", Object.keys(index).length, "prefetched URLs");
    }
    /* Decode each image with a per-image time budget so a stalled external
     * request can no longer hang the evaluation forever. */
    const decodeAll = (imgs, ms) => Promise.all(imgs.map(img => Promise.race([
      img.decode().then(() => img.naturalWidth === 600 && img.naturalHeight === 825 ? img.src : null, () => null),
      new Promise(resolve => setTimeout(() => resolve("TIMEOUT:" + img.src), ms)),
    ])));
    const unique = new Set();
    const timedOut = [];
    /* A decode race that loses still leaves the browser fetching in the
     * background, so re-visiting a set later decodes from cache for free.
     * Sweep the sets up to MAX_PASSES times, stopping once every expected
     * face validated; bounded overall by the total watchdog. */
    const MAX_PASSES = Number(process.env.FACES_PASSES || 3);
    for (let pass = 1; pass <= MAX_PASSES && unique.size < 29; pass++) {
      let positions = 0;
      for (const selection of ["156", "157", "158", "all"]) {
        await page.goto(base + "/?lang=" + (process.env.FACES_LANG || "zh") + "&set=" + selection);
        const faces = page.locator(".card-reference img");
        await faces.first().waitFor({ timeout: 5000 });
        await faces.evaluateAll(images => images.forEach(img => { img.loading = "eager"; }));
        const result = await bounded(
          faces.evaluateAll(decodeAll, IMAGE_WAIT_MS),
          IMAGE_WAIT_MS + OP_TIMEOUT_MS, `decode pass=${pass} set=${selection}`);
        const valid = result.filter(u => u && !u.startsWith("TIMEOUT:"));
        if (pass === MAX_PASSES) {
          for (const u of result.filter(u => typeof u === "string" && u.startsWith("TIMEOUT:"))) timedOut.push(u.slice(8));
        }
        console.log("Rankings", selection, "pass", pass, "valid thumbnails", valid.length, "/", result.length);
        positions += valid.length;
        for (const url of valid) unique.add(url);
        console.log("Rendered", selection, JSON.stringify(valid));
      }
      if (unique.size === 29 || pass === MAX_PASSES) assert.equal(positions, 56);
    }
    console.log("Distinct images", unique.size);
    if (timedOut.length) console.log("Timed-out images (not counted):", JSON.stringify(timedOut));
    const faces = page.locator(".card-reference img");
    await faces.first().click();
    const dialog = page.locator("dialog.card-zoom");
    await dialog.waitFor();
    await bounded(dialog.locator("img").evaluate((img, ms) => Promise.race([
      img.decode(),
      new Promise((_, reject) => setTimeout(() => reject(Error("zoom timeout")), ms)),
    ]), IMAGE_WAIT_MS), IMAGE_WAIT_MS + OP_TIMEOUT_MS, "zoom image decode");
    assert(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth));
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    const frame = page.locator(".with-face").first();
    const key = await frame.getAttribute("data-key");
    await page.route("**/forced-missing.webp", route => route.abort());
    await frame.locator("img").evaluate(img => { img.src = "./forced-missing.webp"; });
    const fallback = page.locator(`.card-placeholder[data-key="${key}"]`).first();
    await fallback.locator("button").waitFor({ state: "detached" });
    assert.match(await fallback.locator("a").getAttribute("href"), /^https:\/\//);
    assert.deepEqual(errors, []);
    console.log("zoom, Escape and loading failure recovery passed");
    /* The 29-image coverage assertion runs last: it depends on the external
     * image host, while zoom/fallback above are first-party behaviour. */
    assert.equal(unique.size, 29);
  } catch (error) {
    const report = {
      failing: error instanceof OpTimeout ? error.label : String(error && error.message || error),
      pendingRequests: [...inflight.entries()].map(([url, since]) => `${url} (open ${Date.now() - since}ms)`),
      console: consoleLog.slice(-20),
      errors: errors.slice(0, 20),
      url: page.url(),
    };
    console.error("DIAGNOSTICS " + JSON.stringify(report, null, 1));
    if (output) {
      await page.screenshot({ path: path.join(output, "FAILURE-faces.png"), fullPage: true }).catch(() => {});
      await writeFile(path.join(output, "FAILURE-faces.json"), JSON.stringify(report, null, 1)).catch(() => {});
    }
    throw error;
  } finally {
    clearTimeout(watchdog);
    await browser.close().catch(() => {});
  }
}
verify().catch(err => { console.error(err); process.exitCode = 1; });
