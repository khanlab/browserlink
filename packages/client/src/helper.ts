/**
 * One browserlink helper (docs/helper-api.md). No DOM here. Every request sends
 * the token as `Authorization: Bearer …`, never in a URL.
 */
import type { HelperAddress } from "./address.js";
import type { AppOptions } from "./args.js";
import { appLabel } from "./format.js";
import { baseName, filesPath, joinPath } from "./paths.js";

/** The helper API versions this client works with: the current one and the previous one. */
export const API_VERSION = 1;
export const SUPPORTED_API = [API_VERSION - 1, API_VERSION].filter((v) => v >= 1);

// ---- what the API returns ------------------------------------------------------

/** GET /api/version. Adapters add their own fields: extend this. */
export interface HelperVersion {
  api_version: number;
  /** missing in helpers older than browserlink itself */
  helper_version?: string;
  adapter?: { name: string; version?: string | null };
  latest_version: string | null;
  features: string[];
  executor?: string;
  platform: { os: string; release: string; machine: string; python: string };
  cpus: number;
  memory_bytes: number | null;
  gpus: { name: string; memory_bytes: number | null }[];
  roots: string[] | null;
  max_runs: number;
  work_root?: string | null;
  clean_work?: boolean;
  queue?: QueueState;
}

/** The helper's queue (feature "queue"): manual mode starts paused. */
export interface QueueState {
  mode: "manual" | "auto";
  paused: boolean;
  queued: number;
  running: number;
}

export interface FsEntry {
  name: string;
  kind: "dir" | "file";
  size?: number;
  mtime?: string;
  /** the adapter's marks, e.g. `bids: true` */
  [mark: string]: unknown;
}

export interface FsListing {
  path: string;
  parent: string | null;
  free_bytes: number | null;
  entries: FsEntry[];
  [mark: string]: unknown;
}

export interface FsRoots {
  roots: { path: string; label: string; free_bytes?: number | null }[];
  recent: string[];
}

export interface CheckProblem {
  level: "error" | "warning" | "info";
  text: string;
}

/** POST /api/check, plus the adapter's fields. */
export interface CheckResult {
  ok: boolean;
  problems: CheckProblem[];
}

export type RunState = "queued" | "running" | "done" | "failed" | "cancelled" | "interrupted";

export interface RunQc {
  status: "pass" | "flag" | (string & {});
  n_flags?: number;
  flags?: string[];
  report?: string | null;
}

/** GET /api/runs/{id}, plus the adapter's fields: extend this. */
export interface RunView {
  id: string;
  state: RunState;
  input: string;
  output: string;
  created: string;
  started: string | null;
  finished: string | null;
  step: string | null;
  fraction: number;
  step_fraction: number | null;
  steps: Record<string, { seconds?: number; error?: string }>;
  qc: RunQc | null;
  error: string | null;
  exit_code: number | null;
  notes: { t: string; message: string }[];
  last_seq: number;
  command: string[];
  position?: number;
  executor?: string;
}

/** One line of GET /api/runs/{id}/events. Ignore types you don't know. */
export interface RunEvent {
  seq: number;
  t: string;
  type: "state" | "step" | "progress" | "plan" | "job" | "log" | "qc" | "note" | (string & {});
  [k: string]: unknown;
}

export interface UpdateStatus {
  installed: string;
  latest: string | null;
  update_available: boolean;
  install: string;
  pinned: boolean;
  gpu: boolean;
  command: string[] | null;
  command_line: string | null;
  instructions: string | null;
  replace_after_exit: boolean;
  job?: {
    state: "running" | "done" | "failed" | "handed_off";
    version: string;
    command_line: string;
    exit_code: number | null;
    error?: string;
    log: string;
  };
}

// ---- errors --------------------------------------------------------------------

/** Why a helper can't be used. */
export type HelperProblem =
  /** fetch failed before reaching the helper: local network access not allowed, or no helper on that port */
  | "unreachable"
  /** the helper answered 401: it was restarted (new token) */
  | "token"
  /** 403 bad_origin: this site is not on the helper's allowlist */
  | "origin"
  /** api_version not supported */
  | "version"
  /** a helper for another app than this site's */
  | "app"
  | "other";

export class HelperError extends Error {
  /** a refused run: what its check found */
  problems?: CheckProblem[];
  constructor(
    message: string,
    readonly problem: HelperProblem,
    readonly status: number | null = null,
    readonly code: string | null = null,
    readonly field: string | null = null,
  ) {
    super(message);
    this.name = "HelperError";
  }
}

export function toHelperError(e: unknown): HelperError {
  return e instanceof HelperError ? e : new HelperError(e instanceof Error ? e.message : String(e), "other");
}

/** A HelperError("version") when this client doesn't support the helper's API, else null. */
export function apiProblem(v: HelperVersion, label: string = appLabel(v)): HelperError | null {
  if (SUPPORTED_API.includes(v.api_version)) return null;
  return new HelperError(`${label} speaks helper API ${v.api_version}; this site needs ${SUPPORTED_API.join(" or ")}`, "version");
}

// ---- files as byte sources and zarr stores ---------------------------------------

/** Random access to a file's bytes. */
export interface ByteSource {
  size: number;
  read(offset: number, length: number): Promise<ArrayBuffer>;
}

/** A read-only zarr store, as zarrita's AsyncReadable. */
export interface ReadableStore {
  get(key: `/${string}`): Promise<Uint8Array | undefined>;
  getRange(key: `/${string}`, range: { offset: number; length: number } | { suffixLength: number }): Promise<Uint8Array | undefined>;
}

/** A folder: its file names, and a ByteSource per file. */
export interface SourceFolder {
  name: string;
  /** the folder's path on the helper's computer (null for dropped folders) */
  path: string | null;
  list(): Promise<string[]>;
  source(name: string): Promise<ByteSource | null>;
}

/**
 * Splits NDJSON text into complete lines: the parsed objects and the unfinished
 * rest (to prepend to the next chunk).
 */
export function ndjsonLines(buffer: string): { items: unknown[]; rest: string } {
  const parts = buffer.split("\n");
  const rest = parts.pop() ?? "";
  const items: unknown[] = [];
  for (const line of parts) {
    const t = line.trim();
    if (!t) continue;
    try {
      items.push(JSON.parse(t));
    } catch {
      /* a broken line: skip it */
    }
  }
  return { items, rest };
}

const JSON_HEADERS = { "Content-Type": "application/json" };
const runPath = (id: string, what = "") => `/api/runs/${encodeURIComponent(id)}${what}`;

export class Helper<V extends HelperVersion = HelperVersion, R extends RunView = RunView> {
  readonly base: string;
  constructor(
    readonly address: HelperAddress,
    private readonly fetchFn: typeof fetch = (...a) => fetch(...a),
  ) {
    this.base = `http://${address.host}`;
  }

  get headers(): Record<string, string> {
    return { Authorization: `Bearer ${this.address.token}` };
  }

  /** fetch with the token; network failures and HTTP errors become HelperError. */
  async request(path: string, init: RequestInit = {}, okStatuses: number[] = []): Promise<Response> {
    let r: Response;
    try {
      r = await this.fetchFn(this.base + path, { ...init, headers: { ...this.headers, ...(init.headers as Record<string, string>) }, cache: "no-store" });
    } catch (e) {
      throw new HelperError(`could not reach the helper at ${this.address.host}: ${(e as Error).message}`, "unreachable");
    }
    if (r.ok || okStatuses.includes(r.status)) return r;
    let body: { error?: string; code?: string; field?: string; problems?: CheckProblem[] } = {};
    try {
      body = (await r.json()) ?? {};
    } catch {
      /* not JSON */
    }
    const problem: HelperProblem = r.status === 401 ? "token" : r.status === 403 && body.code === "bad_origin" ? "origin" : "other";
    const err = new HelperError(body.error ?? `helper: HTTP ${r.status}`, problem, r.status, body.code ?? null, body.field ?? null);
    if (body.problems) err.problems = body.problems;
    throw err;
  }

  async json<T>(path: string, init: RequestInit = {}): Promise<T> {
    return (await this.request(path, init)).json() as Promise<T>;
  }

  post<T>(path: string, body: unknown): Promise<T> {
    return this.json<T>(path, { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) });
  }

  /** Why this site can't use a helper with this version, or null. Override to add a site's own rules. */
  problem(v: V): HelperError | null {
    return apiProblem(v);
  }

  /** GET /api/version; throws what `problem` says about it. */
  async version(): Promise<V> {
    const v = await this.json<V>("/api/version");
    const problem = this.problem(v);
    if (problem) throw problem;
    return v;
  }

  // ---- folders ---------------------------------------------------------------------

  fs<L extends FsListing = FsListing>(path: string): Promise<L> {
    return this.json<L>("/api/fs?" + new URLSearchParams({ path }));
  }

  fsRoots(): Promise<FsRoots> {
    return this.json<FsRoots>("/api/fs/roots");
  }

  // ---- runs ------------------------------------------------------------------------

  /** GET /api/options (feature "options"). */
  options(): Promise<AppOptions> {
    return this.json<AppOptions>("/api/options");
  }

  /** POST /api/check; the body and the result's other fields are the adapter's. */
  check<C extends CheckResult = CheckResult>(body: object): Promise<C> {
    return this.post<C>("/api/check", body);
  }

  async runs(): Promise<R[]> {
    return (await this.runsAndQueue()).runs;
  }

  /** GET /api/runs; `queue` is null for helpers without the "queue" feature. */
  async runsAndQueue(signal?: AbortSignal): Promise<{ runs: R[]; queue: QueueState | null }> {
    const j = await this.json<{ runs: R[]; queue?: QueueState }>("/api/runs", signal ? { signal } : {});
    return { runs: j.runs, queue: j.queue ?? null };
  }

  /** POST /api/queue: start (paused = false) or pause the queue. */
  setQueue(paused: boolean): Promise<QueueState> {
    return this.post<QueueState>("/api/queue", { paused });
  }

  run(id: string): Promise<R> {
    return this.json<R>(runPath(id));
  }

  /**
   * POST /api/runs; the body is the adapter's. A refused run throws a
   * HelperError with the code, field and (for a failed check) `problems`.
   */
  submitRun(body: object): Promise<R> {
    return this.post<R>("/api/runs", body);
  }

  cancelRun(id: string): Promise<R> {
    return this.post<R>(runPath(id, "/cancel"), {});
  }

  runQc<Q = unknown>(id: string): Promise<Q> {
    return this.json<Q>(runPath(id, "/qc"));
  }

  /** The run's QC report as a Blob (show it from a blob URL, so no token in a URL). */
  async runReport(id: string): Promise<Blob> {
    const r = await this.request(runPath(id, "/report"));
    return new Blob([await r.arrayBuffer()], { type: "text/html" });
  }

  /**
   * Follows a run's events from after `since` until the stream ends (the run
   * finished, or the connection dropped: then the caller reconnects with the
   * last seq it saw, as `followRun` does). Returns that last seq.
   */
  async events(id: string, since: number, onEvent: (e: RunEvent) => void, signal?: AbortSignal): Promise<number> {
    const r = await this.request(runPath(id, `/events?since=${since}`), signal ? { signal } : {});
    let last = since;
    if (!r.body) return last;
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    const take = (text: string) => {
      const { items, rest } = ndjsonLines(buf + text);
      buf = rest;
      for (const e of items as RunEvent[]) {
        if (typeof e?.seq === "number") {
          if (e.seq <= last) continue;
          last = e.seq;
        }
        onEvent(e);
      }
    };
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (e) {
        if ((e as Error).name === "AbortError") return last;
        throw new HelperError(`events of ${id}: ${(e as Error).message}`, "unreachable");
      }
      if (chunk.done) return last;
      take(decoder.decode(chunk.value, { stream: true }));
    }
  }

  // ---- updating the tool -------------------------------------------------------------

  /** GET /api/update (contacts the package index: only on request). */
  update(): Promise<UpdateStatus> {
    return this.json<UpdateStatus>("/api/update");
  }

  /** POST /api/update: 202, or a refusal (HelperError with its code). */
  startUpdate(): Promise<{ state: string; version: string; message: string }> {
    return this.post("/api/update", {});
  }

  // ---- files -------------------------------------------------------------------------

  /** A file's URL. It needs `headers`: the token is never in a URL. */
  fileUrl(path: string): string {
    return this.base + filesPath(path);
  }

  /** Size of a file (HEAD), or null when it doesn't exist. */
  async size(path: string): Promise<number | null> {
    const r = await this.request(filesPath(path), { method: "HEAD" }, [404]);
    if (r.status === 404) return null;
    return Number(r.headers.get("Content-Length"));
  }

  /**
   * Bytes [offset, offset + length) of a file; null when the file doesn't
   * exist. Shorter at the end of the file.
   */
  async range(path: string, offset: number, length: number): Promise<ArrayBuffer | null> {
    if (length <= 0) return new ArrayBuffer(0);
    const r = await this.request(filesPath(path), { headers: { Range: `bytes=${offset}-${offset + length - 1}` } }, [404, 416]);
    if (r.status === 404) return null;
    if (r.status === 416) return new ArrayBuffer(0);
    const buf = await r.arrayBuffer();
    // 200: the server sent the whole file
    return r.status === 200 ? buf.slice(offset, offset + length) : buf;
  }

  async whole(path: string): Promise<ArrayBuffer | null> {
    const r = await this.request(filesPath(path), {}, [404]);
    return r.status === 404 ? null : r.arrayBuffer();
  }

  /** A ByteSource over a file (size from a listing, or a HEAD request). */
  async source(path: string, size?: number): Promise<ByteSource> {
    const n = size ?? (await this.size(path));
    if (n === null) throw new HelperError(`no such file: ${path}`, "other", 404);
    return {
      size: n,
      read: async (o, len) => (await this.range(path, o, Math.min(len, n - o))) ?? new ArrayBuffer(0),
    };
  }

  /** A zarr store (for zarrita) over a folder, read through /files. */
  store(dir: string): ReadableStore {
    return {
      get: async (key) => {
        const buf = await this.whole(joinPath(dir, key));
        return buf ? new Uint8Array(buf) : undefined;
      },
      getRange: async (key, range) => {
        const path = joinPath(dir, key);
        let buf: ArrayBuffer | null;
        if ("suffixLength" in range) {
          const r = await this.request(filesPath(path), { headers: { Range: `bytes=-${range.suffixLength}` } }, [404]);
          buf = r.status === 404 ? null : await r.arrayBuffer();
          // 200: the server sent the whole file
          if (buf && r.status === 200) buf = buf.slice(Math.max(0, buf.byteLength - range.suffixLength));
        } else buf = await this.range(path, range.offset, range.length);
        return buf ? new Uint8Array(buf) : undefined;
      },
    };
  }
}

/** A folder on the helper's computer, listed once (sizes included). */
export async function helperFolder(helper: Pick<Helper, "fs" | "source">, path: string): Promise<SourceFolder> {
  const listing = await helper.fs(path);
  const sizes = new Map(listing.entries.filter((e) => e.kind === "file").map((e) => [e.name, e.size ?? 0]));
  return {
    name: baseName(listing.path),
    path: listing.path,
    list: async () => [...sizes.keys()],
    source: async (name) => (sizes.has(name) ? helper.source(joinPath(listing.path, name), sizes.get(name)) : null),
  };
}
