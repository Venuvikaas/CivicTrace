import type { ReactNode } from "react";
import { WorkspaceGate } from "../../lib/workspace-context";

export default function CasesLayout({ children }: { children: ReactNode }): React.JSX.Element {
  return <WorkspaceGate>{children}</WorkspaceGate>;
}
