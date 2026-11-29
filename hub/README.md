# Client Ops Hub

**A multi-tenant AI operations platform built entirely in n8n.** One deployment serves many small businesses at once (in this repo a vet clinic, a dental practice and an accounting firm). Every customer message from any channel goes through the same pipeline: authenticated intake, a durable job queue, PII redaction, AI triage, a policy engine written in code, a tenant-scoped AI agent with real tools, an output guard, and either an automatic reply or a staff task with an SLA. Each step is metered, audited and shown on a live dashboard.

The 11 demos in this repo are single automations. The hub is what an automation agency would run in production for all of its clients: the same ideas, hardened and multi-tenant.

> Built and tested on **n8n 2.49.8** with Gemini (`gemini-3.5-flash-lite` for triage, `gemini-3.1-flash-lite` for the agent). 8 workflows, 160 nodes, 8 data tables, a 75-check end-to-end test suite. See [test results](#test-results).

![Ops dashboard](screenshots/dashboard.png)

---

## Contents

- [What it does, in one minute](#what-it-does-in-one-minute)
- [Architecture](#architecture)
- [The eight workflows](#the-eight-workflows)
- [What happens to one message](#what-happens-to-one-message)
- [Run it](#run-it)
- [Try it with curl](#try-it-with-curl)
- [Test results](#test-results)
- [Documentation](#documentation)
- [Limits and what I'd do next](#limits-and-what-id-do-next)

Deeper docs:

| Doc | What's in it |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Data model, queue and lease design, retry maths, tenancy model, PII handling, policy engine, output guard, budgets, failure modes |
| [docs/API.md](docs/API.md) | Every endpoint, header, body field, status code and example response |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Install, onboard a client, daily checks, what to do when an alert fires, going live |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Ten design decisions (ADRs) with the alternatives I rejected and when to revisit them, including scaling to Postgres and queue mode |
| [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) | The full output of the last end-to-end run, scenario by scenario |

---

## What it does, in one minute

| A customer writes… | The hub… |
|---|---|
| "Can I book Luna in for her booster on Tuesday at 11?" (web form, vet) | Checks the diary, books the slot, replies with a booking reference. No human involved. |
| "Help! Biscuit just ate a bag of raisins" (WhatsApp, vet) | Code spots the red flag before any AI runs, sends the clinic's fixed emergency message, opens a 15-minute callback task and alerts reception. |
| "How much do I owe you?" (email, vet) | The agent looks up **only that sender's** account and quotes £186.40. The output guard checks that the amount really came from the account. |
| An angry complaint with a card number in it (email, dentist) | The card number is destroyed before the AI sees it. The AI drafts a reply, but complaints always need a person, so it becomes an approval task. Staff edit and send it. |
| "Should I set up a limited company?" (web, accountant) | Tax advice is never automated for this tenant. The agent asks for a callback, the customer is told when to expect it, and a task appears in the staff queue. |
| A message in Polish (SMS, vet) | AI drafts a reply in Polish; a person approves it before it goes out. |
| Anything, after the client's daily AI budget is spent | No AI call is made. The message becomes a follow-up task, so cost can't run away. |

And around that:

- **Every request is authenticated per client.** API keys are stored as SHA-256 hashes. A key for one client can't touch another client's data.
- **Per-client rate limits** (429), **de-duplication** (a retried webhook returns the original job), and **202 Accepted in milliseconds**. No AI runs at intake, so a slow model can never slow or break intake.
- **A real queue**: priorities, leases, crash recovery, exponential backoff, dead letters, replay.
- **Staff work through an API**: list tasks with SLA countdowns, approve / edit / reject. Two people clicking at once can't double-send.
- **An SLA monitor** escalates overdue tasks to the owner exactly once.
- **An admin API** onboards a new client in one call and returns their keys once.
- **A live dashboard**: KPIs, how each client's messages were handled, AI budget burn, the staff queue and the audit feed.

---

## Architecture

```mermaid
flowchart LR
    subgraph Channels
        E[Email<br/>Gmail / Outlook trigger]
        W[WhatsApp / SMS<br/>Twilio webhook]
        V[Voice<br/>end-of-call transcript]
        F[Web form / chat]
    end

    subgraph Hub["Client Ops Hub (n8n)"]
        I["Hub 01 · Intake API<br/>auth · rate limit · dedupe<br/>202 in ms"]
        Q[("hub_queue")]
        WK["Hub 02 · Queue worker<br/>claim · lease · retry · DLQ"]
        P["Hub 03 · Process job<br/>budget · PII · triage · policy<br/>agent · output guard"]
        T[("hub_tasks")]
        S["Hub 04 · Staff tasks API"]
        SLA["Hub 05 · SLA monitor"]
        A["Hub 06 · Admin API"]
        D["Hub 07 · Dashboard"]
        SEND["Send once<br/>(outbox, idempotent)"]
        BOOK["Check availability /<br/>Book appointment"]
    end

    E & W & V & F --> I --> Q
    WK -->|every minute| Q
    WK --> P
    P --> BOOK
    P -->|safe| SEND
    P -->|needs a person| T
    S --> T
    S --> SEND
    SLA --> T
    SLA -->|escalate once| SEND
    A -->|onboard, replay, run| Q
    D -.reads.-> Q & T
```

Three ideas carry the whole design:

1. **Accept fast, process later.** Intake only validates, authenticates and enqueues. The slow and failure-prone work (AI, bookings, sending) happens in a worker that can retry. This is the standard pattern for webhooks in production, and it's what makes the system survive a model outage.
2. **The model classifies and writes; code decides.** Whether something is an emergency, needs approval, is over budget or contains invented facts is decided by plain code and per-tenant config, not by a prompt. The AI never sends, books or decides on its own.
3. **Every side effect has a key.** Messages (`hub-reply:{job}`, `hub-ack:{job}`, `hub-alert:{job}`, `hub-sla:{task}`, `dlq:{job}`), bookings (`hub:{job}`) and decisions (conditional update on `status = open`) are all idempotent. Retries, replays and double clicks are safe.

---

## The eight workflows

| Workflow | Trigger | Job |
|---|---|---|
| [Hub 00 · Setup](workflows/h0_setup.json) | Manual, once | Creates the 8 tables, seeds 4 tenants (keys hashed), their knowledge base, client accounts and the admin key hash |
| [Hub 01 · Intake API](workflows/h1_intake_api.json) | `POST /webhook/hub/intake/{tenant}` | Normalises 4 channel formats, validates (400), authenticates (401/403), rate-limits (429), de-duplicates (200), enqueues (202) |
| [Hub 02 · Queue worker](workflows/h2_queue_worker.json) | Every minute, or Admin API | Recovers expired leases, claims due jobs atomically (urgent first), runs Hub 03 per job, retries with backoff, dead-letters and alerts |
| [Hub 03 · Process job](workflows/h3_process_job.json) | Called by the worker | Budget check → PII redaction → AI triage → policy engine → emergency template / AI agent with 5 tenant-scoped tools → output guard → send or create staff task → usage + audit |
| [Hub 04 · Staff tasks API](workflows/h4_staff_tasks_api.json) | `GET /webhook/hub/tasks`, `POST /webhook/hub/tasks/decide` | Lists open tasks with SLA countdown; approve / edit / reject with race-safe closing and send-once |
| [Hub 05 · SLA monitor](workflows/h5_sla_monitor.json) | Every 5 minutes, or Admin API | Escalates overdue tasks to the tenant owner once, flags them, audits |
| [Hub 06 · Admin API](workflows/h6_admin_api.json) | `POST /webhook/hub/admin` | `tenants` (onboard), `replay` (dead letter), `run-worker`, `run-sla` |
| [Hub 07 · Dashboard](workflows/h7_ops_dashboard.json) | `GET /webhook/hub/dashboard` (basic auth) | One HTML page rendered from the tables, refreshes every 30 s |

The hub reuses three shared sub-workflows from this repo: [Send message once](../shared/02_send_message_once.json), [Check availability](../shared/03_check_availability.json) and [Book appointment](../shared/04_book_appointment.json).

![Process job workflow](screenshots/h3_process_job.png)

A real execution (Hannah's booking): the green path runs through AI triage, the agent's `book_appointment` tool, the output guard, the send-once reply and the audit.

![Hub 03 execution: booking](screenshots/run_process_booking.png)

The worker draining a batch of five, including a job that failed and was scheduled for retry:

![Hub 02 execution](screenshots/run_worker_batch.png)

Every workflow has its own screenshot in [screenshots/](screenshots/).

---

## What happens to one message

```mermaid
sequenceDiagram
    autonumber
    participant C as Channel (e.g. Twilio)
    participant I as Intake API
    participant Q as hub_queue
    participant W as Worker
    participant P as Process job
    participant M as Gemini
    participant X as Tools (KB, account, diary)
    participant O as Outbox
    participant S as Staff

    C->>I: POST /hub/intake/riverside-vets (x-api-key)
    I->>I: normalise, validate, hash key, rate limit, dedupe
    I->>Q: insert job (status queued, priority 1 or 2)
    I-->>C: 202 {job_id}
    W->>Q: recover expired leases, fetch due jobs (urgent first)
    W->>Q: UPDATE status=processing WHERE job_id=… AND status=queued
    Note over W,Q: 0 rows back means another worker won. Skip.
    W->>P: process(job_id)
    P->>P: budget check, redact PII (cards destroyed, contacts tokenised)
    P->>M: triage (category, urgency, sentiment, language)
    P->>P: policy engine: red flags, approval rules, SLA
    alt emergency
        P->>O: fixed emergency message (once)
        P->>S: task + immediate alert
    else assist
        P->>M: tenant-scoped agent
        M->>X: knowledge_base / my_account / check_availability / book_appointment
        P->>P: output guard (restore contacts, block invented £ and foreign emails)
        alt safe and allowed
            P->>O: reply (once)
        else needs a person
            P->>S: task with AI draft + SLA
            P->>O: "we'll reply by …" (once)
        end
    end
    P->>P: record usage + audit
    P-->>W: route, result_status, task_id
    W->>Q: status=done (or retry with backoff / dead letter)
```

---

## Run it

You need n8n 2.x (self-hosted, Docker or npm), a Gemini API key (the free tier is enough for the demo), and Python 3 for the test script.

1. **Import the shared sub-workflows and the hub workflows**

   ```bash
   n8n import:workflow --separate --input=shared/
   n8n import:workflow --separate --input=hub/workflows/
   ```

2. **Create two credentials** in n8n and attach them when n8n asks:
   - *Google Gemini (PaLM) API* for the triage model and the agent model.
   - *Basic Auth* named "Hub dashboard login" for the dashboard webhook (the demo uses `ops` / `hub-dashboard-demo`).

3. **Run Hub 00 · Setup once** (open it, click *Execute workflow*). It creates the tables and seeds the demo tenants.

4. **Publish the workflows** in this order (sub-workflows first, because a workflow can't be published while it calls an unpublished one): Send message once, Error handler, Check availability, Book appointment, Hub 03, then Hub 01, 02, 04, 05, 06, 07.

5. **Run the tests**

   ```bash
   export N8N_API_KEY=...          # n8n Settings → n8n API
   python3 hub/scripts/hub_reset.py
   python3 hub/scripts/hub_test.py
   ```

6. Open **http://localhost:5678/webhook/hub/dashboard** (login `ops` / `hub-dashboard-demo`).

Full details, including going live with real email/WhatsApp, are in the [runbook](docs/RUNBOOK.md).

### Demo keys

These exist only in this README and the test script. The hub stores their SHA-256 hashes.

| Tenant | What it is | API key (`x-api-key`) | Staff key (`x-staff-key`) |
|---|---|---|---|
| `riverside-vets` | Vet clinic, 20 req/min, urgent SLA 15 min | `rv_demo_key_2026` | `rv_staff_demo_2026` |
| `brightsmile-dental` | Dental practice, 20 req/min, urgent SLA 30 min | `bs_demo_key_2026` | `bs_staff_demo_2026` |
| `ledger-and-co` | Accountants, 10 req/min, urgent SLA 60 min, tax advice always to a person | `lc_demo_key_2026` | `lc_staff_demo_2026` |
| `sandbox-limits` | Test tenant: 3 req/min, budget of 1 token, 1-minute SLA, to exercise every limit | `sb_demo_key_2026` | `sb_staff_demo_2026` |

Admin key (`x-admin-key`): `hub_admin_demo_key_change_me`. Change it by editing the *Admin key* node in Hub 00 and re-running setup.

---

## Try it with curl

```bash
H=http://localhost:5678/webhook/hub

# 1. A WhatsApp emergency (Twilio's format)
curl -s -X POST $H/intake/riverside-vets -H 'x-api-key: rv_demo_key_2026' \
  -H 'content-type: application/json' \
  -d '{"From":"whatsapp:+447700900111","ProfileName":"Sarah Collins","Body":"Help! Biscuit just ate a bag of raisins","MessageSid":"SM123"}'
# → 202 {"status":"queued","job_id":"J-1LZRYCCOGL","priority":"urgent"}

# 2. Process now instead of waiting for the next minute
curl -s -X POST $H/admin -H 'x-admin-key: hub_admin_demo_key_change_me' \
  -H 'content-type: application/json' -d '{"action":"run-worker"}'
# → {"status":"worker_ran","claimed":1}

# 3. What reception sees
curl -s "$H/tasks?tenant=riverside-vets" -H 'x-staff-key: rv_staff_demo_2026'

# 4. Approve a draft, or send your own text
curl -s -X POST $H/tasks/decide -H 'x-staff-key: bs_staff_demo_2026' -H 'content-type: application/json' \
  -d '{"tenant":"brightsmile-dental","task_id":"T-…","decision":"edit","reply":"Hi Gary, …","by":"priya"}'

# 5. Onboard a new client in one call
curl -s -X POST $H/admin -H 'x-admin-key: hub_admin_demo_key_change_me' -H 'content-type: application/json' \
  -d '{"action":"tenants","tenant_id":"oaktree-physio","name":"Oak Tree Physio","vertical":"other","staff_email":"desk@oaktree.example","red_flags":"chest pain|numbness"}'
# → 201 {"status":"created","api_key":"<40 hex chars>","staff_key":"<40 hex chars>", …}  (shown once)
```

Every endpoint is documented in [docs/API.md](docs/API.md).

---

## Test results

`hub/scripts/hub_test.py` drives the running system through its public APIs only and then checks the tables. Last run, on a fresh reset:

| Area | Checks | Result |
|---|---|---|
| Intake contract (400, 401 ×3, 202, duplicate, 429, admin 401/404) | 9 | all pass |
| 11 real scenarios across 3 businesses and 4 channels: booking, emergency, balance, angry complaint with a card number, prices, HMRC letter, booking, tax advice, Polish SMS, transient failure, permanent failure | 47 | all pass |
| Staff tasks API (401, list, cross-tenant 404, 400, edit-and-send, double decision 409, exactly one reply, approve) | 8 | all pass |
| SLA monitor escalates once | 2 | all pass |
| Dead-letter replay | 3 | all pass |
| Tenant onboarding (400, 201, 409, new key works) | 4 | all pass |
| Dashboard auth | 2 | all pass |
| **Total** | **75** | **75 passed in 265 s** |

The suite also found six real bugs while I was building it (lost context after AI tool calls, duplicate tasks, card numbers kept in storage, a missing booking reference…). They're listed with their fixes in the results doc, along with one case where the output guard correctly stopped the AI quoting a wrong price.

The full output, and what each scenario produced (the actual replies, tasks and audit records), is in [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md).

---

## Documentation

- [Architecture](docs/ARCHITECTURE.md): how and why it works, table by table and step by step.
- [API reference](docs/API.md)
- [Runbook](docs/RUNBOOK.md)
- [Design decisions](docs/DECISIONS.md)
- [Test results](docs/TEST_RESULTS.md)

## Limits and what I'd do next

Being honest about where this stops:

- **Storage is n8n data tables** so the whole thing runs on one n8n with no other accounts. For more than a few thousand messages a day I'd move the queue and tasks to Postgres (`SELECT … FOR UPDATE SKIP LOCKED` for claiming) and run n8n in queue mode with several workers. The workflows are already shaped for that: see [ADR-002 and ADR-010](docs/DECISIONS.md).
- **Token usage is estimated** from text length (about 4 characters per token). Gemini returns exact usage in its response metadata; wiring that in is a small change.
- **Sending is dry-run.** Every message is written to the `sb_outbox` table instead of being sent. Turning on live sending is one flag plus a Gmail/SMTP/Twilio credential.
- **The staff side is an API, not a UI.** A small front end (or a Slack app with buttons) on top of `GET /tasks` and `POST /tasks/decide` is the obvious next step.
- **Dates and times** are handled in UTC in storage and Europe/London for anything a person reads.
