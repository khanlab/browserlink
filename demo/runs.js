// A minimal page for a browserlink helper: connect with the link the helper
// printed (#helper=127.0.0.1:PORT&token=...), check and queue runs, and follow
// them rule by rule. No build step: plain ES modules.

const $ = (id) => document.getElementById(id);
const KEY = "browserlink.helper";

function readLink() {
  const frag = new URLSearchParams(location.hash.slice(1));
  if (frag.get("helper") && frag.get("token")) {
    const h = { helper: frag.get("helper"), token: frag.get("token") };
    sessionStorage.setItem(KEY, JSON.stringify(h));
    // the token stays out of the address bar and the history
    history.replaceState(null, "", location.pathname + location.search);
    return h;
  }
  try {
    return JSON.parse(sessionStorage.getItem(KEY));
  } catch {
    return null;
  }
}

const link = readLink();
const base = link ? `http://${link.helper}` : null;

async function api(method, path, body) {
  const r = await fetch(base + path, {
    method,
    headers: {
      Authorization: `Bearer ${link.token}`,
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

async function* events(rid, since, signal) {
  const r = await fetch(`${base}/api/runs/${rid}/events?since=${since}`, {
    headers: { Authorization: `Bearer ${link.token}` },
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

let selected = null;
let follow = null; // {rid, abort, ev}

function setStatus(text, ok) {
  const s = $("status");
  s.textContent = text;
  s.className = ok === undefined ? "" : ok ? "ok" : "bad";
}

function argList(text) {
  const t = text.trim();
  if (!t) return [];
  // one per line, or split like a shell (quotes keep spaces)
  const out = [];
  for (const m of t.matchAll(/"([^"]*)"|'([^']*)'|(\S+)/g)) out.push(m[1] ?? m[2] ?? m[3]);
  return out;
}

function request() {
  const body = {
    input: $("input").value.trim(),
    output: $("output").value.trim(),
    analysis_level: $("level").value,
  };
  const args = argList($("args").value);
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
    const res = await api("POST", "/api/check", { ...request(), dry_run: true });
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
    const run = await api("POST", "/api/runs", request());
    showMessage(`Queued ${run.id}`);
    selected = run.id;
    await refresh();
  } catch (e) {
    showMessage(e.message + (e.data?.problems ? "\n" + problemsText(e.data.problems) : ""), "bad");
  }
}

function renderQueue(q) {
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
    return `<tr class="run ${r.id === selected ? "sel" : ""}" data-id="${r.id}">
      <td>${esc(r.id)}<div class="muted">${esc((r.output || "").split("/").pop())}</div></td>
      <td class="state-${r.state}">${r.state}</td>
      <td><div class="bar"><div style="width:${pct}%"></div></div><span class="muted">${pct}%</span></td>
      <td>${esc(now)}</td></tr>`;
  });
  $("runs").querySelector("tbody").innerHTML = rows.join("") ||
    `<tr><td colspan="4" class="muted">No runs yet.</td></tr>`;
  for (const tr of $("runs").querySelectorAll("tr.run")) {
    tr.onclick = () => {
      selected = tr.dataset.id;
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
  if (c) c.onclick = () => api("POST", `/api/runs/${run.id}/cancel`, {}).then(refresh);
}

async function followRun(rid) {
  if (follow?.rid === rid) return follow.ev;
  follow?.abort.abort();
  const abort = new AbortController();
  const ev = new RunEvents();
  follow = { rid, abort, ev };
  (async () => {
    try {
      for await (const e of events(rid, 0, abort.signal)) {
        ev.add(e);
        if (selected === rid) scheduleRender();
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
    const run = lastRuns.find((r) => r.id === selected);
    if (run && follow?.rid === run.id) renderDetail(run, follow.ev);
  });
}

async function refresh() {
  const { runs, queue } = await api("GET", "/api/runs");
  lastRuns = runs;
  if (!selected && runs.length) selected = runs[0].id;
  renderQueue(queue);
  renderRuns(runs);
  const run = runs.find((r) => r.id === selected);
  if (run) renderDetail(run, await followRun(run.id));
  else renderDetail(null);
}

async function connect() {
  if (!link) {
    setStatus("not connected: open the link the helper printed", false);
    return;
  }
  try {
    const v = await api("GET", "/api/version");
    setStatus(`connected to ${v.adapter.name} ${v.adapter.version} on ${link.helper}`, true);
    document.title = `${v.adapter.name}: runs`;
    for (const id of ["check", "submit", "queue-start", "queue-pause"]) $(id).disabled = false;
    await refresh();
    setInterval(() => refresh().catch(() => setStatus("lost the helper", false)), 2000);
  } catch (e) {
    setStatus(`can't reach the helper at ${link.helper} (${e.message}); is it running, and is local network access allowed?`, false);
  }
}

$("check").onclick = check;
$("submit").onclick = submit;
$("queue-start").onclick = () => api("POST", "/api/queue", { paused: false }).then(refresh);
$("queue-pause").onclick = () => api("POST", "/api/queue", { paused: true }).then(refresh);
connect();
