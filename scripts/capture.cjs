// Captures README screenshots + a demo video of the live panel (needs the app running on BASE).
// Run:  NODE_PATH=<dir with @playwright/test> node scripts/capture.cjs
const { chromium } = require("@playwright/test");
const path = require("path");
const BASE = process.env.BASE || "http://127.0.0.1:8200";
const OUT = path.join(__dirname, "..", "docs");
const fs = require("fs");
const FRAMES = process.env.FRAMES_DIR;   // optional: dump frames so scripts/make_gif.py can build docs/demo.gif
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, recordVideo: { dir: path.join(OUT, "video"), size: { width: 1280, height: 800 } } });
  const page = await ctx.newPage();
  let grabbing = !!FRAMES, n = 0;
  if (FRAMES) { fs.mkdirSync(FRAMES, { recursive: true }); (async () => { while (grabbing) { await page.screenshot({ path: path.join(FRAMES, `f${String(n++).padStart(4, "0")}.png`) }).catch(() => {}); await sleep(350); } })(); }
  await page.goto(BASE);
  await page.getByTestId("conn").filter({ hasText: "live" }).waitFor();
  await page.getByTestId("worker-worker-1").waitFor();
  await sleep(1500);
  await page.screenshot({ path: path.join(OUT, "img", "01-idle.png") });

  await page.getByTestId("inject").click();
  await sleep(2500);
  await page.screenshot({ path: path.join(OUT, "img", "02-working.png") });

  await page.getByTestId("kill").click();                       // kill -9 the busy worker
  await page.getByTestId("state-worker-1").filter({ hasText: "stopped" }).waitFor({ timeout: 15000 });
  await page.screenshot({ path: path.join(OUT, "img", "03-worker-killed.png") });

  await page.getByTestId("state-worker-1").filter({ hasText: /working|idle/ }).waitFor({ timeout: 30000 });   // supervisor restarted it
  await sleep(8000);
  await page.screenshot({ path: path.join(OUT, "img", "04-recovered.png") });

  const esc = page.getByTestId("col-escalated").locator(".mail").first();
  if (await esc.count()) await esc.click();
  await sleep(800);
  await page.screenshot({ path: path.join(OUT, "img", "05-escalation-detail.png") });
  const done = page.getByTestId("col-drafted").locator(".mail").first();
  if (await done.count()) await done.click();
  await sleep(800);
  await page.screenshot({ path: path.join(OUT, "img", "06-draft-detail.png") });
  grabbing = false;
  await ctx.close();
  await browser.close();
})();
