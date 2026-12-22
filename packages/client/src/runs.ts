/**
 * A run as a page shows it: its record (GET /api/runs/{id}) kept up to date by
 * its events stream. No DOM here. Mirrors the helper's runs.py (Progress).
 */
import { formatSeconds } from "./format.js";
import { toHelperError, type Helper, type QueueState, type RunEvent, type RunQc, type RunState, type RunView } from "./helper.js";

export const ACTIVE: RunState[] = ["queued", "running"];
export const isActive = (r: { state: RunState }) => ACTIVE.includes(r.state);

const MAX_LOG = 400;

export interface ModelOptions {
  /** share of the whole run per step, as the adapter's step_weights; without: steps count equally */
  weights?: Record<string, number>;
  /** the log line for an event, or null for none; default: "LEVEL message" of log events */
  logLine?: (e: RunEvent) => string | null;
}

/** What the events said about one step (a rule, for snakemake). */
export interface StepInfo {
  status: "waiting" | "running" | "done" | "failed";
  done: number;
  total: number | null;
  seconds: number | null;
  error: string | null;
}

export interface RunModel<R extends RunView = RunView> {
  view: R;
  /** last event seq applied (resume the stream after it) */
  seq: number;
  /** events up to this seq are already in `view` (the record's last_seq) */
  recorded: number;
  /** steps started and not ended, innermost last */
  open: string[];
  /** done/total per step (1 when ended) */
  stepFraction: Record<string, number>;
  /** done/total of the whole run, from progress events without a step */
  overall: number | null;
  /** per step, in the order seen; planned steps first */
  steps: Map<string, StepInfo>;
  /** snakemake: the jobs to run */
  plan: { jobs: Record<string, number>; total: number } | null;
  /** the latest progress event's text, e.g. "fuse: 120 / 512 blocks" */
  progress: string | null;
  /** at most the last 400 lines */
  log: string[];
  options: ModelOptions;
}

const defaultLogLine = (e: RunEvent) => (e.type === "log" ? `${e.level ?? ""} ${e.message ?? ""}`.trim() : null);

function recordFractions(view: RunView): Record<string, number> {
  const f: Record<string, number> = {};
  for (const [s, info] of Object.entries(view.steps ?? {})) if (!info?.error) f[s] = 1;
  if (view.step && view.step_fraction !== null) f[view.step] = view.step_fraction;
  return f;
}

export function newModel<R extends RunView>(view: R, options: ModelOptions = {}): RunModel<R> {
  return {
    view: { ...view },
    seq: 0,
    recorded: view.last_seq ?? 0,
    open: view.step ? [view.step] : [],
    stepFraction: recordFractions(view),
    overall: null,
    steps: new Map(),
    plan: null,
    progress: null,
    log: [],
    options,
  };
}

/** A newer record from GET /api/runs replaces the view; what the events said is kept. */
export function mergeView<R extends RunView>(m: RunModel<R>, view: R): RunModel<R> {
  // the stream is ahead of the record (or saw the run end before the record did)
  if (view.last_seq < m.seq || (view.last_seq === m.seq && isActive(view) && !isActive(m.view))) return m;
  const active = isActive(view);
  return {
    ...m,
    view: { ...view },
    recorded: view.last_seq,
    open: !active ? [] : m.seq > 0 ? m.open : view.step ? [view.step] : [],
    stepFraction: { ...m.stepFraction, ...recordFractions(view) },
    progress: active ? m.progress : null,
  };
}

/** The run's fraction as the helper computes it; null when the events don't say. */
function fraction(m: RunModel): number | null {
  const round = (x: number) => Math.round(1000 * x) / 1000;
  if (m.overall !== null) return round(m.overall);
  const w = m.options.weights;
  if (w) {
    const total = Object.values(w).reduce((a, b) => a + b, 0);
    let done = 0;
    for (const [s, x] of Object.entries(w)) done += x * Math.min(1, m.stepFraction[s] ?? 0);
    return total > 0 ? round(done / total) : null;
  }
  const seen = Object.values(m.stepFraction);
  return seen.length ? round(seen.reduce((a, b) => a + b, 0) / seen.length) : null;
}

function step(m: RunModel, name: string): StepInfo {
  let s = m.steps.get(name);
  if (!s) m.steps.set(name, (s = { status: "waiting", done: 0, total: null, seconds: null, error: null }));
  return s;
}

/**
 * Applies one event (in place) and returns the model. Events the record already
 * has (a stream read from the start) only fill in the log and the steps.
 */
export function applyEvent<R extends RunView>(m: RunModel<R>, e: RunEvent): RunModel<R> {
  let news = true;
  if (typeof e.seq === "number") {
    if (e.seq <= m.seq) return m;
    m.seq = e.seq;
    news = e.seq > m.recorded;
  }
  const line = (m.options.logLine ?? defaultLogLine)(e);
  if (line !== null) {
    m.log.push(line);
    if (m.log.length > MAX_LOG) m.log.splice(0, m.log.length - MAX_LOG);
  }
  const v = m.view;
  switch (e.type) {
    case "state": {
      const state = e.state as RunState;
      if (!isActive({ state })) {
        m.open = [];
        m.progress = null;
      }
      if (!news) break;
      v.state = state;
      if (state === "running" && !v.started) v.started = e.t;
      if (!isActive(v)) v.finished = v.finished ?? e.t;
      if (e.error) v.error = String(e.error);
      if (state === "done") v.fraction = 1;
      break;
    }
    case "plan": {
      const jobs = (e.jobs ?? {}) as Record<string, number>;
      m.plan = { jobs, total: Number(e.total) || 0 };
      for (const [name, n] of Object.entries(jobs)) step(m, name).total = n;
      break;
    }
    case "step": {
      const name = String(e.step);
      const info = step(m, name);
      m.progress = null;
      if (e.status === "start") {
        m.open.push(name);
        m.stepFraction[name] = 0;
        info.status = "running";
        break;
      }
      m.open = m.open.filter((s) => s !== name);
      info.status = e.status === "end" ? "done" : "failed";
      if (typeof e.seconds === "number") info.seconds = e.seconds;
      if (e.status === "end") m.stepFraction[name] = 1;
      if (e.error) info.error = String(e.error);
      if (!news) break;
      v.steps = { ...v.steps, [name]: { seconds: e.seconds as number } };
      if (e.status === "failed" && e.error) v.error = String(e.error);
      break;
    }
    case "progress": {
      const total = Number(e.total) || 0;
      const done = Number(e.done) || 0;
      const count = `${done} / ${total}${e.unit ? ` ${e.unit}` : ""}`;
      if (e.step === undefined || e.step === null) {
        if (total > 0) m.overall = Math.min(1, done / total);
        // a step's own progress says more
        if (!m.open.length) m.progress = count;
        break;
      }
      const name = String(e.step);
      if (total > 0) m.stepFraction[name] = Math.min(1, done / total);
      Object.assign(step(m, name), { done, total });
      m.progress = `${name}${e.stage ? ` (${e.stage})` : ""}: ${count}`;
      break;
    }
    case "qc": {
      if (!news) break;
      const { seq: _s, t: _t, type: _ty, ...qc } = e;
      v.qc = qc as unknown as RunQc;
      break;
    }
    case "note":
      if (news) v.notes = [...(v.notes ?? []), { t: e.t, message: String(e.message ?? "") }];
      break;
  }
  if (!news) return m;
  v.step = isActive(v) ? (m.open[m.open.length - 1] ?? null) : null;
  v.step_fraction = v.step ? (m.stepFraction[v.step] ?? null) : null;
  if (v.state !== "done") v.fraction = fraction(m) ?? v.fraction;
  return m;
}

// ---- following a run -----------------------------------------------------------

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve) => {
    if (signal?.aborted) return resolve();
    const done = () => {
      clearTimeout(t);
      signal?.removeEventListener("abort", done);
      resolve();
    };
    const t = setTimeout(done, ms);
    signal?.addEventListener("abort", done);
  });

/**
 * Keeps `model` up to date (in place) from the run's events until the run ends,
 * the signal aborts, or the helper refuses (a new token, or the run is gone).
 * After a dropped connection it resumes from the last event seen.
 */
export async function followRun<R extends RunView>(
  helper: Pick<Helper<any, R>, "events" | "run">,
  model: RunModel<R>,
  onChange: (m: RunModel<R>) => void,
  { signal, retryMs = 1000, maxRetryMs = 30000 }: { signal?: AbortSignal; retryMs?: number; maxRetryMs?: number } = {},
): Promise<void> {
  const id = model.view.id;
  let delay = retryMs;
  while (!signal?.aborted) {
    const before = model.seq;
    try {
      await helper.events(
        id,
        model.seq,
        (e) => {
          if (signal?.aborted) return;
          applyEvent(model, e);
          onChange(model);
        },
        signal,
      );
      if (signal?.aborted || !isActive(model.view)) return;
      // the stream ended while the run is active (the helper is restarting?): ask again
      if (model.seq > before) delay = retryMs;
      await sleep(delay, signal);
      if (signal?.aborted) return;
      Object.assign(model, mergeView(model, await helper.run(id)));
      onChange(model);
      // ended meanwhile: once more for the events in between
      if (!isActive(model.view) && model.seq >= model.recorded) return;
    } catch (e) {
      if (signal?.aborted) return;
      const err = toHelperError(e);
      if (err.problem === "token" || err.problem === "origin" || err.status === 404) return;
      if (model.seq > before) delay = retryMs;
      await sleep(delay, signal);
    }
    delay = Math.min(delay * 2, maxRetryMs);
  }
}

// ---- text ------------------------------------------------------------------------

/** One line about a run's state, e.g. "running · fuse 41% · 12 min". */
export function describeRun(m: Pick<RunModel, "view">, now: number = Date.now()): string {
  const v = m.view;
  switch (v.state) {
    case "queued":
      return v.position ? `queued (${v.position} ahead)` : "queued (next)";
    case "running": {
      const parts = ["running"];
      if (v.step) parts.push(`${v.step}${v.step_fraction !== null ? ` ${Math.round(v.step_fraction * 100)}%` : ""}`);
      if (v.started) parts.push(formatSeconds((now - Date.parse(v.started)) / 1000));
      return parts.join(" · ");
    }
    case "done": {
      const s = v.started && v.finished ? (Date.parse(v.finished) - Date.parse(v.started)) / 1000 : null;
      return `done${s !== null ? ` in ${formatSeconds(s)}` : ""}`;
    }
    default:
      return v.state;
  }
}

/** "QC: pass" / "QC: 2 flags (registration_residuals, gains)". */
export function describeQc(qc: RunQc | null): string | null {
  if (!qc) return null;
  if (qc.status === "pass") return "QC: pass";
  const n = qc.n_flags ?? qc.flags?.length ?? 0;
  const flags = qc.flags?.length ? ` (${qc.flags.join(", ")})` : "";
  return `QC: ${n} flag${n === 1 ? "" : "s"}${flags}`;
}

/**
 * The queue's line and its button: "start" (paused with runs waiting), "pause"
 * (started, runs left to start) or none.
 */
export function describeQueue(q: QueueState): { text: string; action: "start" | "pause" | null } {
  const waiting = `${q.queued} run${q.queued === 1 ? "" : "s"} waiting`;
  if (q.mode === "auto") return { text: q.queued ? `Runs start as soon as they are queued (${waiting}).` : "Runs start as soon as they are queued.", action: null };
  if (q.paused) {
    if (q.running) return { text: `Queue paused: the running run finishes, ${waiting}.`, action: q.queued ? "start" : null };
    return q.queued ? { text: `Queue paused: ${waiting}. Start it when you have added all runs.`, action: "start" } : { text: "Queue empty. Add runs, then start the queue.", action: null };
  }
  return { text: q.queued ? `Queue running: ${waiting} after the current one.` : "Queue running: the last run.", action: "pause" };
}
