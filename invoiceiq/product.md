# InvoiceIQ

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**App launcher** → InvoiceIQ

**Why is \$7,000 of a \$42,000 invoice on hold?** Bella Macchine billed Calder for twelve machines at \$3,500 each. Calder has received ten. The **three-way match** compares what Calder ordered, what the supplier delivered and what the supplier billed. [View the three-way match screenshot](../docs/screens/invoiceiq.png).

## Review the exception

1. Select purchase order **507**. Choose **View order and receipts**. Receipt GR-201 covers ten units. The invoice covers twelve. Try **Ask agent** with “Can a transfer from our own depot count as a supplier delivery?”
2. Select **Record final receipt**. Change **Quantity accepted** from 2 to **1**, then choose **Confirm 1 unit**.
3. Open **Variance detail**. The hold should now be **\$3,500**. Look for receipt GR-202. Only one machine still needs proof of delivery.
4. Choose **Record delivery** and confirm the final unit. The hold should now be **\$0** and the status **Matched**.

**Check your result.** Invoice 884 still totals \$42,000. You changed the evidence of delivery, so the full invoice is now eligible for approval. To test a price change, [try a revised invoice](#test-a-supplier-revision-on-po-507) before posting.

![InvoiceIQ matches a purchase order to an invoice and delivery receipts before posting](docs/architecture.svg)

## Post a matched invoice

Choose **Approve and post → Post to journal**. This locks the invoice in the demo. Select **Download journal CSV** and look for entry JE-507. The equipment debit and accounts payable credit should each equal \$42,000. Posting records the liability. No payment leaves the demo.

**Activity** shows recent changes. **Reset demo** restores all three invoices and clears the sample receipts added during the exercise, credits, reviews and journal entries. Previous activity remains visible.

## Work the full inbox

| Purchase order | Why it is blocked | What to do |
| --- | --- | --- |
| 507 | Two machines still need receipts. | Confirm one or both as they arrive. |
| 508 | Six grinders were billed at \$950 each instead of \$900. | Choose **Match supplier credit → Apply credit memo** for \$300 against invoice 907. Review the net \$5,400. |
| 509 | Four of sixteen counter modules are outstanding. | Record all four deliveries. Review the matched \$64,000 invoice. |

For any supplier credit or total of \$50,000 or more, choose **Review as controller → Grant clearance** before posting. The demo lets one person play both roles. After posting all three original cases with the exact credit, open **Journal → Download all journal entries**. Total debits and credits should each equal **\$111,400**.

To investigate a supplier, select **Open supplier review** on an unposted invoice. The whole invoice goes on hold. **Clear supplier review** restores the amount calculated from the evidence. Quantity and price discrepancies still need resolution. Reopening review cancels previous controller clearance.

## Test a supplier revision on PO 507

With all twelve units received and the invoice still unposted, choose **Import invoice**. Paste the following fields, check the preview and select **Replace invoice**.

```text
Vendor: Bella Macchine
PO: 507
Invoice: 885
Quantity: 12
Unit price: $3,550.00
```

The \$50 difference on twelve units puts **\$600** on hold. Try importing 885 again to see duplicate detection across the inbox. Use a fresh invoice number and a \$3,500 unit price to clear the discrepancy. A lower price can leave a zero hold while the exact-price rule still prevents posting.

**Variance detail** separates missing units, excess prices on received units and any extra investigation hold. Replacing an invoice archives its previous credits and clearance.

## File limits and scope

Use the field names above on separate lines in plain text or a searchable PDF, up to 5 MB and 30,000 characters. InvoiceIQ displays the extracted fields in its own layout. Each order has one invoice line. The demo cannot read scanned images, contact vendors, post to an external accounting system or issue payments.

For developers, run `python -B -m unittest invoiceiq.test_product` from the repository root.
