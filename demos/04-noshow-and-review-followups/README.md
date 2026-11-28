# Demo 4 · No-show rebooking + review requests (scheduled)

**Clients:** both clinics. **Problem:** no-shows are lost revenue unless someone chases them, and happy patients are rarely asked for a review. Nobody on reception has time to do either consistently.

![Workflow](workflow.png)

## What happens (every hour, or "Run now")

- **No-shows not yet contacted** → AI writes a short, warm, no-blame rebooking note from the appointment facts only → sent once (key `noshow:<booking_ref>`) → row flagged `noshow_followup_sent`.
- **Completed visits 2h–7 days ago without a review ask** → AI writes a short thank-you + review link (no incentives, no pressure) → sent once (key `review:<booking_ref>`) → row flagged `review_request_sent`.
- Batching with a delay between AI calls keeps it inside API rate limits; retries on every external call.

**Two layers stop double-sends:** the flag on the appointment row, and the outbox key. In testing I reset a flag by hand and re-ran: the AI wrote a fresh note, but *Send message once* returned `duplicate_skipped` and nothing went out.

![Run](run.png)

## Real output (Gemini Flash-Lite)

```
To: sarah.collins@example.com
Subject: Sorry we missed you. Want to find another time?

Hi Sarah, we missed you and Biscuit on Friday 27 November at 10:00 for the vaccination booster.
We know how hectic life can get! When you're ready, please reply to this email or call us on
01632 960 123 to reschedule.

Riverside Vets
```
```
To: tom.price@example.com
Subject: Thanks for visiting. Could you spare 30 seconds?

Hi Tom,
Thank you for bringing Mittens in for her dental check on Friday 27 November. It was a pleasure
to see you both! If you have a quick moment, we would love your feedback on Google:
https://g.page/r/EXAMPLE/review. Reviews really help a small local practice like ours.
No pressure at all, though!

Riverside Vets
```
Cancelled appointments are ignored; a second run with nothing new sends nothing.

## Going live
Read appointments from the practice system or Google Calendar, send by SMS (Twilio) as well as email, and only ask for reviews after visits the clinic marks as "happy" (or skip anyone who complained).
