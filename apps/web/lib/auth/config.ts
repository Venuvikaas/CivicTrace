/** Server-only configuration for the opt-in confidential OIDC browser client. */
export interface BrowserAuthConfig {
  origin: string;
  issuer: string;
  clientId: string;
  clientSecret: string;
  apiAudience: string;
  scopes: string;
  resource?: string;
  idTokenAlgorithm: "RS256" | "ES256";
  redisUrl: string;
  encryptionKey: Buffer;
}

function required(env: Readonly<Record<string, string | undefined>>, key: string): string {
  const value = env[key]?.trim();
  if (!value || value.length > 4096) throw new Error("Browser authentication configuration is incomplete.");
  return value;
}

function httpsUrl(value: string): URL {
  let url: URL;
  try { url = new URL(value); } catch { throw new Error("Browser authentication requires fixed HTTPS URLs."); }
  if (!/^[\x21-\x7e]+$/.test(value) || value.includes("\\") || url.protocol !== "https:"
    || url.username || url.password || url.hash || url.search) {
    throw new Error("Browser authentication requires fixed HTTPS URLs.");
  }
  return url;
}

export function browserAuthEnabled(env: Readonly<Record<string, string | undefined>> = process.env): boolean {
  const mode = env.CIVICTRACE_BROWSER_AUTH;
  if (mode && mode !== "oidc" && mode !== "disabled") throw new Error("Unsupported browser authentication mode.");
  return mode === "oidc";
}

export function browserAuthConfig(env: Readonly<Record<string, string | undefined>> = process.env): BrowserAuthConfig {
  if (!browserAuthEnabled(env)) throw new Error("Browser authentication is not configured.");
  const origin = httpsUrl(required(env, "CIVICTRACE_APP_ORIGIN"));
  if (origin.pathname !== "/") throw new Error("Application origin must not contain a path.");
  const issuer = required(env, "CIVICTRACE_OIDC_ISSUER");
  httpsUrl(issuer);
  if (issuer.length > 512 || issuer.endsWith("/")) throw new Error("Configure the exact API issuer without a trailing slash.");
  const redisUrl = required(env, "CIVICTRACE_SESSION_REDIS_URL");
  let redis: URL;
  try { redis = new URL(redisUrl); } catch { throw new Error("Browser sessions require a valid TLS Redis URL."); }
  if (redis.protocol !== "rediss:" || redis.hash) throw new Error("Browser sessions require TLS Redis.");
  const encoded = required(env, "CIVICTRACE_SESSION_ENCRYPTION_KEY");
  const encryptionKey = Buffer.from(encoded, "base64url");
  if (encryptionKey.length !== 32 || encryptionKey.toString("base64url") !== encoded) {
    throw new Error("Session encryption requires a canonical 32-byte base64url key.");
  }
  const scopes = env.CIVICTRACE_OIDC_SCOPES?.trim() || "openid profile email";
  if (scopes.length > 1024 || !/^[\x21-\x7e ]+$/.test(scopes)
    || !scopes.split(/\s+/).includes("openid") || scopes.split(/\s+/).includes("offline_access")) {
    throw new Error("Browser authentication requires bounded OpenID scopes without offline access.");
  }
  const algorithm = env.CIVICTRACE_OIDC_ID_TOKEN_ALG || "RS256";
  if (algorithm !== "RS256" && algorithm !== "ES256") throw new Error("Unsupported ID token algorithm.");
  const resource = env.CIVICTRACE_OIDC_RESOURCE?.trim();
  if (resource) httpsUrl(resource);
  const apiAudience = required(env, "CIVICTRACE_OIDC_API_AUDIENCE");
  if (apiAudience.length > 256) throw new Error("API audience exceeds its bound.");
  return {
    origin: origin.origin, issuer,
    clientId: required(env, "CIVICTRACE_OIDC_CLIENT_ID"),
    clientSecret: required(env, "CIVICTRACE_OIDC_CLIENT_SECRET"),
    apiAudience,
    scopes, resource, idTokenAlgorithm: algorithm, redisUrl, encryptionKey,
  };
}
