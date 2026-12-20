// The form for an app's own options, as GET /api/options lists them
// (docs/helper-api.md). Only the options the user set become arguments, so the
// app's defaults stay the app's.

const FIRST = ["participant_label", "exclude_participant_label"];

const el = (tag, props = {}, ...children) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children);
  return e;
};

// split like a shell (quotes keep spaces, also inside a word: --a="b c")
export function splitArgs(text) {
  const out = [];
  for (const m of text.matchAll(/(?:"[^"]*"|'[^']*'|[^\s"'])+/g)) {
    out.push(m[0].replace(/"([^"]*)"|'([^']*)'/g, (_, a, b) => a ?? b));
  }
  return out;
}

// for showing a command line that can be pasted in a shell
export const quoteArg = (a) =>
  /^[\w@%+=:,./-]+$/.test(a) ? a : `'${a.replaceAll("'", `'\\''`)}'`;

const shown = (v) => (Array.isArray(v) ? v.join(" ") : String(v));
const hasDefault = (o) =>
  o.default !== null && o.default !== undefined && o.default !== false && shown(o.default) !== "";

// the help without argparse's "(default: x)": the form shows defaults itself
const helpText = (o) => (o.help || "").replace(/\s*\(default: [^()]*\)\s*$/, "");

// one option and its value ("" / [] / false: not set) as arguments
export function optionArgs(o, value) {
  if (o.kind === "flag") return value ? [o.flag] : [];
  if (o.kind === "switch") return value ? [value] : [];
  const values = (
    Array.isArray(value) ? value : o.multiple ? splitArgs(value || "") : [(value || "").trim()]
  ).filter((v) => v !== "");
  if (!values.length) return [];
  // a value with a leading dash would be read as an option
  const one = (v) => (v.startsWith("-") ? [`${o.flag}=${v}`] : [o.flag, v]);
  if (o.repeat || !o.multiple) return values.flatMap(one);
  return values.length === 1 ? one(values[0]) : [o.flag, ...values];
}

// Draws the form in `root`. `values` (option flag -> value) is kept up to date;
// `changed()` is called after each change.
export function renderForm(root, options, values, changed) {
  const set = (o) => optionArgs(o, values[o.flag]).length > 0;
  const counters = [];
  const update = () => {
    for (const c of counters) c();
    changed();
  };

  const control = (o) => {
    const save = (v) => {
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
      const boxes = o.choices.map((c) => {
        const box = el("input", { type: "checkbox", value: c, checked: (v || []).includes(String(c)) });
        box.onchange = () => save(boxes.filter((b) => b.checked).map((b) => b.value));
        return box;
      });
      return el("div", { className: "choices", id },
        ...boxes.map((b) => el("label", {}, b, ` ${b.value}`)));
    }
    if (o.choices) {
      const def = o.kind === "switch" ? o.choices[o.default === false ? 1 : 0] : shown(o.default);
      const some = hasDefault(o) || (o.kind === "switch" && o.default === false);
      const none = o.required ? "choose…" : some ? `default (${def})` : "not set";
      const sel = el("select", { id }, el("option", { value: "", textContent: none }),
        ...o.choices.map((c) => el("option", { value: c, textContent: c })));
      sel.value = v || "";
      sel.onchange = () => save(sel.value);
      return sel;
    }
    const number = !o.multiple && (o.kind === "int" || o.kind === "float");
    const box = el("input", {
      id,
      type: number ? "number" : "text",
      value: v || "",
      autocomplete: "off",
      placeholder: hasDefault(o) ? shown(o.default) : "",
    });
    if (number) box.step = o.kind === "int" ? "1" : "any";
    box.oninput = () => save(box.value);
    return box;
  };

  const row = (o) => {
    const hints = [];
    if (o.count) hints.push(`${o.count} values, separated by spaces`);
    else if (o.multiple && !o.choices) hints.push("one or more, separated by spaces");
    // (a select names its default itself)
    if (hasDefault(o) && o.kind !== "flag" && (o.multiple || !o.choices)) {
      hints.push(`default: ${shown(o.default)}`);
    }
    const name = el("label", { htmlFor: `opt${o.flag}` }, el("code", { textContent: o.flag }));
    if (o.required) name.append(el("b", { className: "required", textContent: " required" }));
    const c = control(o);
    const r = el("div", { className: "opt" });
    if (o.kind === "flag") name.prepend(c, " ");
    r.append(name);
    if (o.kind !== "flag") r.append(c);
    const help = [helpText(o), hints.join("; ")].filter(Boolean);
    if (help.length) r.append(el("div", { className: "hint", textContent: help.join(" · ") }));
    r.dataset.text = `${o.flags.join(" ")} ${o.help || ""} ${o.group || ""}`.toLowerCase();
    counters.push(() => r.classList.toggle("set", set(o)));
    return r;
  };

  root.replaceChildren();
  const first = options.filter((o) => o.required || FIRST.includes(o.name));
  const main = el("div", { className: "first" }, ...first.map(row));
  const groups = new Map();
  for (const o of options) {
    if (first.includes(o)) continue;
    const g = o.group || "options";
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(o);
  }
  const folds = [...groups].map(([name, opts]) => {
    const n = el("span", { className: "count" });
    const d = el("details", {}, el("summary", {}, `${name} (${opts.length})`, n), ...opts.map(row));
    counters.push(() => {
      const k = opts.filter(set).length;
      n.textContent = k ? ` ${k} set` : "";
    });
    return d;
  });

  const filter = el("input", {
    type: "search",
    id: "opt-filter",
    placeholder: `Find an option (${options.length})`,
    autocomplete: "off",
  });
  filter.oninput = () => {
    const words = filter.value.toLowerCase().split(/\s+/).filter(Boolean);
    for (const r of root.querySelectorAll(".opt")) {
      r.hidden = !words.every((w) => r.dataset.text.includes(w));
    }
    for (const d of folds) {
      const some = [...d.querySelectorAll(".opt")].some((r) => !r.hidden);
      d.hidden = !some;
      d.open = words.length > 0 && some;
    }
  };
  root.append(filter, main, ...folds);
  update();
}
