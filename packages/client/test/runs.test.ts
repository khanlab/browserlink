import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { applyEvent, describeQc, describeQueue, describeRun, followRun, Helper, mergeView, newModel, type QueueState, type RunEvent } from "../src/index.js";
import { FakeHelper, view } from "./fake.js";

let seq = 0;
beforeEach(() => void (seq = 0));
const ev = (type: string, fields: Record<string, unknown> = {}): RunEvent => ({ seq: ++seq, t: "2026-12-11T10:01:00+00:00", type, ...fields });

describe("run model", () => {
  it("follows weighted steps", () => {
    const m = newModel(view(), { weights: { import: 0.4, fuse: 0.6 } });
    applyEvent(m, ev("state", { state: "running" }));
    applyEvent(m, ev("step", { step: "import", status: "start" }));
    applyEvent(m, ev("progress", { step: "import", stage: "read", done: 3, total: 4, unit: "slabs" }));
    expect(m.progress).toBe("import (read): 3 / 4 slabs");
    expect([m.view.step, m.view.step_fraction, m.view.fraction]).toEqual(["import", 0.75, 0.3]);
    expect(describeRun(m, Date.parse("2026-12-11T10:03:00+00:00"))).toBe("running · import 75% · 2 min");
    applyEvent(m, ev("step", { step: "import", status: "end", seconds: 12 }));
    expect([m.view.fraction, m.view.steps.import.seconds, m.progress]).toEqual([0.4, 12, null]);
    applyEvent(m, ev("state", { state: "done" }));
    expect([m.view.state, m.view.fraction, m.view.step]).toEqual(["done", 1, null]);
  });

  it("follows rules: the plan, and progress of the whole run", () => {
    const m = newModel(view());
    applyEvent(m, ev("state", { state: "running" }));
    applyEvent(m, ev("plan", { jobs: { subject: 3, summary: 1 }, total: 4 }));
    applyEvent(m, ev("step", { step: "subject", status: "start" }));
    applyEvent(m, ev("progress", { step: "subject", done: 1, total: 3, unit: "jobs" }));
    applyEvent(m, ev("progress", { done: 1, total: 4, unit: "jobs" }));
    expect(m.view.fraction).toBe(0.25);
    expect(m.progress).toBe("subject: 1 / 3 jobs");
    expect(m.steps.get("subject")).toMatchObject({ status: "running", done: 1, total: 3 });
    expect(m.steps.get("summary")).toMatchObject({ status: "waiting", total: 1 });
    applyEvent(m, ev("step", { step: "subject", status: "failed", error: "boom" }));
    expect(m.steps.get("subject")).toMatchObject({ status: "failed", error: "boom" });
    applyEvent(m, ev("progress", { done: 2, total: 4, unit: "jobs" }));
    expect(m.progress).toBe("2 / 4 jobs");
  });

  it("goes back to the outer step when an inner one ends", () => {
    const m = newModel(view({ state: "running" }));
    for (const s of ["all", "inner"]) applyEvent(m, ev("step", { step: s, status: "start" }));
    applyEvent(m, ev("step", { step: "inner", status: "end" }));
    expect(m.view.step).toBe("all");
  });

  it("reading a recorded stream again fills in the log, not the record", () => {
    const record = view({ state: "done", fraction: 1, last_seq: 4, notes: [{ t: "", message: "again" }], steps: { a: { seconds: 2 } } });
    const m = newModel(record);
    for (const e of [ev("state", { state: "running" }), ev("note", { message: "again" }), ev("log", { level: "INFO", message: "x" }), ev("step", { step: "a", status: "end", seconds: 2 })]) {
      applyEvent(m, e);
      expect(m.view).toEqual(record);
    }
    expect(m.log).toEqual(["INFO x"]);
    expect(m.steps.get("a")).toMatchObject({ status: "done", seconds: 2 });
  });

  it("ignores events it has seen", () => {
    const m = newModel(view({ state: "running" }));
    for (const s of [5, 5, 4]) applyEvent(m, { seq: s, t: "", type: "log", level: "INFO", message: "a" });
    expect(m.log).toEqual(["INFO a"]);
  });

  it("a newer record replaces the view, keeping what the events said", () => {
    const m = newModel(view({ state: "running" }));
    applyEvent(m, { seq: 3, t: "", type: "log", level: "INFO", message: "x" });
    const merged = mergeView(m, view({ state: "done", last_seq: 9, steps: { a: { seconds: 1 } } }));
    expect([merged.view.state, merged.log, merged.stepFraction.a, merged.seq]).toEqual(["done", ["INFO x"], 1, 3]);
    expect(mergeView(m, view({ last_seq: 1 }))).toBe(m);
    applyEvent(m, { seq: 7, t: "", type: "state", state: "done" });
    expect(mergeView(m, view({ state: "running", last_seq: 7 }))).toBe(m);
  });

  it("log lines as the page wants them", () => {
    const m = newModel(view(), { logLine: (e) => (e.type === "note" ? `NOTE ${e.message}` : null) });
    applyEvent(m, ev("log", { message: "no" }));
    applyEvent(m, ev("note", { message: "yes" }));
    expect(m.log).toEqual(["NOTE yes"]);
  });
});

describe("followRun", () => {
  let fake: FakeHelper;
  beforeEach(async () => {
    fake = await new FakeHelper().start();
  });
  afterEach(() => fake.stop());
  const quick = { retryMs: 5, maxRetryMs: 20 };

  it("resumes after dropped connections until the run ends", async () => {
    fake.runs = [view({ state: "running" })];
    fake.events = [ev("state", { state: "running" }), ev("log", { level: "INFO", message: "a" }), ev("log", { level: "INFO", message: "b" }), ev("state", { state: "done" })];
    fake.cutAfter = 1;
    const m = newModel(view({ state: "running" }));
    let changes = 0;
    await followRun(new Helper(fake.address), m, () => changes++, quick);
    expect([m.view.state, m.log]).toEqual(["done", ["INFO a", "INFO b"]]);
    expect(changes).toBeGreaterThanOrEqual(4);
    expect(fake.log.filter((l) => l.includes("/events"))).toEqual([0, 1, 2, 3].map((n) => `GET /api/runs/r-1/events?since=${n}`));
  });

  it("goes on after the helper was away", async () => {
    fake.events = [ev("state", { state: "done" })];
    await fake.stop();
    const m = newModel(view({ state: "running" }));
    const done = followRun(new Helper(fake.address), m, () => undefined, quick);
    await new Promise((r) => setTimeout(r, 30));
    expect(m.view.state).toBe("running");
    await fake.start();
    await done;
    expect(m.view.state).toBe("done");
  });

  it("stops for a new token, a run that is gone, and an abort", async () => {
    const follow = (token: string, signal?: AbortSignal) => followRun(new Helper({ host: fake.host, token }), newModel(view({ state: "running" })), () => undefined, { ...quick, signal });
    await follow("old");
    await follow(fake.token); // no events, then 404 for the run
    fake.runs = [view({ state: "running" })];
    const abort = new AbortController();
    const p = follow(fake.token, abort.signal);
    setTimeout(() => abort.abort(), 20);
    await p;
  });
});

describe("text", () => {
  it("queue position, QC", () => {
    expect(describeRun(newModel(view({ position: 0 })))).toBe("queued (next)");
    expect(describeRun(newModel(view({ position: 2 })))).toBe("queued (2 ahead)");
    expect(describeQc({ status: "pass" })).toBe("QC: pass");
    expect(describeQc({ status: "flag", flags: ["gains"] })).toBe("QC: 1 flag (gains)");
  });
  it("the queue's button", () => {
    const q = (o: Partial<QueueState>): QueueState => ({ mode: "manual", paused: true, queued: 0, running: 0, ...o });
    expect(describeQueue(q({ queued: 2 })).action).toBe("start");
    expect(describeQueue(q({})).action).toBeNull();
    expect(describeQueue(q({ paused: false, running: 1 })).action).toBe("pause");
    expect(describeQueue(q({ mode: "auto", queued: 1 })).action).toBeNull();
  });
});
