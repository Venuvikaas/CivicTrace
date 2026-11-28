/** Package a pre-start validator from the same TypeScript policy used by routes. */
import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
import ts from "typescript";

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const target = path.join(web, ".next", "standalone");
await readFile(path.join(target, "server.js"));
await mkdir(path.join(target, "bootstrap"), { recursive: true });
await writeFile(path.join(target, "bootstrap", "package.json"), '{"type":"commonjs"}\n');
for (const name of ["config", "api-origin"]) {
  const source = await readFile(path.join(web, "lib", "auth", name + ".ts"), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } });
  await writeFile(path.join(target, "bootstrap", name + ".js"), compiled.outputText);
}
await writeFile(path.join(target, "start.cjs"), `// Validate runtime settings before Next opens its listener.
process.env.NODE_ENV = "production";
const { browserAuthEnabled, browserAuthConfig } = require("./bootstrap/config.js");
const { configuredApiOrigin } = require("./bootstrap/api-origin.js");
configuredApiOrigin();
if (browserAuthEnabled()) browserAuthConfig();
require("./server.js");
`);
await cp(path.join(web, ".next", "static"), path.join(target, ".next", "static"), { recursive: true });
await mkdir(path.join(target, "public"), { recursive: true });
try { await cp(path.join(web, "public"), path.join(target, "public"), { recursive: true }); }
catch (error) { if (error.code !== "ENOENT") throw error; }
console.log("Packaged standalone startup validation and public assets.");
