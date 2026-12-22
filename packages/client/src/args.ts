/** An app's own options (GET /api/options) and command-line arguments. No DOM here. */

export interface AppOption {
  /** the spelling to use; `flags` has all of them */
  flag: string;
  flags: string[];
  name: string;
  group: string | null;
  help: string | null;
  /** switch: `choices` has the two flags, on and off */
  kind: "flag" | "switch" | "choice" | "int" | "float" | "text";
  choices: (string | number)[] | null;
  /** takes several values: after one flag, or with `repeat` with the flag repeated */
  multiple: boolean;
  repeat: boolean;
  count: number | null;
  default: unknown;
  required: boolean;
}

export interface AppOptions {
  /** loading: ask again (starting the app can take a minute) */
  state: "loading" | "ready" | "failed";
  error: string | null;
  analysis_levels?: string[];
  snakemake?: string | null;
  /** whether runs report their progress */
  progress?: boolean;
  options?: AppOption[];
}

/** What a form holds for an option: text, checked, or the chosen values. */
export type OptionValue = string | boolean | string[] | undefined;

/** Splits like a shell (quotes keep spaces, also inside a word: --a="b c"). */
export function splitArgs(text: string): string[] {
  return [...text.matchAll(/(?:"[^"]*"|'[^']*'|[^\s"'])+/g)].map((m) => m[0].replace(/"([^"]*)"|'([^']*)'/g, (_, a, b) => a ?? b));
}

/** An argument as it can be pasted in a shell. */
export const quoteArg = (a: string): string => (/^[\w@%+=:,./-]+$/.test(a) ? a : `'${a.replaceAll("'", `'\\''`)}'`);

/** One option and its value ("" / [] / false: not set) as arguments. */
export function optionArgs(o: AppOption, value: OptionValue): string[] {
  if (o.kind === "flag") return value ? [o.flag] : [];
  if (o.kind === "switch") return value ? [String(value)] : [];
  const text = typeof value === "string" ? value : "";
  const values = (Array.isArray(value) ? value : o.multiple ? splitArgs(text) : [text.trim()]).filter((v) => v !== "");
  if (!values.length) return [];
  // a value with a leading dash would be read as an option
  const one = (v: string) => (v.startsWith("-") ? [`${o.flag}=${v}`] : [o.flag, v]);
  if (o.repeat || !o.multiple) return values.flatMap(one);
  return values.length === 1 ? one(values[0]) : [o.flag, ...values];
}
