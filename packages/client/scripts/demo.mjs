// Copies the built client to demo/browserlink/ (not in git), where the demo page imports it from
import { cpSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const to = join(root, "..", "..", "demo", "browserlink");
rmSync(to, { recursive: true, force: true });
cpSync(join(root, "dist"), to, { recursive: true, filter: (f) => !f.endsWith(".d.ts") });
console.log(`client copied to ${to}`);
