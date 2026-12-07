# Compare two processed PDFs

Open a case, upload a schedule or permit and an invoice, and process both.
Select **Compare processed PDFs** on the processing result or **compare** in the
case navigation. Choose each PDF's role and compare quantities.

Each candidate shows the difference, the two original source pages and the
quantity selected from each region. Open the source review to see the region
highlighted on the PDF. A reviewer can record an exact value verification.
A case lead or admin with both source-write and review access can correct
the selected quantity and give a reason. The correction preserves
the surrounding passage, creates a reviewed annotation, and refreshes the
comparison. The original PDF is retained.

When the workspace has the quantity-variance claim template, **Save as draft
claim** records the candidate and both proposed evidence links in one
transaction. The draft still follows the existing evidence, control, tolerance
and review workflow. A comparison assigns no controlling source or tolerance.

The comparison runs locally on the existing extracted text. It compares
unambiguous shared item references, or one explicitly labeled permitted
quantity and one explicitly labeled invoiced quantity. Both values must use
the same supported unit. It skips ambiguous rows and quantities whose value
and unit are split across different regions. An empty comparison means the
matching rules found no eligible difference in the extracted text.

The demo workspace already has the quantity-variance template. In another
workspace, a workspace administrator configures the template before users can
save drafts. Preview and value review are available independently of the
template.

The local browser acceptance run used the strict rootless processor. It uploaded
two new fixture PDFs, found the 60 m difference, opened both highlighted page
regions, recorded two value verifications, and checked both links on the draft.
The API tests cover accepted corrections and rejection of stale previews and
changed drafts.
