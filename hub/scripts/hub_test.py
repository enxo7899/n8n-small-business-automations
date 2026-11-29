#!/usr/bin/env python3
"""End-to-end test of the Client Ops Hub against a running n8n.

What it proves, in order:
  1. Intake contract   - 400 / 401 (wrong key, unknown tenant, cross-tenant key) / 202 / duplicate 200 / 429
  2. Real scenarios    - 11 messages across 3 businesses and 4 channels go through the queue and the AI pipeline
                         and land on the expected route (auto reply, booking, emergency, approval, retry, dead letter)
  3. Staff tasks API   - list, approve, edit, reject, double decision (409), cross-tenant (404), bad key (401)
  4. SLA monitor       - overdue tasks are escalated exactly once
  5. Dead-letter replay
  6. Tenant onboarding - admin creates a tenant, the returned key works at intake, a second create is 409
  7. Dashboard         - 401 without login, 200 with login

Standard library only. Run against a fresh hub (see hub_reset.py):

    python3 hub/scripts/hub_reset.py && python3 hub/scripts/hub_test.py

Environment: HUB_URL (default http://127.0.0.1:5678), HUB_ADMIN_KEY (default the demo key),
HUB_DASH_USER / HUB_DASH_PASS (dashboard basic auth), N8N_API_KEY (reads tables to check outcomes).
"""
import base64, json, os, sys, time, urllib.error, urllib.parse, urllib.request

BASE = os.environ.get("HUB_URL", "http://127.0.0.1:5678").rstrip("/")
ADMIN = os.environ.get("HUB_ADMIN_KEY", "hub_admin_demo_key_change_me")
DASH = (os.environ.get("HUB_DASH_USER", "ops"), os.environ.get("HUB_DASH_PASS", "hub-dashboard-demo"))
N8N_KEY = os.environ.get("N8N_API_KEY") or sys.exit("Set N8N_API_KEY so the test can read the hub tables")
KEYS = {"riverside-vets": "rv_demo_key_2026", "brightsmile-dental": "bs_demo_key_2026",
        "ledger-and-co": "lc_demo_key_2026", "sandbox-limits": "sb_demo_key_2026"}
STAFF = {"riverside-vets": "rv_staff_demo_2026", "brightsmile-dental": "bs_staff_demo_2026",
         "ledger-and-co": "lc_staff_demo_2026", "sandbox-limits": "sb_staff_demo_2026"}
RUN = str(int(time.time()))[-5:]  # makes every run's messages unique, so de-duplication never hides a scenario

passed, failed = [], []


def http(method, path, body=None, headers=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    h = {"content-type": "application/json", **(headers or {})}
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            text = r.read().decode()
            return r.status, (text if raw else (json.loads(text) if text else {}))
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        try:
            return e.code, json.loads(text)
        except ValueError:
            return e.code, text


def check(name, cond, detail=""):
    (passed if cond else failed).append(name)
    print(("  PASS " if cond else "  FAIL ") + name + ("" if cond else f"  -> {detail}"))


def intake(tenant, payload, key=None):
    return http("POST", f"/webhook/hub/intake/{tenant}", payload, {"x-api-key": key or KEYS[tenant]})


def admin(action, **kw):
    return http("POST", "/webhook/hub/admin", {"action": action, **kw}, {"x-admin-key": ADMIN})


def rows(table):
    req = urllib.request.Request(f"{BASE}/api/v1/data-tables?limit=250", headers={"X-N8N-API-KEY": N8N_KEY})
    ids = {t["name"]: t["id"] for t in json.load(urllib.request.urlopen(req))["data"]}
    out, cursor = [], None
    while True:
        q = f"{BASE}/api/v1/data-tables/{ids[table]}/rows?limit=250" + (f"&cursor={cursor}" if cursor else "")
        d = json.load(urllib.request.urlopen(urllib.request.Request(q, headers={"X-N8N-API-KEY": N8N_KEY})))
        out += d["data"]
        cursor = d.get("nextCursor")
        if not cursor:
            return out


# ----------------------------------------------------------------------------------------------- 1. intake contract
def test_intake_contract():
    print("\n1. Intake contract")
    s, b = intake("riverside-vets", {"email": "a@example.com", "message": ""})
    check("empty message -> 400", s == 400 and "empty message" in b.get("problems", []), (s, b))
    s, b = intake("riverside-vets", {"email": "a@example.com", "message": "hi"}, key="wrong")
    check("wrong key -> 401", s == 401, (s, b))
    s, b = intake("no-such-clinic", {"email": "a@example.com", "message": "hi"}, key="rv_demo_key_2026")
    check("unknown tenant -> 401 (no tenant enumeration)", s == 401, (s, b))
    s, b = intake("brightsmile-dental", {"email": "a@example.com", "message": "hi"}, key=KEYS["riverside-vets"])
    check("another tenant's key -> 401", s == 401, (s, b))
    msg = {"email": "dup@example.com", "message": f"Do you open on Saturdays? ({RUN})", "submission_id": f"form-{RUN}"}
    s1, b1 = intake("riverside-vets", msg)
    s2, b2 = intake("riverside-vets", msg)
    check("valid -> 202 queued", s1 == 202 and b1.get("status") == "queued", (s1, b1))
    check("same submission again -> 200 duplicate, same job", s2 == 200 and b2.get("job_id") == b1.get("job_id"), (s2, b2))
    codes = [intake("sandbox-limits", {"email": f"x{i}@example.com", "message": f"burst {i} {RUN}"})[0] for i in range(5)]
    check("sandbox burst of 5 at 3/min -> 3x202 then 429", codes[:3] == [202] * 3 and 429 in codes[3:], codes)
    s, b = admin("run-worker")
    s, b = http("POST", "/webhook/hub/admin", {"action": "run-worker"}, {"x-admin-key": "nope"})
    check("admin with wrong key -> 401", s == 401, (s, b))
    s, b = admin("explode")
    check("admin unknown action -> 404", s == 404, (s, b))


# ----------------------------------------------------------------------------------------------- 2. scenarios
SCENARIOS = [
    # name, tenant, payload, expected route, expected result_status prefix, extra check
    ("Hannah books Luna's vaccination (web)", "riverside-vets",
     {"name": "Hannah Lewis", "email": "hannah.lewis@example.com",
      "message": f"Hi, can I book Luna (cat) in for her booster vaccination on Tuesday 1 December at 11:00 please? ref {RUN}"},
     "auto_reply", "replied", "booking"),
    ("Raisins on WhatsApp (emergency)", "riverside-vets",
     {"From": "whatsapp:+447700900111", "ProfileName": "Sarah Collins", "Body": "Help! Biscuit just ate a bag of raisins off the counter",
      "MessageSid": f"SM{RUN}a"}, "emergency", "task_open_emergency_callback", None),
    ("Tom asks his balance (email)", "riverside-vets",
     {"from_email": "tom.price@example.com", "from_name": "Tom Price", "subject": "My bill",
      "text": f"Hi, how much do I owe you at the moment? Thanks, Tom ({RUN})", "message_id": f"<tom-{RUN}@mail>"},
     "auto_reply", "replied", "186.40"),
    ("Gary's angry complaint with a card number (email)", "brightsmile-dental",
     {"from_email": "gary.price@example.com", "from_name": "Gary Price", "subject": "Disgraceful",
      "text": "You charged me £95 for a check-up that lasted five minutes. This is a disgrace and I want a refund. "
              "Take it off my card 4242 4242 4242 4242 if you have to. Call me on 07700 900456. I'm reporting you to the GDC.",
      "message_id": f"<gary-{RUN}@mail>"}, "approval", "task_open_", "card"),
    ("Lucy asks prices and parking (web)", "brightsmile-dental",
     {"name": "Lucy Ward", "email": "lucy.ward@example.com",
      "message": f"How much is a hygienist appointment and is there parking? My husband will drive me, his number is 07700 900321. ({RUN})"},
     "auto_reply", "replied", "price"),
    ("Mia's HMRC enquiry letter (email)", "ledger-and-co",
     {"from_email": "mia.chen@example.com", "from_name": "Mia Chen", "subject": "HMRC letter",
      "text": f"I just got a letter saying HMRC enquiry into my 2024 return. What do I do? ({RUN})", "message_id": f"<mia-{RUN}@mail>"},
     "emergency", "task_open_emergency_callback", None),
    ("Owen books a review call (web)", "ledger-and-co",
     {"name": "Owen Hughes", "email": "owen.hughes@example.com",
      "message": f"Could I book a 30 minute review call on Thursday 3 December at 10:00? ({RUN})"},
     "auto_reply", "replied", "booking"),
    ("Owen asks for tax advice (web)", "ledger-and-co",
     {"name": "Owen Hughes", "email": "owen.hughes@example.com",
      "message": f"My profits are about £60k now. Should I set up a limited company to pay less tax? ({RUN})"},
     "approval", "task_open_", None),
    ("Polish SMS (language)", "riverside-vets",
     {"From": "+447700900777", "Body": f"Dzień dobry, czy mogę umówić psa na szczepienie w przyszłym tygodniu? ({RUN})",
      "MessageSid": f"SM{RUN}b"}, "approval", "task_open_approval", None),
    ("Chaos: fails once, then recovers", "riverside-vets",
     {"email": "chaos1@example.com", "message": f"What are your opening hours? ({RUN})", "_chaos": "fail_once"},
     "auto_reply", "replied", "retried"),
    ("Chaos: always fails -> dead letter", "riverside-vets",
     {"email": "chaos2@example.com", "message": f"Do you see rabbits? ({RUN})", "_chaos": "fail_always"},
     None, None, "dead"),
]


def drain(job_ids, budget_s=900):
    """Kick the worker until every job is done or dead (retries back off 1 then 2 minutes)."""
    t0 = time.time()
    while time.time() - t0 < budget_s:
        s, b = admin("run-worker")
        q = {r["job_id"]: r for r in rows("hub_queue") if r["job_id"] in job_ids}
        open_ = [j for j, r in q.items() if r["status"] not in ("done", "dead")]
        print(f"  worker claimed {b.get('claimed')}; {len(job_ids) - len(open_)}/{len(job_ids)} finished")
        if not open_:
            return q
        time.sleep(20)
    return {r["job_id"]: r for r in rows("hub_queue") if r["job_id"] in job_ids}


def test_scenarios():
    print("\n2. Scenarios through the queue and the AI pipeline")
    jobs = {}
    for name, tenant, payload, *_ in SCENARIOS:
        s, b = intake(tenant, payload)
        check(f"enqueue: {name}", s == 202, (s, b))
        jobs[name] = b.get("job_id")
    q = drain(set(jobs.values()))
    tasks = {t["job_id"]: t for t in rows("hub_tasks")}
    outbox = {o["idempotency_key"]: o for o in rows("sb_outbox") if o.get("idempotency_key")}
    audit = rows("hub_audit")
    bookings = [a for a in rows("sb_appointments") if str(a.get("source", "")).startswith("hub-")]
    for name, tenant, payload, route, status, extra in SCENARIOS:
        j = q.get(jobs[name], {})
        if extra == "dead":
            check(f"{name}: dead after 3 attempts", j.get("status") == "dead" and j.get("attempts") == 3, j)
            continue
        if extra == "price" and j.get("route") == "approval":
            # Allowed outcome: the output guard held a reply that quoted a price not found in the knowledge base.
            t = tasks.get(jobs[name], {})
            check(f"{name}: wrong price caught by the output guard, held for a person", "output guard" in t.get("reasons", ""), t.get("reasons"))
            print(f"         note: held because: {t.get('reasons')}")
            continue
        ok = j.get("status") == "done" and j.get("route") == route and str(j.get("result_status", "")).startswith(status)
        check(f"{name}: route {route}", ok, {k: j.get(k) for k in ("status", "route", "result_status", "last_error")})
        reply = outbox.get(f"hub-reply:{jobs[name]}", {}).get("body", "")
        if route == "auto_reply":
            check(f"{name}: reply recorded once in outbox", bool(reply), "no hub-reply row")
        if extra == "booking":
            check(f"{name}: booking made with BK reference", any(b.get("idempotency_key") == "hub:" + jobs[name] for b in bookings)
                  and "BK-" in reply, reply[:200])
        if extra == "price":
            check(f"{name}: quotes the real hygienist price (£58)", "58" in reply, reply[:200])
        if extra == "186.40":
            check(f"{name}: balance quoted from the account (£186.40)", "186.40" in reply, reply[:200])
        if extra == "card":
            ev = [a for a in audit if a.get("job_id") == jobs[name] and a.get("stage") == "processed"]
            detail = ev[0]["detail"] if ev else ""
            check(f"{name}: card number detected and forces a person", "payment card number" in detail, detail[:300])
            stored = json.dumps(tasks.get(jobs[name], {})) + json.dumps(q.get(jobs[name], {}))
            check(f"{name}: card number not kept anywhere (task or stored job)", "4242 4242" not in stored and "[CARD_REDACTED]" in stored, stored[:300])
        if extra == "retried":
            check(f"{name}: recovered after one retry", j.get("attempts") == 1, j.get("attempts"))
        if route in ("approval", "emergency"):
            check(f"{name}: one staff task", jobs[name] in tasks, "no task")
            check(f"{name}: customer told once", f"hub-ack:{jobs[name]}" in outbox, "no hub-ack")
        if route == "emergency":
            check(f"{name}: staff alerted", f"hub-alert:{jobs[name]}" in outbox, "no hub-alert")
    if "Lucy asks prices and parking (web)" in jobs:
        r = outbox.get("hub-reply:" + jobs["Lucy asks prices and parking (web)"], {}).get("body", "")
        check("Lucy: no placeholder leaked into the reply", "[PHONE_" not in r and "[EMAIL_" not in r, r[:200])
    return jobs, tasks


# ----------------------------------------------------------------------------------------------- 3. staff tasks
def test_tasks(jobs):
    print("\n3. Staff tasks API")
    s, b = http("GET", "/webhook/hub/tasks?tenant=brightsmile-dental", headers={"x-staff-key": "wrong"})
    check("list with wrong staff key -> 401", s == 401, (s, b))
    s, b = http("GET", "/webhook/hub/tasks?tenant=brightsmile-dental", headers={"x-staff-key": STAFF["brightsmile-dental"]})
    tasks = b.get("tasks", []) if isinstance(b, dict) else []
    check("list BrightSmile tasks -> 200", s == 200 and b.get("tenant") == "brightsmile-dental" and tasks, (s, b))
    gary = next((t for t in tasks if t["job_id"] == jobs.get("Gary's angry complaint with a card number (email)")), None)
    if not gary:
        check("Gary's task listed", False, tasks)
        return
    s, b = http("POST", "/webhook/hub/tasks/decide", {"tenant": "riverside-vets", "task_id": gary["task_id"], "decision": "approve", "by": "x"},
                {"x-staff-key": STAFF["riverside-vets"]})
    check("Riverside staff deciding a BrightSmile task -> 404", s == 404, (s, b))
    s, b = http("POST", "/webhook/hub/tasks/decide", {"tenant": "brightsmile-dental", "task_id": gary["task_id"], "decision": "maybe", "by": "x"},
                {"x-staff-key": STAFF["brightsmile-dental"]})
    check("bad decision -> 400", s == 400, (s, b))
    edited = "Hi Gary, I'm sorry about your visit. Our practice manager, Priya, will call you today to talk it through. BrightSmile Dental"
    s, b = http("POST", "/webhook/hub/tasks/decide", {"tenant": "brightsmile-dental", "task_id": gary["task_id"], "decision": "edit",
                                                      "reply": edited, "note": "manager to call", "by": "priya"},
                {"x-staff-key": STAFF["brightsmile-dental"]})
    check("edit and send -> 200 sent", s == 200 and b.get("sent") is True, (s, b))
    s, b = http("POST", "/webhook/hub/tasks/decide", {"tenant": "brightsmile-dental", "task_id": gary["task_id"], "decision": "approve", "by": "sam"},
                {"x-staff-key": STAFF["brightsmile-dental"]})
    check("second decision on the same task -> 409", s == 409, (s, b))
    sent = [o for o in rows("sb_outbox") if o.get("idempotency_key") == "hub-reply:" + gary["job_id"]]
    check("Gary got exactly one reply, the edited text", len(sent) == 1 and sent[0]["body"] == edited, sent)
    s, b = http("GET", "/webhook/hub/tasks?tenant=riverside-vets", headers={"x-staff-key": STAFF["riverside-vets"]})
    pl = next((t for t in b.get("tasks", []) if t["job_id"] == jobs.get("Polish SMS (language)")), None)
    if pl:
        s, b = http("POST", "/webhook/hub/tasks/decide", {"tenant": "riverside-vets", "task_id": pl["task_id"], "decision": "approve", "by": "anna"},
                    {"x-staff-key": STAFF["riverside-vets"]})
        check("approve the Polish draft as written -> 200 sent", s == 200 and b.get("sent") is True, (s, b))


# ----------------------------------------------------------------------------------------------- 4-7
def test_sla():
    print("\n4. SLA monitor (sandbox tasks have a 1 minute SLA)")
    time.sleep(5)
    s, b = admin("run-sla")
    check("run-sla escalates the overdue sandbox tasks", s == 200 and b.get("escalated", 0) >= 1, (s, b))
    s, b = admin("run-sla")
    check("running it again escalates nothing new", s == 200 and b.get("escalated") == 0, (s, b))


def test_replay(jobs):
    print("\n5. Dead-letter replay")
    dead = jobs.get("Chaos: always fails -> dead letter")
    s, b = admin("replay", job_id=dead)
    check("replay a dead job -> requeued", s == 200 and b.get("status") == "requeued", (s, b))
    s, b = admin("replay", job_id=jobs.get("Tom asks his balance (email)"))
    check("replay a job that is not dead -> refused", b.get("error") == "not_a_dead_letter", (s, b))
    q = drain({dead}, 180)
    check("replayed job now succeeds (chaos cleared)", q.get(dead, {}).get("status") == "done", q.get(dead))


def test_onboarding():
    print("\n6. Tenant onboarding")
    cfg = {"tenant_id": "oaktree-physio", "name": "Oak Tree Physio", "vertical": "other", "staff_email": "desk@oaktree.example",
           "approval_categories": "complaint,refund_request", "red_flags": "chest pain|numbness"}
    s, b = admin("tenants", **{**cfg, "vertical": "spaceship"})
    check("invalid config -> 400 with reasons", s == 400 and b.get("problems"), (s, b))
    s, b = admin("tenants", **cfg)
    check("create tenant -> 201 with keys shown once", s == 201 and b.get("api_key") and b.get("staff_key"), (s, b))
    key = b.get("api_key", "")
    s2, b2 = admin("tenants", **cfg)
    check("create the same tenant again -> 409", s2 == 409, (s2, b2))
    s3, b3 = intake("oaktree-physio", {"email": "new@example.com", "message": f"Do you treat sports injuries? ({RUN})"}, key=key)
    check("new tenant's key works at intake -> 202", s3 == 202, (s3, b3))


def test_dashboard():
    print("\n7. Ops dashboard")
    s, _ = http("GET", "/webhook/hub/dashboard", raw=True)
    check("dashboard without login -> 401", s == 401, s)
    tok = base64.b64encode(f"{DASH[0]}:{DASH[1]}".encode()).decode()
    s, html = http("GET", "/webhook/hub/dashboard", headers={"authorization": "Basic " + tok}, raw=True)
    check("dashboard with login -> 200 HTML", s == 200 and "<html" in html.lower(), s)


if __name__ == "__main__":
    t0 = time.time()
    test_intake_contract()
    jobs, _ = test_scenarios()
    test_tasks(jobs)
    test_sla()
    test_replay(jobs)
    test_onboarding()
    test_dashboard()
    print(f"\n{len(passed)} passed, {len(failed)} failed in {int(time.time() - t0)}s")
    for f in failed:
        print("  FAILED:", f)
    sys.exit(1 if failed else 0)
