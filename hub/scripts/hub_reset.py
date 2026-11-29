#!/usr/bin/env python3
"""Reset the Client Ops Hub demo data (queue, tasks, usage, audit, hub messages, hub bookings).

Tenants, knowledge base and accounts are kept; the tenant created by the onboarding test is removed.
Uses the n8n public API. Needs N8N_API_KEY in the environment (Settings -> n8n API).

    N8N_API_KEY=... python3 hub/scripts/hub_reset.py
"""
import json, os, sys, urllib.parse, urllib.request

BASE = os.environ.get("N8N_URL", "http://127.0.0.1:5678").rstrip("/")
KEY = os.environ.get("N8N_API_KEY") or sys.exit("Set N8N_API_KEY (n8n Settings -> n8n API)")


def api(method, path):
    req = urllib.request.Request(BASE + "/api/v1" + path, method=method, headers={"X-N8N-API-KEY": KEY})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
        return json.loads(body) if body else {}


def tables():
    return {t["name"]: t["id"] for t in api("GET", "/data-tables?limit=250")["data"]}


def delete_rows(table_id, *filters):
    f = urllib.parse.quote(json.dumps({"type": "and", "filters": list(filters)}))
    api("DELETE", f"/data-tables/{table_id}/rows/delete?filter={f}")


def main():
    t = tables()
    everything = {"columnName": "id", "condition": "gte", "value": 0}
    for name in ("hub_queue", "hub_tasks", "hub_usage", "hub_audit"):
        if name in t:
            delete_rows(t[name], everything)
            print("cleared", name)
    if "sb_outbox" in t:
        delete_rows(t["sb_outbox"], {"columnName": "idempotency_key", "condition": "like", "value": "hub%"})
        delete_rows(t["sb_outbox"], {"columnName": "idempotency_key", "condition": "eq", "value": None})
        print("cleared hub messages from sb_outbox")
    if "sb_appointments" in t:
        delete_rows(t["sb_appointments"], {"columnName": "source", "condition": "like", "value": "hub-%"})
        print("cleared hub bookings from sb_appointments")
    if "hub_tenants" in t:
        delete_rows(t["hub_tenants"], {"columnName": "tenant_id", "condition": "eq", "value": "oaktree-physio"})
        print("removed onboarding test tenant")


if __name__ == "__main__":
    main()
