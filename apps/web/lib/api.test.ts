import { afterEach, describe, expect, test, vi } from "vitest";
import {
  ApiError,
  apiFetch,
  configureApi,
  isApiError,
  isForbidden,
  isUnauthorized,
  resetApiConfig,
} from "./api";

function mockFetch(handler: (url: string, init?: RequestInit) => unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => handler(url, init)),
  );
}

function jsonResponse(status: number, body: unknown) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (typeof body === "string" ? body : JSON.stringify(body)),
    arrayBuffer: async () => new TextEncoder().encode(JSON.stringify(body)).buffer,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  resetApiConfig();
});

describe("apiFetch success", () => {
  test("GET resolves parsed JSON against the same-origin base", async () => {
    let seenUrl = "";
    mockFetch((url) => {
      seenUrl = url;
      return jsonResponse(200, { items: [{ id: "c1" }] });
    });
    const data = await apiFetch<{ items: { id: string }[] }>("/workspaces/ws1/cases");
    expect(seenUrl).toBe("/api/v1/workspaces/ws1/cases");
    expect(data).toEqual({ items: [{ id: "c1" }] });
  });

  test("POST serializes JSON with content type", async () => {
    let seen: RequestInit | undefined;
    mockFetch((_url, init) => {
      seen = init;
      return jsonResponse(201, { id: "c2" });
    });
    await apiFetch("/workspaces/ws1/cases", { method: "POST", body: { title: "T" } });
    expect(seen?.method).toBe("POST");
    expect((seen?.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(seen?.body).toBe(JSON.stringify({ title: "T" }));
  });

  test("ArrayBuffer passes through without JSON encoding", async () => {
    let seen: RequestInit | undefined;
    mockFetch((_url, init) => {
      seen = init;
      return jsonResponse(200, { ok: true });
    });
    const bytes = new Uint8Array([80, 75]).buffer;
    await apiFetch("/exports/verify?workspace_id=ws1", { method: "POST", body: bytes });
    expect(seen?.body).toBe(bytes);
    expect((seen?.headers as Record<string, string>)["Content-Type"] ?? "").not.toContain(
      "application/json",
    );
  });

  test("backend-issued /api/v1 upload_url is not double-prefixed", async () => {
    let seenUrl = "";
    mockFetch((url) => {
      seenUrl = url;
      return { ok: true, status: 200, text: async () => "", arrayBuffer: async () => new ArrayBuffer(0) };
    });
    await apiFetch("/api/v1/upload-sessions/s1/bytes?workspace_id=ws1&case_id=c1", {
      method: "PUT",
      body: new Uint8Array([1]).buffer,
    });
    expect(seenUrl).toBe("/api/v1/upload-sessions/s1/bytes?workspace_id=ws1&case_id=c1");
  });

  test("empty responses resolve to undefined", async () => {
    mockFetch(() => ({ ok: true, status: 204, text: async () => "" }));
    await expect(apiFetch("/cases/c1")).resolves.toBeUndefined();
  });
});

describe("apiFetch errors", () => {
  test("RFC 9457 403 decodes status, code, detail, correlation id", async () => {
    mockFetch(() =>
      jsonResponse(403, {
        type: "https://civictrace.example/problems/forbidden",
        title: "Forbidden",
        status: 403,
        code: "forbidden",
        detail: "no workspace membership",
        correlationId: "corr-1",
      }),
    );
    const err = await apiFetch("/workspaces/ws1/cases").catch((e) => e);
    expect(isApiError(err)).toBe(true);
    const apiErr = err as ApiError;
    expect(apiErr.status).toBe(403);
    expect(apiErr.code).toBe("forbidden");
    expect(apiErr.detail).toBe("no workspace membership");
    expect(apiErr.correlationId).toBe("corr-1");
    expect(isForbidden(err)).toBe(true);
    expect(isUnauthorized(err)).toBe(false);
  });

  test("401 surfaces unauthorized even with a generic problem code", async () => {
    mockFetch(() => jsonResponse(401, { code: "http_error", detail: "missing bearer token" }));
    const err = await apiFetch("/cases/c1").catch((e) => e);
    expect(isUnauthorized(err)).toBe(true);
    expect(isForbidden(err)).toBe(false);
    expect((err as ApiError).detail).toBe("missing bearer token");
  });

  test("non-JSON error bodies are handled safely", async () => {
    mockFetch(() => ({ ok: false, status: 502, text: async () => "<html>Bad Gateway</html>" }));
    const err = (await apiFetch("/cases/c1").catch((e) => e)) as ApiError;
    expect(err.status).toBe(502);
    expect(err.detail).toContain("Bad Gateway");
  });

  test("network failure maps to status 0 network_error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    );
    const err = (await apiFetch("/cases/c1").catch((e) => e)) as ApiError;
    expect(err.status).toBe(0);
    expect(err.code).toBe("network_error");
    expect(err.isNetworkError).toBe(true);
  });
});

describe("apiFetch auth headers", () => {
  test("production strips every development header source", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_TEST_ISSUER", "dev");
    vi.stubEnv("NEXT_PUBLIC_TEST_SUBJECT", "admin");
    let seen: RequestInit | undefined;
    mockFetch((_url, init) => { seen = init; return jsonResponse(401, {}); });
    configureApi({ devIdentity: { issuer: "dev", subject: "admin" } });
    await expect(apiFetch("/cases/private", {
      devIdentity: { issuer: "override", subject: "admin" },
      headers: { "X-Test-Subject": "raw-admin", "x-test-issuer": "raw-dev" },
    })).rejects.toMatchObject({ status: 401 });
    expect(Object.keys(seen?.headers ?? {}).some((name) => name.toLowerCase().startsWith("x-test-"))).toBe(false);
  });

  test("production rejects fake bearer without sending it", async () => {
    vi.stubEnv("NODE_ENV", "production");
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    await expect(apiFetch("/cases/private", { token: "fake:dev:admin" })).rejects.toMatchObject({ status: 401 });
    expect(fetcher).not.toHaveBeenCalled();
  });

  test("network errors cannot echo supplied token values", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("sensitive-token-value"); }));
    const error = await apiFetch("/cases/private", { token: "sensitive-token-value" }).catch((value: unknown) => value);
    expect(String(error)).not.toContain("sensitive-token-value");
  });
  test("no identity headers by default", async () => {
    let seen: RequestInit | undefined;
    mockFetch((_url, init) => {
      seen = init;
      return jsonResponse(200, {});
    });
    await apiFetch("/cases/c1");
    const headers = seen?.headers as Record<string, string>;
    expect(headers["Authorization"] ?? null).toBeNull();
    expect(headers["x-test-issuer"] ?? null).toBeNull();
  });

  test("explicit dev identity attaches test headers", async () => {
    let seen: RequestInit | undefined;
    mockFetch((_url, init) => {
      seen = init;
      return jsonResponse(200, {});
    });
    configureApi({ devIdentity: { issuer: "test-issuer", subject: "alice" } });
    await apiFetch("/cases/c1");
    const headers = seen?.headers as Record<string, string>;
    expect(headers["x-test-issuer"]).toBe("test-issuer");
    expect(headers["x-test-subject"]).toBe("alice");
  });

  test("bearer token from callback and per-request override", async () => {
    const seen: (RequestInit | undefined)[] = [];
    mockFetch((_url, init) => {
      seen.push(init);
      return jsonResponse(200, {});
    });
    configureApi({ getBearerToken: () => "callback-token" });
    await apiFetch("/cases/c1");
    await apiFetch("/cases/c1", { token: "explicit-token" });
    expect((seen[0]?.headers as Record<string, string>)["Authorization"]).toBe(
      "Bearer callback-token",
    );
    expect((seen[1]?.headers as Record<string, string>)["Authorization"]).toBe(
      "Bearer explicit-token",
    );
  });
});
