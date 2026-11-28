/* Shared same-origin API client (T1 foundation).
 *
 * Browser requests target the same-origin `/api/v1` path so they flow
 * through the Next API transport route instead of hitting the backend directly
 * (no backend CORS change required). Server components may pass an explicit
 * `baseUrl` or rely on `NEXT_PUBLIC_API_BASE_URL`.
 *
 * Authentication reuses the existing backend contract only:
 * - `Authorization: Bearer <token>` (real OIDC JWT, or the documented
 *   `fake:<issuer>:<subject>` form when the backend runs in fake mode).
 *   Tokens are never hardcoded: callers supply `token` per request or a
 *   `getBearerToken` callback via `configureApi`.
 * - `x-test-issuer` / `x-test-subject` dev/test headers are attached
 *   only when explicitly configured (config, per-request option, or the
 *   `NEXT_PUBLIC_TEST_ISSUER` / `NEXT_PUBLIC_TEST_SUBJECT` pair).
 *
 * Error responses follow RFC 9457 Problem Details
 * (`{type, title, status, code, detail, correlationId, errors?}`) and are
 * decoded into `ApiError`, which always exposes `status` and the
 * problem details to callers. Non-JSON and network failures are mapped to
 * the same error type so pages never duplicate fetch/error logic.
 */

import { csrfForRequest } from "./browser-csrf";

export interface ProblemDetails {
  type?: string;
  title?: string;
  status?: number;
  code?: string;
  detail?: string;
  correlationId?: string;
  errors?: unknown;
  [key: string]: unknown;
}

export interface DevIdentity {
  issuer: string;
  subject: string;
}

export type HttpMethod = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

export interface ApiRequestOptions extends Omit<RequestInit, "method" | "body" | "headers"> {
  method?: HttpMethod | string;
  /** JSON-serializable value, or raw BodyInit (File/Blob/ArrayBuffer/...) passthrough. */
  body?: unknown;
  headers?: Record<string, string>;
  /** Bearer token for this request (overrides ``getBearerToken``). */
  token?: string | null;
  /** Dev/test identity for this request (overrides global config). */
  devIdentity?: DevIdentity | null;
  /** Base URL override (server components / tests). */
  baseUrl?: string;
  /** Return the raw ArrayBuffer (binary downloads) instead of decoded JSON. */
  raw?: "arrayBuffer";
}

export interface ApiConfig {
  baseUrl?: string;
  getBearerToken?: () => string | null | undefined | Promise<string | null | undefined>;
  devIdentity?: DevIdentity | null;
}

const DEFAULT_SAME_ORIGIN_BASE = "/api/v1";
const FALLBACK_SERVER_BASE = "http://127.0.0.1:8000/api/v1";

let activeConfig: ApiConfig = {};

export function configureApi(next: ApiConfig): void {
  activeConfig = { ...activeConfig, ...next };
}

export function resetApiConfig(): void {
  activeConfig = {};
}

export function getApiConfig(): ApiConfig {
  return { ...activeConfig };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;
  readonly correlationId?: string;
  readonly problem?: ProblemDetails;
  readonly isNetworkError: boolean;

  constructor(args: {
    status: number;
    code: string;
    detail: string;
    correlationId?: string;
    problem?: ProblemDetails;
    isNetworkError?: boolean;
  }) {
    super(args.detail);
    this.name = "ApiError";
    this.status = args.status;
    this.code = args.code;
    this.detail = args.detail;
    this.correlationId = args.correlationId;
    this.problem = args.problem;
    this.isNetworkError = args.isNetworkError ?? false;
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

/** 401: the caller is unauthenticated (missing/invalid credentials). */
export function isUnauthorized(error: unknown): boolean {
  return isApiError(error) && error.status === 401;
}

/** 403: the caller is authenticated but denied (no membership/capability). */
export function isForbidden(error: unknown): boolean {
  return isApiError(error) && error.status === 403;
}

function resolveBaseUrl(explicit?: string): string {
  const trim = (value: string): string => value.replace(/\/+$/, "");
  if (explicit) return trim(explicit);
  if (activeConfig.baseUrl) return trim(activeConfig.baseUrl);
  if (typeof window !== "undefined") return DEFAULT_SAME_ORIGIN_BASE;
  return trim(process.env.NEXT_PUBLIC_API_BASE_URL ?? FALLBACK_SERVER_BASE);
}

function joinUrl(base: string, path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  // Paths already shaped as /api/v1/... stay origin-relative so the
  // backend-issued upload_url (/api/v1/...) is never double-prefixed.
  if (path === "/api/v1" || path.startsWith("/api/v1/")) {
    if (base.startsWith("/")) return path;
    const origin = base.replace(/\/api\/v1\/?$/, "").replace(/\/+$/, "");
    return `${origin}${path}`;
  }
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${base}${suffix}`;
}

function resolveDevIdentity(explicit?: DevIdentity | null): DevIdentity | null {
  if (process.env.NODE_ENV === "production") return null;
  if (explicit !== undefined) return explicit;
  if (activeConfig.devIdentity !== undefined) return activeConfig.devIdentity;
  const issuer =
    typeof process !== "undefined" ? process.env.NEXT_PUBLIC_TEST_ISSUER : undefined;
  const subject =
    typeof process !== "undefined" ? process.env.NEXT_PUBLIC_TEST_SUBJECT : undefined;
  if (issuer && subject) return { issuer, subject };
  return null;
}

function isRawBody(value: unknown): value is BodyInit {
  if (typeof value === "string") return true;
  if (value instanceof URLSearchParams) return true;
  if (typeof FormData !== "undefined" && value instanceof FormData) return true;
  if (typeof Blob !== "undefined" && value instanceof Blob) return true;
  if (value instanceof ArrayBuffer) return true;
  if (typeof ArrayBuffer !== "undefined" && ArrayBuffer.isView(value)) return true;
  return false;
}

function toApiError(status: number, data: unknown): ApiError {
  const problem =
    typeof data === "object" && data !== null ? (data as ProblemDetails) : undefined;
  const code =
    typeof problem?.code === "string" && problem.code
      ? problem.code
      : status === 401
        ? "unauthorized"
        : status === 403
          ? "forbidden"
          : "http_error";
  const detail =
    typeof problem?.detail === "string" && problem.detail
      ? problem.detail
      : status === 401
        ? "Authentication is required."
        : status === 403
          ? "Access denied: the current principal lacks access."
          : typeof data === "string" && data
            ? data.slice(0, 500)
            : `Request failed with status ${status}.`;
  return new ApiError({
    status,
    code,
    detail,
    correlationId: typeof problem?.correlationId === "string" ? problem.correlationId : undefined,
    problem,
  });
}

/**
 * Perform an API request and return the decoded JSON body.
 *
 * Throws :class:`ApiError` for HTTP errors (with RFC 9457 details), malformed
 * error payloads, and network failures. ``204``/empty responses resolve to
 * ``undefined``.
 */
export async function apiFetch<T = unknown>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const { method = "GET", body, headers = {}, token, devIdentity, baseUrl, raw, ...rest } = options;
  const url = joinUrl(resolveBaseUrl(baseUrl), path);

  const finalHeaders: Record<string, string> = { ...headers };
  const csrf = csrfForRequest(url, method);
  if (csrf) finalHeaders["x-civictrace-csrf"] = csrf;
  let finalBody: BodyInit | undefined;
  if (body !== undefined) {
    if (isRawBody(body)) {
      finalBody = body;
    } else {
      finalHeaders["Content-Type"] = finalHeaders["Content-Type"] ?? "application/json";
      finalBody = JSON.stringify(body);
    }
  }

  const bearer = token ?? (activeConfig.getBearerToken ? await activeConfig.getBearerToken() : null);
  if (bearer) finalHeaders["Authorization"] = `Bearer ${bearer}`;

  const identity = resolveDevIdentity(devIdentity);
  if (identity?.issuer && identity?.subject) {
    finalHeaders["x-test-issuer"] = identity.issuer;
    finalHeaders["x-test-subject"] = identity.subject;
  }
  if (process.env.NODE_ENV === "production") {
    for (const key of Object.keys(finalHeaders)) {
      const name = key.toLowerCase();
      if (name === "x-test-issuer" || name === "x-test-subject") delete finalHeaders[key];
      if (name === "authorization" && /^Bearer\s+fake:/i.test(finalHeaders[key])) {
        throw new ApiError({ status: 401, code: "unauthorized", detail: "Development authentication is disabled." });
      }
    }
  }

  let response: Response;
  try {
    response = await fetch(url, { ...rest, method, headers: finalHeaders, body: finalBody });
  } catch {
    throw new ApiError({
      status: 0,
      code: "network_error",
      detail: "Network request failed.",
      isNetworkError: true,
    });
  }

  if (raw === "arrayBuffer") {
    const buffer = await response.arrayBuffer().catch(() => new ArrayBuffer(0));
    if (!response.ok) {
      let data: unknown = null;
      try {
        data = JSON.parse(new TextDecoder().decode(buffer));
      } catch {
        data = null;
      }
      throw toApiError(response.status, data);
    }
    return buffer as T;
  }

  const text = await response.text().catch(() => "");
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  } else {
    data = undefined;
  }

  if (!response.ok) throw toApiError(response.status, data);
  return data as T;
}
