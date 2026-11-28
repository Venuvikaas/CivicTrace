import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import LoginPage from "./page";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
test("anonymous users can start the same-origin organization sign-in flow", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ code: "unauthorized" }, { status: 401 })));
  render(<LoginPage />);
  const button = await screen.findByRole("button", { name: "Continue to sign in" });
  expect(button.closest("form")?.getAttribute("method")).toBe("post");
  expect(button.closest("form")?.getAttribute("action")).toBe("/auth/login");
});
test("authenticated account exposes an explicit CSRF-bound sign-out form", async () => {
  vi.spyOn(document, "cookie", "get").mockReturnValue("__Host-ct_csrf=" + "a".repeat(43));
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ authenticated: true,
    user: { displayName: "Reviewer" }, expiresAt: Math.floor(Date.now() / 1000) + 120 })));
  render(<LoginPage />);
  expect(await screen.findByText("Reviewer")).toBeDefined();
  const button = screen.getByRole("button", { name: "Sign out" });
  expect(button.closest("form")?.getAttribute("action")).toBe("/auth/logout");
  expect(button.closest("form")?.querySelector("input[name=csrf]")?.getAttribute("value")).toBe("a".repeat(43));
});
test("unavailable identity never renders a working sign-in or success state", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 503 })));
  render(<LoginPage />);
  expect(await screen.findByRole("alert")).toBeDefined();
  expect(screen.queryByRole("button", { name: "Continue to sign in" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
});
