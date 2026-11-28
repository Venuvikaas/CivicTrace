import { afterEach, expect, test } from "vitest";
import { browserCsrf, csrfForRequest } from "./browser-csrf";

afterEach(() => { document.cookie = "__Host-ct_csrf=; Path=/; Max-Age=0; Secure"; });
test("a browser CSRF secret is attached only to same-origin unsafe API calls", () => {
  // jsdom's test origin is HTTP; use a plain cookie name injection through the
  // document getter to model a Secure cookie delivered by the HTTPS application.
  const original = Object.getOwnPropertyDescriptor(document, "cookie");
  Object.defineProperty(document, "cookie", { configurable: true, value: "__Host-ct_csrf=" + "a".repeat(43) });
  try {
    expect(browserCsrf()).toBe("a".repeat(43));
    expect(csrfForRequest("/api/v1/cases", "POST")).toBe("a".repeat(43));
    expect(csrfForRequest("/api/v1/cases", "GET")).toBeNull();
    expect(csrfForRequest("https://attacker.test/api/v1/cases", "POST")).toBeNull();
    expect(csrfForRequest("/unrelated", "POST")).toBeNull();
  } finally {
    if (original) Object.defineProperty(document, "cookie", original);
    else Reflect.deleteProperty(document, "cookie");
  }
});
