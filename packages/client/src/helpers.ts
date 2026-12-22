/**
 * Several helpers at once (this computer, a cluster through `browserlink
 * connect`, …): kept in the browser's storage, added by opening their links,
 * and polled for their runs. No DOM here.
 */
import { takeLink, validHost, type HelperAddress } from "./address.js";
import type { AppOptions } from "./args.js";
import { appLabel } from "./format.js";
import { Helper, HelperError, toHelperError, type HelperVersion, type QueueState, type RunView } from "./helper.js";

export interface StorageLike {
  getItem(k: string): string | null;
  setItem(k: string, v: string): void;
  removeItem(k: string): void;
}

/** One helper and what it last said. */
export interface HelperEntry<V extends HelperVersion = HelperVersion, R extends RunView = RunView> {
  /** host:port, unique in the list */
  readonly host: string;
  readonly helper: Helper<V, R>;
  /** its link was opened in this page (otherwise: remembered from before) */
  readonly fromLink: boolean;
  status: "connecting" | "ok" | "error";
  /** why it can't be used (status "error") */
  error: HelperError | null;
  /** also set when the version is the problem */
  version: V | null;
  runs: R[];
  /** null: a helper without a queue */
  queue: QueueState | null;
  /** GET /api/options, for helpers with the feature "options" */
  options: AppOptions | null;
}

export interface HelpersOptions<V extends HelperVersion, R extends RunView> {
  /**
   * Where the list is kept. Pages of one origin share localStorage, so give
   * every site its own key.
   */
  storageKey: string;
  /** default: localStorage */
  storage?: StorageLike;
  /** false: not a helper for this site (another app) */
  accept?: (v: V) => boolean;
  /** default: new Helper(address) */
  create?: (address: HelperAddress) => Helper<V, R>;
  /** between polls of a helper that answers; one that doesn't is asked less and less often */
  pollMs?: number;
  /** poll /api/runs; false for pages that only read files. Default true */
  runs?: boolean;
}

interface Poll {
  failures: number;
  /** when to ask next (ms since epoch); Infinity: only when asked to */
  next: number;
  busy: Promise<void> | null;
}

const MAX_BACKOFF_MS = 60000;
const TIMEOUT_MS = 20000;

export class Helpers<V extends HelperVersion = HelperVersion, R extends RunView = RunView> {
  private entries: HelperEntry<V, R>[] = [];
  private readonly polls = new WeakMap<HelperEntry<V, R>, Poll>();
  private readonly listeners = new Set<() => void>();
  private readonly key: string;
  private readonly storage: StorageLike;
  private readonly pollMs: number;
  private timer: ReturnType<typeof setInterval> | undefined;
  /** the last link opened was incomplete, or not on this computer (it was ignored) */
  badLink = false;

  constructor(private readonly options: HelpersOptions<V, R>) {
    this.key = options.storageKey;
    this.storage = options.storage ?? localStorage;
    this.pollMs = options.pollMs ?? 2000;
    this.entries = this.read().map((a) => this.entry(a, false));
  }

  // ---- the list --------------------------------------------------------------------

  get list(): readonly HelperEntry<V, R>[] {
    return this.entries;
  }

  get(host: string): HelperEntry<V, R> | null {
    return this.entries.find((e) => e.host === host) ?? null;
  }

  /** The helper to use for something new: the one chosen, else the first connected one. */
  get active(): HelperEntry<V, R> | null {
    const chosen = this.get(this.storage.getItem(`${this.key}.active`) ?? "");
    return chosen?.status === "ok" ? chosen : (this.entries.find((e) => e.status === "ok") ?? null);
  }

  setActive(host: string): void {
    this.storage.setItem(`${this.key}.active`, host);
    this.emit();
  }

  /** Adds a helper, or replaces the one at the same address (restarted: a new token). */
  add(address: HelperAddress): HelperEntry<V, R> {
    if (!validHost(address.host)) throw new HelperError(`${address.host} is not on this computer`, "other");
    const entry = this.entry(address, true);
    const at = this.entries.findIndex((e) => e.host === address.host);
    if (at >= 0) this.entries = this.entries.map((e, i) => (i === at ? entry : e));
    else this.entries = [...this.entries, entry];
    // from what is stored now: another tab may have added one
    this.write([...this.read().filter((a) => a.host !== address.host), address]);
    this.emit();
    return entry;
  }

  /** Forgets a helper (its runs go on). */
  remove(host: string): void {
    this.entries = this.entries.filter((e) => e.host !== host);
    this.write(this.read().filter((a) => a.host !== host));
    if (this.storage.getItem(`${this.key}.active`) === host) this.storage.removeItem(`${this.key}.active`);
    this.emit();
  }

  /** All helpers' runs, newest first. */
  runs(): { entry: HelperEntry<V, R>; run: R }[] {
    return this.entries
      .flatMap((entry) => entry.runs.map((run) => ({ entry, run })))
      .sort((a, b) => String(b.run.created ?? "").localeCompare(String(a.run.created ?? "")));
  }

  // ---- changes ---------------------------------------------------------------------

  /** Calls fn after every change (not now). Returns the unsubscribe function. */
  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => void this.listeners.delete(fn);
  }

  private emit() {
    for (const fn of [...this.listeners]) fn();
  }

  // ---- the page --------------------------------------------------------------------

  /**
   * Takes a helper link out of the address bar and adds its helper, now and when
   * another one is opened in this tab (that only changes the hash), follows
   * changes made in other tabs, and polls. Resolves when each helper has
   * answered, or failed to.
   */
  start(): Promise<void> {
    if (this.timer !== undefined) return this.refresh();
    this.takeLink();
    window.addEventListener("hashchange", this.onHash);
    window.addEventListener("storage", this.onStorage);
    this.timer = setInterval(() => this.tick(), Math.min(this.pollMs, 1000));
    return this.refresh();
  }

  stop(): void {
    clearInterval(this.timer);
    this.timer = undefined;
    window.removeEventListener("hashchange", this.onHash);
    window.removeEventListener("storage", this.onStorage);
  }

  /** Adds the helper of a link in the address bar, if there is one (`start` does this). */
  takeLink(): HelperEntry<V, R> | null {
    const { address, badLink } = takeLink(location, (u) => history.replaceState(history.state, "", u));
    if (address || badLink) this.badLink = badLink;
    if (address) {
      const entry = this.add(address);
      this.setActive(entry.host);
      return entry;
    }
    if (badLink) this.emit();
    return null;
  }

  private readonly onHash = () => {
    const entry = this.takeLink();
    if (entry) void this.refresh(entry.host);
  };

  private readonly onStorage = (e: { key: string | null }) => {
    if (e.key !== this.key && e.key !== null) return;
    this.entries = this.read().map((a) => {
      const old = this.get(a.host);
      return old && old.helper.address.token === a.token ? old : this.entry(a, false);
    });
    this.emit();
    this.tick();
  };

  // ---- asking the helpers ------------------------------------------------------------

  /** Asks all helpers (or one) now. */
  async refresh(host?: string): Promise<void> {
    await Promise.all(
      this.entries
        .filter((e) => host === undefined || e.host === host)
        .map(async (e) => {
          // a poll under way may have the answer from before a change
          await this.polls.get(e)!.busy;
          await this.poll(e);
        }),
    );
  }

  private tick() {
    const now = Date.now();
    for (const e of this.entries) if (this.polls.get(e)!.next <= now) void this.poll(e);
  }

  private poll(e: HelperEntry<V, R>): Promise<void> {
    const p = this.polls.get(e)!;
    p.busy ??= this.ask(e, p).finally(() => {
      p.busy = null;
      if (this.entries.includes(e)) this.emit();
    });
    return p.busy;
  }

  private async ask(e: HelperEntry<V, R>, p: Poll): Promise<void> {
    try {
      if (e.status !== "ok") {
        const v = await e.helper.json<V>("/api/version", { signal: AbortSignal.timeout(TIMEOUT_MS) });
        e.version = v;
        const problem = e.helper.problem(v);
        if (problem) throw problem;
        if (this.options.accept && !this.options.accept(v)) throw new HelperError(`${e.host} is a helper for ${appLabel(v)}, which this site doesn't use`, "app");
      }
      const features = e.version!.features ?? [];
      if (this.options.runs !== false && features.includes("runs")) {
        const { runs, queue } = await e.helper.runsAndQueue(AbortSignal.timeout(TIMEOUT_MS));
        e.runs = runs;
        e.queue = queue;
      } else if (e.status === "ok") {
        // no runs to ask for: is it still there?
        await e.helper.json("/api/version", { signal: AbortSignal.timeout(TIMEOUT_MS) });
      }
      if (this.options.runs !== false && features.includes("options") && (e.options?.state ?? "loading") === "loading") {
        e.options = await e.helper.options().catch((err) => ({ state: "failed" as const, error: toHelperError(err).message }));
      }
      e.status = "ok";
      e.error = null;
      p.failures = 0;
      p.next = Date.now() + this.pollMs;
    } catch (err) {
      e.error = toHelperError(err);
      e.status = "error";
      if (e.error.problem !== "version" && e.error.problem !== "app") e.version = null;
      e.runs = [];
      e.queue = null;
      e.options = null;
      p.failures++;
      // a new token, version or allowlist needs a restart of the helper, and so a new link
      const retry = e.error.problem === "unreachable" || e.error.problem === "other";
      p.next = retry ? Date.now() + Math.min(this.pollMs * 2 ** (p.failures - 1), MAX_BACKOFF_MS) : Infinity;
    }
  }

  // ---- storage ---------------------------------------------------------------------

  private entry(address: HelperAddress, fromLink: boolean): HelperEntry<V, R> {
    const e: HelperEntry<V, R> = {
      host: address.host,
      helper: this.options.create?.(address) ?? new Helper<V, R>(address),
      fromLink,
      status: "connecting",
      error: null,
      version: null,
      runs: [],
      queue: null,
      options: null,
    };
    this.polls.set(e, { failures: 0, next: 0, busy: null });
    return e;
  }

  /** [{helper: "127.0.0.1:PORT", token}] */
  private read(): HelperAddress[] {
    let list: unknown;
    try {
      list = JSON.parse(this.storage.getItem(this.key) ?? "[]");
    } catch {
      list = [];
    }
    if (!Array.isArray(list)) return [];
    return list
      .filter((x) => typeof x?.helper === "string" && typeof x.token === "string" && validHost(x.helper))
      .map((x) => ({ host: x.helper, token: x.token }));
  }

  private write(list: HelperAddress[]) {
    this.storage.setItem(this.key, JSON.stringify(list.map(({ host, token }) => ({ helper: host, token }))));
  }
}
