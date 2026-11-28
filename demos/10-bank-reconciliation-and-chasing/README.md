# Demo 10 · Accounting firm: bank reconciliation + automatic chasing

**Client:** Ledger & Co (fictional accountants), doing the books for Harbour Cafe Ltd.
**Problem:** every month a bookkeeper ticks bank lines off against invoices, guesses what card payments were for, then writes the same "your invoice is overdue" emails. It takes hours per client and it's where mistakes creep in.

![Workflow](workflow.png)

## How it's built

Upload the client's bank statement CSV (`POST /webhook/ledger-bank-rec`, field `statement`), or press *Run with sample statement*.

1. **Normalise + key every line.** Each line gets an id from a hash of firm + date + description + amount + balance. Lines already reconciled are skipped, so **uploading the same statement twice changes nothing**.
2. **Code matches the money**, in 4 passes you can audit:
   1. invoice number in the reference + exact amount
   2. customer name (fuzzy, so "FPS HOVE YOGA" matches "Hove Yoga Studio") + exact amount
   3. one payment covering 2-3 invoices from the same customer
   4. a part payment against that customer's oldest invoice
3. **AI only handles the leftovers.** One call suggests a nominal account and VAT treatment for each expense and explains unknown receipts, each with a confidence level. Anything `low` goes on the accountant's review list.
4. **Invoices are updated** (paid / part paid) and every bank line is recorded with how it was matched.
5. **Chasing.** Customers who still owe money get one email per week. **Code sets the tone from days overdue** (friendly under 15 days, firm up to 30, final notice after that). AI writes the wording using the exact invoice numbers and amounts. Emails go through the send-once outbox.
6. **The accountant gets a report.**

## Tested (real output)

Sample statement: [`sample_statement_harbour_cafe_nov.csv`](sample_statement_harbour_cafe_nov.csv), 14 lines.

```
Bank reconciliation: Harbour Cafe Ltd
14 lines on the statement, 14 new.
Receipts: 5 of 7 matched to invoices automatically (£3458.50).
  exact reference 2, name + amount 1, combined 1, part payments 1
Expenses categorised by AI: 7.

NEEDS YOUR REVIEW (2):
- 2026-11-14 AMZNMKTPLACE*2K4LP -£89.97 → Office supplies (low). VAT: check receipt. Amazon marketplace purchase; please provide receipt to verify VAT.
- 2026-11-21 FPS J SMITH £150.00 → Unidentified receipt (low). Unidentified faster payment received; awaiting details from client.

CHASED THIS WEEK (2):
- The Lanes Hotel: £1140.00 (HC-1045), worst 9 days, tone: friendly reminder
- Seven Dials Events: £2140.00 (HC-1047, HC-1050), worst 20 days, tone: firm but polite: ask for a payment date
```

| Bank line | How it was matched |
|---|---|
| FPS BRIGHTON ROWING CLUB REF HC-1041 £420 | exact reference → HC-1041 |
| BGC SALTDEAN PRIMARY SCH INV 1042 £1,260 | exact reference → HC-1042 |
| FPS KEMPTOWN DENTAL £593.50 | combined payment → HC-1043 + HC-1044 |
| FPS LANES HOTEL LTD PART PAYMENT £1,000 | part payment → HC-1045 (£1,140 left) |
| FPS HOVE YOGA £185 | name + amount → HC-1046 |
| SQUARE PAYMENTS PAYOUT £3,412.60 | AI: Card takings (Square), high |
| HMRC VAT -£2,318 | AI: VAT payment (HMRC), high |
| DIRECTOR LOAN K MORGAN -£500 | AI: Director's loan account, high |

The firm chase email to Seven Dials Events listed both invoices with their exact amounts and days overdue and asked for a payment date. The friendly one to The Lanes Hotel thanked them for the part payment.

**Re-upload:** sending lines that were already reconciled returned `{"status":"already_reconciled","message":"Every line on this statement was reconciled before. Nothing changed."}`

![Run](run.png)

## Going live
Statements from Open Banking (TrueLayer, Plaid) or Xero/QuickBooks bank feeds instead of CSV, invoices read from and written back to Xero, and the AI suggestions learned from the bookkeeper's corrections (kept as rules in a table).
