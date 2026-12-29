# BidForge

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**App launcher** → BidForge

**Can Calder promise four-hour service at twelve hotels?** The service map covers ten. Use the partner agreement to cover Hotels 11 and 12, then export a proposal with evidence for every promise. [View the proposal editor screenshot](../docs/screens/bidforge.png).

## Try the bid

1. Open **Proposal → Service coverage**. Read requirement 4.2 in the request for proposals (RFP). The two uncovered hotels prevent approval. Try **Export** to see what still needs review.
2. Choose **Add signed agreement**. This replaces the coverage draft. If asked, choose **Replace response** to use the supplied Northline terms.
3. Check that the revised answer cites both the service map and the partner agreement. Choose **Approve response**.
4. Choose **Export**. Download the proposal as text or the compliance matrix as a CSV. The matrix pairs each requirement with Calder’s response.

**Check your result.** On a fresh bid all five responses are reviewed and the export is available. Changing a response, owner or source reopens affected reviews. Previously downloaded files stay on disk.

![BidForge checks service coverage before the reviewer can release the proposal](docs/architecture.svg)

## Add a client requirement

Choose **Add RFP addendum**. Try a single line of sample text such as “The supplier shall record attendance at every training session.” Select **Import clauses**, open the new requirement, choose evidence, write the response and save it. Check whether the evidence actually supports the promise before you approve it.

Use plain text or a searchable PDF up to 5 MB. The importer finds up to twelve unique obligations containing “must”, “shall”, “mandatory” or “required” in one addendum. Put each obligation on its own line. Check PDF line breaks against the original. Scanned images and signatures need separate verification.

## Compare commercial decisions

Open **Bid decision**. The twelve installations bring in \$14,400. Costs include 96 crew hours, freight to twelve sites, a \$440 partner allowance and a contingency reserve. Try **Model overtime** to preview how extra costs affect profit. **Apply estimate** saves the change and requires committee review.

The score measures readiness for this sample bid. It takes **80 points** to qualify. Open **How we score bids** to see the breakdown.

| What counts | Points |
| --- | --- |
| Hotels covered | Up to 35, proportional to coverage, rounded down |
| Responses approved | Up to 25, proportional to completed reviews, rounded down |
| Gross margin | One per whole percentage point, up to 25 |
| Time left after review and production | One per spare hour, up to 15 |

Missing evidence, open reviews, conflicting terms, a margin below 12% or insufficient time can still block release. Owners work in parallel. Allow two hours per open response for the busiest owner, plus four hours for production. A lead can decline a bid at any time. To authorize release, resolve every blocker and record a reason.

## Reconcile client revisions

1. In **Amendments**, choose **Register bulletin**. Bulletin 02 moves the deadline from June 12 to June 10 and increases each workshop from 60 to 90 minutes.
2. Choose **Adopt bulletin**, then **Book extended workshop**. The change adds six crew hours. Open section 4.3 to review the updated evidence and response. To keep the original terms instead, choose **Use signed clarification** at the earlier decision and review the response again.
3. On the adopted path, advance the clock by **+48h** and **+12h**. Starting at 09:00 Pacific on June 8, 2026, that puts you four hours past the June 10 deadline. Choose **Apply 48h client extension** once and check the remaining hours.
4. Clear any open responses in **Owner queue**. In **Bid decision**, choose **Authorize bid**, enter a rationale and select **Record decision**. Later edits can invalidate that decision and block a new export.

## Scope

This demo uses a simulated clock, fictional owners, local approvals and sample documents. The score cannot predict a win. The coverage rule checks only the twelve sample sites. Assignments send no notifications. **Reset demo** restores the original bid.

For developers, run `python -B -m unittest bidforge.test_product` from the repository root.
