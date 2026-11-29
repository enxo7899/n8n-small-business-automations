# Runbook

How to install, operate and fix the Client Ops Hub. Commands assume:

```bash
H=http://localhost:5678/webhook/hub
ADMIN='x-admin-key: hub_admin_demo_key_change_me'
export N8N_API_KEY=...   # n8n → Settings → n8n API, only needed for the scripts
```

- [Install](#install)
- [Onboard a new client](#onboard-a-new-client)
- [Connect real channels](#connect-real-channels)
- [Daily checks](#daily-checks)
- [When an alert fires](#when-an-alert-fires)
- [Common tasks](#common-tasks)
- [Before going live](#before-going-live)

---

## Install

1. **n8n 2.x** (tested on 2.49.8). Docker, npm or n8n Cloud all work. Data tables must be enabled (they are by default in 2.x).
2. **Import** the shared sub-workflows (`shared/`) and the hub workflows (`hub/workflows/`), either from the editor (*Import from file*) or:

   ```bash
   n8n import:workflow --separate --input=shared/
   n8n import:workflow --separate --input=hub/workflows/
   ```

3. **Credentials**
   - *Google Gemini (PaLM) API*: used by *Triage model* and *Agent model* in Hub 03. Any chat model n8n supports can be swapped in (OpenAI, Anthropic, Mistral, a local Ollama): replace the two model sub-nodes.
   - *Basic Auth* "Hub dashboard login": used by the Hub 07 webhook.
4. **Run Hub 00 · Setup** once from the editor. It's safe to run again: tables are created only if missing and seed rows are upserts.
5. **Publish** in dependency order: *02 · Send message once*, *01 · Error handler*, *03 · Check availability*, *04 · Book appointment*, *Hub 03*, then Hub 01, 02, 04, 05, 06, 07. (n8n won't publish a workflow whose sub-workflow isn't published.)
6. **Smoke test**: `python3 hub/scripts/hub_test.py`. A full run takes about 5 minutes, mostly waiting for the retry backoff.

---

## Onboard a new client

One call. Decide the client's rules first: which categories always need a person, what counts as an emergency, their emergency wording and SLAs.

```bash
curl -s -X POST $H/admin -H "$ADMIN" -H 'content-type: application/json' -d '{
  "action": "tenants",
  "tenant_id": "oaktree-physio",
  "name": "Oak Tree Physio",
  "vertical": "other",
  "staff_email": "desk@oaktree.example",
  "owner_email": "owner@oaktree.example",
  "approval_categories": "complaint,refund_request,clinical_question",
  "red_flags": "chest pain|numbness|can'"'"'t feel|fainted",
  "emergency_message": "Please call 999 now. For anything else we will call you back within 30 minutes.",
  "sla_minutes_urgent": 30, "sla_minutes_normal": 240,
  "rate_limit_per_min": 20, "daily_token_budget": 50000,
  "tone": "warm and encouraging; sign off \"Oak Tree Physio team\""
}'
```

The response contains `api_key` and `staff_key` **once**. Put them in your password manager straight away; only hashes are stored. Then:

- Add the client's facts to `hub_kb` (one row per topic, `kb_key = tenant:topic`).
- If they take bookings, set `diary_id` and add their opening hours to the *Check availability* sub-workflow.
- If customers ask about balances, load `hub_accounts` from their billing system.
- Point their channels at `POST /webhook/hub/intake/oaktree-physio` with their `api_key` (next section).

**Rotating a key:** generate a new random key, put its SHA-256 in the tenant row (`api_key_hash` or `staff_key_hash`), give the client the new key. The old key stops working immediately.

**Suspending a client:** set `status` to `suspended` in `hub_tenants`. Intake returns 403; queued jobs still finish.

---

## Connect real channels

Every channel just needs to POST to the intake URL with the client's key. Typical set-ups:

| Channel | How |
|---|---|
| **Email** | A small n8n workflow per mailbox: *Gmail Trigger* (or *Microsoft Outlook Trigger* / *Email Trigger (IMAP)*) → *HTTP Request* to the intake URL with `from_email`, `from_name`, `subject`, `text`, `message_id`. The message id makes re-polls harmless. |
| **WhatsApp / SMS** | Twilio: set the number's incoming-message webhook to the intake URL. Twilio sends form-encoded data; put a two-node n8n workflow (Webhook → HTTP Request) in front to add the `x-api-key` header and forward as JSON, or add the header with a Twilio Function. |
| **Voice** | Point the voice platform's end-of-call webhook at a forwarder that sends `from`, `name`, `transcript`, `call_id`. (Demo 8 in this repo is a full voice back end.) |
| **Website** | The form's submit handler, or a tiny serverless function, POSTs `name`, `email`, `message`, `submission_id`. Keep the key server-side, never in browser code. |

**Turning on real sending.** Open *02 · Send message once*, set `live_send` to `true` in the *Config* node and attach a Gmail (or SMTP) credential to *Send email (Gmail)*. Add a Twilio node on the same branch for WhatsApp/SMS if you need it. The outbox keeps recording every message either way.

---

## Daily checks

Open the dashboard (`$H/dashboard`). Things worth a look:

| Look at | Healthy | Act if |
|---|---|---|
| Dead letters | 0 | Any: see below |
| Open staff tasks, "past SLA" | 0 late | Late tasks: nudge the client, check the SLA settings make sense |
| Queue: `queued` | Close to 0 outside bursts | Growing steadily: the worker isn't keeping up or isn't running |
| Queue: `processing` | 0 to 5 | Stuck for over 5 minutes: leases will recover them; check n8n restarts |
| Budget bars | Blue | Red: client's AI is off for today (messages become follow-ups) |
| "Resolved by AI" | Depends on the client; 50 to 80% is typical | A sudden drop usually means the knowledge base is missing something customers keep asking |

---

## When an alert fires

### "Dead letter: J-… (tenant)"

A job failed 3 times. The email includes the last error.

1. Look at the error. Typical causes:
   - Model quota or outage (`429`, `503`, `RESOURCE_EXHAUSTED`): wait for it to clear.
   - A broken tenant config (for example a diary id that doesn't exist): fix the row.
   - A bug: open the failed execution of *Hub 03* in n8n (Executions, filter by error) and look at the red node.
2. Replay:

   ```bash
   curl -s -X POST $H/admin -H "$ADMIN" -H 'content-type: application/json' \
     -d '{"action":"replay","job_id":"J-…"}'
   ```

   Replays are safe: anything already sent or booked for that job is skipped.

### "URGENT T-…" (to the client's staff)

An emergency message came in. The customer has already been sent the client's emergency text. Staff should call back before the time in the alert, then close the task with `reject` (nothing more to send) or `edit` (send a follow-up).

### "SLA breached: T-…" (to the client's owner)

A task wasn't handled in time. Escalation happens once per task. The task stays open until someone decides it.

### "n8n failure: …" (from the shared error handler)

A workflow failed outside the queue's own handling (for example the dashboard or a staff API call). The email links the execution. Intake failures matter most: the caller got a 5xx and will normally retry, and de-duplication makes that safe.

---

## Common tasks

**Process the queue now:** `curl -s -X POST $H/admin -H "$ADMIN" -H 'content-type: application/json' -d '{"action":"run-worker"}'`

**Run the SLA monitor now:** same with `"run-sla"`.

**Find out why a customer got a particular reply:** look up the job in `hub_audit` (stage `processed`). `detail` lists the route, category, sentiment, every reason, PII counts, tools used, guard problems and the booking reference.

**Change what always needs a person:** edit `approval_categories` in the tenant row. Takes effect on the next job; nothing to redeploy.

**Add an emergency trigger:** edit `red_flags` (a case-insensitive regex). Test it first, e.g. in a browser console: `new RegExp(flags, 'i').test('my dog ate grapes')`.

**Raise a client's budget:** edit `daily_token_budget`. Budgets reset at midnight UTC.

**Reset the demo:** `python3 hub/scripts/hub_reset.py` clears the queue, tasks, usage, audit, hub messages in the outbox and hub bookings. Tenants, knowledge and accounts are kept.

**Back up:** Data tables live in n8n's database. Back up the n8n database (SQLite file or Postgres) as usual; export workflows with `n8n export:workflow --all --separate --output=backup/`.

---

## Before going live

This repo is a working reference build. For real clients I'd also do the following:

- **TLS and a domain** in front of n8n (Caddy, nginx or a cloud load balancer). Webhook keys must never travel over plain HTTP.
- **Change every demo key**, the admin key and the dashboard password.
- **Postgres instead of SQLite** for n8n's own database, and regular backups.
- **Retention**: decide how long messages, tasks and audit rows are kept (UK GDPR). A scheduled workflow that deletes or anonymises rows older than N days per tenant is a small addition.
- **Data processing agreements** with each client and with the model provider. Redaction means card, NI and bank numbers never leave the hub, but names and message text do.
- **Exact token usage** from the model's response metadata instead of the estimate.
- **Monitoring of n8n itself** (uptime check on `/healthz`) so you know if the worker stopped.
- **Scaling**: see [DECISIONS.md, ADR-010](DECISIONS.md#adr-010-how-this-scales).
