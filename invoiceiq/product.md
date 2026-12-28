# InvoiceIQ

Calder Coffee ordered twelve Alto 2 espresso machines for the Meridian rollout. Bella Macchine billed $42,000. The receiving team has confirmed ten machines, leaving $7,000 without a matching supplier receipt. The document desk highlights the disputed field and shows all three records side by side.

![InvoiceIQ compares the order, supplier invoice and receipts before allowing a journal entry.](docs/architecture.svg)

## Review the exception

1. Select **View order and receipts** to compare PO 507 with goods receipts GR-201 and GR-202. Use **Ask agent** to investigate why a transfer from Calder’s own depot cannot settle a supplier invoice.
2. **Open supplier review** holds the full invoice while an operator investigates. **Clear supplier review** restores the calculated hold. The original quantity discrepancy remains.
3. **Record final receipt** and confirm one machine. The hold drops to $3,500 and a new receipt appears in the evidence list. Record the second delivery, then review the invoice before approving it.
4. **Approve and post** records an equipment debit and an equal accounts payable credit in sandbox journal JE-507. Download the CSV and compare both amounts. No funds move. **Activity** shows the changes. **Reset demo** returns to the original invoice.

## Work the full inbox

| Purchase order | Exception | Resolution |
| --- | --- | --- |
| 507 | Two machines lack delivery receipts. | Accept one or both machines as they arrive. |
| 508 | Each of six grinders was billed at $950 instead of $900. | Match a simulated $300 credit against invoice 907. Review the net $5,400 as controller, then approve posting as accounts payable. |
| 509 | Four of sixteen counter modules are outstanding. | Accept the remaining units. Controller clearance is required for the $64,000 order. |

**Variance detail** splits the amount on hold into missing units, price differences on accepted units and any additional investigation hold. Prior supplier credits and clearance are archived when a new revision replaces an invoice. Reopening review invalidates controller clearance. Duplicate vendor references are checked across the entire inbox.

**Journal** consolidates posted orders into a downloadable CSV. Posting all three original cases after applying the exact supplier credit yields equal debit and credit totals of $111,400. The controller and final approval steps simulate two roles in a single browser session. There is no authenticated separation of duties.

## Test a supplier revision on PO 507

Choose **Import invoice**, paste these fields and select **Replace invoice**.

```text
Vendor: Bella Macchine
PO: 507
Invoice: 885
Quantity: 12
Unit price: $3,550.00
```

With all twelve units received, the $50 price difference holds $600. Reusing 885 triggers duplicate detection. A fresh reference with a $3,500 unit price resolves the variance. A lower price can leave a zero monetary hold while still blocking posting under the exact-price policy.

The importer accepts the displayed field names on separate lines in plain text or a simple text PDF, up to 5 MB and 30,000 characters. Review the extracted text before replacing the working copy. The invoice sheet renders those structured fields. It does not reproduce the source file’s layout. Each purchase order contains one invoice line. Scanned-image OCR, live vendor communication, ERP posting and payment are outside this three-order sandbox.

Run `python -B -m unittest test_product` in this directory to exercise the matching rules.
