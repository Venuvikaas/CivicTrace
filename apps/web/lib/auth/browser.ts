import { randomBytes, timingSafeEqual } from "node:crypto";
import { browserAuthConfig, browserAuthEnabled, type BrowserAuthConfig } from "./config";
import { connectOidc, type IdentityProvider, type IdentityTokens, type LoginRecord } from "./oidc";
import { AuthStore, connectRedis } from "./store";

export const SESSION_COOKIE = "__Host-ct_session";
export const LOGIN_COOKIE = "__Host-ct_login";
export const CSRF_COOKIE = "__Host-ct_csrf";
export const CSRF_HEADER = "x-civictrace-csrf";
interface SessionRecord extends IdentityTokens { csrf: string }
const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);
const ID = /^[A-Za-z0-9_-]{43}$/;
const privateHeaders = { "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff" };

function problem(status: number, code: string): Response {
  return Response.json({ status, code, title: status === 401 ? "Sign in required" : status === 403 ? "Request rejected" : "Authentication unavailable",
    detail: status === 401 ? "Sign in to CivicTrace to continue." : "The sign-in request could not be completed." },
  { status, headers: { ...privateHeaders, "Content-Type": "application/problem+json" } });
}

function cookie(request: Request, name: string): string | null {
  const matches = (request.headers.get("cookie") || "").split(";").map(x => x.trim()).filter(x => x.startsWith(name + "="));
  if (matches.length !== 1) return null;
  const value = matches[0].slice(name.length + 1);
  return ID.test(value) ? value : null;
}

function setCookie(response: Response, name: string, value: string, ttl: number, httpOnly = true): void {
  response.headers.append("set-cookie", `${name}=${value}; Path=/; Max-Age=${ttl}; Secure; SameSite=${name === CSRF_COOKIE ? "Strict" : "Lax"}${httpOnly ? "; HttpOnly" : ""}`);
}
function clearCookies(response: Response, includeLogin = false): Response {
  setCookie(response, SESSION_COOKIE, "", 0);
  setCookie(response, CSRF_COOKIE, "", 0, false);
  if (includeLogin) setCookie(response, LOGIN_COOKIE, "", 0);
  return response;
}
function equal(a: string | null, b: string): boolean {
  return a !== null && ID.test(a) && ID.test(b) && timingSafeEqual(Buffer.from(a), Buffer.from(b));
}
async function readForm(request: Request): Promise<URLSearchParams> {
  if (!request.headers.get("content-type")?.startsWith("application/x-www-form-urlencoded")) throw new Error("Invalid form.");
  const reader = request.body?.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  if (reader) {
    try {
      for (;;) {
        const item = await reader.read();
        if (item.done) break;
        size += item.value.length;
        if (size > 4096) throw new Error("Form exceeds its bound.");
        chunks.push(item.value);
      }
    } finally { await reader.cancel(); }
  }
  return new URLSearchParams(Buffer.concat(chunks).toString("utf8"));
}
function sameOrigin(request: Request, config: BrowserAuthConfig): boolean {
  const site = request.headers.get("sec-fetch-site");
  return new URL(request.url).origin === config.origin && request.headers.get("origin") === config.origin
    && (site === null || site === "same-origin" || site === "none");
}
export function safeReturnTo(value: unknown, origin: string): string {
  if (typeof value !== "string" || value.length > 2048 || !value.startsWith("/") || value.startsWith("//")
    || /[\\\x00-\x20]|%(?:2f|5c|0[ad])/i.test(value)) return "/cases";
  const url = new URL(value, origin);
  if (url.origin !== origin || url.pathname.startsWith("/auth/") || url.pathname === "/login") return "/cases";
  return url.pathname + url.search;
}

/** Handlers depend on explicit shared storage and a cryptographically verifying provider. */
export class BrowserAuth {
  constructor(readonly config: BrowserAuthConfig, readonly store: AuthStore,
    readonly provider: IdentityProvider, private readonly now = () => Math.floor(Date.now() / 1000)) {}

  private async session(request: Request): Promise<{ id: string; value: SessionRecord } | null> {
    const id = cookie(request, SESSION_COOKIE);
    if (!id) return null;
    const value = await this.store.get<SessionRecord>("session", id);
    if (!value || !ID.test(value.csrf) || typeof value.accessToken !== "string" || value.expiresAt <= this.now()) {
      await this.store.delete("session", id);
      return null;
    }
    return { id, value };
  }

  async login(request: Request): Promise<Response> {
    if (request.method !== "POST") return problem(405, "method_not_allowed");
    if (!sameOrigin(request, this.config)) return problem(403, "csrf_rejected");
    let form: URLSearchParams;
    try { form = await readForm(request); } catch { return problem(400, "invalid_request"); }
    const prior = cookie(request, LOGIN_COOKIE);
    if (prior) await this.store.delete("login", prior);
    const id = randomBytes(32).toString("base64url");
    const record: LoginRecord = { state: randomBytes(32).toString("base64url"), nonce: randomBytes(32).toString("base64url"),
      verifier: randomBytes(32).toString("base64url"), returnTo: safeReturnTo(form.get("returnTo"), this.config.origin), expiresAt: this.now() + 300 };
    const target = await this.provider.authorization(record);
    await this.store.put("login", id, record, 300);
    const response = new Response(null, { status: 303, headers: { ...privateHeaders, Location: target } });
    setCookie(response, LOGIN_COOKIE, id, 300);
    return response;
  }

  async callback(request: Request): Promise<Response> {
    const failed = () => {
      const response = new Response(null, { status: 303, headers: { ...privateHeaders, Location: this.config.origin + "/login?error=sign_in_failed" } });
      setCookie(response, LOGIN_COOKIE, "", 0);
      return response;
    };
    const url = new URL(request.url);
    if (request.method !== "GET" || url.origin !== this.config.origin || url.pathname !== "/auth/callback"
      || url.href.length > 8192) return failed();
    const id = cookie(request, LOGIN_COOKIE);
    if (!id) return failed();
    // GETDEL happens before token exchange: a callback cannot be replayed or race twice.
    const record = await this.store.get<LoginRecord>("login", id, true);
    if (!record || record.expiresAt <= this.now() || url.searchParams.getAll("state").length !== 1
      || url.searchParams.getAll("code").length !== 1 || !equal(url.searchParams.get("state"), record.state)) return failed();
    let tokens: IdentityTokens;
    try { tokens = await this.provider.exchange(url, record); } catch { return failed(); }
    if (tokens.expiresAt <= this.now() || tokens.expiresAt > this.now() + 900) return failed();
    const previous = cookie(request, SESSION_COOKIE);
    if (previous) await this.store.delete("session", previous);
    const sessionId = randomBytes(32).toString("base64url");
    const csrf = randomBytes(32).toString("base64url");
    const ttl = tokens.expiresAt - this.now();
    await this.store.put("session", sessionId, { ...tokens, csrf }, ttl);
    const response = new Response(null, { status: 303, headers: { ...privateHeaders,
      Location: this.config.origin + safeReturnTo(record.returnTo, this.config.origin) } });
    setCookie(response, LOGIN_COOKIE, "", 0);
    setCookie(response, SESSION_COOKIE, sessionId, ttl);
    setCookie(response, CSRF_COOKIE, csrf, ttl, false);
    return response;
  }

  async status(request: Request): Promise<Response> {
    if (request.method !== "GET") return problem(405, "method_not_allowed");
    if (new URL(request.url).origin !== this.config.origin) return problem(403, "csrf_rejected");
    const session = await this.session(request);
    if (!session) return clearCookies(problem(401, "unauthorized"));
    return Response.json({ authenticated: true, expiresAt: session.value.expiresAt,
      user: { subject: session.value.subject, displayName: session.value.displayName } }, { headers: privateHeaders });
  }

  async logout(request: Request): Promise<Response> {
    if (request.method !== "POST") return problem(405, "method_not_allowed");
    if (!sameOrigin(request, this.config)) return problem(403, "csrf_rejected");
    const session = await this.session(request);
    let csrf = request.headers.get(CSRF_HEADER);
    if (!csrf && request.headers.get("content-type")?.startsWith("application/x-www-form-urlencoded")) {
      try { csrf = (await readForm(request)).get("csrf"); } catch { return problem(400, "invalid_request"); }
    }
    if (session && !equal(csrf, session.value.csrf)) return problem(403, "csrf_rejected");
    if (session) await this.store.delete("session", session.id);
    const login = cookie(request, LOGIN_COOKIE);
    if (login) await this.store.delete("login", login);
    return clearCookies(new Response(null, { status: 303, headers: { ...privateHeaders, Location: this.config.origin + "/login?signedOut=1" } }), true);
  }

  async authorizeApi(request: Request): Promise<string | Response> {
    if (new URL(request.url).origin !== this.config.origin) return problem(403, "csrf_rejected");
    const session = await this.session(request);
    if (!session) return clearCookies(problem(401, "unauthorized"));
    if (!SAFE.has(request.method) && (!sameOrigin(request, this.config) || !equal(request.headers.get(CSRF_HEADER), session.value.csrf))) {
      return problem(403, "csrf_rejected");
    }
    return session.value.accessToken;
  }

  async upstreamDenied(request: Request, response: Response): Promise<void> {
    const id = cookie(request, SESSION_COOKIE);
    if (id) await this.store.delete("session", id);
    clearCookies(response);
  }
}

let runtime: Promise<BrowserAuth> | undefined;
export function runtimeAuth(): Promise<BrowserAuth> {
  if (!runtime) {
    const config = browserAuthConfig();
    runtime = connectOidc(config)
      .then(async provider => new BrowserAuth(config, new AuthStore(await connectRedis(config), config), provider))
      .catch(error => { runtime = undefined; throw error; });
  }
  return runtime;
}
export async function handleAuth(request: Request, action: "login" | "callback" | "logout" | "status"): Promise<Response> {
  try {
    if (!browserAuthEnabled()) return problem(503, "authentication_unavailable");
    return await (await runtimeAuth())[action](request);
  } catch { return problem(503, "authentication_unavailable"); }
}
