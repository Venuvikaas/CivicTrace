import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { AppShell } from "./app-shell";
import { CaseScope, WorkspaceProvider } from "./workspace-context";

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
});
