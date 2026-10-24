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
    <section
      data-testid="workspace-setup"
      aria-label="Workspace setup"
      className="w-full max-w-md rounded-sm border border-dashed border-rule bg-paper/70 p-3"
    >
      <p className="text-xs leading-5 text-ink-soft">
        No workspace selected. Enter a workspace id created via the API.
      </p>
      <div className="mt-2 flex items-center gap-2">
        <input
          aria-label="workspace id"
          placeholder="workspace id"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          className="min-w-0 flex-1 rounded-sm border border-rule bg-paper px-2.5 py-1.5 font-mono text-xs text-ink placeholder:text-ink-soft/60"
        />
        <button
          onClick={() => setWorkspaceId(value)}
          disabled={!value.trim()}
          className="rounded-sm border border-accent bg-accent px-3 py-1.5 font-mono text-[0.6rem] font-semibold uppercase tracking-[0.14em] text-paper transition-colors hover:bg-accent-strong disabled:cursor-not-allowed disabled:opacity-50"
        >
          Use workspace
        </button>
      </div>
    </section>
  );
}

export function WorkspaceBadge(): React.JSX.Element {
  const { workspaceId, clearWorkspace } = useWorkspace();
  if (!workspaceId) return <WorkspaceSetup />;
  return (
    <div
      data-testid="workspace-badge"
      className="flex items-center gap-2.5 rounded-sm border border-rule bg-paper/70 px-3 py-1.5"
    >
      <span className="font-mono text-[0.6rem] uppercase tracking-[0.16em] text-ink-soft">
        Workspace:
      </span>
      <strong
        data-testid="workspace-id"
        className="max-w-[14rem] truncate font-mono text-[0.7rem] font-semibold text-ink"
      >
        {workspaceId}
      </strong>
      <button
        onClick={clearWorkspace}
        aria-label="switch workspace"
        className="ml-0.5 border-l border-rule pl-2.5 font-mono text-[0.6rem] uppercase tracking-[0.14em] text-ink-soft transition-colors hover:text-accent"
      >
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

export function CaseNav({
  routeCaseId = null,
  activeSection = null,
}: {
  routeCaseId?: string | null;
  activeSection?: string | null;
} = {}): React.JSX.Element {
  const scopedCaseId = useCaseId();
  const caseId = scopedCaseId ?? routeCaseId;
  const { workspaceId } = useWorkspace();
  if (!caseId || !workspaceId) {
    return (
      <div className="border-b border-rule/60 bg-paper-deep/30">
        <p
          data-testid="case-nav-empty"
          className="mx-auto max-w-6xl px-4 py-2 font-mono text-[0.6rem] uppercase tracking-[0.16em] text-ink-soft sm:px-6"
        >
          Open a case to see its workspace navigation.
        </p>
      </div>
    );
  }
  return (
    <div className="border-b border-rule/60 bg-paper-deep/30">
      <nav
        data-testid="case-nav"
        aria-label="Case sections"
        className="mx-auto flex max-w-6xl flex-wrap items-center gap-1 px-4 py-2 sm:px-6"
      >
        {CASE_SECTIONS.map((section) => {
          const active = section === activeSection;
          return (
            <a
              key={section}
              href={`/cases/${caseId}/${section}`}
              aria-current={active ? "page" : undefined}
              className={`whitespace-nowrap rounded-sm px-2 py-1 font-mono text-[0.6rem] uppercase tracking-[0.14em] transition-colors ${
                active
                  ? "bg-paper text-accent"
                  : "text-ink-soft hover:bg-paper/80 hover:text-accent"
              }`}
            >
              {section}
            </a>
          );
        })}
      </nav>
    </div>
  );
}
