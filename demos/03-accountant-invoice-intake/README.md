# Demo 3 · Accounting firm: supplier invoice intake → validated ledger rows

**Client:** Ledger & Co (fictional bookkeeping firm) processing invoices for clients like Harbour Physio Ltd.
**Problem:** clients email PDFs in every format. Someone types them into the ledger, sometimes twice, and arithmetic mistakes on the supplier's side slip through.

![Workflow](workflow.png)

## What happens

1. **Webhook** receives the PDF (`file`) and the client name (`client_firm`). In production: a Gmail trigger on `invoices@` or a shared Drive folder.
2. **Extract from File** pulls the text out of the PDF.
3. **AI: read invoice fields (Information Extractor)** returns typed JSON: supplier, VAT number, invoice number, dates, currency, net / VAT / total, line items, and a suggested expense category. Told to copy numbers as printed and return `null` rather than guess.
4. **Validate in code** (the model doesn't get to decide if the maths is right):
   - net + VAT = total (±1p)
   - line items add up to net
   - VAT rate is 0, 5 or 20%
   - dates parse, due date isn't before the invoice date, invoice isn't dated in the future
   - required fields present
5. **Duplicate check** on client + supplier + invoice number (normalised, so "CloudNine Software Ltd" = "Cloudnine Software"). Duplicates are rejected with HTTP 409 and the date it was first received.
6. **Ledger row** written with status `ready_to_post` or `needs_review` + the reasons. The bookkeeper gets one email per problem invoice.

## Tested runs (sample PDFs in this folder)

| File | Result |
|---|---|
| [invoice_clean_cloudnine.pdf](invoice_clean_cloudnine.pdf) | `ready_to_post`: CN-20871, net 211.50, VAT 42.30, total 253.80, *Software & subscriptions*, 3 line items |
| [invoice_bad_vat_brightsparks.pdf](invoice_bad_vat_brightsparks.pdf) | `needs_review`: "net 339.80 + VAT 67.96 = 407.76, but total says 420.00", *Repairs & maintenance* |
| clean invoice sent **again** | `409 duplicate_rejected`: "already received on 2026-11-28 and is ready_to_post. Not posted again." |

Needs-review run:
![Needs review](run_needs_review.png)

Duplicate run (stops before anything is written):
![Duplicate](run_duplicate.png)

Bookkeeper notification:
```
Subject: Invoice needs review: Bright Sparks Electrical #BSE-0442 (Harbour Physio Ltd)
The invoice from Bright Sparks Electrical (#BSE-0442, GBP 420) for Harbour Physio Ltd was NOT posted because:
- net 339.80 + VAT 67.96 = 407.76, but total says 420.00
```

## Try it
```bash
curl -X POST $N8N/webhook/invoice-intake -F client_firm="Harbour Physio Ltd" \
  -F "file=@invoice_clean_cloudnine.pdf;type=application/pdf"
```

## Going live
Replace the data table with **Xero / QuickBooks (create bill as draft)** or a Google Sheet per client, add the Gmail trigger, and for scanned invoices put an OCR / vision-model step before extraction. Keep the validation node exactly as is: it's what makes the AI safe to use on money.
