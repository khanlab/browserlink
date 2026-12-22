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

const [link, bids, out, shots, link2] = process.argv.slice(2);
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

// without a helper: index.html leads to runs.html, which says how to start one
await page.goto(new URL("./", link).href);
await page.waitForURL(/runs\.html$/);
ok(await page.isVisible("#help"), "no helper: the page says how to start one");

// a link to another computer is ignored: no request, and not kept
const asked = [];
page.on("request", (r) => r.url().includes("evil.example") && asked.push(r.url()));
await page.goto(new URL("runs.html", link).href + "#helper=evil.example:80&token=x");
await page.waitForFunction(() => /not on this computer/.test(document.querySelector("#status").textContent));
ok(!page.url().includes("token="), "bad link: token removed from the address");
ok((await page.locator(".pill").count()) === 0 && !asked.length, "bad link: ignored");

await page.goto(link);
await page.waitForSelector("#status .pill.ok", { timeout: 20000 });
ok(true, "connected: " + (await page.textContent("#status")));
ok(!page.url().includes("token="), "token removed from the address");
ok(!(await page.isVisible("#help")), "connected: the help is hidden");

await page.waitForSelector("#options .opt", { timeout: 60000 });
const levels = await page.$$eval("#level option", (os) => os.map((o) => o.value));
ok(levels.join() === "participant,group,qc", "the app's analysis levels: " + levels.join());
ok(await page.isVisible('[id="opt--participant-label"]'), "participants shown first");
ok(!(await page.isVisible('[id="opt--smooth-fwhm"]')), "other options folded");
ok(!(await page.isVisible("#args-preview")), "nothing set: no arguments");
await page.fill("#opt-filter", "fwhm");
ok(await page.isVisible('[id="opt--smooth-fwhm"]'), "found with the filter");
ok(!(await page.isVisible('[id="opt--kernel"]')), "others filtered out");
await page.fill('[id="opt--smooth-fwhm"]', "-2.5");
await page.fill("#opt-filter", "");
await page.click("#options summary:has-text('SMOOTHING')");
await page.check('[id="opt--smooth"]');
await page.selectOption('[id="opt--kernel"]', "box");
await page.check('[id="opt--hemi"] input[value=R]');
await page.fill('[id="opt--participant-label"]', "01 03");
await page.fill("#args", "--jobname 'a {jobid}'");
const preview = await page.textContent("#args-preview");
ok(
  preview === "--jobname 'a {jobid}' --participant-label 01 03 --smooth --smooth-fwhm=-2.5 --kernel box --hemi R",
  "arguments: " + preview,
);
ok((await page.textContent("#options .count")) === " 4 set", "options set are counted");
await page.waitForTimeout(2500); // a poll keeps what was filled in
ok((await page.textContent("#args-preview")) === preview, "kept after a refresh");
await page.screenshot({ path: `${shots}/demo-form.png`, fullPage: true });

await page.fill("#input", bids);
await page.fill("#output", out);
await page.click("#check");
await page.waitForFunction(() => document.querySelector("#plan table"), null, { timeout: 120000 });
const plan = await page.textContent("#plan");
ok(plan.includes("4 jobs to run") && plan.includes("subject"), "dry run plan shown");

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
ok(/subject\s*2\/2/.test(detail), "rule table: subject 2/2 (the chosen participants)");
ok(/summary\s*1\/1/.test(detail), "rule table: summary 1/1");
await page.screenshot({ path: `${shots}/demo-done.png`, fullPage: true });

if (link2) {
  // a second helper (through `browserlink connect`): both listed, runs merged
  await page.goto(link2);
  await page
    .waitForFunction(() => document.querySelectorAll(".pill.ok").length === 2, null, { timeout: 20000 })
    .catch(async (e) => {
      const why = await page.$$eval(".pill", (ps) => ps.map((p) => `${p.className}: ${p.title}`));
      console.log("FAIL second helper:", why.join(" | "));
      throw e;
    });
  ok(true, "two helpers connected: " + (await page.textContent("#status")).replace(/\s+/g, " "));
  const addr2 = new URL(link2.replace("#", "?")).searchParams.get("helper");
  await page.selectOption("#target", addr2);
  await page.fill("#output", out + "-2");
  await page.fill("#args", "");
  await page.click("#submit");
  await page.waitForFunction(() => /Queued .* on /.test(document.querySelector("#form-msg").textContent));
  if (await page.isEnabled("#queue-start")) await page.click("#queue-start");
  await page.waitForFunction(
    (a) => document.querySelector(`tr.run.sel[data-key^="${a}|"] .state-done`),
    addr2,
    { timeout: 180000 },
  );
  ok(true, "run on the second helper done");
  const rows = await page.$$eval("tr.run", (trs) => trs.map((t) => t.dataset.key.split("|")[0]));
  ok(new Set(rows).size === 2, `runs of both helpers listed (${rows.length} runs)`);
  await page.screenshot({ path: `${shots}/demo-two-helpers.png`, fullPage: true });
  // forget the second helper
  await page.click(".pill:nth-child(2) button.x");
  await page.waitForFunction(() => document.querySelectorAll(".pill").length === 1);
  const dropped = await page
    .waitForFunction(() => document.querySelectorAll("tr.run").length === 1, null, { timeout: 10000 })
    .then(() => true, () => false);
  ok(dropped, "forgetting a helper drops its runs");
}

// an invalid request is refused with the reason
await page.fill("#args", "--logger x");
await page.click("#submit");
await page.waitForFunction(() => /logger/.test(document.querySelector("#form-msg").textContent));
ok((await page.getAttribute("#form-msg", "class")).includes("bad"), "refused: --logger");

// an old link of a restarted helper: what to do
ok(!(await page.isVisible("#problem")), "no problem shown so far");
const helper = new URL(link.replace("#", "?")).searchParams.get("helper");
await page.goto(new URL("runs.html", link).href + `#helper=${helper}&token=old`);
await page.waitForFunction(() => /restarted/.test(document.querySelector("#problem").textContent));
ok(await page.isVisible("#problem"), "old token: " + (await page.textContent("#problem")));
await page.screenshot({ path: `${shots}/demo-problem.png`, fullPage: true });
await page.goto(link);
await page.waitForSelector("#status .pill.ok", { timeout: 20000 });
ok(!(await page.isVisible("#problem")), "its new link replaces it");

ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join("; ") : ""));
await browser.close();
console.log(failed ? `${failed} check(s) failed` : "all checks passed");
process.exit(failed ? 1 : 0);
