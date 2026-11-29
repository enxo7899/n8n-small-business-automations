#!/usr/bin/env python3
"""Print a Markdown report of what the hub did with every job: message, route, reasons, what was sent.

    N8N_API_KEY=... python3 hub/scripts/hub_report.py > report.md
"""
import json, os, sys, urllib.request

BASE = os.environ.get("N8N_URL", "http://127.0.0.1:5678").rstrip("/")
KEY = os.environ.get("N8N_API_KEY") or sys.exit("Set N8N_API_KEY")


def get(path):
    return json.load(urllib.request.urlopen(urllib.request.Request(BASE + "/api/v1" + path, headers={"X-N8N-API-KEY": KEY})))


def rows(ids, table):
    out, cur = [], None
    while True:
        d = get(f"/data-tables/{ids[table]}/rows?limit=250" + (f"&cursor={cur}" if cur else ""))
        out += d["data"]
        cur = d.get("nextCursor")
        if not cur:
            return out


def quote(text, limit=700):
    text = str(text or "").strip()
    text = text if len(text) <= limit else text[:limit] + " …"
    return "\n".join("> " + line if line else ">" for line in text.splitlines()) or "> (empty)"


def main():
    ids = {t["name"]: t["id"] for t in get("/data-tables?limit=250")["data"]}
    jobs = sorted(rows(ids, "hub_queue"), key=lambda r: r["id"])
    tasks = {t["job_id"]: t for t in rows(ids, "hub_tasks")}
    outbox = {o["idempotency_key"]: o for o in rows(ids, "sb_outbox") if o.get("idempotency_key")}
    audit = {}
    for a in rows(ids, "hub_audit"):
        if a["stage"] == "processed":
            audit[a["job_id"]] = json.loads(a["detail"] or "{}")
    for j in jobs:
        jid = j["job_id"]
        d = audit.get(jid, {})
        print(f"### {jid} · {j['tenant_id']} · {j['channel']}\n")
        print(f"**From:** {j['sender_name'] or ''} `{j['sender']}`  ")
        print(f"**Outcome:** `{j['status']}` · route `{j['route'] or '-'}` · `{j['result_status'] or '-'}`"
              + (f" · task `{j['task_id']}`" if j.get("task_id") else "")
              + (f" · {j['latency_s']} s" if j.get("latency_s") is not None else "")
              + (f" · attempts {j['attempts']}" if j.get("attempts") else "") + "\n")
        print("**Message (as stored, after scrubbing):**\n")
        print(quote(j["body"], 400) + "\n")
        if d.get("category"):
            bits = [f"category `{d.get('category')}`", f"urgency `{d.get('urgency')}`", f"sentiment `{d.get('sentiment')}`",
                    f"PII items redacted: {d.get('pii_redacted')}"]
            if d.get("sensitive"):
                bits.append("sensitive: " + ", ".join(d["sensitive"]))
            if d.get("tools"):
                bits.append(f"tools: `{d['tools']}`")
            if d.get("booking_ref"):
                bits.append(f"booking `{d['booking_ref']}`")
            if d.get("guard"):
                bits.append("guard: " + "; ".join(d["guard"]))
            print("**Decision trail:** " + " · ".join(bits) + "\n")
        t = tasks.get(jid)
        if t:
            print(f"**Staff task `{t['task_id']}`** ({t['kind']}, {t['status']}"
                  + (f" by {t['decided_by']}" if t.get("decided_by") else "") + f"). Why a person: {t['reasons']}\n")
        for k, label in (("hub-ack:", "Sent to the customer first"), ("hub-reply:", "Reply sent"), ("hub-alert:", "Staff alert")):
            o = outbox.get(k + jid)
            if o:
                print(f"**{label}** ({o['channel']} to `{o['to']}`):\n")
                print(quote(o["body"]) + "\n")
        if j.get("last_error"):
            print(f"**Last error:** `{j['last_error']}`\n")
        print("---\n")


if __name__ == "__main__":
    main()
