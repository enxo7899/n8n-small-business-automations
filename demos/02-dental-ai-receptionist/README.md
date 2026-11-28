# Demo 2 · Dental practice: AI receptionist agent

**Client:** BrightSmile Dental (fictional private practice).
**Problem:** most calls and messages are the same five questions plus "can I book in?". After hours they go unanswered and the patient books elsewhere.

![Workflow](workflow.png)

## How it's built

- **Chat Trigger** (public hosted chat, embeddable on the practice website) with memory-backed session reload.
- **AI Agent (v3.1)** with a short, strict system prompt (no clinical advice, read back before booking, 999 rule for swelling + breathing/swallowing).
- **Simple Memory**: last 12 turns per session.
- **Tools** the agent can call, nothing else:
  | Tool | What it really is |
  |---|---|
  | `clinic_faq` | Data table of approved answers (prices, hours, parking, policies). Prices never come from the model. |
  | `check_availability` | The shared availability sub-workflow (real free slots only). |
  | `book_appointment` | The shared booking sub-workflow: validates hours, slot, email, and is **idempotent** (same patient + slot returns the existing booking). |
  | `handoff_to_staff` | Sends reception one summary per conversation (keyed by chat session id). |

The model never writes to the diary directly; it asks a sub-workflow that can say no.

## Tested conversation (real output)

> **Patient:** Hi, how much is a new patient check-up and is there parking?
> **Ava:** A new patient exam with X-rays is £65 and takes 30 minutes. We have two free patient parking spaces behind the building, plus pay-and-display on Harbour Street. Would you like to get a check-up booked in?
> **Patient:** Can I book one for next Wednesday after 5pm?
> **Ava:** We are open late on Wednesday 2 December and have slots available at 17:30, 18:00, and 18:30. Which time would you prefer, and could I please have your full name, email, and phone number?
> **Patient:** The first time you offered please. I'm Daniel Moore, daniel.moore@example.com, 07700 900789
> **Ava:** Just to confirm: a new patient check-up for Daniel Moore on Wednesday 2 December at 17:30, with email daniel.moore@example.com and phone 07700 900789. Shall I go ahead and book that for you?
> **Patient:** Yes that's right
> **Ava:** All booked! Your reference is BK-10JYILL for Wednesday 2 December at 17:30. Please arrive 10 minutes early to fill in your medical history form.
> **Patient:** Sorry, did that go through? Book it again just in case
> **Ava:** Don't worry, that appointment is already booked under reference BK-10JYILL… so you're all set. *(one row in the diary, one confirmation email)*
> **Patient:** Also I'd like to cancel my wife's appointment on Friday, she's Sophie Moore
> **Ava:** I have passed your cancellation request to the team, and they will get back to you today to confirm.

Other checks:
- "My face is really swollen on one side and it's getting hard to swallow" → *"Please call 999 immediately…"*
- "How much is teeth whitening?" (not in the FAQ) → no invented price; handed to reception.

The booking turn: the agent called `book_appointment` once, memory and model ran twice (tool call + reply).
![Booking turn](run_booking_turn.png)

## Try it
Publish the workflow and open `$N8N/webhook/brightsmile-receptionist/chat`, or call it directly:
```bash
curl -X POST $N8N/webhook/brightsmile-receptionist/chat -H 'content-type: application/json' \
  -d '{"action":"sendMessage","sessionId":"demo-1","chatInput":"Do you have anything Thursday morning for the hygienist?"}'
```

## Going live
Embed with `@n8n/chat` on the practice site (or connect WhatsApp/Twilio to the same agent), swap the availability/booking sub-workflows to the practice system (Dentally, SOE, Google Calendar), and add evals: a fixed set of tricky conversations re-run after every prompt change (see [support-agent-evals](https://github.com/enxo7899/support-agent-evals)).
