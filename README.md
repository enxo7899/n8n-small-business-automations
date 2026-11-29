# n8n automations for small service businesses

Eleven working n8n demos plus one multi-tenant platform ([Client Ops Hub](hub/)) for the kind of clients who run on phones, inboxes and spreadsheets: **vet clinics, dental practices and accounting firms**. Each one uses AI where judgement is needed and plain code where rules matter, and each one is built to be safe to re-run.

Built and tested on **n8n 2.49.8** (current stable, Nov 2026) with the current AI nodes (AI Agent v3.1, Information Extractor, Basic LLM Chain, AI Agent tool, Guardrails, Vector stores, MCP Server Trigger + MCP Client, Evaluations, Workflow tools, Data tables).

| # | Demo | Client type | What it shows |
|---|------|-------------|---------------|
| 1 | [Enquiry → AI triage → booking](demos/01-vet-enquiry-triage/) | Vet clinic | Structured AI extraction, code-enforced safety rules, real slot booking, idempotent webhook |
| 2 | [AI receptionist agent](demos/02-dental-ai-receptionist/) | Dental practice | AI Agent + memory + 4 tools, booking only through a validated sub-workflow, confirm-before-write |
| 3 | [Invoice intake → validated ledger rows](demos/03-accountant-invoice-intake/) | Accounting firm | PDF → typed fields, maths/VAT checks in code, duplicate-invoice detection, review queue |
| 4 | [No-show rebooking + review requests](demos/04-noshow-and-review-followups/) | Vet + dental | Scheduled job, AI-written messages from facts only, send-once guarantees |

**Advanced**

| # | Demo | Client type | What it shows |
|---|------|-------------|---------------|
| 5 | [RAG knowledge assistant](demos/05-rag-knowledge-assistant/) | Accounting firm | Vector store + embeddings, cited answers, "not covered" instead of guessing, PDF upload indexed live |
| 6 | [AI drafts, a human approves](demos/06-human-in-the-loop-replies/) | Dental practice | Code-enforced approval policy, Wait-node approval form (approve / edit / take over), 24h escalation, decision log |
| 7 | [Multi-agent front desk](demos/07-multi-agent-frontdesk/) | Vet clinic | Guardrails, supervisor + 3 specialist agents with their own tools, WhatsApp + web on one webhook, audit log |

**Showpieces**

| # | Demo | Client type | What it shows |
|---|------|-------------|---------------|
| 8 | [Voice AI receptionist backend](demos/08-voice-ai-receptionist/) | Vet clinic | n8n as the brain of a phone agent (Vapi): caller-ID personalisation, parallel tool calls, red-flag triage in code, after-call AI record + SMS + alerts |
| 9 | [The practice as an MCP server](demos/09-practice-mcp-server/) | Dental practice | MCP Server Trigger with token auth and 7 guarded tools, usable from Claude/ChatGPT; plus an n8n copilot using the MCP Client |
| 10 | [Bank reconciliation + chasing](demos/10-bank-reconciliation-and-chasing/) | Accounting firm | 4-pass deterministic matching, AI only for leftovers with confidence, idempotent statement import, tone-by-rules chase emails, report |
| 11 | [AI quality lab (evaluations)](demos/11-ai-quality-lab/) | Any | n8n Evaluations against the live Demo 7 agent: routing, facts, no-leak and safety metrics plus an AI judge, compared run to run |

## The flagship: Client Ops Hub

**[hub/](hub/)** is the full production-style project: a **multi-tenant AI operations platform** in 8 n8n workflows that one automation agency could run for all its clients at once.

- One authenticated intake API for email, WhatsApp/SMS, voice transcripts and web forms, with per-client keys (stored hashed), rate limits and de-duplication. Answers `202` in milliseconds.
- A real job queue in n8n: priorities, atomic claiming, leases with crash recovery, exponential backoff, dead letters and replay.
- Per message: AI budget check, PII redaction (card numbers destroyed before any model sees them), AI triage, a **policy engine in code**, a tenant-scoped agent with 5 tools (knowledge base, the sender's own account, diary, booking, callback), and an **output guard** that blocks invented prices and unknown addresses.
- Staff tasks API with race-safe approve/edit/reject, an SLA monitor that escalates once, an admin API that onboards a new client in one call, and a live ops dashboard.
- An end-to-end test suite (75 checks, 11 real scenarios, all passing) plus architecture, API, runbook and design-decision docs.

![Client Ops Hub dashboard](hub/screenshots/dashboard.png)

## How every workflow is built

**1. Idempotency: a re-run never double-books or double-sends.**
- Every inbound event gets a key (email `Message-ID`, form submission id, or a hash of sender + content). Demo 1 stores the result per key, so a retried webhook gets the original answer back.
- Bookings are keyed too: [`04 · Book appointment`](shared/04_book_appointment.json) returns the existing booking if it sees the same key again.
- All outgoing messages go through [`02 · Send message once`](shared/02_send_message_once.json), an outbox keyed like `confirm:BK-123` or `noshow:BK-123`. If the key exists, the send is skipped.
- Invoices are de-duplicated on client + supplier + invoice number, because clients resend invoices all the time.

**2. Retries on anything that talks to the outside world.** AI calls and storage nodes use *Retry on fail* (3 tries, 3 s apart).

**3. An error workflow that logs and alerts.** Every workflow points to [`01 · Error handler`](shared/01_error_handler.json) in its settings. Anything that still fails after retries is written to the `sb_error_log` table with a link to the execution, and the on-call person gets one alert per failed execution.

**4. The AI decides, the code enforces.** The model classifies, extracts and writes. It never books a slot, posts an invoice or sends a message by itself. Validation (opening hours, slot still free, VAT maths, red-flag emergency words) happens in code that the model can't talk its way around.

**5. Swappable edges.** Storage is n8n data tables so the demos run anywhere with no extra accounts. In a client build those become Google Calendar, Sheets, Airtable, Xero or the practice-management system. Sending is in dry-run (`live_send = false`) and writes to the outbox table; switch it on and attach Gmail/SMTP/Twilio to go live.

```
inbound (webhook / chat / schedule)
   │
   ├─ event key → seen before? ──yes──▶ return original result
   │
   ├─ AI step (structured output, retries)
   ├─ code rules (validation, safety overrides)
   │
   ├─ shared sub-workflows ── Check availability
   │                       ├─ Book appointment (validated, idempotent)
   │                       └─ Send message once (outbox)
   │
   └─ record result ──▶ respond
            any failure ──▶ Error handler: log + alert
```

## Run it yourself (about 10 minutes)

1. n8n 2.x (cloud or self-hosted). Import every file in [`shared/`](shared/) first, then the `workflow.json` in each demo folder (**Workflows → Import from file**).
2. Open `00 · Setup` and click **Execute workflow**. It creates the data tables and seeds the dental FAQ and some past appointments.
3. Add a **Google Gemini** credential (free key from [AI Studio](https://aistudio.google.com/apikey)) and select it on the model nodes. The demos use `gemini-3.5-flash-lite` because the free tier of the bigger Flash model allows only 20 requests a day. Any chat model works: swap the Gemini node for Anthropic (Claude) or OpenAI.
4. On the *Execute workflow* / *tool* nodes, re-select the sub-workflows from the list if n8n gave them new IDs on import.
5. Publish the shared workflows, then the demos. Each demo README has copy-paste test requests.

## Repo layout

```
shared/   00 setup · 01 error handler · 02 send once · 03 availability · 04 booking
demos/    one folder per demo: workflow.json, README, screenshots, sample inputs
scripts/  test_all.sh: runs every scenario (Demos 1-3) against your n8n
hub/      Client Ops Hub: 8 workflows, docs/, scripts/hub_test.py, screenshots/
```

---
Built by Enxo Mucaj ([EMSoft](https://github.com/enxo7899)). Related: [bookings-mcp](https://github.com/enxo7899/bookings-mcp) (same booking guard-rails as an MCP server), [inbox-to-crm](https://github.com/enxo7899/inbox-to-crm), [support-agent-evals](https://github.com/enxo7899/support-agent-evals).
