# BidForge

Review Calder Coffee’s proposal to install espresso machines at twelve Meridian hotels. The service map covers ten sites. Two require a signed partner agreement.

![BidForge coverage checks and approval flow](docs/architecture.svg)

## Try the bid

1. Open **Service coverage**. Check §4.2 against the service map. Export stays blocked while any response needs review.
2. Choose **Add signed agreement**. This attaches the synthetic Northline agreement and replaces the coverage draft. Inspect both citations, then choose **Approve response**.
3. Choose **Export** to save a plain-text proposal or a CSV compliance matrix. Changing an owner, revising a response or removing evidence reopens affected reviews. Already downloaded copies stay on disk.
4. Use **Add RFP addendum** to try synthetic plain text or a simple text PDF up to 5 MB. For example, use “The supplier shall record attendance at every training session.” Select supporting evidence, write the response, save and review.

## Compare commercial decisions

Open **Bid decision**. The proposal covers $14,400 in installation services. The base estimate includes 96 crew hours, freight for twelve sites, a $440 allowance for two partner locations and contingency. **Model overtime** previews a change in the browser. **Apply estimate** saves it and requires committee review. A lead can record a no-bid decision at any time. Authorizing release requires clearing all blockers and recording a rationale.

The score gives up to 35 points for covered hotels and 25 for approved responses, both proportional and rounded down. Each full percentage point of gross margin adds one point up to 25. Each hour left after review and production adds one point up to 15. The threshold is 80. A margin below 12%, missing evidence, open reviews, unresolved terms or insufficient time block release regardless of the total. Each owner needs two hours per open response. Reviews run in parallel, then production takes four hours.

## Reconcile client revisions

1. In **Amendments**, register Bulletin 02. Its 90-minute session and June 10 cutoff conflict with the June 12 response window and the standard 60-minute training plan.
2. Adopt the signed revision to retire the old plan, add six crew hours and reopen §4.3. Attach the workshop order and review its evidence. Alternatively, apply signed clarification C-12 to retain the original terms with fresh owner review.
3. Advance the simulated Pacific clock by 48 hours and then 12 hours. Under the adopted bulletin the deadline has passed. Apply the signed 48-hour extension once, then check the revised score and remaining hours.
4. Clear outstanding responses in the owner queue. Record a lead decision under **Bid decision**. Edits invalidate the export and any saved lead decision.

The demo starts at 09:00 Pacific on June 8, 2026. Actions update a case clock independently of real time. Record names, committee roles and all signed source documents are synthetic. The score illustrates the sample team's policy and does not predict win probability.

## Scope

The parser selects up to twelve unique obligations containing “must”, “shall”, “mandatory” or “required” from one addendum. Use one obligation per line. Check imported clauses against the original, especially when PDF lines wrap. This workflow has no OCR or signature verification. The built-in coverage rule checks the twelve fixture sites. Reviewers decide whether written answers and selected citations truly support each claim. Assignments are local and send no notifications. Reset restores the sample bid.

Run the product tests from this directory with `python -B -m unittest test_product`.
