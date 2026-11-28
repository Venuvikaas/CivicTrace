import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { ApiError } from "./api";
import { ApiErrorView } from "./api-state";

function problemError(status: number, code: string, detail: string): ApiError {
  return new ApiError({ status, code, detail, problem: { status, code, detail } });
}

describe("ApiErrorView", () => {
  test("proxy/server failures include actionable startup help", () => {
    render(<ApiErrorView error={problemError(500, "http_error", "Internal Server Error")} />);
    expect(screen.getByTestId("api-startup-help").textContent).toContain("local_dev.py doctor");
    expect(screen.getByRole("link", { name: "API readiness" }).getAttribute("href")).toBe("/api/v1/health/ready");
  });
  test("403 renders access denied, not a bare status", () => {
    render(<ApiErrorView error={problemError(403, "forbidden", "no workspace membership")} />);
    expect(screen.getByTestId("access-denied")).toBeDefined();
    expect(screen.getByTestId("access-denied").textContent).toContain("Access denied");
    expect(screen.queryByTestId("api-error")).toBeNull();
  });

  test("401 renders the sign-in prompt", () => {
    render(<ApiErrorView error={problemError(401, "http_error", "missing bearer token")} />);
    expect(screen.getByTestId("unauthorized")).toBeDefined();
  });

  test("network failure renders retryable state", () => {
    const err = new ApiError({
      status: 0,
      code: "network_error",
      detail: "Network request failed.",
      isNetworkError: true,
    });
    render(<ApiErrorView error={err} onRetry={() => {}} />);
    expect(screen.getByTestId("network-error")).toBeDefined();
  });
});
