/** Real Chromium journey against the owned packaged Next/HTTPS protocol fixture. */
import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

const [base, runtimePath, output] = process.argv.slice(2);
const runtime = JSON.parse(await readFile(runtimePath, "utf8"));
const environment = home => ({ HOME: home, PATH: process.env.PATH, LANG: "C.UTF-8",
  LD_LIBRARY_PATH: runtime.library_path, PLAYWRIGHT_BROWSERS_PATH: runtime.browser_cache });
const launch = home => chromium.launch({ headless: true, chromiumSandbox: true, env: environment(home) });

const untrusted = await launch(runtime.untrusted_home);
try {
  const page = await untrusted.newPage({ ignoreHTTPSErrors: false });
  let denied = false;
  try { await page.goto(base + "/login"); }
  catch (error) { denied = String(error).includes("ERR_CERT_AUTHORITY_INVALID"); }
  assert(denied, "A browser without the private fixture CA must refuse HTTPS");
} finally { await untrusted.close(); }

const browser = await launch(runtime.trusted_home);
try {
  const context = await browser.newContext({ ignoreHTTPSErrors: false, viewport: { width: 1365, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.name));
  await page.goto(base + "/login");
  await page.getByRole("button", { name: "Continue to sign in", exact: true }).waitFor();
  await page.screenshot({ path: path.join(output, "packaged-login-desktop.png") });
  await page.getByRole("button", { name: "Continue to sign in", exact: true }).click();
  await page.waitForURL(base + "/cases");
  await page.getByRole("heading", { name: "Select a workspace", exact: true }).waitFor();
  const status = await page.evaluate(async () => {
    const response = await fetch("/auth/session", { cache: "no-store" });
    const body = await response.json();
    return { status: response.status, name: body.user?.displayName, tokenVisible: "accessToken" in body };
  });
  assert.equal(status.status, 200);
  assert.equal(status.name, "Local fixture reviewer");
  assert.equal(status.tokenVisible, false);
  const cookies = await context.cookies(base);
  const session = cookies.find(cookie => cookie.name === "__Host-ct_session");
  const csrf = cookies.find(cookie => cookie.name === "__Host-ct_csrf");
  assert(session?.httpOnly && session.secure && session.sameSite === "Lax");
  assert(csrf && !csrf.httpOnly && csrf.secure && csrf.sameSite === "Strict");
  assert.equal(await page.evaluate(() => document.cookie.includes("__Host-ct_session=")), false);
  const binary = await page.evaluate(async () => {
    const proof = document.cookie.split("; ").find(cookie => cookie.startsWith("__Host-ct_csrf="))?.split("=")[1];
    const bytes = new Uint8Array(65536);
    for (let i = 0; i < bytes.length; i++) bytes[i] = i % 256;
    const denied = await fetch("/api/v1/probe", { method: "POST", body: bytes });
    const allowed = await fetch("/api/v1/probe", { method: "POST", body: bytes,
      headers: { "x-civictrace-csrf": proof, authorization: "Bearer forged-browser-token" } });
    const result = await allowed.json();
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)), b => b.toString(16).padStart(2, "0")).join("");
    return { denied: denied.status, allowed: allowed.status, intact: result.bytes === bytes.length && result.sha256 === digest };
  });
  assert.deepEqual(binary, { denied: 403, allowed: 200, intact: true });
  await page.goto(base + "/login");
  await page.getByRole("heading", { name: "Your account", exact: true }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: path.join(output, "packaged-account-mobile.png") });
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.waitForURL(base + "/login?signedOut=1");
  await page.getByRole("button", { name: "Continue to sign in", exact: true }).waitFor();
  await context.addCookies([session]);
  assert.equal(await page.evaluate(async () => (await fetch("/auth/session", { cache: "no-store" })).status), 401);
  assert.equal(errors.length, 0, "The actual hydrated pages must have no JavaScript exceptions");
  let browserProcesses = 0;
  for (const entry of await readdir("/proc")) {
    if (!/^\d+$/.test(entry)) continue;
    let args;
    try { args = (await readFile(`/proc/${entry}/cmdline`, "utf8")).split("\0"); }
    catch { continue; }
    if (!args[0]?.startsWith(runtime.browser_cache)) continue;
    browserProcesses++;
    assert(!args.includes("--no-sandbox"));
    assert(!args.some(arg => arg.startsWith("--ignore-certificate-errors")));
  }
  assert(browserProcesses > 0);
  console.log(JSON.stringify({ browser: browser.version(), untrusted_ca_denied: true,
    chromium_sandbox_enabled: true, ignored_certificate_errors: false, authenticated: true,
    secure_cookie_contract: true, csrf_denied: true, binary_upload_intact: true,
    logout_replay_denied: true, javascript_errors: errors.length }));
} finally { await browser.close(); }
