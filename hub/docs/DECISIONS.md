# Design decisions

Short architecture decision records. Each one says what was decided, what else was considered, and when to revisit it.

| # | Decision |
|---|---|
| [001](#adr-001-accept-fast-process-in-a-worker) | Accept fast, process in a worker |
| [002](#adr-002-n8n-data-tables-as-the-store) | n8n data tables as the store |
| [003](#adr-003-claim-jobs-with-a-conditional-update) | Claim jobs with a conditional update |
| [004](#adr-004-exponential-backoff-and-a-dead-letter-queue) | Exponential backoff and a dead-letter queue |
| [005](#adr-005-the-model-classifies-code-decides) | The model classifies, code decides |
| [006](#adr-006-tenancy-by-row-with-hashed-keys) | Tenancy by row, with hashed keys |
| [007](#adr-007-redact-before-the-model-restore-after) | Redact before the model, restore after |
| [008](#adr-008-one-staff-task-per-job) | One staff task per job |
| [009](#adr-009-every-side-effect-has-a-key) | Every side effect has a key |
| [010](#adr-010-how-this-scales) | How this scales |

---

## ADR-001: Accept fast, process in a worker

**Decision.** Intake validates, authenticates, rate-limits, de-duplicates and enqueues, then returns `202`. All AI and side effects happen in a separate worker.

**Why.** Webhook senders (Twilio, form providers, mail forwarders) expect a quick answer and retry when they don't get one. If the AI ran inside the request, a slow model would cause timeouts, the sender would retry, and the same message would be processed twice. A queue also gives retries, priorities and a place for failed work to wait.

**Rejected.** Synchronous processing in the webhook (simpler, but couples intake to model latency and availability). n8n's *Respond immediately* mode followed by processing in the same execution (answers quickly, but no retries, no backlog, no priority).

**Revisit when.** Never for webhooks. For a chat widget that needs a live answer, add a synchronous path for that channel only.

---

## ADR-002: n8n data tables as the store

**Decision.** Queue, tasks, usage, audit, tenants, knowledge and accounts are n8n Data Tables.

**Why.** The whole system runs on one n8n with nothing else to provision, which matters for a small agency and for a reviewer who wants to run it. Data tables support the operations needed: filtered get with ordering, conditional update that returns the changed rows, upsert, delete.

**Rejected.** Postgres from day one (better at scale, but another service to run and secure for every deployment). Google Sheets or Airtable (no conditional update, so no safe claiming; rate limits; slower).

**Revisit when.** More than a few thousand jobs a day, several workers, or reporting needs SQL. See ADR-010. The workflows use a small set of operations (get with filter and order, conditional update, insert), each of which maps one-to-one to a Postgres node.

---

## ADR-003: Claim jobs with a conditional update

**Decision.** A worker owns a job only if `UPDATE … SET status='processing' WHERE job_id=? AND status='queued'` changes a row. A lease (`lease_until`, 5 minutes) lets other workers recover jobs from a worker that died.

**Why.** It's safe with any number of concurrent workers and needs no locks or extra infrastructure. It's the optimistic version of Postgres' `FOR UPDATE SKIP LOCKED`.

**Rejected.** Fetch-then-mark without a condition (two workers can both process a job). A single worker with n8n's "one execution at a time" (works until someone runs it manually, or n8n is scaled out).

**Trade-off.** Under heavy contention several workers fetch the same rows and most claims fail. At this scale that costs nothing. In Postgres, `SKIP LOCKED` removes it.

---

## ADR-004: Exponential backoff and a dead-letter queue

**Decision.** Node-level *Retry on fail* (3 × 3 s) for short blips; job-level retries after 1 and 2 minutes; dead letter after 3 failed attempts, with one alert and a replay endpoint.

**Why.** Model rate limits and brief outages are the common failures, and they need time, not immediate retries. A dead-letter queue makes failure visible instead of silent, and a replay that is safe by construction (ADR-009) means the fix is one API call.

**Rejected.** Unlimited retries (hides real bugs and burns budget). No job-level retries (a 30-second outage would turn into lost messages).

---

## ADR-005: The model classifies, code decides

**Decision.** The model does three things: triage into a fixed schema, write replies, choose tool calls. Everything with consequences (is it an emergency, does it need a person, is the reply safe, which customer's data can be read) is decided by code and tenant config.

**Why.** Small businesses can't absorb an AI mistake on an emergency, a refund or a tax question. Code is deterministic, testable, auditable and the same for every tenant; config makes it different per tenant without new prompts. It also makes prompt injection mostly harmless: there is nothing the model can be talked into that the code will then carry out.

**Rejected.** Letting the agent decide when to escalate (works most of the time, which isn't good enough). A second "judge" model checking the first (adds cost and a second thing that can be wrong; used for offline evaluation in Demo 11 instead).

---

## ADR-006: Tenancy by row, with hashed keys

**Decision.** One set of workflows and tables for all tenants. Every row carries `tenant_id`. Every tool and lookup is bound to the job's tenant in node parameters. Keys are stored as SHA-256 hashes.

**Why.** One deployment to maintain, and a new client is one admin call. Binding the tenant in node parameters, rather than trusting the model to pass the right id, makes cross-tenant access impossible from inside a conversation. Hashing means a leaked table doesn't leak working keys.

**Rejected.** A copy of the workflows per client (easy to start, painful to maintain at 20 clients). Tenant passed to tools by the model (one confused or manipulated model call away from a data leak).

**Note.** SHA-256 without a salt is fine for long random keys (40 hex characters, 160 bits) because they can't be guessed. It would not be fine for human-chosen passwords.

---

## ADR-007: Redact before the model, restore after

**Decision.** Cards (Luhn-checked), NI numbers and bank details are removed irreversibly before any model call. Email addresses and phone numbers become tokens (`[PHONE_1]`) that are restored after the model has written its reply.

**Why.** The model never needs payment or identity numbers, so they shouldn't leave the system. Contact details sometimes do need to appear in a reply ("we'll call you on …"), and tokens let that happen without the model ever seeing the real value. Messages with irreversible PII are always sent to a person, because the customer usually needs telling not to send that kind of thing by email.

**Rejected.** No redaction (simplest, but sends card numbers to a third party). Irreversible redaction of everything (replies can't mention a number the customer gave).

---

## ADR-008: One staff task per job

**Decision.** A job creates at most one task. When the agent decides a person is needed it calls `request_callback`, which writes nothing; the output guard sees the call and the job becomes one task of kind `callback`.

**Why.** The first version let `request_callback` insert its own task. For a message that also triggered an approval rule (Owen's tax question), staff saw two tasks for the same message, and approving one left the other open and eventually breaching its SLA. Making the task a single, deterministic step after the guard fixed it and simplified the decision API.

**Learned from.** The first end-to-end test run. See [TEST_RESULTS.md](TEST_RESULTS.md#bugs-the-tests-found).

---

## ADR-009: Every side effect has a key

**Decision.** Every message, booking, alert and decision is keyed by the job or task id, and the shared *Send message once* and *Book appointment* sub-workflows check the key before acting.

**Why.** It turns "at least once" processing (which is what retries, replays, crashed workers and double clicks give you) into "effectively once" for the customer. It's what makes the retry and replay design safe at all.

**Detail.** The reply key `hub-reply:{job}` is shared by the auto-reply path and the staff decision path, so a job can't receive both.

---

## ADR-010: How this scales

The current build is sized for an agency with tens of clients and up to a few thousand messages a day on one n8n instance. The worker handles 5 jobs a minute per run; Gemini's rate limit is the real ceiling long before n8n is.

Steps, in the order I'd take them:

1. **More throughput on one box.** Raise the worker batch size and run the schedule more often. Use a paid model tier to lift the rate limit.
2. **n8n queue mode.** Run n8n with `EXECUTIONS_MODE=queue`, Redis and several n8n workers. Nothing in the hub needs to change: concurrent workers are already safe (ADR-003).
3. **Postgres for hub data.** Move `hub_queue` and `hub_tasks` to Postgres. Claim with:

   ```sql
   UPDATE hub_queue SET status = 'processing', worker_id = $1, lease_until = now() + interval '5 minutes'
   WHERE job_id IN (
     SELECT job_id FROM hub_queue
     WHERE status = 'queued' AND available_at <= now()
     ORDER BY priority, received_at
     LIMIT 5
     FOR UPDATE SKIP LOCKED)
   RETURNING *;
   ```

   Add indexes on `(status, available_at, priority)` for the queue, `(tenant_id, status, sla_due)` for tasks, and `(tenant_id, received_at)` for rate limiting. Partition `hub_audit` by month.
4. **Rate limits in Redis** (`INCR` with a 60-second expiry per tenant) instead of counting rows.
5. **Fairness between tenants.** At high volume one busy client can delay others. Fetch per tenant in round-robin, or give each tenant a concurrency cap.
6. **A real message broker** (SQS, Pub/Sub, RabbitMQ) only if volumes go well beyond what Postgres comfortably handles. n8n has triggers for all of them.
