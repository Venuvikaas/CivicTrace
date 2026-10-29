import { fireEvent, render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { beforeEach, describe, expect, test, vi } from "vitest";
import {
  CaseNav,
  CaseScope,
  useCase,
  useWorkspace,
  WORKSPACE_STORAGE_KEY,
  WorkspaceBadge,
  WorkspaceGate,
  WorkspaceProvider,
} from "./workspace-context";

function WorkspaceProbe() {
  const { workspaceId } = useWorkspace();
  return <p data-testid="probe">{workspaceId ?? "none"}</p>;
}

function CaseProbe() {
  const { workspaceId, caseId } = useCase();
  return (
    <p data-testid="case-probe">
      {workspaceId}/{caseId}
    </p>
  );
}

beforeEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("WorkspaceProvider", () => {
  test("server render gates workspace-dependent pages before hydration", () => {
    const html = renderToString(
      <WorkspaceProvider><WorkspaceGate><CaseProbe /></WorkspaceGate></WorkspaceProvider>,
    );
    expect(html).toContain("workspace-loading");
    expect(html).not.toContain("case-probe");
  });

  test("missing selection never mounts a dependent page", () => {
    render(
      <WorkspaceProvider>
        <WorkspaceBadge />
        <WorkspaceGate><CaseScope caseId="case-7"><CaseProbe /></CaseScope></WorkspaceGate>
      </WorkspaceProvider>,
    );
    expect(screen.getByTestId("workspace-required")).toBeDefined();
    expect(screen.queryByTestId("case-probe")).toBeNull();
    fireEvent.change(screen.getByLabelText("workspace id"), { target: { value: "   " } });
    fireEvent.click(screen.getByText("Use workspace"));
    expect(screen.queryByTestId("case-probe")).toBeNull();
  });

  test("storage-only navigation and refresh mount safely after hydration", () => {
    window.localStorage.setItem(WORKSPACE_STORAGE_KEY, "ws-stored");
    const tree = (
      <WorkspaceProvider>
        <WorkspaceGate><CaseScope caseId="case-7"><CaseProbe /></CaseScope></WorkspaceGate>
      </WorkspaceProvider>
    );
    const first = render(tree);
    expect(screen.getByTestId("case-probe").textContent).toBe("ws-stored/case-7");
    first.unmount();
    render(tree);
    expect(screen.getByTestId("case-probe").textContent).toBe("ws-stored/case-7");
  });

  test("switch unmounts the old page and persists replacement across refresh", () => {
    const tree = (
      <WorkspaceProvider initialWorkspaceId="ws-seed">
        <WorkspaceBadge />
        <WorkspaceGate><CaseScope caseId="case-7"><CaseProbe /></CaseScope></WorkspaceGate>
      </WorkspaceProvider>
    );
    const first = render(tree);
    fireEvent.click(screen.getByRole("button", { name: "switch workspace" }));
    expect(screen.queryByTestId("case-probe")).toBeNull();
    fireEvent.change(screen.getByLabelText("workspace id"), { target: { value: " ws-replacement " } });
    fireEvent.click(screen.getByText("Use workspace"));
    expect(screen.getByTestId("case-probe").textContent).toBe("ws-replacement/case-7");
    first.unmount();
    render(tree);
    expect(screen.getByTestId("case-probe").textContent).toBe("ws-replacement/case-7");
  });

  test("renders setup prompt when no workspace is set", () => {
    render(
      <WorkspaceProvider>
        <WorkspaceBadge />
        <WorkspaceProbe />
      </WorkspaceProvider>,
    );
    expect(screen.getByTestId("workspace-setup")).toBeDefined();
    expect(screen.getByTestId("probe").textContent).toBe("none");
  });

  test("confirmed workspace shows badge and persists to storage", async () => {
    render(
      <WorkspaceProvider>
        <WorkspaceBadge />
        <WorkspaceProbe />
      </WorkspaceProvider>,
    );
    fireEvent.change(screen.getByLabelText("workspace id"), { target: { value: "ws-9" } });
    fireEvent.click(screen.getByText("Use workspace"));
    expect(await screen.findByTestId("workspace-id")).toBeDefined();
    expect(screen.getByTestId("workspace-id").textContent).toBe("ws-9");
    expect(window.localStorage.getItem(WORKSPACE_STORAGE_KEY)).toBe("ws-9");
  });

  test("initialWorkspaceId seeds context without prompting", () => {
    render(
      <WorkspaceProvider initialWorkspaceId="ws-seed">
        <WorkspaceBadge />
        <WorkspaceProbe />
      </WorkspaceProvider>,
    );
    expect(screen.getByTestId("workspace-id").textContent).toBe("ws-seed");
    expect(screen.queryByTestId("workspace-setup")).toBeNull();
  });

  test("stored workspace hydrates on mount", async () => {
    window.localStorage.setItem(WORKSPACE_STORAGE_KEY, "ws-stored");
    render(
      <WorkspaceProvider>
        <WorkspaceBadge />
        <WorkspaceProbe />
      </WorkspaceProvider>,
    );
    expect(await screen.findByTestId("workspace-id")).toBeDefined();
    expect(screen.getByTestId("workspace-id").textContent).toBe("ws-stored");
  });

  test("useWorkspace outside the provider throws", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<WorkspaceProbe />)).toThrow(/WorkspaceProvider/);
    spy.mockRestore();
  });
});

describe("CaseScope", () => {
  test("case id is provided once and consumed with the workspace", () => {
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <WorkspaceGate>
          <CaseScope caseId="case-7">
            <CaseNav />
            <CaseProbe />
          </CaseScope>
        </WorkspaceGate>
      </WorkspaceProvider>,
    );
    expect(screen.getByTestId("case-probe").textContent).toBe("ws-1/case-7");
    expect(screen.getByTestId("case-nav")).toBeDefined();
  });

  test("missing case renders the nav placeholder, not section links", () => {
    render(
      <WorkspaceProvider initialWorkspaceId="ws-1">
        <CaseNav />
        <WorkspaceProbe />
      </WorkspaceProvider>,
    );
    expect(screen.getByTestId("case-nav-empty")).toBeDefined();
    expect(screen.queryByTestId("case-nav")).toBeNull();
  });
});
