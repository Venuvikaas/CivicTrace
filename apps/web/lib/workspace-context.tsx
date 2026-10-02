"use client";

/* Workspace/case context (T1 foundation).
 *
 * There is intentionally no workspace-list endpoint on the backend
 * (available: POST /workspaces, GET /workspaces/{id}/cases), so no
 * selector can be populated from real data. The provider therefore holds
 * an explicit workspace id sourced from (in priority order):
 *   1. the ``initialWorkspaceId`` prop (server layout env seeding),
 *   2. ``localStorage`` (previously confirmed workspace),
 * and otherwise renders a setup prompt asking for a real workspace id.
 * Nothing here fabricates workspace data; a null workspace renders an
 * explicit setup state instead of silently using a fake id.
 */

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";

export const WORKSPACE_STORAGE_KEY = "civictrace.workspaceId";

interface WorkspaceState {
  workspaceId: string | null;
  setWorkspaceId: (id: string) => void;
  clearWorkspace: () => void;
}

const WorkspaceContext = createContext<WorkspaceState | null>(null);
const CaseContext = createContext<string | null>(null);

function readStoredWorkspace(): string | null {
  try {
    const stored = window.localStorage.getItem(WORKSPACE_STORAGE_KEY);
    return stored && stored.trim() ? stored : null;
  } catch {
    return null;
  }
}

export function WorkspaceProvider({
  initialWorkspaceId = null,
  children,
}: {
  initialWorkspaceId?: string | null;
  children: ReactNode;
}): React.JSX.Element {
  const [workspaceId, setWorkspaceIdState] = useState<string | null>(initialWorkspaceId);
  useEffect(() => {
    if (initialWorkspaceId) return;
    const stored = readStoredWorkspace();
    if (stored) setWorkspaceIdState(stored);
  }, [initialWorkspaceId]);

  const setWorkspaceId = useCallback((id: string) => {
    const value = id.trim();
    if (!value) return;
    try {
      window.localStorage.setItem(WORKSPACE_STORAGE_KEY, value);
    } catch {
      /* storage unavailable: keep in-memory state only */
    }
    setWorkspaceIdState(value);
  }, []);

  const clearWorkspace = useCallback(() => {
    try {
      window.localStorage.removeItem(WORKSPACE_STORAGE_KEY);
    } catch {
      /* ignore */
    }
    setWorkspaceIdState(null);
  }, []);

  return (
    <WorkspaceContext.Provider value={{ workspaceId, setWorkspaceId, clearWorkspace }}>
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceState {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used within WorkspaceProvider");
  return ctx;
}

/** Workspace id or throw: pages must not silently fall back to a fake id. */
export function useWorkspaceId(): string {
  const { workspaceId } = useWorkspace();
  if (!workspaceId) throw new Error("Workspace is not set: confirm a workspace id first.");
  return workspaceId;
}

export function CaseScope({
  caseId,
  children,
}: {
  caseId: string;
  children: ReactNode;
}): React.JSX.Element {
  return <CaseContext.Provider value={caseId}>{children}</CaseContext.Provider>;
}

export function useCaseId(): string | null {
  return useContext(CaseContext);
}

/** Workspace + case pair for case-workspace pages (both required). */
export function useCase(): { workspaceId: string; caseId: string } {
  const workspaceId = useWorkspaceId();
  const caseId = useCaseId();
  if (!caseId) throw new Error("Case is not set: render inside the case workspace layout.");
  return { workspaceId, caseId };
}

function WorkspaceSetup(): React.JSX.Element {
  const { setWorkspaceId } = useWorkspace();
  const [value, setValue] = useState("");
  return (
    <section data-testid="workspace-setup" aria-label="Workspace setup">
      <p>No workspace selected. Enter a workspace id created via the API.</p>
      <input
        aria-label="workspace id"
        placeholder="workspace id"
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      <button onClick={() => setWorkspaceId(value)} disabled={!value.trim()}>
        Use workspace
      </button>
    </section>
  );
}

export function WorkspaceBadge(): React.JSX.Element {
  const { workspaceId, clearWorkspace } = useWorkspace();
  if (!workspaceId) return <WorkspaceSetup />;
  return (
    <div data-testid="workspace-badge">
      <span>
        Workspace: <strong data-testid="workspace-id">{workspaceId}</strong>
      </span>{" "}
      <button onClick={clearWorkspace} aria-label="switch workspace">
        Switch
      </button>
    </div>
  );
}

const CASE_SECTIONS = [
  "claims",
  "sources",
  "search",
  "upload",
  "timeline",
  "reconcile",
  "challenge",
  "ai",
  "export",
] as const;

export function CaseNav(): React.JSX.Element {
  const caseId = useCaseId();
  const { workspaceId } = useWorkspace();
  if (!caseId || !workspaceId) {
    return <p data-testid="case-nav-empty">Open a case to see its workspace navigation.</p>;
  }
  return (
    <nav data-testid="case-nav" aria-label="Case sections">
      <ul>
        {CASE_SECTIONS.map((section) => (
          <li key={section}>
            <a href={`/cases/${caseId}/${section}`}>{section}</a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
