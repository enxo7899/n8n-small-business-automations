# API reference

Base URL: `http://<your-n8n>/webhook/hub`. All bodies are JSON (`content-type: application/json`) except the dashboard, which returns HTML.

| Endpoint | Auth | Purpose |
|---|---|---|
| [`POST /intake/{tenant}`](#post-intaketenant) | `x-api-key` (per tenant) | Submit a customer message from any channel |
| [`GET /tasks?tenant=`](#get-taskstenant) | `x-staff-key` (per tenant) | Open staff tasks, most urgent first |
| [`POST /tasks/decide`](#post-tasksdecide) | `x-staff-key` (per tenant) | Approve, edit or reject a task |
| [`POST /admin`](#post-admin) | `x-admin-key` | Onboard a tenant, replay a dead letter, run the worker or SLA monitor |
| [`GET /dashboard`](#get-dashboard) | HTTP basic auth | Live ops dashboard |

Error bodies always have an `error` field.

---

## `POST /intake/{tenant}`

Accepts one message and queues it for processing. Returns in milliseconds; no AI runs during the request.

**Headers:** `x-api-key: <tenant API key>`

**Body:** one of four shapes, detected automatically.

<details open>
<summary>Web form / chat</summary>

```json
{
  "name": "Hannah Lewis",
  "email": "hannah.lewis@example.com",
  "subject": "Booking",                 // optional, default "Website enquiry"
  "message": "Can I book Luna in for her booster on Tuesday at 11?",
  "submission_id": "form-8812"          // optional; used for de-duplication
}
```
</details>

<details>
<summary>Email (from a Gmail / Outlook trigger or an inbound-parse service)</summary>

```json
{
  "from_email": "tom.price@example.com",
  "from_name": "Tom Price",
  "subject": "My bill",
  "text": "Hi, how much do I owe you at the moment?",
  "message_id": "<CAF=abc@mail.gmail.com>"
}
```
</details>

<details>
<summary>WhatsApp or SMS (Twilio's webhook fields, as JSON)</summary>

```json
{
  "From": "whatsapp:+447700900111",     // no "whatsapp:" prefix = SMS
  "ProfileName": "Sarah Collins",
  "Body": "Help! Biscuit just ate a bag of raisins",
  "MessageSid": "SM5f2c…"
}
```
</details>

<details>
<summary>Voice (end-of-call transcript from a voice platform)</summary>

```json
{
  "from": "+447700900222",
  "name": "James",
  "transcript": "Caller asked whether the clinic is open on Saturday…",
  "call_id": "call_7781"
}
```
</details>

Test-only field on any shape: `"_chaos": "fail_once" | "fail_always"` makes processing fail on purpose.

**Responses**

| Status | When | Body |
|---|---|---|
| `202` | Queued | `{"status":"queued","job_id":"J-1LZRYCCOGL","priority":"urgent"}` (`priority` is `urgent` or `normal`) |
| `200` | Same message already received (same provider id, or same sender + text) | `{"status":"duplicate","job_id":"J-…","job_status":"done"}` |
| `400` | Payload problems (all listed) | `{"error":"bad_request","problems":["empty message","no sender (email or phone) found"]}` |
| `401` | Unknown tenant, missing key, wrong key, or another tenant's key | `{"error":"unauthorised"}` |
| `403` | Tenant suspended | `{"error":"tenant_suspended"}` |
| `429` | Over the tenant's per-minute limit | `{"error":"rate_limited","limit_per_min":3,"retry_after_s":60}` |

Validation rules: tenant id `[a-z0-9-]{3,40}`; body 1 to 8000 characters; a sender (email or phone) is required.

---

## `GET /tasks?tenant=`

**Headers:** `x-staff-key: <tenant staff key>`

```bash
curl -s "$H/tasks?tenant=riverside-vets" -H 'x-staff-key: rv_staff_demo_2026'
```

**200**

```json
{
  "tenant": "riverside-vets",
  "open": 2,
  "breached": 0,
  "tasks": [
    {
      "task_id": "T-1LZRYCCOGL",
      "job_id": "J-1LZRYCCOGL",
      "kind": "emergency_callback",
      "category": "emergency",
      "customer": "Sarah Collins <+447700900111>",
      "channel": "whatsapp",
      "reasons": "red flag: \"raisin\"",
      "message": "Help! Biscuit just ate a bag of raisins off the counter",
      "draft_reply": "Hi Sarah, This sounds like an emergency. Please call Riverside Vets now on 01632 960 123 …",
      "sla_due": "2026-11-29T22:17:39.284Z",
      "minutes_left": 9,
      "escalated": false
    }
  ]
}
```

`kind` is one of:

| kind | Meaning | `draft_reply` |
|---|---|---|
| `approval` | The AI wrote a reply but a rule says a person must check it | the AI draft |
| `callback` | The agent decided the customer needs a person | the AI's holding reply |
| `emergency_callback` | A red flag matched; the customer already has the emergency text | the emergency text that was sent |
| `follow_up` | The tenant's AI budget was spent; no AI ran | empty |

`minutes_left` is negative when the task is late. Tasks are sorted by `sla_due`, earliest first.

**401** if the staff key doesn't match the tenant.

---

## `POST /tasks/decide`

**Headers:** `x-staff-key: <tenant staff key>`

```json
{
  "tenant": "brightsmile-dental",
  "task_id": "T-11H0O1MJHW",
  "decision": "edit",               // approve | edit | reject
  "reply": "Hi Gary, I'm sorry …",  // required for edit; ignored otherwise
  "note": "manager to call",        // optional, stored on the task and in the audit
  "by": "priya"                     // who decided
}
```

| decision | Effect |
|---|---|
| `approve` | Sends `draft_reply` as written. Not allowed on tasks with no draft. |
| `edit` | Sends `reply` instead of the draft |
| `reject` | Closes the task, sends nothing |

**Responses**

| Status | When | Body |
|---|---|---|
| `200` | Decided | `{"status":"edited","task_id":"T-…","sent":true}` |
| `400` | Bad decision, `edit` without `reply`, `approve` with no draft | `{"error":"decision must be approve, edit or reject"}` |
| `401` | Wrong staff key | `{"error":"unauthorised"}` |
| `404` | No such task **for this tenant** (including another tenant's task) | `{"error":"task_not_found"}` |
| `409` | Already decided, or someone else decided a moment earlier | `{"error":"already_decided"}` |

The reply is sent with idempotency key `hub-reply:{job_id}`, so a job can only ever get one reply whether it came from the AI or from staff.

---

## `POST /admin`

**Headers:** `x-admin-key: <admin key>`

All actions are `POST` with an `action` field.

### `tenants`: onboard a client

```json
{
  "action": "tenants",
  "tenant_id": "oaktree-physio",
  "name": "Oak Tree Physio",
  "vertical": "other",                          // vet | dental | accounting | other
  "staff_email": "desk@oaktree.example",
  "owner_email": "owner@oaktree.example",       // optional, default staff_email
  "diary_id": "",                               // optional; leave empty if no booking diary
  "rate_limit_per_min": 20,                     // optional
  "daily_token_budget": 50000,                  // optional
  "sla_minutes_urgent": 30,                     // optional
  "sla_minutes_normal": 480,                    // optional
  "approval_categories": "complaint,refund_request",  // optional
  "red_flags": "chest pain|numbness",           // optional, must be a valid regex
  "emergency_message": "Please call 999 …",     // optional
  "tone": "friendly and professional"           // optional
}
```

| Status | Body |
|---|---|
| `201` | `{"status":"created","tenant_id":"oaktree-physio","intake_url":"/webhook/hub/intake/oaktree-physio","api_key":"<40 hex>","staff_key":"<40 hex>","note":…}`. **The keys are shown once**; only their hashes are stored. |
| `400` | `{"error":"invalid_config","problems":["vertical: vet | dental | accounting | other"]}` |
| `409` | `{"error":"tenant_exists"}` |

### `replay`: retry a dead letter

```json
{"action": "replay", "job_id": "J-0XQ1…"}
```

Returns `{"status":"requeued","job_id":"J-…"}`, or `{"error":"not_a_dead_letter"}` if the job isn't `dead`. Attempts are reset and any test fault is cleared. The job is processed on the next worker run.

### `run-worker`

```json
{"action": "run-worker"}
```

Runs one worker pass now and waits for it. Returns `{"status":"worker_ran","claimed":5}`. The worker also runs every minute on its own.

### `run-sla`

```json
{"action": "run-sla"}
```

Runs the SLA monitor now. Returns `{"status":"sla_ran","escalated":2}`.

| Status | When |
|---|---|
| `401` | Wrong or missing admin key |
| `404` | Unknown action: `{"error":"unknown_action"}` |

---

## `GET /dashboard`

HTTP basic auth (an n8n *Basic Auth* credential on the webhook). Returns a self-contained HTML page that refreshes every 30 seconds. `401` without credentials.

---

## Idempotency keys you'll see in the outbox

| Key | Message |
|---|---|
| `hub-reply:{job_id}` | The reply (automatic or staff-decided) |
| `hub-ack:{job_id}` | "We'll reply by …", or the emergency text |
| `hub-alert:{job_id}` | Urgent alert to the tenant's staff |
| `hub-sla:{task_id}` | SLA breach escalation to the tenant owner |
| `dlq:{job_id}` | Dead-letter alert to ops |
