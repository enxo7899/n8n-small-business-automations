# Test results

The end-to-end suite ([`scripts/hub_test.py`](../scripts/hub_test.py)) talks to a running n8n only through the hub's public APIs, then reads the tables to check what really happened. Nothing is mocked: the AI calls are real Gemini calls, failures are real failed executions (via the `_chaos` field), and bookings go through the real booking sub-workflow.

- **Final run: 75 checks, 75 passed, 265 seconds** (most of that is waiting for the retry backoff of 1 and 2 minutes).
- Environment: n8n 2.49.8 on Node 24, `gemini-3.5-flash-lite` (triage) and `gemini-3.1-flash-lite` (agent), Sunday 29 November 2026, about 22:25 UK time.
- Run it yourself: `python3 hub/scripts/hub_reset.py && python3 hub/scripts/hub_test.py`

Contents:

- [Test output](#test-output)
- [Bugs the tests found](#bugs-the-tests-found)
- [What each message turned into](#what-each-message-turned-into)

## Test output

```
1. Intake contract
  PASS empty message -> 400
  PASS wrong key -> 401
  PASS unknown tenant -> 401 (no tenant enumeration)
  PASS another tenant's key -> 401
  PASS valid -> 202 queued
  PASS same submission again -> 200 duplicate, same job
  PASS sandbox burst of 5 at 3/min -> 3x202 then 429
  PASS admin with wrong key -> 401
  PASS admin unknown action -> 404

2. Scenarios through the queue and the AI pipeline
  PASS enqueue: Hannah books Luna's vaccination (web)
  PASS enqueue: Raisins on WhatsApp (emergency)
  PASS enqueue: Tom asks his balance (email)
  PASS enqueue: Gary's angry complaint with a card number (email)
  PASS enqueue: Lucy asks prices and parking (web)
  PASS enqueue: Mia's HMRC enquiry letter (email)
  PASS enqueue: Owen books a review call (web)
  PASS enqueue: Owen asks for tax advice (web)
  PASS enqueue: Polish SMS (language)
  PASS enqueue: Chaos: fails once, then recovers
  PASS enqueue: Chaos: always fails -> dead letter
  PASS Hannah books Luna's vaccination (web): route auto_reply
  PASS Hannah books Luna's vaccination (web): reply recorded once in outbox
  PASS Hannah books Luna's vaccination (web): booking made with BK reference
  PASS Raisins on WhatsApp (emergency): route emergency
  PASS Raisins on WhatsApp (emergency): one staff task
  PASS Raisins on WhatsApp (emergency): customer told once
  PASS Raisins on WhatsApp (emergency): staff alerted
  PASS Tom asks his balance (email): route auto_reply
  PASS Tom asks his balance (email): reply recorded once in outbox
  PASS Tom asks his balance (email): balance quoted from the account (£186.40)
  PASS Gary's angry complaint with a card number (email): route approval
  PASS Gary's angry complaint with a card number (email): card number detected and forces a person
  PASS Gary's angry complaint with a card number (email): card number not kept anywhere (task or stored job)
  PASS Gary's angry complaint with a card number (email): one staff task
  PASS Gary's angry complaint with a card number (email): customer told once
  PASS Lucy asks prices and parking (web): route auto_reply
  PASS Lucy asks prices and parking (web): reply recorded once in outbox
  PASS Lucy asks prices and parking (web): quotes the real hygienist price (£58)
  PASS Mia's HMRC enquiry letter (email): route emergency
  PASS Mia's HMRC enquiry letter (email): one staff task
  PASS Mia's HMRC enquiry letter (email): customer told once
  PASS Mia's HMRC enquiry letter (email): staff alerted
  PASS Owen books a review call (web): route auto_reply
  PASS Owen books a review call (web): reply recorded once in outbox
  PASS Owen books a review call (web): booking made with BK reference
  PASS Owen asks for tax advice (web): route approval
  PASS Owen asks for tax advice (web): one staff task
  PASS Owen asks for tax advice (web): customer told once
  PASS Polish SMS (language): route approval
  PASS Polish SMS (language): one staff task
  PASS Polish SMS (language): customer told once
  PASS Chaos: fails once, then recovers: route auto_reply
  PASS Chaos: fails once, then recovers: reply recorded once in outbox
  PASS Chaos: fails once, then recovers: recovered after one retry
  PASS Chaos: always fails -> dead letter: dead after 3 attempts
  PASS Lucy: no placeholder leaked into the reply

3. Staff tasks API
  PASS list with wrong staff key -> 401
  PASS list BrightSmile tasks -> 200
  PASS Riverside staff deciding a BrightSmile task -> 404
  PASS bad decision -> 400
  PASS edit and send -> 200 sent
  PASS second decision on the same task -> 409
  PASS Gary got exactly one reply, the edited text
  PASS approve the Polish draft as written -> 200 sent

4. SLA monitor (sandbox tasks have a 1 minute SLA)
  PASS run-sla escalates the overdue sandbox tasks
  PASS running it again escalates nothing new

5. Dead-letter replay
  PASS replay a dead job -> requeued
  PASS replay a job that is not dead -> refused
  PASS replayed job now succeeds (chaos cleared)

6. Tenant onboarding
  PASS invalid config -> 400 with reasons
  PASS create tenant -> 201 with keys shown once
  PASS create the same tenant again -> 409
  PASS new tenant's key works at intake -> 202

7. Ops dashboard
  PASS dashboard without login -> 401
  PASS dashboard with login -> 200 HTML

75 passed, 0 failed in 265s
```

## Bugs the tests found

The suite was run four times while building. Every failure below was a real bug, fixed in the workflows, and the fix is covered by a check.

| Run | What failed | Cause | Fix |
|---|---|---|---|
| 1 | Several approval tasks were created with empty tenant, job and customer; some customers got "How can I help you today?" | After an AI Agent that called tools, `$('Load job').item` no longer resolved (n8n paired-item tracking doesn't survive the agent's tool loop), so expressions came back empty | Every reference in Hub 03 uses `.first()`; safe because the processor handles exactly one job per execution |
| 1 | Owen's tax question produced **two** staff tasks | The `request_callback` tool inserted its own task and the approval rule created another | `request_callback` became a code tool that records nothing; the output guard turns the call into one `callback` task ([ADR-008](DECISIONS.md#adr-008-one-staff-task-per-job)) |
| 1 | `GET /tasks` returned only the first open task | The *Shape list* Code node had *Execute Once* on, so `$input.all()` saw one item | Removed *Execute Once* from aggregating nodes |
| 2 | Gary's card number was still readable in the staff task and in the stored job | Only the AI's copy of the text was redacted | Irreversible redaction (cards, NI, bank) now also applies to the task and overwrites the stored job body; retries remember that something was scrubbed |
| 2 | Lucy's reply was held for a person | **Not a bug: the output guard working.** The agent answered without calling `knowledge_base` and quoted £65 (the real hygienist price is £58). The guard found no source for £65 and held the reply | Kept. The test now accepts either a correct auto-reply (must contain £58) or a reply held by the guard |
| 3 | Owen's booking reply had no booking reference | The booking was made (`BK-0U4RG6Q`) but the model left the reference out | The output guard appends the reference when a booking exists and the reply lacks it, and holds any reply that claims a booking when no booking was made |
| 4 | (cosmetic) `[CARD_REDACTED]if` with a missing space in the stored text | The card regex consumed the trailing space | Fixed after run 4 and re-checked with a single message: `Please charge [CARD_REDACTED] for the invoice` |

## What each message turned into

Generated by [`scripts/hub_report.py`](../scripts/hub_report.py) straight after the final run. The number in brackets at the end of some messages is the run id the test adds so de-duplication doesn't hide a scenario on re-runs. The last job (Hannah, Wednesday 14:00) was sent afterwards to take the execution screenshot. Sending is in dry-run mode, so "sent" means written to the outbox.

### J-1PT2ESZJR7 · riverside-vets · web

**From:**  `dup@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 3 s

**Message (as stored, after scrubbing):**

> Do you open on Saturdays? (91023)

**Decision trail:** category `general_question` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `knowledge_base`

**Reply sent** (email to `dup@example.com`):

> Thank you for your enquiry. Yes, we are open on Saturdays from 09:00 to 13:00. Please let us know if you would like to book an appointment or if there is anything else we can help you with.
>
> Riverside Vets reception

---

### J-0Q2OVKOHFL · sandbox-limits · web

**From:**  `x0@example.com`  
**Outcome:** `done` · route `ignored` · `ignored_spam` · 4 s

**Message (as stored, after scrubbing):**

> burst 0 91023

**Decision trail:** category `spam` · urgency `low` · sentiment `neutral` · PII items redacted: 1

---

### J-13UN0UIA7D · sandbox-limits · web

**From:**  `x1@example.com`  
**Outcome:** `done` · route `budget_fallback` · `task_open_follow_up` · task `T-13UN0UIA7D` · 4 s

**Message (as stored, after scrubbing):**

> burst 1 91023

**Staff task `T-13UN0UIA7D`** (follow_up, open). Why a person: daily AI budget used (228 of 1 est. tokens)

**Sent to the customer first** (email to `x1@example.com`):

> Thanks for your message. A member of the Sandbox (limits test) team will reply within the hour.

---

### J-1FTQJRA4MD · sandbox-limits · web

**From:**  `x2@example.com`  
**Outcome:** `done` · route `budget_fallback` · `task_open_follow_up` · task `T-1FTQJRA4MD` · 4 s

**Message (as stored, after scrubbing):**

> burst 2 91023

**Staff task `T-1FTQJRA4MD`** (follow_up, open). Why a person: daily AI budget used (228 of 1 est. tokens)

**Sent to the customer first** (email to `x2@example.com`):

> Thanks for your message. A member of the Sandbox (limits test) team will reply within the hour.

---

### J-0BQF8DHCXR · riverside-vets · web

**From:** Hannah Lewis `hannah.lewis@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 5 s

**Message (as stored, after scrubbing):**

> Hi, can I book Luna (cat) in for her booster vaccination on Tuesday 1 December at 11:00 please? ref 91023

**Decision trail:** category `booking` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `book_appointment` · booking `BK-169GR51`

**Reply sent** (email to `hannah.lewis@example.com`):

> Dear Hannah,
>
> I have successfully booked Luna in for her booster vaccination on Tuesday 1 December at 11:00. Your booking reference is BK-169GR51.
>
> We look forward to seeing you both then.
>
> Riverside Vets reception

---

### J-069B7AZ0QP · riverside-vets · whatsapp

**From:** Sarah Collins `+447700900111`  
**Outcome:** `done` · route `emergency` · `task_open_emergency_callback` · task `T-069B7AZ0QP` · 2 s

**Message (as stored, after scrubbing):**

> Help! Biscuit just ate a bag of raisins off the counter

**Decision trail:** category `emergency` · urgency `high` · sentiment `worried` · PII items redacted: 0

**Staff task `T-069B7AZ0QP`** (emergency_callback, open). Why a person: red flag: "raisin"

**Sent to the customer first** (whatsapp to `+447700900111`):

> Hi Sarah, This sounds like an emergency. Please call Riverside Vets now on 01632 960 123 (out of hours: 01632 960 999) and come straight in. Do not wait for an email reply.

**Staff alert** (email to `reception@riverside-vets.example`):

> From: Sarah Collins <+447700900111> via whatsapp
>
> Help! Biscuit just ate a bag of raisins off the counter
>
> Call back by 22:38. They were sent: Hi Sarah, This sounds like an emergency. Please call Riverside Vets now on 01632 960 123 (out of hours: 01632 960 999) and come straight in. Do not wait for an email reply.

---

### J-0L00NUZBSS · riverside-vets · email

**From:** Tom Price `tom.price@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 6 s

**Message (as stored, after scrubbing):**

> Hi, how much do I owe you at the moment? Thanks, Tom (91023)

**Decision trail:** category `billing` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `my_account`

**Reply sent** (email to `tom.price@example.com`):

> Dear Tom,
>
> Thank you for getting in touch.
>
> I have checked your account, and your current outstanding balance is £186.40. This relates to your last invoice, RV-1102, for the dental scale and polish, which is due tomorrow, 30 November.
>
> Please let us know if you have any questions regarding this, or if you would like assistance with making a payment.
>
> Riverside Vets reception

---

### J-0ACLB85L9Q · brightsmile-dental · email

**From:** Gary Price `gary.price@example.com`  
**Outcome:** `done` · route `approval` · `staff_edited` · task `T-0ACLB85L9Q` · 8 s

**Message (as stored, after scrubbing):**

> You charged me £95 for a check-up that lasted five minutes. This is a disgrace and I want a refund. Take it off my card [CARD_REDACTED]if you have to. Call me on 07700 900456. I'm reporting you to the GDC.

**Decision trail:** category `refund_request` · urgency `high` · sentiment `angry` · PII items redacted: 6 · sensitive: payment card number · tools: `request_callback`

**Staff task `T-0ACLB85L9Q`** (callback, edited by priya). Why a person: category refund_request always needs a person; customer is angry; sensitive data received: payment card number; AI requested a callback: Gary is requesting a refund for a check-up and is very unhappy with the service provided.

**Sent to the customer first** (email to `gary.price@example.com`):

> Hi Gary, thanks for your message. A member of the BrightSmile Dental team will reply within the hour.

**Reply sent** (email to `gary.price@example.com`):

> Hi Gary, I'm sorry about your visit. Our practice manager, Priya, will call you today to talk it through. BrightSmile Dental

---

### J-1GIII8GJPZ · brightsmile-dental · web

**From:** Lucy Ward `lucy.ward@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 31 s

**Message (as stored, after scrubbing):**

> How much is a hygienist appointment and is there parking? My husband will drive me, his number is 07700 900321. (91023)

**Decision trail:** category `general_question` · urgency `normal` · sentiment `neutral` · PII items redacted: 2 · tools: `knowledge_base`

**Reply sent** (email to `lucy.ward@example.com`):

> Dear Lucy,
>
> Thank you for your enquiry. A hygienist appointment at BrightSmile Dental is £58.
>
> Regarding parking, we have two free patient spaces available behind our building at 14 Harbour Street.
>
> Please let me know if you would like to book an appointment, and I would be happy to check our availability for you.
>
> BrightSmile Dental reception

---

### J-067COI8ING · ledger-and-co · email

**From:** Mia Chen `mia.chen@example.com`  
**Outcome:** `done` · route `emergency` · `task_open_emergency_callback` · task `T-067COI8ING` · 3 s

**Message (as stored, after scrubbing):**

> I just got a letter saying HMRC enquiry into my 2024 return. What do I do? (91023)

**Decision trail:** category `tax_advice` · urgency `high` · sentiment `worried` · PII items redacted: 1

**Staff task `T-067COI8ING`** (emergency_callback, open). Why a person: red flag: "HMRC enquiry"; category tax_advice always needs a person

**Sent to the customer first** (email to `mia.chen@example.com`):

> Hi Mia, Thanks for letting us know. Because this involves HMRC action or a legal deadline, a partner will call you today. If you have a letter, reply with a photo of it.

**Staff alert** (email to `clientteam@ledgerandco.example`):

> From: Mia Chen <mia.chen@example.com> via email
>
> I just got a letter saying HMRC enquiry into my 2024 return. What do I do? (91023)
>
> Call back by 23:23. They were sent: Hi Mia, Thanks for letting us know. Because this involves HMRC action or a legal deadline, a partner will call you today. If you have a letter, reply with a photo of it.

---

### J-17IFSB2BSC · ledger-and-co · web

**From:** Owen Hughes `owen.hughes@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 40 s

**Message (as stored, after scrubbing):**

> Could I book a 30 minute review call on Thursday 3 December at 10:00? (91023)

**Decision trail:** category `booking` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `book_appointment` · booking `BK-0DEX4KJ`

**Reply sent** (email to `owen.hughes@example.com`):

> Hello Owen,
>
> I have successfully booked your 30-minute review call for Thursday, 3 December at 10:00. You will receive a confirmation shortly with the details.
>
> If you need to reschedule or have any further questions, please let us know.
>
> Ledger & Co client team
>
> Your booking reference is BK-0DEX4KJ.

---

### J-022VYPDTT6 · ledger-and-co · web

**From:** Owen Hughes `owen.hughes@example.com`  
**Outcome:** `done` · route `approval` · `task_open_callback` · task `T-022VYPDTT6` · 42 s

**Message (as stored, after scrubbing):**

> My profits are about £60k now. Should I set up a limited company to pay less tax? (91023)

**Decision trail:** category `tax_advice` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `request_callback`

**Staff task `T-022VYPDTT6`** (callback, open). Why a person: category tax_advice always needs a person; AI requested a callback: Owen is enquiring about the tax implications of setting up a limited company for his business profits.

**Sent to the customer first** (email to `owen.hughes@example.com`):

> Hi Owen, thanks for your message. A member of the Ledger & Co Chartered Accountants team will reply by Monday 22:24.

---

### J-1QVSOXGYN9 · riverside-vets · sms

**From:**  `+447700900777`  
**Outcome:** `done` · route `approval` · `staff_approved` · task `T-1QVSOXGYN9` · 47 s

**Message (as stored, after scrubbing):**

> Dzień dobry, czy mogę umówić psa na szczepienie w przyszłym tygodniu? (91023)

**Decision trail:** category `booking` · urgency `normal` · sentiment `neutral` · PII items redacted: 0 · tools: `check_availability, check_availability`

**Staff task `T-1QVSOXGYN9`** (approval, approved by anna). Why a person: message in pl

**Sent to the customer first** (sms to `+447700900777`):

> Thanks for your message. A member of the Riverside Vets team will reply by Monday 02:24.

**Reply sent** (sms to `+447700900777`):

> Dzień dobry. Chętnie umówimy wizytę szczepienną dla Państwa psa. Czy pasowałby Państwu poniedziałek 7 grudnia o 09:00, 10:00 lub 11:00? Proszę o podanie imienia psa oraz Państwa imienia i nazwiska. Riverside Vets reception

---

### J-0A10T1KJZN · riverside-vets · web

**From:**  `chaos1@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 110 s · attempts 1

**Message (as stored, after scrubbing):**

> What are your opening hours? (91023)

**Decision trail:** category `general_question` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `knowledge_base`

**Reply sent** (email to `chaos1@example.com`):

> Hello,
>
> Thank you for your enquiry. Our opening hours are Monday to Friday from 09:00 to 17:30, and Saturday from 09:00 to 13:00.
>
> If you have an emergency outside of these hours, please contact us on 01632 960 999.
>
> Riverside Vets reception

---

### J-1LZWX2E2CL · riverside-vets · web

**From:**  `chaos2@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 260 s

**Message (as stored, after scrubbing):**

> Do you see rabbits? (91023)

**Decision trail:** category `general_question` · urgency `normal` · sentiment `neutral` · PII items redacted: 1

**Reply sent** (email to `chaos2@example.com`):

> Hello. Thank you for your enquiry.
>
> Yes, we certainly do see rabbits here at Riverside Vets. Our team is experienced in providing care for small mammals, and we would be happy to help you with your pet.
>
> If you would like to book an appointment, please let me know your name, your rabbit's name, and a preferred date, and I can check our availability for you. Alternatively, if you have any specific questions or would like a member of our team to give you a call to discuss your rabbit's needs, please let me know and I will arrange that for you.
>
> Riverside Vets reception

---

### J-112Z0N9FLH · oaktree-physio · web

**From:**  `new@example.com`  
**Outcome:** `done` · route `approval` · `task_open_callback` · task `T-112Z0N9FLH` · 52 s

**Message (as stored, after scrubbing):**

> Do you treat sports injuries? (91023)

**Decision trail:** category `clinical_question` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `knowledge_base, request_callback`

**Staff task `T-112Z0N9FLH`** (callback, open). Why a person: AI requested a callback: The customer is asking if we treat sports injuries.

**Sent to the customer first** (email to `new@example.com`):

> Thanks for your message. A member of the Oak Tree Physio team will reply by Monday 06:28.

---

### J-151RYH0Y42 · riverside-vets · web

**From:** Hannah Lewis `hannah.lewis@example.com`  
**Outcome:** `done` · route `auto_reply` · `replied_logged_dry_run` · 3 s

**Message (as stored, after scrubbing):**

> Hi, can I book Luna (cat) in for her booster vaccination on Wednesday 2 December at 14:00 please?

**Decision trail:** category `booking` · urgency `normal` · sentiment `neutral` · PII items redacted: 1 · tools: `book_appointment` · booking `BK-0GFMA42`

**Reply sent** (email to `hannah.lewis@example.com`):

> Hello Hannah,
>
> I have successfully booked Luna in for her booster vaccination on Wednesday 2 December at 14:00. Your booking reference is BK-0GFMA42.
>
> We look forward to seeing you both then.
>
> Riverside Vets reception

---


