# Demo 1 · Vet clinic: enquiry → AI triage → booking

**Client:** Riverside Vets (fictional small-animal practice).
**Problem:** the inbox and website form fill up with a mix of "can I book Luna in?", "how much is…?" and the occasional real emergency hidden in a casual message. Reception reads everything in order, so urgent cases wait.

![Workflow](workflow.png)

## What happens

1. **Webhook** receives the enquiry (website form, or an email forwarded by a Gmail/IMAP trigger).
2. **Event key**: the email `Message-ID` (or a hash of sender + subject + body). If the key has been seen, the original result is returned and nothing else runs.
3. **AI triage (Information Extractor)** returns strict JSON: `intent`, `urgency`, owner, pet, species, reason, preferred date/time, and a summary for staff. Relative dates ("Tuesday morning") are resolved against today.
4. **Safety rules in code**: red-flag phrases (chocolate, rat bait, straining to pee, collapse, seizure…) force `emergency` even if the model said otherwise.
5. **Route by intent**
   - **Emergency** → on-call vet alerted, client told to phone now (with the out-of-hours number).
   - **Book** → checks real availability for the preferred day + next two open days, picks the best slot in the requested window, books it through the shared [Book appointment](../../shared/04_book_appointment.json) workflow, confirmation sent once.
   - **Anything else** (questions, changes, no free slot) → reception gets the AI summary, client gets an acknowledgement.
6. **Result stored** against the event key, returned to the caller.

Retries (3×) on the AI and storage nodes; any remaining failure goes to the [error workflow](../../shared/01_error_handler.json).

## Tested runs (Gemini Flash-Lite, 28 Nov 2026)

| Input ([sample_enquiries.json](sample_enquiries.json)) | Result |
|---|---|
| "Luna is due her annual vaccinations… Tuesday morning?" | `booked` Tue 1 Dec 09:00, `BK-1X0OJWB`, confirmation logged |
| "Max just ate a whole bar of dark chocolate…" | `escalated_emergency`: on-call vet alert + "please call now" reply |
| "Quick question… is the clinic open tomorrow? Also my male cat keeps straining to pee" | `escalated_emergency` (blocked-bladder risk caught inside a casual message) |
| "How much for neutering a male rabbit?" | `handed_to_reception` with summary, client acknowledged |
| The Luna email delivered a **second time** | `duplicate_ignored`, returns the original booking, nothing re-booked or re-sent |

Booking run:
![Booking run](run_booking.png)

Emergency run:
![Emergency run](run_emergency.png)

Confirmation the client gets (from the outbox):
```
Subject: Booking confirmed: Tue 1 Dec, 09:00 (BK-1X0OJWB)

Hi Hannah,
You're booked in at Riverside Vets on Tuesday 1 December at 09:00 for Luna (cat).
Reason: annual vaccination
Reference: BK-1X0OJWB
Need to change it? Just reply to this email (24 hours notice please).
```

## Try it
```bash
curl -X POST $N8N/webhook/vet-enquiry -H 'content-type: application/json' \
  -d '{"from_name":"Hannah Lewis","from_email":"hannah@example.com","subject":"Vaccination","message":"Can Luna (cat) come in Tuesday morning for her jabs?"}'
```

## Going live for a client
- Swap the webhook for a **Gmail trigger** on the clinic inbox (Message-ID becomes the event key automatically).
- Point *Check availability* / *Book appointment* at Google Calendar or the practice system (Vetstoria, ezyVet, Provet) instead of the data table.
- Set `live_send = true` in *Send message once* and attach the clinic's Gmail/SMTP credential.
