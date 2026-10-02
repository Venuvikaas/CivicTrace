import type { ReactNode } from "react";
import { CaseScope } from "../../../lib/workspace-context";

/* Case workspace layout: the route case id is bound into context exactly
 * once here; every page below consumes useCase() instead of re-deriving it.
 */
export default async function CaseWorkspaceLayout({
  params,
  children,
}: {
  params: Promise<{ id: string }>;
  children: ReactNode;
}): Promise<React.JSX.Element> {
  const { id } = await params;
  return <CaseScope caseId={id}>{children}</CaseScope>;
}
