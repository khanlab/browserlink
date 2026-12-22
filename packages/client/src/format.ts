import type { HelperVersion } from "./helper.js";

export function formatGiB(bytes: number | null | undefined): string {
  return bytes ? `${Math.round(bytes / 2 ** 30)} GB` : "?";
}

export function formatSeconds(s: number | null | undefined): string {
  if (s === null || s === undefined || !Number.isFinite(s)) return "";
  if (s < 60) return `${Math.round(s)} s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** The app a helper runs, e.g. "spimquant 0.6.0". */
export function appLabel(v: HelperVersion): string {
  return v.adapter ? [v.adapter.name, v.adapter.version].filter(Boolean).join(" ") : "helper";
}

/** One line about the helper's computer, e.g. "spimquant 0.6.0 · 32 cores · 128 GB · NVIDIA RTX A5000". */
export function describe(v: HelperVersion, label: string = appLabel(v)): string {
  const parts = [label, `${v.cpus} cores`];
  if (v.memory_bytes) parts.push(formatGiB(v.memory_bytes));
  if (v.gpus.length) parts.push(v.gpus.map((g) => g.name).join(", "));
  return parts.join(" · ");
}

/** a > b for release versions like 0.2.0 (pre-releases sort before the release). */
export function isNewer(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b) return false;
  const key = (v: string) => {
    const m = /^v?(\d+(?:\.\d+)*)(.*)$/.exec(v.trim());
    if (!m) return { nums: [0], final: 0 };
    const nums = m[1].split(".").map(Number);
    while (nums.length > 1 && nums[nums.length - 1] === 0) nums.pop();
    const rest = m[2].split("+")[0];
    return { nums, final: !rest ? 1 : /^\.?post/.test(rest) ? 2 : 0 };
  };
  const x = key(a);
  const y = key(b);
  for (let i = 0; i < Math.max(x.nums.length, y.nums.length); i++) {
    const d = (x.nums[i] ?? 0) - (y.nums[i] ?? 0);
    if (d) return d > 0;
  }
  return x.final > y.final;
}
