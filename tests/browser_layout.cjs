// Run with PREVIEW_URL pointing at a prepared site. No external data or writes.
const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.PREVIEW_URL || "http://127.0.0.1:8768";
const output = process.env.SCREENSHOT_DIR;

function inspectLayout() {
  const issues = [];
  if (document.documentElement.scrollWidth > innerWidth) issues.push("page overflow");
  const visible = selector => [...document.querySelectorAll(selector)].filter(el => el.offsetWidth);
  for (const el of visible(".metric-grid dd, .right-value, .covers strong, .chart li strong, nav a, .stat b")) {
    if (el.scrollWidth > el.clientWidth + 1) issues.push("clipped " + el.innerText);
    if (/^(—|NaN|undefined|Infinity)$/.test(el.innerText)) issues.push("placeholder " + el.innerText);
    // Inspect each number, allowing a range to wrap between its endpoints.
    const tree = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (tree.nextNode()) {
      const node = tree.currentNode;
      for (const match of node.data.matchAll(/\$?\d[\d,.]*%?/g)) {
        const range = new Range();
        range.setStart(node, match.index);
        range.setEnd(node, match.index + match[0].length);
        if (range.getClientRects().length > 1) issues.push("split " + match[0]);
      }
    }
  }
  for (const chart of visible(".chart, .data-chart")) {
    const tracks = new Set();
    for (const row of chart.children) {
      const track = row.children[1];
      if (row.children.length !== 3 || !track.matches(".track, .bar-track")) {
        issues.push("broken row " + row.innerText);
        continue;
      }
      tracks.add([track.offsetLeft, track.offsetWidth].join("/"));
      if (track.offsetWidth < 24 || row.firstElementChild.scrollWidth > row.firstElementChild.clientWidth + 1)
        issues.push("chart label " + row.innerText);
    }
    if (tracks.size !== 1) issues.push("misaligned bars");
  }
  for (const list of visible(".rank-panel ol:has(.daily-count)")) {
    if (new Set([...list.querySelectorAll(".track")].map(e => e.offsetWidth)).size !== 1)
      issues.push("daily NFT bar widths");
  }
  return [...new Set(issues)];
}

async function checkLinks(page, lang, width) {
  const links = page.locator(".author-links a");
  const expected = lang === "zh" ? ["关注我的 X", "查看项目源码"] : ["Follow me on X", "View on GitHub"];
  const urls = ["https://x.com/slowmoonship","https://github.com/slowmoonship/pokemon-card-observatory"];
  assert.equal(await links.count(), 2);
  for (const [i, url] of urls.entries()) {
    const link = links.nth(i);
    assert.equal(await link.getAttribute("href"), url);
    assert.equal(await link.getAttribute("target"), "_blank");
    assert.equal(await link.getAttribute("rel"), "noopener noreferrer");
    assert.equal(await link.getAttribute("aria-label"), expected[i]);
    assert.equal(await link.getAttribute("title"), expected[i]);
    assert(await link.evaluate((a, fixed) => {
      const rail = a.parentElement;
      const rect = a.getBoundingClientRect();
      const main = document.querySelector("main").getBoundingClientRect();
      return a.querySelector("svg path").getTotalLength() > 0 &&
        rect.width >= 44 && rect.height >= 44 && rect.right <= innerWidth &&
        (fixed ? getComputedStyle(rail).position === "fixed" && rect.left > main.right
               : rect.top >= main.bottom);
    }, width >= 1400));
  }
  await links.first().focus();
  await page.keyboard.press("Tab");
  assert(await links.last().evaluate(a => document.activeElement === a));
  await links.last().hover();
  await page.evaluate(() => {document.activeElement.blur();scrollTo(0,0);});
}

async function run() {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM});
  const errors = [];
  try {
    const page = await browser.newPage();
    page.on("pageerror", e => errors.push(e.message));
    const stats = await (await page.request.get(base + "/binance-statistics.json")).json();
    for (const lang of ["zh","en"]) {
      for (const view of ["pack","pokemon","global","pack&set=158&draws=100","pokemon&dex=25","pack&set=156&draws=10","pokemon&set=156"]) {
        await page.goto(base + "/?lang=" + lang + "&view=" + view);
        await page.waitForSelector("h1");
        await page.evaluate(async () => {
          scrollTo(0,0);
          for (const img of document.images) img.loading = "eager";
          await Promise.all([...document.images].map(img => img.decode()));
        });
        if (view.startsWith("pack")) {
          assert.deepEqual(await page.locator("#draw-study .controls a").evaluateAll(links =>
            links.map(a => new URL(a.href).searchParams.get("draws"))), ["10","100"]);
          assert.equal(await page.locator('a[href*="draws=1000"]').count(),0);
          assert.doesNotMatch(await page.innerText("main"), /现金回本概率|现金回收率|Cash break-even|Expected cash recovery/i);
        }
        if (view === "pack") {
          const values = stats.windows.all.values;
          const rows = await page.locator(".distribution .chart li").evaluateAll(items => items.map(li =>
            [li.firstElementChild.innerText, li.lastElementChild.innerText, parseFloat(li.querySelector(".track span").style.width)]));
          assert.equal(rows.length, values.histogram.length);
          const max = Math.max(...values.histogram.map(r => r.count));
          values.histogram.forEach(({from,to,count},i) => {
            const dollars = n => (n/100).toLocaleString("en-US");
            assert.equal(rows[i][0], "$" + dollars(from) + (to == null ? "+" : "–" + dollars(to)));
            assert.equal(rows[i][1], count.toLocaleString("en-US") + " · " +
              (100*count/values.count).toLocaleString("en-US",{maximumFractionDigits:2}) + "%");
            assert(Math.abs(rows[i][2] - 100*count/max) < .001);
          });
          assert.equal(await page.locator(".distribution > dl dd").count(),4);
          assert.equal(await page.locator(".distribution details dd").count(),5);
          assert.equal(await page.locator(".scenario").count(),3);
          assert.equal(await page.locator(".distribution + section dd").count(),2);
        }
        if (view === "pokemon&set=156") assert.match(await page.innerText("main"), /0 (?:\/|of) /);
        for (const width of [390,768,1280,1440,1920]) {
          await page.setViewportSize({width,height:width===390?844:1000});
          await page.evaluate(() => { for (const d of document.querySelectorAll("details")) d.open = false; });
          const tag = [view,lang,width].join("-");
          await checkLinks(page, lang, width);
          if (output && !view.includes("&")) await page.screenshot({path:output+"/"+tag+".png",fullPage:true});
          if (view === "pack") {
            const n = await page.locator(".distribution > dl > div").evaluateAll(cards =>
              cards.filter(c => c.offsetTop === cards[0].offsetTop).length);
            assert.equal(n,width<1000 ? 2 : 4,tag);
          }
          await page.evaluate(() => { for (const d of document.querySelectorAll("details")) d.open = true; });
          if (view === "pack") {
            await page.locator(".card-reference").first().click();
            const close = page.locator("dialog[open] button");
            await close.click({timeout:3000});
            assert.equal(await page.locator("dialog[open]").count(), 0);
          }
          const issues = await page.evaluate(inspectLayout);
          if (issues.length) errors.push([tag,issues.slice(0,6)]);
        }
        console.log(lang,view,"checked");
      }
    }
    // Exercise the real renderers with synthetic, deliberately incomplete values.
    await page.route("**/binance.js",async route => {
      const response = await route.fetch();
      await route.fulfill({response,body:await response.text() + "\nglobalThis.testUI = {metrics,section,chart,histogram,pct};"});
    });
    await page.goto(base + "/");
    await page.waitForSelector("h1");
    assert(await page.evaluate(() => {
      const {metrics,section,chart,histogram,pct} = window.testUI;
      const invalid = [null,undefined,NaN,[],{}];
      const template = document.createElement("template");
      template.innerHTML = chart([["<US$50>",0]]);
      return invalid.every(v => section("hidden",metrics([["bad",v]])) === "") &&
        metrics([["count",0],["rate",pct(0)]]).includes("<dd>0</dd>") &&
        metrics([["rate",pct(0)]]).includes("<dd>0%</dd>") &&
        !histogram([],0) && !chart([]) && template.content.querySelector("li").children.length === 3 &&
        template.content.querySelector("li span").textContent === "<US$50>";
    }));
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
