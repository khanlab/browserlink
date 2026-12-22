/** What to do when a helper can't be used, for a panel under the page's header. */
import { API_VERSION, type HelperError, type HelperVersion } from "../helper.js";
import { appLabel } from "../format.js";
import { el } from "./dom.js";

export interface ExplainOptions {
  /** how the helper is started, e.g. "spimprep serve" */
  command: string;
  /** the helper's app and version; default: from its adapter */
  label?: string;
  /** what to do about a helper too old for this page */
  update?: () => (Node | string)[];
}

type Browser = "chrome" | "edge" | "firefox" | "safari" | "other";

export function browserName(ua: string = navigator.userAgent): Browser {
  if (/Edg\//.test(ua)) return "edge";
  if (/Firefox\//.test(ua)) return "firefox";
  if (/Chrome\//.test(ua)) return "chrome";
  if (/Safari\//.test(ua)) return "safari";
  return "other";
}

const HOW: Record<Browser, string> = {
  chrome: "Chrome: click the site-information icon at the left of the address bar, open Site settings, set “Local network access” to Allow, then reload this page.",
  edge: "Edge: click the icon at the left of the address bar, open Permissions for this site, set “Local network access” to Allow, then reload this page.",
  firefox: "Firefox: click the permissions icon at the left of the address bar and remove the block on local network access (or allow it when Firefox asks), then reload this page.",
  safari: "Safari is not supported for the helper; use Chrome, Edge or Firefox.",
  other: "Allow this site to reach apps on this device (local network access) in the browser's site settings, then reload this page.",
};

const p = (...children: (Node | string)[]) => el("p", {}, ...children);
const code = (text: string) => el("code", {}, text);

/** The explanation, as block elements. */
export function explain(error: HelperError, host: string, version: HelperVersion | null, options: ExplainOptions): HTMLElement[] {
  const { command } = options;
  const label = options.label ?? (version ? appLabel(version) : "The helper");
  switch (error.problem) {
    case "unreachable": {
      const mine = browserName();
      const names: Browser[] = ["chrome", "edge", "firefox"];
      if (!names.includes(mine)) names.push(mine);
      const list = el("ul", {}, ...names.map((k) => el("li", { className: k === mine ? "this-browser" : "" }, HOW[k])));
      return [
        p(`The page can't reach ${command} at ${host}. Two usual reasons:`),
        p(
          el("b", {}, "Local network access is not allowed. "),
          "Browsers ask once before a website may talk to a program on your own computer. When asked, choose Allow. If it was blocked:",
        ),
        list,
        p(el("b", {}, "The helper is not running "), `(or no longer on port ${host.split(":").pop()}): start `, code(command), " again and open the link it prints."),
      ];
    }
    case "token":
      return [p("The helper was restarted, so its old link no longer works."), p("Open the new link that ", code(command), " printed (every start makes a new one).")];
    case "origin":
      return [
        p(`The helper doesn't accept requests from ${location.origin}.`),
        p("Start it with ", code(`${command} --allow-origin ${location.origin}`), ", or add the site to allow_origins in serve.yaml."),
      ];
    case "version":
      if (version && version.api_version > API_VERSION) return [p(`${label} is newer than this page knows about. Reload the page (Ctrl+Shift+R) to get the current version of the site.`)];
      return [p(`${label} is too old for this page. Stop ${command}, update it, and start it again.`), ...(options.update?.() ?? []).map((x) => (typeof x === "string" ? p(x) : (x as HTMLElement)))];
    case "app":
      return [p(`${error.message}.`)];
    default:
      return [p(`The helper answered with an error: ${error.message}`)];
  }
}
