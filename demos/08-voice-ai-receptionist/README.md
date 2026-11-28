# Demo 8 · Vet clinic: voice AI receptionist (the n8n backend)

**Client:** Riverside Vets (fictional small-animal clinic).
**Problem:** small clinics miss 20-40% of calls at busy times and after hours. Each missed call is a lost booking, and a missed emergency call is worse. A voice AI can answer every call, but only if it's connected to the clinic's real diary, accounts and rules.

![Workflow](workflow.png)

## How it's built

A voice platform (Vapi in this demo; Retell and ElevenLabs Agents work the same way) does the speech-to-text, the voice and the turn-taking. **n8n is the brain behind it.** One webhook, `/webhook/riverside-voice`, handles the three events a call produces:

| Event | When | What n8n does |
|---|---|---|
| `assistant-request` | The phone rings | Looks up the caller ID in `sb_contacts`. Returns a personalised assistant: greets known clients by name and pet ("Hi Sarah, is this about Biscuit?") and switches to out-of-hours mode after closing. |
| `tool-calls` | Mid-call, the voice model needs a fact or an action | Routes each tool call (several can arrive at once), runs them and answers in Vapi's `{results:[{toolCallId, result}]}` format, in plain sentences the voice can read out. |
| `end-of-call-report` | The caller hangs up | Acknowledges straight away, then AI turns the transcript into a structured call record, logs it, texts the caller a recap **once**, and alerts the team if the call was urgent, unresolved, unhappy or needs a follow-up. |

The tools are the same safe building blocks as the other demos:

- `check_availability`: real free slots (shared sub-workflow)
- `book_appointment`: the validated, **idempotent** booking workflow, keyed on call id + slot, so a voice model retrying a tool call can't double-book
- `triage_check`: **deterministic red-flag rules in code** (toxins, breathing, collapse, bloat, urinary blockage, heavy bleeding). The voice model has to follow its instruction; it never decides urgency itself
- `lookup_account`: balance matched by caller ID, so a caller can only hear their own account

## Tested (real output, Vapi-format events)

**Call starts** from +447700900111 (Sarah Collins, on file) → first message: *"Hi Sarah, it's Rosie at Riverside Vets. Is this about Biscuit?"* The system prompt includes her pets and plan, and says the clinic is closed (the test ran on a Saturday evening) with the out-of-hours number.

**Three tool calls in one request** from Tom Price's number:
```json
{"results":[
 {"toolCallId":"tc2","result":"Free on Tuesday 2026-12-01: 09:30, 10:00, 10:30 (and 13 more)"},
 {"toolCallId":"tc1","result":"EMERGENCY (possible poisoning). Tell the caller to come in now or, if we are closed, call 01632 960 999 immediately. Do not book a routine slot."},
 {"toolCallId":"tc3","result":"Balance £186.40 (RV-1102 due 30 Nov: dental scale & polish). Offer to text a payment link."}]}
```
![Parallel tool calls](run_parallel_tools.png)

**Booking:** `book_appointment` → *"Booked. Reference BK-0I4YRKA for Tuesday 1 December at 10:30. A confirmation email is on its way."*

**After the call:** from a 96-second transcript, the AI produced: reason "Booster vaccination and ear scratching", pet Biscuit, urgency `routine`, outcome `booked`, follow-up "Call Sarah back regarding senior food", sentiment `positive`. The call was logged, an SMS recap was queued once (a second report for the same call was skipped as a duplicate), and reception was alerted about the callback.
![After-call automation](run_after_call.png)

## Try it
```bash
curl -X POST $N8N/webhook/riverside-voice -H 'content-type: application/json' -d '{"message":{"type":"tool-calls","call":{"id":"c1","customer":{"number":"+447700900222"}},"toolCallList":[{"id":"t1","type":"function","function":{"name":"triage_check","arguments":{"symptoms":"my dog ate raisins"}}}]}}'
```
To connect a real phone line: create a Vapi assistant or phone number, set its Server URL to `https://YOUR-N8N/webhook/riverside-voice`, and add the tools from [`vapi_assistant_example.json`](vapi_assistant_example.json).

## Going live
A real number through Vapi or Twilio (typically around 10-20p a minute all-in, depending on the voice and model providers), the SMS channel on the send-once workflow, the caller table synced from the practice system, and an eval set of recorded calls (see Demo 11) before every prompt change.
