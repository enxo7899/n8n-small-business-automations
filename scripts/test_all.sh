#!/usr/bin/env bash
# Runs every demo scenario against an n8n instance where the workflows are imported + published
# and 00 · Setup has been executed. Usage: N8N=http://localhost:5678 ./scripts/test_all.sh
set -u
N8N=${N8N:-http://localhost:5678}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
hr(){ printf '\n\033[1m== %s\033[0m\n' "$1"; }
post(){ curl -s -m 180 -X POST "$N8N/webhook/$1" -H 'content-type: application/json' -d "$2"; echo; }
S="$ROOT/demos/01-vet-enquiry-triage/sample_enquiries.json"
sample(){ python3 -c "import json,sys;print(json.dumps(json.load(open('$S'))['$1']))"; }

hr "Demo 1: booking request";              post vet-enquiry "$(sample booking)"
hr "Demo 1: chocolate ingestion (AI flags emergency)"; post vet-enquiry "$(sample emergency_ai)"
hr "Demo 1: blocked cat hidden in a 'quick question'"; post vet-enquiry "$(sample emergency_rule_override)"
hr "Demo 1: price question -> reception";  post vet-enquiry "$(sample question)"
hr "Demo 1: SAME booking email delivered again (expect duplicate_ignored)"; post vet-enquiry "$(sample booking)"

chat(){ curl -s -m 180 -X POST "$N8N/webhook/brightsmile-receptionist/chat" -H 'content-type: application/json' \
  -d "{\"action\":\"sendMessage\",\"sessionId\":\"$1\",\"chatInput\":$(python3 -c 'import json,sys;print(json.dumps(sys.argv[1]))' "$2")}" \
  | python3 -c 'import sys,json
raw=sys.stdin.read().strip().splitlines()
try:
  objs=[json.loads(l) for l in raw if l.strip()]
  t="".join(o.get("content","") for o in objs if o.get("type")=="item") or objs[0].get("output","")
except Exception: t="\n".join(raw)
print("Ava:",t)'; }
SID="test-$(date +%s)"
hr "Demo 2: AI receptionist conversation ($SID)"
for m in "Hi, how much is a new patient check-up and is there parking?" \
         "Can I book one for next Wednesday after 5pm?" \
         "The first time you offered please. I'm Daniel Moore, daniel.moore@example.com, 07700 900789" \
         "Yes that's right" \
         "Sorry, did that go through? Book it again just in case" \
         "Also I'd like to cancel my wife's appointment on Friday, she's Sophie Moore"; do
  echo "You: $m"; chat "$SID" "$m"; sleep 5; done

D3="$ROOT/demos/03-accountant-invoice-intake"
up(){ curl -s -m 180 -X POST "$N8N/webhook/invoice-intake" -F client_firm="Harbour Physio Ltd" -F "file=@$D3/$1;type=application/pdf" -w '  [HTTP %{http_code}]'; echo; }
hr "Demo 3: clean invoice";        up invoice_clean_cloudnine.pdf
hr "Demo 3: VAT doesn't add up";   up invoice_bad_vat_brightsparks.pdf
hr "Demo 3: client resends the clean invoice (expect 409 duplicate)"; up invoice_clean_cloudnine.pdf

hr "Demo 4: open '40 · Demo 4' in n8n and click 'Execute workflow' (or wait for the hourly schedule)"
