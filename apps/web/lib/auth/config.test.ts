// @vitest-environment node
import { randomBytes } from "node:crypto";
import { expect, test } from "vitest";
import { browserAuthConfig, browserAuthEnabled } from "./config";

function environment(): Record<string, string | undefined> {
  return { CIVICTRACE_BROWSER_AUTH: "oidc", CIVICTRACE_APP_ORIGIN: "https://civictrace.test",
    CIVICTRACE_OIDC_ISSUER: "https://issuer.test/realm", CIVICTRACE_OIDC_CLIENT_ID: "web-client",
    CIVICTRACE_OIDC_CLIENT_SECRET: "synthetic-secret", CIVICTRACE_OIDC_API_AUDIENCE: "civictrace-api",
    CIVICTRACE_SESSION_REDIS_URL: "rediss://redis.test:6379", CIVICTRACE_SESSION_ENCRYPTION_KEY: randomBytes(32).toString("base64url") };
}
test("configuration preserves the exact issuer and separates browser/API audiences", () => {
  const value = browserAuthConfig(environment());
  expect(value.issuer).toBe("https://issuer.test/realm");
  expect(value.clientId).not.toBe(value.apiAudience);
});
test.each([
  ["CIVICTRACE_APP_ORIGIN", "http://civictrace.test"], ["CIVICTRACE_APP_ORIGIN", "https://civictrace.test/path"],
  ["CIVICTRACE_OIDC_ISSUER", "http://issuer.test"], ["CIVICTRACE_OIDC_ISSUER", "https://issuer.test?dynamic=1"],
  ["CIVICTRACE_OIDC_ISSUER", "https://issuer.test/realm/"],
  ["CIVICTRACE_SESSION_REDIS_URL", "redis://redis.test"], ["CIVICTRACE_SESSION_ENCRYPTION_KEY", "invalid"],
  ["CIVICTRACE_OIDC_CLIENT_SECRET", ""], ["CIVICTRACE_OIDC_API_AUDIENCE", ""],
  ["CIVICTRACE_OIDC_SCOPES", "openid offline_access"], ["CIVICTRACE_OIDC_SCOPES", "profile"],
  ["CIVICTRACE_OIDC_ID_TOKEN_ALG", "HS256"], ["CIVICTRACE_BROWSER_AUTH", "fake"],
])("invalid %s configuration is refused", (name, value) => {
  expect(() => browserAuthConfig({ ...environment(), [name]: value })).toThrow();
});
test("disabled mode is explicit and cannot fabricate an identity", () => {
  expect(browserAuthEnabled({})).toBe(false);
  expect(browserAuthEnabled({ CIVICTRACE_BROWSER_AUTH: "disabled" })).toBe(false);
  expect(() => browserAuthConfig({ CIVICTRACE_BROWSER_AUTH: "disabled" })).toThrow();
});

test("malformed Redis URL errors cannot expose embedded credentials", () => {
  try {
    browserAuthConfig({ ...environment(), CIVICTRACE_SESSION_REDIS_URL: "rediss://[synthetic-secret" });
    throw new Error("Expected configuration refusal");
  } catch (error) {
    expect(String(error)).toContain("valid TLS Redis URL");
    expect(String(error)).not.toContain("synthetic-secret");
  }
});
