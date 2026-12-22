/**
 * Helper links: `https://site/page#helper=127.0.0.1:PORT&token=…`. The fragment
 * never reaches the web server; the page takes it out of the address bar.
 */

export interface HelperAddress {
  /** host:port, e.g. 127.0.0.1:8765 */
  host: string;
  token: string;
}

/** Only loopback: a link must not send the token (or file requests) anywhere else. */
export function validHost(host: string): boolean {
  return /^(127\.0\.0\.1|localhost|\[::1\]):\d{1,5}$/.test(host) && Number(host.split(":").pop()) <= 65535;
}

/**
 * The helper address in a URL fragment, and the fragment without it (other
 * parameters are kept). `address` is null without a helper, or with one that
 * isn't on this computer.
 */
export function parseFragment(hash: string): { address: HelperAddress | null; rest: string } {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const host = params.get("helper");
  const token = params.get("token");
  if (host === null && token === null) return { address: null, rest: hash };
  params.delete("helper");
  params.delete("token");
  const rest = params.toString();
  const address = host && token && validHost(host) ? { host, token } : null;
  return { address, rest: rest ? `#${rest}` : "" };
}

/**
 * Takes a helper link out of the address bar (`replace` gets the URL without
 * it). `badLink`: there was one, but it is incomplete or not on this computer.
 */
export function takeLink(
  loc: { hash: string; pathname: string; search: string },
  replace: (url: string) => void,
): { address: HelperAddress | null; badLink: boolean } {
  const { address, rest } = parseFragment(loc.hash);
  if (rest === loc.hash) return { address: null, badLink: false };
  replace(loc.pathname + loc.search + rest);
  return { address, badLink: !address };
}
