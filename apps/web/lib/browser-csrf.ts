/** The CSRF cookie contains a request secret, never an OAuth token or session ID. */
export function browserCsrf(): string | null {
  if (typeof document === "undefined") return null;
  const values = document.cookie.split(";").map(x => x.trim()).filter(x => x.startsWith("__Host-ct_csrf="));
  if (values.length !== 1) return null;
  const token = values[0].slice("__Host-ct_csrf=".length);
  return /^[A-Za-z0-9_-]{43}$/.test(token) ? token : null;
}

export function csrfForRequest(url: string, method: string): string | null {
  if (typeof window === "undefined" || ["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase())) return null;
  const target = new URL(url, window.location.origin);
  return target.origin === window.location.origin && target.pathname.startsWith("/api/v1/") ? browserCsrf() : null;
}
