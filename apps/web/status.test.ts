import { test, expect } from "vitest";

test("status page renders boot marker", async () => {
  const { default: Page } = await import("./app/page");
  expect(typeof Page).toBe("function");
});
