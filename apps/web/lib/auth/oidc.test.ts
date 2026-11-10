// @vitest-environment node
import { randomBytes } from "node:crypto";
import { beforeAll, expect, test } from "vitest";
import { exportJWK, generateKeyPair, SignJWT } from "jose";
import { connectOidc, type LoginRecord } from "./oidc";
import type { BrowserAuthConfig } from "./config";

let keys: Awaited<ReturnType<typeof generateKeyPair>>;
let rogue: Awaited<ReturnType<typeof generateKeyPair>>;
beforeAll(async () => { keys = await generateKeyPair("RS256"); rogue = await generateKeyPair("RS256"); });

async function provider(attack = "") {
  const config: BrowserAuthConfig = { origin: "https://civictrace.test", issuer: "https://issuer.test", clientId: "web-client",
    clientSecret: "synthetic-client-secret", apiAudience: "civictrace-api", scopes: "openid profile email",
    idTokenAlgorithm: "RS256", redisUrl: "rediss://redis.test:6379", encryptionKey: randomBytes(32) };
  const record: LoginRecord = { state: randomBytes(32).toString("base64url"), nonce: randomBytes(32).toString("base64url"),
    verifier: randomBytes(32).toString("base64url"), returnTo: "/cases", expiresAt: Math.floor(Date.now() / 1000) + 300 };
  const requests: string[] = [];
  const publicKey = { ...await exportJWK(keys.publicKey), kid: "synthetic-key", alg: "RS256", use: "sig" };
  const transport: typeof fetch = async (input, init) => {
    const url = new URL(String(input)); requests.push(url.href);
    expect(url.origin).toBe(config.issuer);
    expect(init?.redirect).toBe("error");
    if (url.pathname === "/.well-known/openid-configuration") {
      if (attack === "redirect") return new Response(null, { status: 302, headers: { Location: "https://attacker.test" } });
      if (attack === "oversize") return new Response("a".repeat(262145));
      return Response.json({ issuer: attack === "discovery-issuer" ? "https://attacker.test" : config.issuer,
        authorization_endpoint: config.issuer + "/authorize", token_endpoint: config.issuer + "/token",
        jwks_uri: attack === "foreign-jwks" ? "https://attacker.test/jwks" : config.issuer + "/jwks",
        response_types_supported: ["code"], subject_types_supported: ["public"], id_token_signing_alg_values_supported: ["RS256"],
        token_endpoint_auth_methods_supported: ["client_secret_basic"], code_challenge_methods_supported: ["S256"],
      });
    }
    if (url.pathname === "/jwks") return Response.json({ keys: [publicKey] });
    if (url.pathname === "/token") {
      const body = new URLSearchParams(init?.body as URLSearchParams);
      expect(body.get("code_verifier")).toBe(record.verifier);
      expect(body.get("redirect_uri")).toBe(config.origin + "/auth/callback");
      expect(body.get("grant_type")).toBe("authorization_code");
      const basic = new Headers(init?.headers).get("authorization")!;
      expect(basic.startsWith("Basic ")).toBe(true);
      expect(Buffer.from(basic.slice(6), "base64").toString().split(":").map(decodeURIComponent))
        .toEqual([config.clientId, config.clientSecret]);
      const identity = await new SignJWT({ nonce: attack === "nonce" ? "wrong-nonce" : record.nonce, name: "Synthetic reviewer" })
        .setProtectedHeader({ alg: "RS256", kid: "synthetic-key" }).setSubject("reviewer-1")
        .setIssuer(attack === "token-issuer" ? "https://attacker.test" : config.issuer)
        .setAudience(attack === "id-audience" ? "foreign-client" : config.clientId).setIssuedAt(attack === "id-future" ? Math.floor(Date.now() / 1000) + 600 : undefined)
        .setExpirationTime(attack === "id-expired" ? "-2m" : "5m").sign(attack === "signature" ? rogue.privateKey : keys.privateKey);
      const access = await new SignJWT({ azp: attack === "authorized-party" ? "foreign-client" : config.clientId })
        .setProtectedHeader({ alg: "RS256", kid: "synthetic-key" })
        .setSubject(attack === "access-subject" ? "other-user" : "reviewer-1")
        .setIssuer(config.issuer).setAudience(attack === "api-audience" ? "foreign-api" : config.apiAudience)
        .setIssuedAt(attack === "access-future" ? Math.floor(Date.now() / 1000) + 600 : undefined).setExpirationTime(attack === "access-expired" ? "-2m" : "5m").sign(keys.privateKey);
      return Response.json({ token_type: "Bearer", access_token: access, id_token: identity, expires_in: 300,
        refresh_token: "synthetic-refresh-token-must-be-discarded" });
    }
    throw new Error("Unexpected identity request");
  };
  return { config, record, requests, client: await connectOidc(config, transport) };
}

test("real SDK performs PKCE code exchange, signature/claims validation and bounded session expiry", async () => {
  const h = await provider();
  const authorization = new URL(await h.client.authorization(h.record));
  expect(authorization.origin).toBe(h.config.issuer);
  expect(authorization.searchParams.get("code_challenge_method")).toBe("S256");
  expect(authorization.searchParams.get("nonce")).toBe(h.record.nonce);
  expect(authorization.searchParams.get("state")).toBe(h.record.state);
  expect(authorization.searchParams.get("code_challenge")).not.toBe(h.record.verifier);
  const result = await h.client.exchange(new URL(h.config.origin + "/auth/callback?code=synthetic&state=" + h.record.state), h.record);
  expect(result.subject).toBe("reviewer-1");
  expect(result.displayName).toBe("Synthetic reviewer");
  expect(result.expiresAt).toBeLessThanOrEqual(Math.floor(Date.now() / 1000) + 300);
  expect(result).not.toHaveProperty("refresh_token");
  expect(h.requests).toContain(h.config.issuer + "/jwks");
});

test.each(["nonce", "token-issuer", "id-audience", "id-expired", "signature", "api-audience", "access-subject", "access-expired", "authorized-party", "id-future", "access-future"])("real SDK/JWT verification rejects %s", async attack => {
  const h = await provider(attack);
  await expect(h.client.exchange(new URL(h.config.origin + "/auth/callback?code=synthetic&state=" + h.record.state), h.record)).rejects.toThrow();
});

test.each(["discovery-issuer", "foreign-jwks", "redirect", "oversize"])("discovery refuses %s without following a foreign endpoint", async attack => {
  await expect(provider(attack)).rejects.toThrow();
});
