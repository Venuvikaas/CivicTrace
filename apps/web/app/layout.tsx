import type { ReactNode } from "react";
import type { Metadata } from "next";
import { AppShell } from "../lib/app-shell";
import { WorkspaceProvider } from "../lib/workspace-context";
import "./globals.css";

export const metadata: Metadata = {
  title: "CivicTrace Case Ledger",
  description: "Evidence-backed case work with explicit provenance and human review.",
};

export default function RootLayout({ children }: { children: ReactNode }): React.JSX.Element {
  const initialWorkspaceId = process.env.NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID ?? null;
  return (
    <html lang="en">
      <body className="min-h-screen">
        <WorkspaceProvider initialWorkspaceId={initialWorkspaceId}>
          <AppShell>{children}</AppShell>
        </WorkspaceProvider>
      </body>
    </html>
  );
}
