# browserlink (client)

Lets a static web page use a [browserlink](https://github.com/khanlab/browserlink)
helper: a small server that visitors run on their own computer (or on a cluster, through
a tunnel). The page can then browse folders, read files, and start and follow runs of a
tool there. ES modules with types, no dependencies.

```
npm install browserlink
```

It works without a bundler too: `dist/` has plain ES modules. The
[demo page](https://www.khanlab.ca/browserlink/runs.html) is one
([source](https://github.com/khanlab/browserlink/tree/main/demo)).

## Helpers

A helper prints a link to your page, `https://your.site/page#helper=127.0.0.1:8765&token=…`.
`Helpers` takes it out of the address bar, remembers it, and keeps several helpers' runs
up to date.

```ts
import { describe, Helpers } from "browserlink";

const helpers = new Helpers({
  storageKey: "mysite.helpers",                  // your own: see below
  accept: (v) => v.adapter?.name === "mytool",   // optional: only helpers of your tool
});
helpers.subscribe(render);
await helpers.start();

function render() {
  for (const h of helpers.list) console.log(h.host, h.status, h.version && describe(h.version), h.error?.problem);
  for (const { entry, run } of helpers.runs()) console.log(entry.host, run.id, run.state);
}
```

- `helpers.active` is the helper to use for something new: the one chosen with
  `setActive(host)` (a link just opened chooses its helper), else the first one connected.
- `h.helper` is the `Helper` for requests: `fs`, `check`, `submitRun`, `cancelRun`,
  `setQueue`, `source` (byte ranges of a file), `store` (a zarrita store over a folder), …
  They throw a `HelperError`, whose `problem` says why a helper can't be used.
- **Tokens** are kept in `localStorage`, so a link opened in a new tab joins the others.
  They stop working when the helper restarts. All pages of one origin (such as every
  project page of one GitHub Pages domain) can read them, and share the storage: use
  your own `storageKey`. Pass `storage: sessionStorage` to keep them in one tab.
- Only helpers on this computer (127.0.0.1, localhost) are accepted.

## Runs

```ts
import { describeRun, followRun, newModel } from "browserlink";

const model = newModel(run, { weights: { import: 0.4, fuse: 0.6 } }); // the adapter's step weights
await followRun(h.helper, model, () => show(describeRun(model), model.steps, model.log), { signal });
```

`followRun` reads the run's events until it ends, and resumes after a dropped connection.

## UI

`browserlink/ui` has the parts with DOM:

- `renderForm`: a form for an app's own options (`GET /api/options`), with
  `browserlink/ui.css`; `optionArgs` turns its values into arguments;
- `folderBrowser`: browses the helper's folders, in elements that your page has;
- `explain`: what to do when a helper can't be used.

## Tools with their own fields

Extend the types, and `Helper` if you need more endpoints or rules:

```ts
interface MyVersion extends HelperVersion { mytool_version: string }
class MyHelper extends Helper<MyVersion, MyRun> {}
new Helpers<MyVersion, MyRun>({ storageKey, create: (address) => new MyHelper(address) });
```

The API is described in
[helper-api.md](https://github.com/khanlab/browserlink/blob/main/docs/helper-api.md).

## Development

```
npm ci
npm run typecheck && npm test
npm run build     # dist/
npm run demo      # and copies it to ../../demo/browserlink/
```
