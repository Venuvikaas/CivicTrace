import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { RecipeEvidenceReview } from "./RecipeEvidenceReview";
import { apiFetch } from "../../lib/api";

vi.mock("../../lib/api", () => ({ apiFetch: vi.fn() }));

test("requests typed evidence within the open case and displays source readback", async () => {
  vi.mocked(apiFetch).mockResolvedValue({
    fields: [{
      status: "found",
      citations: [{ handle: "proof", text: "$812.50", page: 2, box: [1, 2, 3, 4] }],
    }],
    assisted: [],
    unavailable_selections: [],
  });

  render(<RecipeEvidenceReview ws="workspace" caseId="case" versionId="version" />);
  fireEvent.click(screen.getByText("Find reconciliation evidence"));
  fireEvent.change(screen.getByLabelText("Page"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("Printed field or column label"), { target: { value: "Total cost" } });
  fireEvent.change(screen.getByLabelText(/Printed row and group/), { target: { value: "Road base\nSable Civil" } });
  fireEvent.click(screen.getByRole("button", { name: "Find evidence" }));
  expect(await screen.findByText("$812.50")).toBeDefined();
  expect(apiFetch).toHaveBeenCalledWith(
    "/sources/versions/version/recipe-evidence?workspace_id=workspace&case_id=case",
    expect.objectContaining({
      method: "POST",
      body: {
        form: "bid_tabulation",
        selections: [{ page: 2 }],
        fields: [{ id: "field", kind: "amount", selection: 0, printed_label: "Total cost", context_labels: ["Road base", "Sable Civil"] }],
      },
    }),
  );
});
