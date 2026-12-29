# RevenueGuard

Open [Investigations](http://127.0.0.1:48850/revenueguard/investigate.html) to audit a set of files, or try the [hotel ledger](#hotel-ledger-demo) to post a correction and reconcile receipts using the original sample records.

## Investigate a batch of files

An investigation covers a complete snapshot of one billing period. Start with synthetic or de-identified records. Include all relevant orders, amendments, invoices, credits and receipts. A missing invoice file can make an already billed order look unbilled. Check the scope before signing off.

1. Select **Load sample** or drop a batch of files onto the page. Download the sample files to inspect or change them. The six Northline orders and their activity are the same in both modes.
2. Choose the analysis method. **Rules only** uses structured records with zero model calls. Selecting a model switches the intact sample to a text agreement. A contract analyst extracts terms with verbatim evidence. A second call checks decisions for contradictions. Structured-only model runs use the second call. If all orders are already on hold, the reviewer has no decisions to check.
3. Select **Run investigation**. The engine groups order references, checks sign-off and calculates each residual in integer cents. Review the evidence for each proposed amount. Use the status filter to inspect holds first.
4. **Dismiss finding** excludes an item with a reason. **Restore finding** returns it to its original status. A controller can approve a positive proposal after all holds and source warnings have been addressed. **Export CSV** includes decisions, amounts, sources, model information and the latest review note.
5. To add a new invoice or revise an agreement, use **Replace evidence** with the entire updated batch. The previous revision remains readable in **Review log**. The new calculation requires fresh approval. A stale browser tab cannot approve an older proposal.

### Check the sample

| Order | Evidence | Correction |
| --- | --- | ---: |
| NL-101 | Accepted at the contract rate | USD 1,450.50 |
| NL-102 | Already invoiced in full, USD 600 received | USD 0 |
| NL-103 | Signed amendment AM-10 waives the fee | USD 0 |
| NL-104 | Approved credit of USD 150.25 | USD 1,300.25 |
| NL-105 | Acceptance declined | USD 0 |
| NL-106 | USD 500 already invoiced under the reference nl106 | USD 950.50 |

The correction totals **USD 3,701.25**. There is also **USD 1,350.50** outstanding on existing invoices. A receipt settles an invoice and never reduces a correction a second time. Invoice balances exclude orders on hold or dismissed from this review.

### Prepare evidence

Use values-only Excel sheets or UTF-8 CSV with one header row. Use the [orders](sample/orders.csv), [activity](sample/activity.csv) and either the [structured agreement](sample/agreement.csv) or [text agreement](sample/agreement.txt) as templates. Use only one representation of each transaction. Additional and ambiguous columns need to be removed or renamed before upload.

```csv
kind,order,customer,amount,accepted,reference
contract,,Alpine Haus,495.02,,AG-4
work,Q-109,Alpine Haus,,yes,
invoice,Q109,,95.50,,IN-7
credit,Q-109,,4.09,yes,CM-65
receipt,Q-109,,80.00,,PAY-7
```

| Field | Meaning |
| --- | --- |
| kind | work, contract, invoice, credit, waiver or receipt. A single-purpose sheet may use recognizable headers such as work_order, rate_usd and signed. |
| order | Work order ID. A customer-wide contract can omit it. Use text cells to preserve leading zeros. |
| customer | Name or account. Use the same value in orders and customer-wide agreements. |
| amount | Nonnegative USD with up to two decimal places. Alternatively, name the column amount_cents and supply whole cents. A work order may inherit its rate from a contract. |
| accepted | yes or no for work acceptance, credit approval or a signed waiver. Blank means unknown. |
| reference | A distinct transaction ID for every invoice, credit and receipt. |

Order matching ignores case, spaces, periods, underscores and hyphens. Conflicting customers, ambiguous zero padding, repeated references, unsigned waivers, partial waivers, conflicting rates and receipts exceeding invoices require review. The engine assumes one fee per work order. It does not calculate tax, perform currency conversion or assign a payment across unrelated orders.

Models can read UTF-8 text, Markdown, Word document bodies and searchable PDFs up to 80 pages. Resolve tracked changes and run OCR on scans first. A model can flag a charge, but only the rules compute the amount and only a person can authorize a proposal. Review the quoted clauses. Valid quotations alone cannot establish that the model identified every condition.

Each upload accepts up to 16 files, 4 MiB per file, 8 MiB total, 1,000 structured records and 120,000 text characters. A model call accepts 32,000 serialized input characters including evidence. Split large investigations by customer. An incomplete or invalid model result stops the run. There is no automatic switch to rules.

**Watch a folder** uses a supported browser's read-only directory picker. Choose a dedicated folder, review its top-level files and start monitoring with rules or a local model. Two consecutive five-second checks must see the same changed contents before a new draft runs. Keep the page open. Turning off monitoring, approving, navigating away, removing a file or encountering an error ends the watch. Browser scheduling can delay checks. Each model run uses the configured quota.

The browser session or signed-in account owns the investigation. PostgreSQL retains the decision history, file names, content fingerprints, normalized evidence, extracted excerpts and review notes. Raw file uploads are processed in memory. Model calls send evidence to the selected provider. Remote runs require confirmation and cannot watch folders. Neither the demo ledger nor connected rollout receives a posting from this page.

## Test ten investigations

1. [Download the test pack](test_cases/RevenueGuard-100.zip?raw=true), unzip it and open **Start here.html** in a browser. It contains 100 fictional documents for 100 orders. Keep **Answer keys** separate from the upload.
2. Choose a customer and upload all ten files in that customer's **Evidence** folder together. Cases 01–03 use **Rules only**. Start with Pinegate Grocers, where six proposed corrections total USD 4,504.28.
3. For cases 04–10, choose a local model to read the PDF, Word, Markdown and text evidence. If the model misquotes an identifier, the investigation stops. To check the arithmetic separately, use **Run this case without a model** in the guide and follow its file selection instructions.
4. Select **Export CSV** before dismissing or approving any rows. In the guide, select the same customer and **Check exported CSV**. The comparison runs locally and flags missing orders, unexpected orders, status changes and differences down to a cent.

Run the automated check from the repository root with `python -B -m unittest revenueguard.test_cases -v`. It reads the ZIP directly, simulates the model replies with [quoted terms](test_cases/terms.json) and an empty challenge list, then verifies the citations and compares each calculated decision with its answer key. The expected 42 proposals total USD 39,199.79. This checks the importer and decision logic. Measure live model performance separately using the original evidence.

## Compare investigation methods

Run from the repository root. The [development set](benchmark_data) contains 27 labeled synthetic orders from three source files. It tests matching, credit arithmetic and exceptions. It has no independent business review. For a meaningful evaluation, freeze the code and use separate orders labeled by a reviewer who has not seen the predictions.

```sh
python -B -m revenueguard.benchmark
python -B -m revenueguard.benchmark --model lmstudio --baselines --json
python -B -m revenueguard.benchmark path/to/batch --predictions alternative=path/to/predictions.csv
```

The first command runs offline. The second requires a [configured local model](../README.md#using-a-language-model). It runs Calder's reviewer and two additional methods. One sees the complete structured evidence for each order. The other receives up to five BM25 matches per order. The two baselines together make up to 54 additional local calls on the supplied batch. This test measures decisions on structured inputs. It does not test contract extraction.

Each baseline answers one order at a time. Invalid responses count as missing predictions in the exact-match score and appear in the report with the affected order ID. A provider failure stops that method. The main investigation always stops on an invalid model response, before writing a new revision.

For your own batch, put evidence and a separate `gold.csv` in a dedicated folder. Supply one row per order with the header `order,status,amount_cents`. Use Proposed with a positive integer, or Review, Billed or Excluded with zero. Alternative prediction files use the same format. The runner withholds labels and declared prediction files from the inputs. Precision and recall count proposals. Check missed and excess dollars as well, since a correct classification can still have the wrong amount. The report lists individual discrepancies, elapsed time and model calls. Write any output files outside the input folder.

## Hotel ledger demo

Compare twelve signed hotel work orders against customer invoices. Four sites were billed. The eight remaining $1,200 fees add up to a proposed $9,600 correction. Each building in the skyline opens the corresponding work order.

![RevenueGuard billing, amendment and approval flow](docs/architecture.svg)

## Review a correction

1. Select Oakland, Hotel 12. Compare the signed handover and rate with the missing invoice. Open **Ask agent** to see the agreement, review policy and workflow checkpoint.
2. Choose **Review correction** and cancel the dialog to leave the draft open. Apply **Signed waiver W-12**. This excludes Oakland and invalidates the old proposal. The revised total is $8,400.
3. Dismiss or restore other individual charges as needed. Review the revised line items and post them to the local ledger. Refresh to verify that the posted items stay reconciled.
4. Choose **Export CSV** for the evidence register. All monetary columns use integer cents. **Reset demo** restores the original sample and preserves the activity log.

## Adjust a draft and review exceptions

1. With fresh records, open **Adjustments** and choose **Load sample**. You can also paste the CSV below or download and upload a UTF-8 CSV up to 12 KB.

   ```csv
   work_order,accepted,credit_usd,reference
   WO-802,yes,250.25,ADJ-1001
   WO-804,no,0,ADJ-1002
   ```

2. Check the preview. A $250.25 credit reduces the Berkeley charge. Withdrawing acceptance at Sausalito removes $1,200 from this proposal. The revised total is $8,149.75.
3. Choose **Import adjustments**. A valid import replaces each listed order’s credit and acceptance, clears any draft and requires fresh sign-off. The server rejects the entire import if any line fails. Order IDs must be unique within the file and uninvoiced. Use a new uppercase reference on every revision.
4. Review the affected records, enter a controller note of 8–200 characters and choose **Verify adjustments**. Return to **Ledger** to review and post the corrected lines. The exported register includes credit cents and acceptance status.

## Reconcile collections

Under **Receipts**, select a posted correction and record a partial payment with a unique reference. **Half** rounds up to the nearest cent. After the sample adjustment, half of the $8,149.75 batch is $4,074.88 and the remaining balance is $4,074.87. Choose **Review receipt** and **Apply receipt**, then apply the remaining balance with a new reference. The ledger rejects duplicate references, overpayments and receipts against unknown batches.

The **Activity** journal filters recent changes by review stage. Controller notes identify which adjustments each approval covered. Receipts apply only to correction batches. The four original invoices are outside this collection workflow.

## Accounting boundary

The reconciliation step sums invoices and corrections by site. Charges require accepted work. A waiver overrides the installation rate. Dismissed rows and fully covered fees cannot enter a new proposal. The API compares the draft with a fresh calculation before posting. Exact replay and out-of-date revisions are rejected.

This is a synthetic single-contract case. A proposed correction is a finance review item. No money is collected and no external invoices are issued.

Run `python -B -m unittest test_product` in this directory to exercise matching, partial invoicing, waivers, credits and stale approvals.
