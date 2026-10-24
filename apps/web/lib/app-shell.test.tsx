import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { AppShell } from "./app-shell";
import { CaseScope, WorkspaceProvider } from "./workspace-context";

const navigation = vi.hoisted(() => ({ pathname: "/" }));

vi.mock("next/navigation", () => ({
  usePathname: () => navigation.pathname,
}));

beforeEach(() => {
  navigation.pathname = "/";
});

describe("AppShell", () => {
  test("renders nav, workspace identity, case placeholder, and content", () => {
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <AppShell>
          <p data-testid="child">hello</p>
        </AppShell>
      </WorkspaceProvider>,
    );
    expect(screen.getByTestId("app-header")).toBeDefined();
    const nav = screen.getByTestId("app-nav");
    expect(nav.textContent).toContain("Cases");
    expect(nav.textContent).toContain("New case");
    expect(screen.getByTestId("workspace-id").textContent).toBe("ws-1");
    expect(screen.getByTestId("case-nav-empty")).toBeDefined();
    expect(screen.getByTestId("child").textContent).toBe("hello");
  });

  test("renders case navigation once inside a case scope", () => {
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <CaseScope caseId="case-7">
          <AppShell>
            <p>child</p>
          </AppShell>
        </CaseScope>
      </WorkspaceProvider>,
    );
    const nav = screen.getByTestId("case-nav");
    expect(nav.textContent).toContain("claims");
    expect(nav.textContent).toContain("export");
  });

  test("direct case routes resolve the active case and section from the pathname", () => {
    navigation.pathname = "/cases/case-42/claims/claim-1";
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <AppShell>
          <p>child</p>
        </AppShell>
      </WorkspaceProvider>,
    );
    expect(screen.queryByTestId("case-nav-empty")).toBeNull();
    const nav = screen.getByTestId("case-nav");
    expect(within(nav).getByRole("link", { name: "claims" }).getAttribute("href")).toBe(
      "/cases/case-42/claims",
    );
    expect(
      within(nav).getByRole("link", { name: "claims" }).getAttribute("aria-current"),
    ).toBe("page");
    expect(
      within(nav).getByRole("link", { name: "sources" }).getAttribute("aria-current"),
    ).toBeNull();
  });

  test("new-case route does not invent a case navigation context", () => {
    navigation.pathname = "/cases/new";
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <AppShell>
          <p>child</p>
        </AppShell>
      </WorkspaceProvider>,
    );
    expect(screen.getByTestId("case-nav-empty")).toBeDefined();
    expect(screen.queryByTestId("case-nav")).toBeNull();
  });
});
