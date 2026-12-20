// A minimal page for browserlink helpers: connect with the link a helper
// printed (#helper=127.0.0.1:PORT&token=...), check and queue runs, and follow
// them rule by rule. Several helpers at once (e.g. this computer and a cluster
// through `browserlink connect`): each link opened adds one; runs are merged.
// No build step: plain ES modules.

import { optionArgs, quoteArg, renderForm, splitArgs } from "./form.js";

const $ = (id) => document.getElementById(id);
const KEY = "browserlink.helpers";

// [{helper: "127.0.0.1:PORT", token}], kept in this browser (tokens change when
// a helper restarts: open its new link to replace the old one)
const fresh = (h) => ({ ...h, version: null, ok: null, runs: [], queue: null, options: null });

function loadHelpers() {
  let list = [];
  try {
    list = JSON.parse(localStorage.getItem(KEY)) || [];
  } catch {
    list = [];
  }
  return list.map(fresh);
}

// a helper link in the address (#helper=...&token=...): add it, or replace the
// one at the same address (a restarted helper has a new token)
function takeLink() {
  const frag = new URLSearchParams(location.hash.slice(1));
  if (!(frag.get("helper") && frag.get("token"))) return false;
  const h = fresh({ helper: frag.get("helper"), token: frag.get("token") });
  const i = helpers.findIndex((x) => x.helper === h.helper);
  if (i >= 0) helpers[i] = h;
  else helpers.push(h);
  // the token stays out of the address bar and the history
  history.replaceState(null, "", location.pathname + location.search);
  saveHelpers();
  return true;
}

function saveHelpers() {
  localStorage.setItem(
    KEY,
    JSON.stringify(helpers.map(({ helper, token }) => ({ helper, token }))),
  );
}

const helpers = loadHelpers();
takeLink();
const byAddr = (addr) => helpers.find((h) => h.helper === addr);
const label = (h) => (h.version ? `${h.version.adapter.name} (${h.helper})` : h.helper);

async function api(h, method, path, body) {
  const r = await fetch(`http://${h.helper}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${h.token}`,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = r.status === 204 ? null : await r.json();
  if (!r.ok) {
    const e = new Error(data?.error || `${r.status}`);
    e.data = data;
    throw e;
  }
  return data;
}

// ---- events of one run (NDJSON over fetch) -------------------------------------

async function* events(h, rid, since, signal) {
  const r = await fetch(`http://${h.helper}/api/runs/${rid}/events?since=${since}`, {
    headers: { Authorization: `Bearer ${h.token}` },
    signal,
  });
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line) yield JSON.parse(line);
    }
  }
}

// what a run's events say, for the detail view
class RunEvents {
  constructor() {
    this.plan = null;
    this.rules = new Map(); // rule -> {done, total, status, seconds, error}
    this.log = [];
    this.seq = 0;
  }
  add(ev) {
    this.seq = ev.seq ?? this.seq;
    const rule = (name) => {
      if (!this.rules.has(name)) this.rules.set(name, { done: 0, total: null, status: "" });
      return this.rules.get(name);
    };
    if (ev.type === "plan") {
      this.plan = ev;
      for (const [name, n] of Object.entries(ev.jobs || {})) rule(name).total = n;
    } else if (ev.type === "step") {
      const r = rule(ev.step);
      r.status = ev.status === "start" ? "running" : ev.status;
      if (ev.seconds != null) r.seconds = ev.seconds;
      if (ev.error) r.error = ev.error;
    } else if (ev.type === "progress" && ev.step) {
      const r = rule(ev.step);
      r.done = ev.done;
      r.total = ev.total;
    } else if (ev.type === "log" || ev.type === "note") {
      const lvl = ev.type === "note" ? "NOTE" : ev.level;
      this.log.push(`${(ev.t || "").slice(11, 19)} ${lvl} ${ev.message}`);
      if (this.log.length > 400) this.log.shift();
    } else if (ev.type === "state" && ev.error) {
      this.log.push(`${(ev.t || "").slice(11, 19)} ${ev.state}: ${ev.error}`);
    }
  }
}

// ---- page state ------------------------------------------------------------------

let selected = null; // "helper|run id"
let follow = null; // {key, abort, ev}
const runKey = (r) => `${r.helper}|${r.id}`;

// the helper new runs, checks and the queue buttons go to
function target() {
  return byAddr($("target").value) || null;
}

function renderHelpers() {
  const pills = helpers.map((h, i) => {
    const cls = h.ok === null ? "" : h.ok ? "ok" : "bad";
    const ex = h.version?.executor ? `, ${h.version.executor} runs` : "";
    const title = h.ok === false ? h.error || "" : `${label(h)}${ex}`;
    return `<span class="pill ${cls}" title="${esc(title)}">${esc(label(h))}${esc(ex)}
      <button class="x" data-i="${i}" title="forget this helper">×</button></span>`;
  });
  $("status").innerHTML = pills.join(" ") ||
    "not connected: open the link a helper printed";
  $("help").hidden = helpers.some((h) => h.ok);
  for (const b of $("status").querySelectorAll("button.x")) {
    b.onclick = () => {
      helpers.splice(Number(b.dataset.i), 1);
      saveHelpers();
      renderHelpers();
      refresh();
    };
  }
  const sel = $("target");
  const cur = sel.value;
  sel.innerHTML = helpers
    .filter((h) => h.ok)
    .map((h) => `<option value="${esc(h.helper)}">${esc(label(h))}</option>`)
    .join("");
  if (byAddr(cur)?.ok) sel.value = cur;
  const any = !!target();
  for (const id of ["check", "submit", "queue-start", "queue-pause"]) $(id).disabled = !any;
  renderOptions();
}

// ---- the app's options -------------------------------------------------------------

const formValues = {}; // helper address -> {flag: value}, kept while the page is open
let formKey = null; // what the form shows now: redrawn only when that changes

function renderOptions() {
  const h = target();
  const o = h?.options;
  const key = h ? `${h.helper}|${h.token}|${o?.state}` : "";
  if (key === formKey) return;
  formKey = key;
  const note = $("options-note");
  note.textContent = !o
    ? ""
    : o.state === "loading"
      ? "Reading the app's options (starting the app can take a minute)…"
      : o.state === "failed"
        ? `${o.error}. Give the app's options as arguments below.`
        : o.progress === false
          ? `This helper can't follow the app's progress (Snakemake ${o.snakemake || "?"}; it needs ` +
            "version 9 and the logger plugin): runs work, and show only their log."
          : "";
  const level = $("level").value;
  const levels = o?.analysis_levels || ["participant", "group"];
  $("level").innerHTML = levels.map((l) => `<option>${esc(l)}</option>`).join("");
  if (levels.includes(level)) $("level").value = level;
  if (o?.state === "ready") {
    formValues[h.helper] ??= {};
    renderForm($("options"), o.options, formValues[h.helper], renderArgs);
  } else {
    $("options").replaceChildren();
  }
  renderArgs();
}

// free arguments first: a list option at the end of them can't take a form value
function allArgs() {
  const h = target();
  const form = h?.options?.state === "ready" ? h.options.options : [];
  const values = formValues[h?.helper] || {};
  return [...splitArgs($("args").value), ...form.flatMap((o) => optionArgs(o, values[o.flag]))];
}

function renderArgs() {
  const args = allArgs();
  $("args-preview").textContent = args.map(quoteArg).join(" ");
  $("args-preview").hidden = !args.length;
}

function request() {
  const body = {
    input: $("input").value.trim(),
    output: $("output").value.trim(),
    analysis_level: $("level").value,
  };
  const args = allArgs();
  if (args.length) body.args = args;
  return body;
}

function showMessage(text, cls = "") {
  const m = $("form-msg");
  m.textContent = text;
  m.className = `msg ${cls}`;
}

function problemsText(problems) {
  return (problems || []).map((p) => `${p.level}: ${p.text}`).join("\n");
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

async function check() {
  showMessage("Checking (a dry run can take a minute or two)…");
  $("plan").innerHTML = "";
  $("check").disabled = true;
  try {
    const res = await api(target(), "POST", "/api/check", { ...request(), dry_run: true });
    const text = problemsText(res.problems);
    showMessage(res.ok ? `OK${text ? "\n" + text : ""}` : text, res.ok ? (text ? "warn" : "") : "bad");
    if (res.plan) {
      const rows = Object.entries(res.plan.jobs || {})
        .map(([r, n]) => `<tr><td>${esc(r)}</td><td>${n}</td></tr>`)
        .join("");
      $("plan").innerHTML = `<p class="muted">${res.plan.total} jobs to run</p>
        <table><thead><tr><th>Rule</th><th>Jobs</th></tr></thead><tbody>${rows}</tbody></table>`;
    }
  } catch (e) {
    showMessage(e.message + (e.data?.problems ? "\n" + problemsText(e.data.problems) : ""), "bad");
  } finally {
    $("check").disabled = false;
  }
}

async function submit() {
  try {
    const h = target();
    const run = await api(h, "POST", "/api/runs", request());
    showMessage(`Queued ${run.id} on ${label(h)}`);
    selected = `${h.helper}|${run.id}`;
    await refresh();
  } catch (e) {
    showMessage(e.message + (e.data?.problems ? "\n" + problemsText(e.data.problems) : ""), "bad");
  }
}

function renderQueue(q) {
  if (!q) {
    $("queue-text").textContent = "";
    return;
  }
  $("queue-text").textContent = q.paused
    ? `Queue paused (${q.queued} waiting)`
    : `Queue running (${q.running} running, ${q.queued} waiting)`;
  $("queue-start").disabled = !q.paused;
  $("queue-pause").disabled = q.paused;
}

function renderRuns(runs) {
  const rows = runs.map((r) => {
    const pct = Math.round((r.fraction || 0) * 100);
    const now = r.state === "running" ? r.step || "" : r.error || "";
    const k = runKey(r);
    const where = helpers.length > 1 ? `<div class="muted">on ${esc(label(byAddr(r.helper)))}</div>` : "";
    return `<tr class="run ${k === selected ? "sel" : ""}" data-key="${esc(k)}">
      <td>${esc(r.id)}<div class="muted">${esc((r.output || "").split("/").pop())}</div>${where}</td>
      <td class="state-${r.state}">${r.state}</td>
      <td><div class="bar"><div style="width:${pct}%"></div></div><span class="muted">${pct}%</span></td>
      <td>${esc(now)}</td></tr>`;
  });
  $("runs").querySelector("tbody").innerHTML = rows.join("") ||
    `<tr><td colspan="4" class="muted">No runs yet.</td></tr>`;
  for (const tr of $("runs").querySelectorAll("tr.run")) {
    tr.onclick = () => {
      selected = tr.dataset.key;
      refresh();
    };
  }
}

function renderDetail(run, ev) {
  if (!run) {
    $("detail").innerHTML = "";
    return;
  }
  const rules = [...ev.rules.entries()]
    .map(([name, r]) => {
      const total = r.total ?? "?";
      const err = r.error ? `<div class="state-failed">${esc(r.error)}</div>` : "";
      return `<tr><td>${esc(name)}</td><td>${r.done}/${total}</td>
        <td class="state-${r.status === "end" ? "done" : r.status}">${r.status === "end" ? "done" : r.status || "waiting"}${err}</td>
        <td>${r.seconds != null ? r.seconds + " s" : ""}</td></tr>`;
    })
    .join("");
  const cancel = ["queued", "running"].includes(run.state)
    ? `<button id="cancel" class="secondary">Cancel</button>` : "";
  $("detail").innerHTML = `<h2 style="margin-top:1em">${esc(run.id)}</h2>
    <div class="muted">${esc(run.command.join(" "))}</div>${cancel}
    ${run.error ? `<div class="msg bad">${esc(run.error)}</div>` : ""}
    <table style="margin-top:.6em"><thead><tr><th>Rule</th><th>Jobs</th><th>Status</th><th>Time</th></tr></thead>
    <tbody>${rules || `<tr><td colspan="4" class="muted">Waiting for the workflow…</td></tr>`}</tbody></table>
    <pre id="log">${esc(ev.log.slice(-60).join("\n"))}</pre>`;
  const c = $("cancel");
  if (c) c.onclick = () => api(byAddr(run.helper), "POST", `/api/runs/${run.id}/cancel`, {}).then(refresh);
}

async function followRun(run) {
  const key = runKey(run);
  if (follow?.key === key) return follow.ev;
  follow?.abort.abort();
  const abort = new AbortController();
  const ev = new RunEvents();
  follow = { key, abort, ev };
  (async () => {
    try {
      for await (const e of events(byAddr(run.helper), run.id, 0, abort.signal)) {
        ev.add(e);
        if (selected === key) scheduleRender();
      }
    } catch (err) {
      if (err.name !== "AbortError") console.warn("events:", err);
    }
  })();
  return ev;
}

let renderPending = false;
let lastRuns = [];
function scheduleRender() {
  if (renderPending) return;
  renderPending = true;
  requestAnimationFrame(() => {
    renderPending = false;
    const run = lastRuns.find((r) => runKey(r) === selected);
    if (run && follow?.key === selected) renderDetail(run, follow.ev);
  });
}

// one helper: its version once, then its runs (a failure marks only that helper)
async function poll(h) {
  try {
    if (!h.version) h.version = await api(h, "GET", "/api/version");
    if (h.version.features?.includes("options") && (h.options?.state ?? "loading") === "loading") {
      h.options = await api(h, "GET", "/api/options");
    }
    const { runs, queue } = await api(h, "GET", "/api/runs");
    h.runs = runs.map((r) => ({ ...r, helper: h.helper }));
    h.queue = queue;
    h.ok = true;
  } catch (e) {
    h.ok = false;
    h.version = null;
    h.runs = [];
    h.error = `can't reach ${h.helper} (${e.message}): is it running, is the tunnel open, and is local network access allowed? A restarted helper has a new link.`;
  }
}

async function refresh() {
  await Promise.all(helpers.map(poll));
  renderHelpers();
  const runs = helpers.flatMap((h) => h.runs);
  runs.sort((a, b) => String(b.created || "").localeCompare(String(a.created || "")));
  lastRuns = runs;
  if (!runs.some((r) => runKey(r) === selected)) selected = runs.length ? runKey(runs[0]) : null;
  renderQueue(target()?.queue);
  renderRuns(runs);
  const run = runs.find((r) => runKey(r) === selected);
  if (run) renderDetail(run, await followRun(run));
  else renderDetail(null);
}

$("check").onclick = check;
$("submit").onclick = submit;
$("target").onchange = () => {
  renderQueue(target()?.queue);
  renderOptions();
};
$("args").oninput = renderArgs;
$("queue-start").onclick = () => api(target(), "POST", "/api/queue", { paused: false }).then(refresh);
$("queue-pause").onclick = () => api(target(), "POST", "/api/queue", { paused: true }).then(refresh);
// another helper's link opened in this tab only changes the hash
window.addEventListener("hashchange", () => {
  if (takeLink()) {
    renderHelpers();
    refresh();
  }
});
renderHelpers();
refresh().then(() => {
  const names = [...new Set(helpers.filter((h) => h.ok).map((h) => h.version.adapter.name))];
  if (names.length) document.title = `${names.join(", ")}: runs`;
});
setInterval(() => refresh().catch((e) => console.warn(e)), 2000);
