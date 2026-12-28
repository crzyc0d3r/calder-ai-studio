# RevenueGuard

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

The local SQL reconciliation sums invoices and corrections by site. Charges require accepted work. A waiver overrides the installation rate. Dismissed rows and fully covered fees cannot enter a new proposal. The API compares the draft with a fresh calculation before posting. Exact replay and out-of-date revisions are rejected.

This is a synthetic single-contract case. A proposed correction is a finance review item. No money is collected and no external invoices are issued.

Run `python -B -m unittest test_product` in this directory to exercise matching, partial invoicing, waivers, credits and stale approvals.
