/**
 * Folder browser over the helper's /api/fs/roots and /api/fs: drives, home,
 * recent folders. Folders the adapter marks open with one click. The page has
 * the elements, so it decides where they are and how they look.
 */
import { formatGiB } from "../format.js";
import { HelperError, type FsListing, type Helper } from "../helper.js";
import { joinChild } from "../paths.js";
import { el } from "./dom.js";

export interface FolderBrowserElements {
  /** shown and hidden as a whole */
  box: HTMLElement;
  /** "Go to…": places and recent folders */
  roots: HTMLSelectElement;
  /** the path typed or shown, in `form` */
  form: HTMLFormElement;
  path: HTMLInputElement;
  up: HTMLButtonElement;
  list: HTMLElement;
  info: HTMLElement;
}

export interface FolderBrowserOptions {
  /** the adapter's mark on folders that can be opened: `bids`, `blaze`, …; also their class name */
  mark: string;
  /** the tag shown on them, e.g. "BIDS" */
  markLabel: string;
  /** the button for the folder shown, when it has the mark, e.g. "Open this dataset" */
  openLabel: string;
  /** called with a marked folder's path */
  onOpen: (path: string) => void;
  /** sessionStorage key (plus the helper's address) for the last folder */
  storageKey: string;
}

export interface FolderBrowser {
  /** shows the helper's places and its last folder (or the first place) */
  show(helper: Pick<Helper, "fs" | "fsRoots" | "address">): Promise<void>;
  hide(): void;
}

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : "s"}`;

export function folderBrowser(els: FolderBrowserElements, options: FolderBrowserOptions): FolderBrowser {
  const { box, roots, path: pathInput, up, list, info } = els;
  let helper: Parameters<FolderBrowser["show"]>[0] | null = null;
  let current: FsListing | null = null;
  // answers to an older question are dropped
  let seq = 0;
  const lastKey = (h: NonNullable<typeof helper>) => `${options.storageKey}.${h.address.host}`;

  function fail(e: unknown) {
    info.textContent = e instanceof HelperError ? e.message : String(e);
    info.classList.add("error");
  }

  async function go(path: string) {
    if (!helper) return;
    const h = helper;
    const my = ++seq;
    info.textContent = `Listing ${path}…`;
    info.classList.remove("error");
    try {
      const listing = await h.fs(path);
      if (my !== seq) return;
      current = listing;
      sessionStorage.setItem(lastKey(h), listing.path);
      render(listing);
    } catch (e) {
      if (my === seq) fail(e);
    }
  }

  function render(l: FsListing) {
    // not while the user is typing a path in it
    if (document.activeElement !== pathInput) pathInput.value = l.path;
    up.disabled = l.parent === null;
    const dirs = l.entries.filter((e) => e.kind === "dir");
    const tag = () => el("span", { className: "tag" }, options.markLabel);
    const items: HTMLElement[] = [];
    if (l[options.mark]) {
      const b = el("button", { type: "button", textContent: options.openLabel });
      b.onclick = () => options.onOpen(l.path);
      items.push(el("li", { className: `${options.mark} here` }, tag(), " this folder ", b));
    }
    for (const d of dirs) {
      const child = joinChild(l.path, d.name);
      const name = el("button", { type: "button", className: "link name", textContent: d.name, title: child });
      name.onclick = () => void go(child);
      const li = el("li", {}, name);
      if (d[options.mark]) {
        li.className = options.mark;
        const open = el("button", { type: "button", className: "secondary", textContent: "Open" });
        open.onclick = () => options.onOpen(child);
        li.prepend(tag(), " ");
        li.append(" ", open);
      }
      items.push(li);
    }
    if (!items.length) items.push(el("li", { className: "empty" }, "no folders here"));
    list.replaceChildren(...items);
    info.textContent = `${count(dirs.length, "folder")}, ${count(l.entries.length - dirs.length, "file")}` + (l.free_bytes ? ` · ${formatGiB(l.free_bytes)} free` : "");
  }

  roots.onchange = () => {
    if (roots.value) void go(roots.value);
  };
  up.onclick = () => {
    if (current?.parent) void go(current.parent);
  };
  els.form.onsubmit = (e) => {
    e.preventDefault();
    pathInput.blur();
    const p = pathInput.value.trim().replace(/^"(.*)"$/, "$1");
    if (p) void go(p);
  };

  return {
    async show(h) {
      helper = h;
      current = null;
      box.hidden = false;
      const asked = ++seq;
      try {
        const r = await h.fsRoots();
        if (helper !== h) return;
        const groups: HTMLElement[] = [
          el("optgroup", { label: "Places" }, ...r.roots.map((x) => new Option(x.label + (x.free_bytes ? ` (${formatGiB(x.free_bytes)} free)` : ""), x.path))),
        ];
        if (r.recent.length) groups.push(el("optgroup", { label: "Recent" }, ...r.recent.map((p) => new Option(p, p))));
        roots.replaceChildren(new Option("Go to…", ""), ...groups);
        const start = sessionStorage.getItem(lastKey(h)) ?? r.recent[0]?.replace(/[\\/][^\\/]+[\\/]?$/, "") ?? r.roots[0]?.path;
        // unless the user went somewhere while the roots were loading
        if (start && seq === asked) await go(start);
      } catch (e) {
        if (helper === h) fail(e);
      }
    },
    hide() {
      helper = null;
      seq++;
      box.hidden = true;
    },
  };
}
