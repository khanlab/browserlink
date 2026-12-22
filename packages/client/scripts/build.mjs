// dist/: one ES module per source file (no bundler: browsers load it as it is), types and ui.css
import { execFileSync } from "node:child_process";
import { copyFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const ts = createRequire(import.meta.url).resolve("typescript/package.json");
rmSync(join(root, "dist"), { recursive: true, force: true });
execFileSync(process.execPath, [join(dirname(ts), "bin", "tsc"), "-p", join(root, "tsconfig.build.json")], { stdio: "inherit" });
copyFileSync(join(root, "src", "ui", "ui.css"), join(root, "dist", "ui.css"));
