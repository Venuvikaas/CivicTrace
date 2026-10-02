import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { AiAvailabilityBanner } from "./ai-availability";
import { WorkspaceProvider } from "./workspace-context";

function ok<T>(body: T): Promise<Response> {
  return Promise.resolve({
    ok: true,
    status: 200,
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response);
}

function err(status: number, code: string, detail: string): Promise<Response> {
  return Promise.resolve({
    ok: false,
    status,
    text: () => Promise.resolve(JSON.stringify({ code, detail })),
  } as Response);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AiAvailabilityBanner", () => {
  test("hidden when the operations registry loads", async () => {
    const fetchMock = vi.fn(async () => ok({ items: [{ operation: "candidate_evidence_link", model_allowlist: ["fake-assistant-v1"] }] }));
    vi.stubGlobal("fetch", fetchMock);
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <AiAvailabilityBanner />
      </WorkspaceProvider>,
    );
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByTestId("ai-unavailable-banner")).toBeNull());
  });

  test("visible with the backend reason when operations fail", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => err(403, "forbidden", "Access denied: the current principal lacks access.")),
    );
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <AiAvailabilityBanner />
      </WorkspaceProvider>,
    );
    const banner = await screen.findByTestId("ai-unavailable-banner");
    expect(banner.textContent).toContain("AI unavailable — manual workflow remains available");
    expect(banner.textContent).toContain("Access denied");
  });

  test("visible when the registry is empty", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ok({ items: [] })));
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <AiAvailabilityBanner />
      </WorkspaceProvider>,
    );
    const banner = await screen.findByTestId("ai-unavailable-banner");
    expect(banner.textContent).toContain("AI unavailable — manual workflow remains available");
    expect(banner.textContent).toContain("no AI operations");
  });

  test("renders nothing without a workspace", async () => {
    const fetchMock = vi.fn(async () => ok({ items: [] }));
    vi.stubGlobal("fetch", fetchMock);
    render(
      <WorkspaceProvider initialWorkspaceId={null}>
        <AiAvailabilityBanner />
      </WorkspaceProvider>,
    );
    expect(screen.queryByTestId("ai-unavailable-banner")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
