"use client";

/* Root navigation shell (T1 foundation): global nav, workspace identity
 * area, and the reusable case-navigation placeholder for later slices.
 */

import { AiAvailabilityBanner } from "./ai-availability";
import { CaseNav, WorkspaceBadge } from "./workspace-context";

export function AppShell({ children }: { children: React.ReactNode }): React.JSX.Element {
  return (
    <>
      <header data-testid="app-header">
        <AiAvailabilityBanner />
        <nav data-testid="app-nav" aria-label="Primary">
          <a href="/">Status</a> <a href="/cases">Cases</a> <a href="/cases/new">New case</a>
        </nav>
        <WorkspaceBadge />
      </header>
      <CaseNav />
      <main data-testid="app-main">{children}</main>
    </>
  );
}
