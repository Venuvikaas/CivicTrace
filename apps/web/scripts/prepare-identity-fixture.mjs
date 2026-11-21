/** Build only the test HTTP adapter; this is not the packaged Next.js entry point. */
import { build } from "esbuild";
import { mkdir, realpath, stat, symlink } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = await realpath(process.argv[2]);
if (root.startsWith("/mnt/") || !path.basename(root).startsWith("civictrace-browser-")) {
  throw new Error("Owned native Linux fixture required.");
}
await stat(path.join(root, ".owned"));
const destination = path.join(root, "worker");
await mkdir(destination, { mode: 0o700, recursive: true });
try { await symlink(path.join(web, "node_modules"), path.join(destination, "node_modules"), "dir"); }
catch (error) {
  if (error.code !== "EEXIST" || await realpath(path.join(destination, "node_modules")) !== await realpath(path.join(web, "node_modules"))) throw error;
}
await build({ entryPoints: [path.join(web, "scripts/browser-identity-worker.ts")],
  outfile: path.join(destination, "worker.mjs"), bundle: true, packages: "external",
  platform: "node", format: "esm", target: "node24", logLevel: "warning" });
console.log(JSON.stringify({ built: "local-auth-handler-adapter", packagedNextServer: false }));
