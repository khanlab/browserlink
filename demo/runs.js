// A minimal page for browserlink helpers: connect with the link a helper
// printed (#helper=127.0.0.1:PORT&token=...), check and queue runs, and follow
// them rule by rule. Several helpers at once (e.g. this computer and a cluster
// through `browserlink connect`): each link opened adds one; runs are merged.
// Plain ES modules. The client (packages/client) is copied to browserlink/ by
// `npm run demo` there; the pages workflow does that for the published page.

import {
  appLabel, followRun, Helpers, isActive, newModel, optionArgs, quoteArg, splitArgs,
} from "./browserlink/index.js";
import { explain, renderForm } from "./browserlink/ui/index.js";

const $ = (id) => document.getElementById(id);

const helpers = new Helpers({ storageKey: "browserlink.helpers" });
const label = (h) => (h.version ? `${h.version.adapter?.name ?? "helper"} (${h.host})` : h.host);

// the time and what happened, for a run's log
function logLine(ev) {
  const t = (ev.t || "").slice(11, 19);
  if (ev.type === "log") return `${t} ${ev.level} ${ev.message}`;
  if (ev.type === "note") return `${t} NOTE ${ev.message}`;
  if (ev.type === "state" && ev.error) return `${t} ${ev.state}: ${ev.error}`;
  return null;
}

// ---- page state ------------------------------------------------------------------

let selected = null; // "helper|run id"
let follow = null; // {key, abort, model}
const runKey = ({ entry, run }) => `${entry.host}|${run.id}`;

// the helper new runs, checks and the queue buttons go to
const target = () => helpers.active;

// why a helper can't be used, in a line
function problem(h) {
  switch (h.error?.problem) {
    case "unreachable":
      return `can't reach ${h.host}: is it running, is the tunnel open, and is local network access allowed?`;
    case "token":
      return `${h.host} was restarted: open its new link`;
    case "origin":
      return `${h.host} doesn't accept this page: start it with --allow-origin ${location.origin}`;
    default:
      return h.error?.message ?? "";
  }
}

// only when it changed: a redraw closes an open list and loses the focus
function setHtml(el, html) {
  if (el.drawn === html) return false;
  el.drawn = html;
  el.innerHTML = html;
  return true;
}

// what to do about a helper whose link was just opened (for remembered ones the
// pill's title says it)
let explained = null;
function renderProblem() {
  const h = helpers.list.findLast((x) => x.fromLink && x.status === "error");
  const key = h && `${h.host}|${h.error.problem}|${h.error.message}`;
  if (key === explained) return;
  explained = key;
  $("problem").hidden = !h;
  $("problem").replaceChildren(
    ...(h ? explain(h.error, h.host, h.version, { command: "browserlink serve" }) : []),
  );
}

function renderHelpers() {
  const pills = helpers.list.map((h) => {
    const cls = { ok: "ok", error: "bad", connecting: "" }[h.status];
    const ex = h.version?.executor ? `, ${h.version.executor} runs` : "";
    const title = h.status === "error" ? problem(h) : h.version ? `${appLabel(h.version)} at ${h.host}${ex}` : "connecting";
    return `<span class="pill ${cls}" title="${esc(title)}">${esc(label(h))}${esc(ex)}
      <button class="x" data-host="${esc(h.host)}" title="forget this helper">×</button></span>`;
  });
  const bad = helpers.badLink
    ? "the link's helper is not on this computer (127.0.0.1 or localhost), so it was ignored"
    : "";
  if (setHtml($("status"), [...pills, bad].join(" ").trim() || "not connected: open the link a helper printed")) {
    for (const b of $("status").querySelectorAll("button.x")) {
      b.onclick = () => helpers.remove(b.dataset.host);
    }
  }
  renderProblem();
  const usable = helpers.list.filter((h) => h.status === "ok");
  $("help").hidden = usable.length > 0;
  setHtml($("target"), usable.map((h) => `<option value="${esc(h.host)}">${esc(label(h))}</option>`).join(""));
  $("target").value = target()?.host ?? "";
  $("check").disabled = !target() || checking;
  $("submit").disabled = !target();
  renderQueue(target()?.queue);
  renderOptions();
}

// ---- the app's options -------------------------------------------------------------

const formValues = {}; // helper address -> {flag: value}, kept while the page is open
let formKey = null; // what the form shows now: redrawn only when that changes

function renderOptions() {
  const h = target();
  const o = h?.options;
  const key = h ? `${h.host}|${h.helper.address.token}|${o?.state}` : "";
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
    formValues[h.host] ??= {};
    renderForm($("options"), o.options, formValues[h.host], renderArgs);
  } else {
    $("options").replaceChildren();
  }
  renderArgs();
}

// free arguments first: a list option at the end of them can't take a form value
function allArgs() {
  const h = target();
  const form = h?.options?.state === "ready" ? h.options.options : [];
  const values = formValues[h?.host] || {};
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

let checking = false;
async function check() {
  checking = true;
  showMessage("Checking (a dry run can take a minute or two)…");
  $("plan").innerHTML = "";
  $("check").disabled = true;
  try {
    const res = await target().helper.check({ ...request(), dry_run: true });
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
    showMessage(e.message + (e.problems ? "\n" + problemsText(e.problems) : ""), "bad");
  } finally {
    checking = false;
    $("check").disabled = !target();
  }
}

async function submit() {
  try {
    const h = target();
    const run = await h.helper.submitRun(request());
    showMessage(`Queued ${run.id} on ${label(h)}`);
    selected = `${h.host}|${run.id}`;
    await helpers.refresh(h.host);
  } catch (e) {
    showMessage(e.message + (e.problems ? "\n" + problemsText(e.problems) : ""), "bad");
  }
}

function renderQueue(q) {
  $("queue-text").textContent = !q
    ? ""
    : q.paused
      ? `Queue paused (${q.queued} waiting)`
      : `Queue running (${q.running} running, ${q.queued} waiting)`;
  $("queue-start").disabled = !q?.paused;
  $("queue-pause").disabled = !q || q.paused;
}

function renderRuns(runs) {
  const rows = runs.map((x) => {
    const { entry, run: r } = x;
    const pct = Math.round((r.fraction || 0) * 100);
    const now = r.state === "running" ? r.step || "" : r.error || "";
    const k = runKey(x);
    const where = helpers.list.length > 1 ? `<div class="muted">on ${esc(label(entry))}</div>` : "";
    return `<tr class="run ${k === selected ? "sel" : ""}" data-key="${esc(k)}">
      <td>${esc(r.id)}<div class="muted">${esc((r.output || "").split("/").pop())}</div>${where}</td>
      <td class="state-${esc(r.state)}">${esc(r.state)}</td>
      <td><div class="bar"><div style="width:${pct}%"></div></div><span class="muted">${pct}%</span></td>
      <td>${esc(now)}</td></tr>`;
  });
  const none = `<tr><td colspan="4" class="muted">No runs yet.</td></tr>`;
  if (!setHtml($("runs").querySelector("tbody"), rows.join("") || none)) return;
  for (const tr of $("runs").querySelectorAll("tr.run")) {
    tr.onclick = () => {
      selected = tr.dataset.key;
      render();
    };
  }
}

function renderDetail(x) {
  if (!x) {
    setHtml($("detail"), "");
    return;
  }
  const { entry, run } = x;
  const { steps, log } = follow.model;
  const rules = [...steps.entries()]
    .map(([name, r]) => {
      const err = r.error ? `<div class="state-failed">${esc(r.error)}</div>` : "";
      return `<tr><td>${esc(name)}</td><td>${r.done}/${r.total ?? "?"}</td>
        <td class="state-${r.status}">${r.status}${err}</td>
        <td>${r.seconds != null ? r.seconds + " s" : ""}</td></tr>`;
    })
    .join("");
  const cancel = isActive(run) ? `<button id="cancel" class="secondary">Cancel</button>` : "";
  const drawn = setHtml($("detail"), `<h2 style="margin-top:1em">${esc(run.id)}</h2>
    <div class="muted">${esc(run.command.join(" "))}</div>${cancel}
    ${run.error ? `<div class="msg bad">${esc(run.error)}</div>` : ""}
    <table style="margin-top:.6em"><thead><tr><th>Rule</th><th>Jobs</th><th>Status</th><th>Time</th></tr></thead>
    <tbody>${rules || `<tr><td colspan="4" class="muted">Waiting for the workflow…</td></tr>`}</tbody></table>
    <pre id="log">${esc(log.slice(-60).join("\n"))}</pre>`);
  const c = $("cancel");
  if (drawn && c) c.onclick = () => act(entry, () => entry.helper.cancelRun(run.id));
}

// follows the events of the run shown (once per run and helper link)
function followSelected({ entry, run }) {
  const key = `${entry.host}|${entry.helper.address.token}|${run.id}`;
  if (follow?.key === key) return;
  follow?.abort.abort();
  const abort = new AbortController();
  follow = { key, abort, model: newModel(run, { logLine }) };
  followRun(entry.helper, follow.model, scheduleRender, { signal: abort.signal });
}

let renderPending = false;
function scheduleRender() {
  if (renderPending) return;
  renderPending = true;
  requestAnimationFrame(() => {
    renderPending = false;
    render();
  });
}

function render() {
  renderHelpers();
  const runs = helpers.runs();
  if (!runs.some((x) => runKey(x) === selected)) selected = runs.length ? runKey(runs[0]) : null;
  renderRuns(runs);
  const x = runs.find((r) => runKey(r) === selected);
  if (x) followSelected(x);
  else {
    follow?.abort.abort();
    follow = null;
  }
  renderDetail(x);
}

// a button's request to a helper, then its runs again
async function act(h, request) {
  try {
    await request();
  } catch (e) {
    showMessage(e.message, "bad");
  }
  await helpers.refresh(h.host);
}

$("check").onclick = check;
$("submit").onclick = submit;
$("target").onchange = () => helpers.setActive($("target").value);
$("args").oninput = renderArgs;
$("queue-start").onclick = () => act(target(), () => target().helper.setQueue(false));
$("queue-pause").onclick = () => act(target(), () => target().helper.setQueue(true));

helpers.subscribe(scheduleRender);
helpers.start().then(() => {
  const names = [...new Set(helpers.list.filter((h) => h.status === "ok").map((h) => h.version.adapter?.name))];
  if (names.length) document.title = `${names.join(", ")}: runs`;
});
render();
