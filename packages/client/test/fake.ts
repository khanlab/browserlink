/** A fake helper: node server with the real one's token, origin, Range, runs and events rules. */
import { createServer, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import type { HelperVersion, QueueState, RunEvent, RunView } from "../src/index.js";

export const VERSION: HelperVersion = {
  api_version: 1,
  helper_version: "0.2.0",
  adapter: { name: "fakeapp", version: "1.0.0" },
  latest_version: null,
  features: ["check", "files", "runs", "queue"],
  platform: { os: "Linux", release: "6.8", machine: "x86_64", python: "3.12.8" },
  cpus: 32,
  memory_bytes: 128 * 2 ** 30,
  gpus: [{ name: "NVIDIA L40S", memory_bytes: 48 * 2 ** 30 }],
  roots: null,
  max_runs: 1,
};

export const view = (over: Partial<RunView> = {}): RunView => ({
  id: "r-1",
  state: "queued",
  input: "/d/in",
  output: "/d/out",
  created: "2026-12-11T10:00:00+00:00",
  started: null,
  finished: null,
  step: null,
  fraction: 0,
  step_fraction: null,
  steps: {},
  qc: null,
  error: null,
  exit_code: null,
  notes: [],
  last_seq: 0,
  command: ["fakeapp", "/d/in", "/d/out"],
  ...over,
});

export class FakeHelper {
  token = "tok";
  version: HelperVersion = VERSION;
  runs: RunView[] = [];
  queue: QueueState = { mode: "manual", paused: true, queued: 0, running: 0 };
  events: RunEvent[] = [];
  /** ends the events stream after this many events (a dropped connection) */
  cutAfter = Infinity;
  options: unknown = { state: "failed", error: "none" };
  files = new Map<string, Uint8Array>();
  ignoreRange = false;
  /** "METHOD path" of every request */
  log: string[] = [];
  private server: Server | null = null;
  port = 0;

  get host() {
    return `127.0.0.1:${this.port}`;
  }
  get address() {
    return { host: this.host, token: this.token };
  }

  async start(): Promise<this> {
    this.server = createServer((req, res) => {
      const url = new URL(req.url!, "http://x");
      this.log.push(`${req.method} ${url.pathname}${url.search}`);
      const json = (status: number, body: unknown) => {
        res.writeHead(status, { "Content-Type": "application/json" });
        res.end(JSON.stringify(body));
      };
      if (req.headers.origin === "https://evil.example") return json(403, { error: "origin not allowed", code: "bad_origin" });
      if (req.headers.authorization !== `Bearer ${this.token}`) return json(401, { error: "missing or wrong token", code: "bad_token" });
      if (url.pathname === "/api/version") return json(200, this.version);
      if (url.pathname === "/api/options") return json(200, this.options);
      if (url.pathname === "/api/runs" && req.method === "POST")
        return json(422, { error: "2 files missing", code: "check_failed", field: "input", problems: [{ level: "error", text: "2 files missing" }] });
      if (url.pathname === "/api/runs") return json(200, { runs: this.runs, queue: this.queue });
      const m = /^\/api\/runs\/([^/]+)(\/events)?$/.exec(url.pathname);
      if (m?.[2]) return this.stream(res, Number(url.searchParams.get("since") ?? 0));
      if (m) {
        const run = this.runs.find((r) => r.id === m[1]);
        return run ? json(200, run) : json(404, { error: "no such run", code: "not_found" });
      }
      if (url.pathname.startsWith("/files/")) return this.file(res, "/" + decodeURIComponent(url.pathname.slice(7)), req.method!, req.headers.range);
      if (url.pathname === "/html") {
        res.writeHead(502, { "Content-Type": "text/html" });
        return res.end("<h1>bad gateway</h1>");
      }
      json(404, { error: "no such endpoint", code: "not_found" });
    });
    await new Promise<void>((r) => this.server!.listen(this.port, "127.0.0.1", r));
    this.port = (this.server.address() as AddressInfo).port;
    return this;
  }

  /** Stops it; `start` uses the same port again. */
  async stop() {
    const s = this.server;
    this.server = null;
    if (!s) return;
    s.closeAllConnections();
    await new Promise((r) => s.close(r));
  }

  private stream(res: ServerResponse, since: number) {
    res.writeHead(200, { "Content-Type": "application/x-ndjson" });
    for (const e of this.events.filter((x) => x.seq > since).slice(0, this.cutAfter)) res.write(JSON.stringify(e) + "\n");
    res.end();
  }

  private file(res: ServerResponse, path: string, method: string, range = "") {
    const data = this.files.get(path);
    if (!data) {
      res.writeHead(404, { "Content-Type": "application/json" });
      return res.end(JSON.stringify({ error: `no such file: ${path}`, code: "not_found" }));
    }
    const m = /^bytes=(\d*)-(\d*)$/.exec(range);
    if (!m || this.ignoreRange) {
      res.writeHead(200, { "Content-Length": data.length });
      return res.end(method === "HEAD" ? undefined : data);
    }
    const start = m[1] ? Number(m[1]) : Math.max(0, data.length - Number(m[2]));
    const end = m[1] && m[2] ? Math.min(Number(m[2]), data.length - 1) : data.length - 1;
    if (start >= data.length) {
      res.writeHead(416);
      return res.end();
    }
    res.writeHead(206, { "Content-Length": end - start + 1 });
    res.end(data.subarray(start, end + 1));
  }
}
