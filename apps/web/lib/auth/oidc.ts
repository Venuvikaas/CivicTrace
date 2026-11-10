import * as oidc from "openid-client";
import { createRemoteJWKSet, customFetch, jwtVerify } from "jose";
import type { BrowserAuthConfig } from "./config";

export interface LoginRecord {
  state: string;
  nonce: string;
  verifier: string;
  returnTo: string;
  expiresAt: number;
}
export interface IdentityTokens {
  accessToken: string;
  subject: string;
  displayName: string;
  expiresAt: number;
}
export interface IdentityProvider {
  authorization(record: LoginRecord): Promise<string>;
  exchange(url: URL, record: LoginRecord): Promise<IdentityTokens>;
}

/** Discovery, token requests and JWKS use only the configured issuer origin. */
export async function connectOidc(config: BrowserAuthConfig, transport: typeof fetch = fetch): Promise<IdentityProvider> {
  const issuer = new URL(config.issuer);
  const boundedFetch: oidc.CustomFetch = async (input, init) => {
    const url = new URL(input);
    if (url.origin !== issuer.origin || url.protocol !== "https:" || url.username || url.password || url.hash) {
      throw new Error("Identity endpoint origin is not allowed.");
    }
    const body = init.body instanceof Uint8Array ? new Uint8Array(init.body).buffer : init.body;
    const result = await transport(url, { ...init, body, redirect: "error", cache: "no-store",
      signal: AbortSignal.any([...(init.signal ? [init.signal] : []), AbortSignal.timeout(5000)]) });
    if (result.status >= 300 && result.status < 400) throw new Error("Identity redirects are refused.");
    // Bound token/metadata/JWKS bodies before the SDK parses them.
    const reader = result.body?.getReader();
    let size = 0;
    const chunks: Uint8Array[] = [];
    if (reader) {
      try {
        for (;;) {
          const item = await reader.read();
          if (item.done) break;
          size += item.value.length;
          if (size > 262144) throw new Error("Identity response exceeds its bound.");
          chunks.push(item.value);
        }
      } finally { await reader.cancel(); }
    }
    const headers = new Headers(result.headers);
    headers.delete("content-encoding");
    headers.delete("content-length");
    return new Response(Buffer.concat(chunks), { status: result.status, headers });
  };
  const client = await oidc.discovery(issuer, config.clientId,
    { id_token_signed_response_alg: config.idTokenAlgorithm }, oidc.ClientSecretBasic(config.clientSecret),
    { timeout: 5, [oidc.customFetch]: boundedFetch, execute: [oidc.enableNonRepudiationChecks] });
  const metadata = client.serverMetadata();
  if (metadata.issuer !== config.issuer) throw new Error("Identity issuer differs from configuration.");
  for (const endpoint of [metadata.authorization_endpoint, metadata.token_endpoint, metadata.jwks_uri]) {
    if (!endpoint) throw new Error("Identity endpoint is missing.");
    const url = new URL(endpoint);
    if (url.origin !== issuer.origin || url.protocol !== "https:" || url.username || url.password || url.hash) {
      throw new Error("Identity endpoint origin is not allowed.");
    }
  }
  const jwks = createRemoteJWKSet(new URL(metadata.jwks_uri!), {
    timeoutDuration: 5000, cacheMaxAge: 300000,
    [customFetch]: (url, init) => boundedFetch(url, { ...init, headers: Object.fromEntries(init.headers), body: undefined }),
  });
  return {
    async authorization(record) {
      return oidc.buildAuthorizationUrl(client, {
        redirect_uri: config.origin + "/auth/callback", response_type: "code", scope: config.scopes,
        state: record.state, nonce: record.nonce, code_challenge_method: "S256",
        code_challenge: await oidc.calculatePKCECodeChallenge(record.verifier),
        ...(config.resource ? { resource: config.resource } : {}),
      }).href;
    },
    async exchange(url, record) {
      const tokens = await oidc.authorizationCodeGrant(client, url, {
        pkceCodeVerifier: record.verifier, expectedState: record.state,
        expectedNonce: record.nonce, idTokenExpected: true,
      }, config.resource ? { resource: config.resource } : undefined);
      const identity = tokens.claims();
      if (!identity?.sub || typeof tokens.access_token !== "string" || tokens.access_token.length > 16384
        || tokens.token_type.toLowerCase() !== "bearer") throw new Error("Identity token response is incomplete.");
      const { payload } = await jwtVerify(tokens.access_token, jwks, {
        issuer: config.issuer, audience: config.apiAudience, algorithms: ["RS256", "ES256"],
        requiredClaims: ["sub", "iss", "aud", "exp", "iat"], clockTolerance: 30,
      });
      if (payload.sub !== identity.sub || (payload.azp !== undefined && payload.azp !== config.clientId)) {
        throw new Error("API token identity differs from browser identity.");
      }
      const now = Math.floor(Date.now() / 1000);
      if (payload.iat! > now + 30 || identity.iat > now + 30) throw new Error("Identity token issuance is in the future.");
      const expiresAt = Math.min(now + 900, payload.exp!, identity.exp,
        typeof tokens.expires_in === "number" ? now + tokens.expires_in : now + 900);
      if (!Number.isSafeInteger(expiresAt) || expiresAt <= now) throw new Error("Identity token has expired.");
      return { accessToken: tokens.access_token, subject: identity.sub,
        displayName: typeof identity.name === "string" ? identity.name.slice(0, 200) : identity.sub.slice(0, 200), expiresAt };
    },
  };
}
