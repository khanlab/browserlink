import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Helpers, type HelpersOptions, type StorageLike } from "../src/index.js";
import { FakeHelper, VERSION, view } from "./fake.js";

class MemoryStorage implements StorageLike {
  map = new Map<string, string>();
  getItem = (k: string) => this.map.get(k) ?? null;
  setItem = (k: string, v: string) => void this.map.set(k, v);
  removeItem = (k: string) => void this.map.delete(k);
}

const KEY = "test.helpers";
let a: FakeHelper, b: FakeHelper, storage: MemoryStorage, page: EventTarget;
let all: Helpers[];
const make = (o: Partial<HelpersOptions<any, any>> = {}) => {
  const h = new Helpers({ storageKey: KEY, storage, pollMs: 20, ...o });
  all.push(h);
  return h;
};
const saved = () => JSON.parse(storage.getItem(KEY) ?? "[]");
/** Opens a URL with this hash in the page, as clicking a link in it does. */
const open = (hash: string) => {
  location.hash = hash;
  page.dispatchEvent(new Event("hashchange"));
};
const link = (f: FakeHelper) => `#helper=${f.host}&token=${f.token}`;

beforeEach(async () => {
  [a, b] = await Promise.all([new FakeHelper().start(), new FakeHelper().start()]);
  storage = new MemoryStorage();
  all = [];
  page = new EventTarget();
  const loc = { hash: "", pathname: "/runs.html", search: "" };
  vi.stubGlobal("window", page);
  vi.stubGlobal("location", loc);
  vi.stubGlobal("history", { state: null, replaceState: (_s: unknown, _t: string, u: string) => void (loc.hash = u.includes("#") ? u.slice(u.indexOf("#")) : "") });
});
afterEach(async () => {
  for (const h of all) h.stop();
  vi.unstubAllGlobals();
  await Promise.all([a.stop(), b.stop()]);
});

describe("Helpers", () => {
  it("adds helpers from the page's link and later ones, and merges their runs", async () => {
    a.runs = [view({ id: "r-a", created: "2026-12-01" })];
    b.runs = [view({ id: "r-b", created: "2026-12-02" })];
    location.hash = link(a);
    const h = make();
    await h.start();
    expect(location.hash).toBe("");
    expect(h.list.map((e) => [e.status, e.fromLink])).toEqual([["ok", true]]);
    open(link(b));
    await vi.waitFor(() => expect(h.runs().map((r) => r.run.id)).toEqual(["r-b", "r-a"]));
    expect(location.hash).toBe("");
    expect(saved()).toEqual([a, b].map((f) => ({ helper: f.host, token: f.token })));
    // the helper just opened is the one to use, until another is chosen
    expect(h.active?.host).toBe(b.host);
    h.setActive(a.host);
    expect(make().list).toHaveLength(2);
    expect(h.active?.host).toBe(a.host);
    h.remove(a.host);
    expect(h.runs().map((r) => r.run.id)).toEqual(["r-b"]);
    expect(h.active?.host).toBe(b.host);
  });

  it("a restarted helper's new link replaces the old one", async () => {
    const h = make();
    h.add(a.address);
    a.token = "new";
    await h.start();
    expect(h.list[0].error?.problem).toBe("token");
    const asked = a.log.length;
    await new Promise((r) => setTimeout(r, 80));
    expect(a.log.length).toBe(asked); // it won't get better by asking again
    open(link(a));
    await vi.waitFor(() => expect(h.list[0].status).toBe("ok"));
    expect(h.list).toHaveLength(1);
  });

  it("one helper away doesn't affect the others, and it comes back", async () => {
    const h = make();
    h.add(a.address);
    h.add(b.address);
    await b.stop();
    await h.start();
    expect(h.list.map((e) => e.status)).toEqual(["ok", "error"]);
    expect(h.list[1].error?.problem).toBe("unreachable");
    expect(h.active?.host).toBe(a.host);
    await b.start();
    await vi.waitFor(() => expect(h.list[1].status).toBe("ok"), { timeout: 5000 });
  });

  it("refuses helpers of other apps and API versions, keeping their version", async () => {
    b.version = { ...VERSION, api_version: 9 };
    const h = make({ accept: (v) => v.adapter?.name === "other" });
    h.add(a.address);
    h.add(b.address);
    await h.start();
    expect(h.list.map((e) => e.error?.problem)).toEqual(["app", "version"]);
    expect(h.list[1].version?.api_version).toBe(9);
    expect(h.active).toBeNull();
  });

  it("ignores links and stored helpers that are not on this computer", async () => {
    storage.setItem(KEY, JSON.stringify([{ helper: "evil.example:80", token: "t" }, null, { helper: a.host }]));
    location.hash = "#helper=evil.example:80&token=t";
    const h = make();
    await h.start();
    expect([h.list.length, h.badLink, location.hash]).toEqual([0, true, ""]);
    expect(() => h.add({ host: "evil.example:80", token: "t" })).toThrow();
    storage.setItem(KEY, "not json");
    expect(make().list).toEqual([]);
  });

  it("tabs share the list", async () => {
    const one = make();
    await one.start();
    const two = make();
    two.add(a.address);
    page.dispatchEvent(Object.assign(new Event("storage"), { key: KEY }));
    await vi.waitFor(() => expect(one.list.map((e) => e.status)).toEqual(["ok"]));
    // a tab that hasn't heard of the other's helper doesn't drop it
    const three = make();
    two.add(b.address);
    three.remove(a.host);
    expect(saved().map((x: { helper: string }) => x.helper)).toEqual([b.host]);
  });

  it("asks for the options until they are read", async () => {
    a.version = { ...VERSION, features: [...VERSION.features, "options"] };
    a.options = { state: "loading", error: null };
    const h = make();
    h.add(a.address);
    await h.start();
    expect(h.list[0].options?.state).toBe("loading");
    a.options = { state: "ready", error: null, options: [] };
    await h.refresh();
    await h.refresh();
    await h.refresh();
    expect(h.list[0].options?.state).toBe("ready");
    const asked = a.log.filter((l) => l.includes("options")).length;
    await h.refresh();
    expect(a.log.filter((l) => l.includes("options")).length).toBe(asked);
  });

  it("a refresh after a change sees the change", async () => {
    const h = make();
    h.add(a.address);
    await h.start();
    const early = h.refresh();
    a.runs = [view()];
    await Promise.all([early, h.refresh()]);
    expect(h.runs()).toHaveLength(1);
  });

  it("pages that only read files don't ask for runs", async () => {
    const h = make({ runs: false });
    h.add(a.address);
    await h.start();
    await h.refresh();
    expect(h.list[0].status).toBe("ok");
    expect(a.log.some((l) => l.includes("/api/runs"))).toBe(false);
  });
});
