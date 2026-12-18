// The demo page against a helper in headless Chromium:
//   node demo/e2e.mjs LINK BIDS_DIR OUTPUT_DIR SCREENSHOT_DIR
// (scripts/demo_e2e.py starts the helper and serves the page.)
import { createRequire } from "node:module";

// require() honours NODE_PATH (e.g. another checkout's node_modules)
const require = createRequire(import.meta.url);
let pw;
try {
  pw = require("playwright");
} catch {
  pw = require("playwright-core");
}
const { chromium } = pw;

const [link, bids, out, shots] = process.argv.slice(2);
const browser = await chromium.launch({
  ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
  args: ["--disable-features=LocalNetworkAccessChecks,PrivateNetworkAccessChecks"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
let failed = 0;
const ok = (cond, what) => {
  console.log(`${cond ? "ok  " : "FAIL"} ${what}`);
  if (!cond) failed++;
};

await page.goto(link);
await page.waitForSelector("#status.ok", { timeout: 20000 });
ok(true, "connected: " + (await page.textContent("#status")));
ok(!page.url().includes("token="), "token removed from the address");

await page.fill("#input", bids);
await page.fill("#output", out);
await page.click("#check");
await page.waitForFunction(() => document.querySelector("#plan table"), null, { timeout: 120000 });
const plan = await page.textContent("#plan");
ok(plan.includes("5 jobs to run") && plan.includes("subject"), "dry run plan shown");

await page.click("#submit");
await page.waitForFunction(() => /Queued/.test(document.querySelector("#form-msg").textContent));
ok(true, "queued");
if (await page.isEnabled("#queue-start")) await page.click("#queue-start");
await page.waitForFunction(
  () => document.querySelector("tr.run.sel .state-done"),
  null,
  { timeout: 180000 },
);
ok(true, "run done");
await page.waitForFunction(() => /summary/.test(document.querySelector("#detail").textContent));
const detail = await page.textContent("#detail");
ok(/subject\s*3\/3/.test(detail), "rule table: subject 3/3");
ok(/summary\s*1\/1/.test(detail), "rule table: summary 1/1");
await page.screenshot({ path: `${shots}/demo-done.png`, fullPage: true });

// an invalid request is refused with the reason
await page.fill("#args", "--logger x");
await page.click("#submit");
await page.waitForFunction(() => /logger/.test(document.querySelector("#form-msg").textContent));
ok((await page.getAttribute("#form-msg", "class")).includes("bad"), "refused: --logger");

ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join("; ") : ""));
await browser.close();
console.log(failed ? `${failed} check(s) failed` : "all checks passed");
process.exit(failed ? 1 : 0);
