import { describe, expect, it } from "vitest";
import { optionArgs, quoteArg, splitArgs, type AppOption } from "../src/index.js";

const opt = (o: Partial<AppOption>): AppOption => ({ flag: "--x", flags: ["--x"], name: "x", group: null, help: null, kind: "text", choices: null, multiple: false, repeat: false, count: null, default: null, required: false, ...o });

describe("arguments", () => {
  it("splits like a shell and quotes back", () => {
    expect(splitArgs(`--jobname 'a {jobid}' --a="b c"  d`)).toEqual(["--jobname", "a {jobid}", "--a=b c", "d"]);
    expect(["a", "a b", "it's"].map(quoteArg)).toEqual(["a", "'a b'", `'it'\\''s'`]);
  });
  it("only options that are set become arguments", () => {
    expect(optionArgs(opt({}), undefined)).toEqual([]);
    expect(optionArgs(opt({}), "  ")).toEqual([]);
    expect(optionArgs(opt({}), " a b ")).toEqual(["--x", "a b"]);
    expect(optionArgs(opt({ kind: "float" }), "-2.5")).toEqual(["--x=-2.5"]);
    expect(optionArgs(opt({ kind: "flag" }), true)).toEqual(["--x"]);
    expect(optionArgs(opt({ kind: "switch", choices: ["--x", "--no-x"] }), "--no-x")).toEqual(["--no-x"]);
  });
  it("options with several values", () => {
    expect(optionArgs(opt({ multiple: true }), "01 '0 2'")).toEqual(["--x", "01", "0 2"]);
    expect(optionArgs(opt({ multiple: true, repeat: true }), ["a", "-b"])).toEqual(["--x", "a", "--x=-b"]);
  });
});
