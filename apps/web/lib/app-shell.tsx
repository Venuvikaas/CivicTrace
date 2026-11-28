"use client";

/* Root navigation shell (T1 foundation): global nav, workspace identity
 * area, and the reusable case-navigation placeholder for later slices.
 */

import { usePathname } from "next/navigation";
import Link from "next/link";
import { AiAvailabilityBanner } from "./ai-availability";
import { CaseNav, WorkspaceBadge } from "./workspace-context";

const NAV_LINKS = [
  { href: "/", label: "Status" },
  { href: "/cases", label: "Cases" },
  { href: "/cases/new", label: "New case" },
  { href: "/login", label: "Account" },
] as const;

const CASE_ROUTE = /^\/cases\/([^/?#]+)(?:\/([^/?#]+))?/;

export function caseIdFromPathname(pathname: string | null | undefined): string | null {
  if (!pathname) return null;
  const match = CASE_ROUTE.exec(pathname);
  if (!match) return null;
  try {
    const id = decodeURIComponent(match[1]);
    return id && id !== "new" ? id : null;
  } catch {
    return null;
  }
}

export function caseSectionFromPathname(pathname: string | null | undefined): string | null {
  if (!pathname) return null;
  return CASE_ROUTE.exec(pathname)?.[2] ?? null;
}

export function AppShell({ children }: { children: React.ReactNode }): React.JSX.Element {
  const pathname = usePathname();
  const routeCaseId = caseIdFromPathname(pathname);
  const activeSection = caseSectionFromPathname(pathname);
  return (
    <>
      <header
        data-testid="app-header"
        className="sticky top-0 z-30 border-b border-rule/80 bg-paper/95 backdrop-blur"
      >
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-3 px-4 py-3 sm:px-6">
          <Link href="/" className="group flex items-baseline gap-2.5">
            <span className="font-display text-[1.35rem] font-semibold leading-none tracking-[-0.02em] text-ink">
              CivicTrace
            </span>
            <span className="hidden font-mono text-[0.58rem] font-semibold uppercase tracking-[0.24em] text-stamp sm:inline">
              Case ledger
            </span>
          </Link>
          <nav
            data-testid="app-nav"
            aria-label="Primary"
            className="order-3 flex w-full items-center gap-1 overflow-x-auto border-t border-rule/70 pt-2 sm:order-none sm:w-auto sm:border-0 sm:pt-0"
          >
            {NAV_LINKS.map((link) => (
              <a
                key={link.href}
                href={link.href}
                className="whitespace-nowrap rounded-sm px-2.5 py-1.5 font-mono text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-ink-soft transition-colors hover:bg-paper-deep/70 hover:text-ink"
              >
                {link.label}
              </a>
            ))}
          </nav>
          <div className="ml-auto">
            <WorkspaceBadge />
          </div>
        </div>
        <AiAvailabilityBanner />
      </header>
      <CaseNav routeCaseId={routeCaseId} activeSection={activeSection} />
      <main
        data-testid="app-main"
        className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6 lg:py-14"
      >
        {children}
      </main>
      <footer className="mx-auto w-full max-w-6xl px-4 pb-8 pt-2 sm:px-6">
        <div className="flex flex-col gap-1 border-t border-rule/70 pt-4 font-mono text-[0.6rem] uppercase tracking-[0.16em] text-ink-soft/80 sm:flex-row sm:justify-between">
          <span>CivicTrace case ledger</span>
          <span>AI proposes. Deterministic software computes. Humans decide.</span>
        </div>
      </footer>
    </>
  );
}
