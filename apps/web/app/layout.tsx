import type { ReactNode } from "react";
import { AppShell } from "../lib/app-shell";
import { WorkspaceProvider } from "../lib/workspace-context";

export default function RootLayout({ children }: { children: ReactNode }): React.JSX.Element {
  const initialWorkspaceId = process.env.NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID ?? null;
  return (
    <html lang="en">
      <body>
        <WorkspaceProvider initialWorkspaceId={initialWorkspaceId}>
          <AppShell>{children}</AppShell>
        </WorkspaceProvider>
      </body>
    </html>
  );
}
