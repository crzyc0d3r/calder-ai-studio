# RevenueGuard

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides) · [Video and samples](#watch-the-walkthrough)

**Which jobs still need an invoice?** RevenueGuard compares accepted work with agreements, waivers, invoices, credits and payments. A **correction** is a charge you may still need to bill. An **open invoice** is a charge you already billed but have yet to collect.

| I want to… | Start here |
| --- | --- |
| Watch the investigation and download the inputs | [Video and sample files](#watch-the-walkthrough) |
| Investigate six sample orders without a model | [Run the sample](#investigate-a-batch-of-files) |
| Check a batch of my own records | [Prepare evidence](#prepare-evidence) |
| Try 100 sample documents with answer keys | [Test ten investigations](#test-ten-investigations) |
| Post a correction and record a partial payment in a simulation | [Use the hotel ledger](#hotel-ledger-demo) |
| Compare automated decisions with known answers | [Run the developer benchmark](#compare-investigation-methods) |

## Watch the walkthrough

[Watch or download the 90-second video (MP4)](../docs/demo/revenueguard-walkthrough.mp4?raw=true) · [Get the sample files (ZIP)](../docs/demo/revenueguard-sample-files.zip?raw=true) · [Read the exported audit (CSV)](../docs/demo/revenueguard-sample-audit.csv)

The recording follows a fictional Northline Foods installation audit. You can follow it without installing Calder. It has on-screen captions, no audio and shorter waits for the model. The chapter times are approximate.

| Time | What to look for |
| --- | --- |
| 0:05 | The analyst loads orders, activity and a plain-text agreement, then selects a local model in LM Studio. |
| 0:23 | [Findings](../docs/demo/revenueguard-northline.png) separate three new charges from money already invoiced. |
| 0:31 | [Amendment AM-10](../docs/demo/revenueguard-waiver.png) waives the fee for NL-103. |
| 0:38 | A credit lowers NL-104 by \$150.25. An earlier invoice covers \$500 of NL-106. |
| 0:54 | [Execution](../docs/demo/revenueguard-execution.png) shows the two model calls. One extracts terms and the other checks decisions. Rules do the arithmetic. |
| 1:05 | A controller approves the simulated proposal, checks the review log and exports the audit at 1:24. |

### Try the files from the video

Extract the [sample ZIP](../docs/demo/revenueguard-sample-files.zip?raw=true). Open **RevenueGuard → Investigations**. Choose one folder and upload all its files together. Mixing folders would repeat transactions or combine different customers.

| Folder | Analysis method | Expected result |
| --- | --- | --- |
| `rules` | **Rules only** with three CSV files | Northline Foods, \$3,701.25 proposed and \$1,350.50 still open. No model calls. |
| `local-model` | [Connect a local model](../docs/calder.md#connect-a-model), then use the two CSV files and `agreement.txt` | Same Northline totals if the model extracts the rate and waiver correctly. This is the version in the video. |
| `juniper` | Use a local model with `terms.pdf` and `service-register.xlsx` | [Juniper Works](../docs/demo/revenueguard-juniper.png), \$1,455.55 proposed. Page two waives JP-19. The other two fees are \$785.40 each, less a \$100 invoice and a \$15.25 credit. |

If you downloaded the whole repository, open `docs/demo/index.html` in your browser to watch the recording, jump between chapters and inspect individual benchmark errors. No server is required for that page.

## Investigate a batch of files

1. Open **RevenueGuard → Investigations**. Under **Analysis method**, choose **Rules only**. Select **Load sample**, then **Run investigation**.
2. In **Findings**, open order **NL-103**. Expand its evidence and find signed amendment AM-10. The waiver explains the zero charge.
3. Open **NL-104**. The \$1,450.50 rate less a \$150.25 approved credit leaves \$1,300.25 to bill.
4. Check **Execution**. This run uses structured records and should show zero model calls.

**Check your result.** Three of the six Northline Foods orders need corrections totaling **\$3,701.25**. Another **\$1,350.50** remains unpaid on existing invoices. Keep those amounts separate to avoid billing the same work twice.

### Check the sample

| Order | What happened | Correction |
| --- | --- | ---: |
| NL-101 | Customer accepted the work at the contract rate | \$1,450.50 |
| NL-102 | Invoiced in full, \$600 received | \$0 |
| NL-103 | Signed waiver covers the fee | \$0 |
| NL-104 | Approved credit reduces the fee | \$1,300.25 |
| NL-105 | Customer declined acceptance | \$0 |
| NL-106 | An invoice for \$500 already exists under reference `nl106` | \$950.50 |

A receipt reduces the unpaid balance of an invoice. It cannot reduce the proposed correction again. Open invoice totals exclude orders on hold or dismissed from the review.

### Review and export a recommendation

- Filter for **Review** and check missing or conflicting evidence first. For an item that belongs outside this proposal, choose **Dismiss finding** and explain why. Use **Restore finding** to reconsider it.
- After resolving holds and source warnings, a controller can choose **Approve proposal** and enter a note of at least five characters. This locks the current decisions. It sends no invoices and makes no entries in the hotel ledger or connected rollout.
- **Export CSV** saves the decisions, amounts, sources, model information and latest review note. **Review log** lets you inspect earlier revisions.
- To add an invoice or correct an agreement, choose **Replace evidence** and supply the **entire updated batch**. Each revision needs fresh approval. Refresh a stale browser tab before reviewing changes.

### Prepare evidence

Start with fictional or de-identified data. Include all relevant work orders, amendments, invoices, credits and receipts for the same billing period. An omitted invoice can make billed work look unbilled.

Use the sample [orders](sample/orders.csv), [activity](sample/activity.csv) and either the [structured agreement](sample/agreement.csv) or [text agreement](sample/agreement.txt) as templates. Include each transaction once. Use values-only Excel sheets or UTF-8 CSV with one header row. Remove extra columns and rename ambiguous ones.

For example, save the following as a CSV and try it in **Rules only** mode. Order Q-109 should have a **\$395.43 correction** and an **open invoice balance of \$15.50**.

```csv
kind,order,customer,amount,accepted,reference
contract,,Alpine Haus,495.02,,AG-4
work,Q-109,Alpine Haus,,yes,
invoice,Q109,,95.50,,IN-7
credit,Q-109,,4.09,yes,CM-65
receipt,Q-109,,80.00,,PAY-7
```

| Column | What to enter |
| --- | --- |
| `kind` | `work`, `contract`, `invoice`, `credit`, `waiver` or `receipt`. Single-purpose sheets can use recognizable headings such as `work_order`, `rate_usd` and `signed`. |
| `order` | Work order ID. Use text cells to preserve leading zeros. Leave blank for a customer-wide contract. |
| `customer` | Use the same name or account for orders and customer-wide contracts. |
| `amount` | Nonnegative US dollars with up to two decimal places. For whole cents, use `amount_cents` instead. Work orders can inherit a contract rate. |
| `accepted` | `yes` or `no` for work acceptance, credit approval or a signed waiver. Blank means unknown. |
| `reference` | A distinct transaction ID for each invoice, credit and receipt. |

The calculator uses whole cents and one fee per order. It ignores case, spaces, periods, underscores and hyphens in order IDs. Check conflicting customers or rates, ambiguous leading zeros, repeated references, unsigned or partial waivers and receipts larger than their invoices. Handle taxes, currency conversion and payments across unrelated orders separately.

### Choose files and a model

| Input | What happens |
| --- | --- |
| CSV or Excel with **Rules only** | Calder matches records and calculates amounts without calling a model. |
| Structured files with a model | A reviewer checks the decisions for contradictions. If every order is on hold, there is nothing to review. |
| Text agreements with a model | An analyst extracts terms with direct quotations before the reviewer checks decisions. Selecting a model for the untouched sample switches to the text agreement. |

Use UTF-8 text, Markdown, Word document bodies or searchable PDFs of up to 80 pages. Accept or reject tracked changes first. Convert scans to searchable text before upload. A quotation can be accurate even when the model missed a condition. Check the clauses yourself. Rules calculate amounts and a person authorizes the proposal. An invalid or incomplete model result stops the run.

- **Each batch** accepts up to 16 files with distinct names, 4 MiB per file, 8 MiB total, 1,000 structured records and 120,000 text characters.
- **Each model request** can include up to 32,000 characters of formatted input. Split large batches by customer.
- **Your browser session or account** owns the investigation. Raw uploads are processed in memory. PostgreSQL keeps file names, content fingerprints, normalized evidence, extracted excerpts, notes and decision history. Model calls send evidence to the selected provider. Remote runs require confirmation.

### Monitor a folder

If your browser supports read-only folder selection, choose **Watch a folder**. Pick a dedicated folder, verify its top-level files and start monitoring with rules or a local model. Keep the page open. Two consecutive five-second checks must see the same changed contents before a new draft runs. Browser scheduling may delay checks.

Each local model run uses quota. Remote models cannot monitor folders. Monitoring ends if you choose **Stop watching**, approve the proposal, leave the page, remove a file or encounter an error.

## Test ten investigations

1. [Download the test pack](test_cases/RevenueGuard-100.zip?raw=true), unzip it and open **Start here.html** in a browser. It contains 100 fictional documents for 100 orders. Keep **Answer keys** out of the upload.
2. In Investigations, upload all ten files from one customer’s **Evidence** folder together. Cases 01–03 use **Rules only**. Start with Pinegate Grocers. Six proposed corrections should total **\$4,504.28**.
3. Cases 04–10 use a local model for PDF, Word, Markdown and text files. A misquoted identifier stops the run. To check arithmetic separately, follow **Run this case without a model** in the guide.
4. Select **Export CSV** before dismissing or approving any rows. In the supplied guide, select the same customer and **Check exported CSV**. The local comparison flags missing or unexpected orders, changed statuses and differences down to a cent.

For an automated check, run `python -B -m unittest revenueguard.test_cases -v` from the repository root. This reads the ZIP, simulates model replies using [quoted terms](test_cases/terms.json) and an empty challenge list, verifies citations and checks the calculated decisions. Expect **42 proposals totaling \$39,199.79**. Test live model performance separately using the original documents.

## Hotel ledger demo

Open the **hotel ledger**. This separate simulation starts with twelve signed work orders and four billed sites. The other eight installations cost \$1,200 each, giving a **\$9,600** proposal. Select a building in the skyline to open its work order. [View the hotel ledger screenshot](../docs/screens/revenueguard.png).

![RevenueGuard checks installation charges, amendments and approval before posting](docs/architecture.svg)

### Review a correction

1. Select Hotel 12 in Oakland. Compare the signed handover, fee and missing invoice. Open **Ask agent** to ask when the installation fee can be waived.
2. Choose **Review correction**, then **Cancel**. Apply **Signed waiver W-12**. Oakland drops out and the proposal falls to **\$8,400**.
3. If needed, dismiss or restore individual charges. Review the revised proposal and post it to the local ledger. Refresh to check that posted items stay reconciled.
4. Choose **Export CSV** for the evidence register. Amounts use whole cents. **Reset demo** restores the sample records and retains the activity log.

### Adjust a draft and review exceptions

Start from fresh hotel records without the waiver. In **Adjustments**, choose **Load sample**. You can also paste the following or upload a UTF-8 CSV up to 12 KB.

```csv
work_order,accepted,credit_usd,reference
WO-802,yes,250.25,ADJ-1001
WO-804,no,0,ADJ-1002
```

1. Check the preview. The Berkeley credit removes \$250.25 and the withdrawn Sausalito acceptance removes \$1,200. The revised total should be **\$8,149.75**.
2. Choose **Import adjustments**. A valid batch replaces credit and acceptance for each listed order and clears the draft. One invalid line blocks the whole import. List each uninvoiced order only once and use a new uppercase reference for every revision.
3. Review affected orders, enter a controller note of 8–200 characters and select **Verify adjustments**. Return to **Ledger** to review and post the corrected lines.

### Reconcile collections

In **Receipts**, select a posted correction, enter a unique reference and choose **Half**. This rounds up to the nearest cent. On the \$8,149.75 batch, a \$4,074.88 payment leaves **\$4,074.87**. Choose **Review receipt → Apply receipt**. Use a new reference and **Remaining balance** to finish.

Duplicate references, overpayments and unknown batches are rejected. Receipts apply only to posted corrections. The four original invoices stay outside this workflow. In **Activity**, filter by review stage and check which adjustments the controller approved.

### Accounting boundary

Calder totals invoices and corrections by site. Charges require accepted work. Waivers override the rate. Dismissed and fully covered fees stay out of new proposals. The server recalculates before posting and rejects duplicate or outdated requests. No external invoices are issued and no money changes hands.

Run `python -B -m unittest revenueguard.test_product` from the repository root to check matching, partial invoicing, waivers, credits and stale approvals.

## Compare investigation methods

How much does a model help when the records already have clear columns? In this [recorded comparison](../docs/demo/revenueguard-benchmark.json), rules alone matched all 27 expected outcomes. A model review left those decisions unchanged. The data comes from a separate test with \$3,780.04 in expected corrections.

| Method | Exact matches | Missed charges | Excess charges | Model calls |
| --- | ---: | ---: | ---: | ---: |
| Rules only | 27 of 27 | \$0 | \$0 | 0 |
| Rules with model review | 27 of 27 | \$0 | \$0 | 1 |
| Model given all evidence | 15 of 27 | \$3,029.29 | \$1,363.42 | 27 |
| Keyword search (BM25) then model | 18 of 27 | \$2,614.29 | \$21.15 | 27 |

An **exact match** requires the correct status and amount to the cent. Missed and excess charges are counted separately so an overcharge cannot hide a missed fee. These results describe one run on records used during development. They do not measure how well a model reads new agreements.

### Reproduce the comparison

The [development set](benchmark_data) contains 27 labeled orders from three synthetic files. It tests matching, credit calculations and exceptions on structured records. It has no independent business review. For a separate accuracy check, freeze the code and use new orders labeled by a reviewer who has never seen the predictions.

From the repository root, start offline.

```sh
python -B -m revenueguard.benchmark
```

With a [configured local model](../docs/calder.md#connect-a-model), compare Calder’s reviewer with two alternatives. One receives all the structured evidence for an order. The other receives up to five documents selected by BM25 keyword search. Together they make up to 54 additional model calls on this batch. This measures decisions on structured evidence. Test contract extraction separately.

```sh
python -B -m revenueguard.benchmark --model lmstudio --baselines --json
```

Each alternative answers one order at a time. Invalid responses count as missing predictions and appear with the affected order ID. A provider failure stops that method. In the main investigation, an invalid response stops the run before saving a revision.

For your own comparison, put the evidence and a separate `gold.csv` in a dedicated folder. Use one row per order with the header `order,status,amount_cents`. Use `Proposed` with a positive whole number of cents, or `Review`, `Billed` or `Excluded` with zero. Supply alternative predictions in the same format. Replace both paths in this example.

```sh
python -B -m revenueguard.benchmark path/to/batch --predictions alternative=path/to/predictions.csv
```

The runner excludes labels and declared prediction files from the evidence. Keep outputs outside the input folder. Precision measures how many proposed corrections were warranted. Recall measures how many warranted corrections the method found. Check missed and excess dollars too. A correct decision can still have the wrong amount. The report includes discrepancies, elapsed time and model calls.
