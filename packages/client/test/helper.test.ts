import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  baseName,
  describe as describeHelper,
  filesPath,
  Helper,
  HelperError,
  helperFolder,
  isNewer,
  isWindowsPath,
  joinChild,
  joinPath,
  ndjsonLines,
  parseFragment,
  takeLink,
  validHost,
  type FsListing,
  type RunEvent,
} from "../src/index.js";
import { FakeHelper, VERSION } from "./fake.js";

describe("helper link", () => {
  it("reads and strips the fragment, keeping other parameters", () => {
    expect(parseFragment("#helper=127.0.0.1:8765&token=Zx3-_a")).toEqual({ address: { host: "127.0.0.1:8765", token: "Zx3-_a" }, rest: "" });
    expect(parseFragment("#view=2&helper=localhost:8766&token=t")).toEqual({ address: { host: "localhost:8766", token: "t" }, rest: "#view=2" });
    expect(parseFragment("#view=2")).toEqual({ address: null, rest: "#view=2" });
  });
  it("only accepts loopback hosts", () => {
    for (const h of ["127.0.0.1:8765", "localhost:1", "[::1]:8765"]) expect(validHost(h)).toBe(true);
    for (const h of ["evil.example:443", "127.0.0.1", "127.0.0.2:80", "127.0.0.1:99999", "127.0.0.1:80/x", "127.0.0.1:80@evil.example", "localhost.evil.example:80"]) expect(validHost(h)).toBe(false);
  });
  it("takes links out of the address bar, bad ones too", () => {
    const urls: string[] = [];
    const take = (hash: string) => takeLink({ hash, pathname: "/p", search: "?a=1" }, (u) => urls.push(u));
    expect(take("#helper=127.0.0.1:1&token=t&open=x")).toEqual({ address: { host: "127.0.0.1:1", token: "t" }, badLink: false });
    expect(take("#helper=evil.example:1&token=t")).toEqual({ address: null, badLink: true });
    expect(take("#open=x")).toEqual({ address: null, badLink: false });
    expect(urls).toEqual(["/p?a=1#open=x", "/p?a=1"]);
  });
});

describe("paths and text", () => {
  it("builds /files URLs like the helper's path_to_url", () => {
    expect(filesPath("/data/a b/x[00 x 01].tif")).toBe("/files/data/a%20b/x%5B00%20x%2001%5D.tif");
    expect(filesPath("D:\\data\\x.tif")).toBe("/files/D%3A/data/x.tif");
    expect(filesPath("\\\\server\\share\\x")).toBe("/files///server/share/x");
    expect([isWindowsPath("C:\\"), isWindowsPath("/data")]).toEqual([true, false]);
  });
  it("joins paths", () => {
    expect(joinPath("/data/a.zarr/", "/0/zarr.json")).toBe("/data/a.zarr/0/zarr.json");
    expect(joinPath("D:\\a.zarr", "/0/c/0")).toBe("D:\\a.zarr\\0\\c\\0");
    expect([joinChild("/", "b"), joinChild("D:\\", "b"), joinChild("/a", "b")]).toEqual(["/b", "D:\\b", "/a/b"]);
    expect(baseName("D:\\data\\brain1\\")).toBe("brain1");
  });
  it("compares release versions", () => {
    expect(isNewer("0.10.0", "0.9.1")).toBe(true);
    expect(isNewer("0.1.0", "0.1")).toBe(false);
    expect(isNewer("0.2.0", "0.2.0rc1")).toBe(true);
    expect(isNewer(null, "0.1.0")).toBe(false);
  });
  it("describes a helper", () => {
    expect(describeHelper(VERSION)).toBe("fakeapp 1.0.0 · 32 cores · 128 GB · NVIDIA L40S");
  });
  it("splits NDJSON, skipping broken lines", () => {
    const { items, rest } = ndjsonLines('{"a":1}\nnope\n\n{"c":');
    expect([items, rest]).toEqual([[{ a: 1 }], '{"c":']);
  });
});

describe("Helper", () => {
  let fake: FakeHelper;
  beforeEach(async () => {
    fake = await new FakeHelper().start();
  });
  afterEach(() => fake.stop());

  it("classifies failures", async () => {
    await expect(new Helper({ host: fake.host, token: "wrong" }).version()).rejects.toMatchObject({ problem: "token", status: 401 });
    const evil = new Helper(fake.address, (u, init) => fetch(u, { ...init, headers: { ...(init?.headers as object), Origin: "https://evil.example" } }));
    await expect(evil.version()).rejects.toMatchObject({ problem: "origin", status: 403 });
    fake.version = { ...VERSION, api_version: 99 };
    await expect(new Helper(fake.address).version()).rejects.toMatchObject({ problem: "version" });
    await expect(new Helper(fake.address).json("/html")).rejects.toMatchObject({ problem: "other", status: 502 });
    await fake.stop();
    await expect(new Helper(fake.address).version()).rejects.toMatchObject({ problem: "unreachable" });
  });

  it("a refused run carries the code, field and check problems", async () => {
    const e = await new Helper(fake.address).submitRun({ input: "/d" }).catch((x) => x);
    expect(e).toBeInstanceOf(HelperError);
    expect(e).toMatchObject({ status: 422, code: "check_failed", field: "input", problems: [{ level: "error", text: "2 files missing" }] });
  });

  it("streams events across chunk boundaries, dropping ones already seen", async () => {
    const line = '{"seq":3,"type":"log","t":"","message":"é"}\n{"seq":4,"type":"state","t":"","state":"done"}\n';
    const bytes = new TextEncoder().encode(line);
    const cut = line.indexOf("é") + 1; // inside the two bytes of é
    const h = new Helper({ host: "127.0.0.1:1", token: "t" }, async () =>
      new Response(new ReadableStream({ start: (c) => (c.enqueue(bytes.slice(0, cut)), c.enqueue(bytes.slice(cut)), c.close()) })),
    );
    const got: RunEvent[] = [];
    expect(await h.events("r", 2, (e) => got.push(e))).toBe(4);
    expect(got.map((e) => e.message ?? e.state)).toEqual(["é", "done"]);
    const again: RunEvent[] = [];
    await h.events("r", 3, (e) => again.push(e));
    expect(again.map((e) => e.seq)).toEqual([4]);
  });

  it("an error in the page's own event handler is not a network problem", async () => {
    fake.events = [{ seq: 1, t: "", type: "log" }];
    const e = await new Helper(fake.address)
      .events("r", 0, () => {
        throw new TypeError("bug");
      })
      .catch((x) => x);
    expect(e).toBeInstanceOf(TypeError);
  });

  it.each([false, true])("reads files as byte sources and zarr stores (server ignores Range: %s)", async (ignoreRange) => {
    fake.ignoreRange = ignoreRange;
    fake.files.set("/d/a.zarr/0", Uint8Array.from([1, 2, 3, 4, 5, 6]));
    const h = new Helper(fake.address);
    const src = await h.source("/d/a.zarr/0");
    expect(src.size).toBe(6);
    expect([...new Uint8Array(await src.read(4, 50))]).toEqual([5, 6]);
    await expect(h.source("/d/nope")).rejects.toMatchObject({ status: 404 });
    const store = h.store("/d/a.zarr");
    expect((await store.get("/0"))?.length).toBe(6);
    expect(await store.get("/nope")).toBeUndefined();
    expect([...(await store.getRange("/0", { offset: 2, length: 3 }))!]).toEqual([3, 4, 5]);
    expect([...(await store.getRange("/0", { suffixLength: 2 }))!]).toEqual([5, 6]);
  });

  it("lists a folder once, sizes included", async () => {
    const listing: FsListing = { path: "/d", parent: "/", free_bytes: null, entries: [{ name: "x", kind: "dir" }, { name: "a", kind: "file", size: 6 }] };
    const h = new Helper({ host: "127.0.0.1:1", token: "t" }, async () => Response.json(listing));
    const folder = await helperFolder(h, "/d");
    expect(await folder.list()).toEqual(["a"]);
    expect((await folder.source("a"))?.size).toBe(6);
    expect(await folder.source("x")).toBeNull();
  });
});
