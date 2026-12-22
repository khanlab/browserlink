/**
 * The form for an app's own options, as GET /api/options lists them. Only the
 * options the user set become arguments, so the app's defaults stay the app's.
 */
import { optionArgs, type AppOption, type OptionValue } from "../args.js";
import { el } from "./dom.js";

const FIRST = ["participant_label", "exclude_participant_label"];

const shown = (v: unknown) => (Array.isArray(v) ? v.join(" ") : String(v));
const hasDefault = (o: AppOption) => o.default !== null && o.default !== undefined && o.default !== false && shown(o.default) !== "";

// the help without argparse's "(default: x)": the form shows defaults itself
const helpText = (o: AppOption) => (o.help ?? "").replace(/\s*\(default: [^()]*\)\s*$/, "");

/**
 * Draws the form in `root`. `values` (option flag -> value) is kept up to date;
 * `changed()` is called now and after each change.
 */
export function renderForm(root: HTMLElement, options: AppOption[], values: Record<string, OptionValue>, changed: () => void): void {
  const isSet = (o: AppOption) => optionArgs(o, values[o.flag]).length > 0;
  const counters: (() => void)[] = [];
  const update = () => {
    for (const c of counters) c();
    changed();
  };

  const control = (o: AppOption): HTMLElement => {
    const save = (v: OptionValue) => {
      values[o.flag] = v;
      update();
    };
    const v = values[o.flag];
    const id = `opt${o.flag}`;
    if (o.kind === "flag") {
      const box = el("input", { type: "checkbox", id, checked: !!v });
      box.onchange = () => save(box.checked);
      return box;
    }
    if (o.choices && o.multiple) {
      const chosen = Array.isArray(v) ? v : [];
      const boxes = o.choices.map((c) => {
        const box = el("input", { type: "checkbox", value: String(c), checked: chosen.includes(String(c)) });
        box.onchange = () => save(boxes.filter((b) => b.checked).map((b) => b.value));
        return box;
      });
      return el("div", { className: "choices", id }, ...boxes.map((b) => el("label", {}, b, ` ${b.value}`)));
    }
    const text = typeof v === "string" ? v : "";
    if (o.choices) {
      const def = o.kind === "switch" ? o.choices[o.default === false ? 1 : 0] : shown(o.default);
      const some = hasDefault(o) || (o.kind === "switch" && o.default === false);
      const none = o.required ? "choose…" : some ? `default (${def})` : "not set";
      const sel = el("select", { id }, el("option", { value: "", textContent: none }), ...o.choices.map((c) => el("option", { value: String(c), textContent: String(c) })));
      sel.value = text;
      sel.onchange = () => save(sel.value);
      return sel;
    }
    const number = !o.multiple && (o.kind === "int" || o.kind === "float");
    const box = el("input", { id, type: number ? "number" : "text", value: text, autocomplete: "off", placeholder: hasDefault(o) ? shown(o.default) : "" });
    if (number) box.step = o.kind === "int" ? "1" : "any";
    box.oninput = () => save(box.value);
    return box;
  };

  const row = (o: AppOption) => {
    const hints: string[] = [];
    if (o.count) hints.push(`${o.count} values, separated by spaces`);
    else if (o.multiple && !o.choices) hints.push("one or more, separated by spaces");
    // (a select names its default itself)
    if (hasDefault(o) && o.kind !== "flag" && (o.multiple || !o.choices)) hints.push(`default: ${shown(o.default)}`);
    const name = el("label", { htmlFor: `opt${o.flag}` }, el("code", { textContent: o.flag }));
    if (o.required) name.append(el("b", { className: "required", textContent: " required" }));
    const c = control(o);
    const r = el("div", { className: "opt" });
    if (o.kind === "flag") name.prepend(c, " ");
    r.append(name);
    if (o.kind !== "flag") r.append(c);
    const help = [helpText(o), hints.join("; ")].filter(Boolean);
    if (help.length) r.append(el("div", { className: "hint", textContent: help.join(" · ") }));
    r.dataset.text = `${o.flags.join(" ")} ${o.help ?? ""} ${o.group ?? ""}`.toLowerCase();
    counters.push(() => r.classList.toggle("set", isSet(o)));
    return r;
  };

  root.classList.add("browserlink-form");
  const first = options.filter((o) => o.required || FIRST.includes(o.name));
  const main = el("div", { className: "first" }, ...first.map(row));
  const groups = new Map<string, AppOption[]>();
  for (const o of options) {
    if (first.includes(o)) continue;
    const g = o.group || "options";
    groups.set(g, [...(groups.get(g) ?? []), o]);
  }
  const folds = [...groups].map(([name, opts]) => {
    const n = el("span", { className: "count" });
    const d = el("details", {}, el("summary", {}, `${name} (${opts.length})`, n), ...opts.map(row));
    counters.push(() => {
      const k = opts.filter(isSet).length;
      n.textContent = k ? ` ${k} set` : "";
    });
    return d;
  });

  const filter = el("input", { type: "search", id: "opt-filter", placeholder: `Find an option (${options.length})`, autocomplete: "off" });
  filter.oninput = () => {
    const words = filter.value.toLowerCase().split(/\s+/).filter(Boolean);
    for (const r of root.querySelectorAll<HTMLElement>(".opt")) r.hidden = !words.every((w) => r.dataset.text!.includes(w));
    for (const d of folds) {
      const some = [...d.querySelectorAll<HTMLElement>(".opt")].some((r) => !r.hidden);
      d.hidden = !some;
      d.open = words.length > 0 && some;
    }
  };
  root.replaceChildren(filter, main, ...folds);
  update();
}
