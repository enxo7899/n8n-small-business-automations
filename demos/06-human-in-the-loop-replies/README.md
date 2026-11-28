# Demo 6 · Dental practice: AI drafts, a human approves

**Client:** BrightSmile Dental (fictional private practice).
**Problem:** the practice wants fast replies to patient emails, but would never let an AI send a reply to a complaint, a refund request or a clinical question on its own.

![Workflow](workflow.png)

## How it's built

1. **Patient email in** (webhook; in production a Gmail/Outlook trigger). A Code node builds an **event key** from the `Message-ID` (or a hash of sender + text).
2. **Seen before?** If this email was already handled, it returns the original decision. Nothing is sent twice.
3. **AI: classify + draft reply.** Gemini returns structured JSON: category, risk, reasons and a draft reply grounded in the practice FAQ table.
4. **Apply approval policy (code, not AI).** A reply needs a human if *any* of these are true:
   - category is `complaint`, `refund_request` or `clinical_question`
   - the AI itself flagged it high risk
   - the email mentions money (`£95`), refunds, solicitors, the GDC, pain, swelling, bleeding or infection
   The AI can make the policy *stricter*, never looser.
5. **Low risk:** sent automatically through the shared *Send message once* outbox, logged, done.
6. **High risk:** the sender gets an immediate "we've received it" response, and the practice manager gets an email with a link to an **n8n approval form** (Wait node). The form shows the draft pre-filled in an editable box, with three choices:
   - **Approve as written**
   - **Send my edited version**
   - **Don't send, I'll handle it**
7. **No answer in 24 hours:** escalated to the practice owner automatically.
8. **Log decision:** every outcome goes to the `sb_approvals` table: who, what was sent, the manager's note, and how long the patient waited.

## Tested runs (real output)

**Low risk, sent automatically in 2 seconds.** Laura asked about parking:
> Dear Laura, … We have two free patient spaces located behind the building at 14 Harbour Street… there is pay-and-display parking available directly on Harbour Street. We look forward to welcoming you for your first appointment on Wednesday.

Logged as `auto_sent`.
![Auto-sent run](run_auto_sent.png)

**High risk, paused for the manager.** Gary emailed: *"I was charged £95 for a check-up that I was told would be free. This is the second time. I want a refund or I will leave a review."*

The workflow answered:
```json
{"status":"awaiting_approval","category":"complaint",
 "why":"category is complaint; AI flagged: A patient is threatening a negative review over an unexpected charge and demanding a refund...; mentions \"£95\"",
 "approval_form":"…/form-waiting/190?signature=…"}
```
The manager opened the form, rewrote the reply ("…You are right that your check-up should have been covered, and I have refunded the £95 today…"), added the note *"Refund issued, call Gary Monday"*, and submitted. The edited version was sent once and logged as `edited_and_sent`, `waited_minutes: 6`.
![Manager edited run](run_manager_edited.png)

Other checks:
- A clinical question from another patient was paused and **approved as written**.
- Re-sending a handled email returned `duplicate_ignored`.

## Try it
```bash
curl -X POST $N8N/webhook/dental-inbox -H 'content-type: application/json' \
  -d '{"message_id":"demo-1","from_name":"Gary Price","from_email":"gary@example.com","subject":"Very unhappy","message":"I was charged £95 for a check-up that I was told would be free. I want a refund."}'
# open the approval_form link from the response in a browser
```

## Going live
Gmail/Outlook trigger in place of the webhook, the approval link sent by Slack or Teams as well as email, and a weekly summary from `sb_approvals` (how many replies were auto-sent, edited, or taken over; average wait).
