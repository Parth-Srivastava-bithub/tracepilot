# TracePilot Python Client & `curl` Integration Guide (Easy Hinglish)

> **Purpose:** Kisi bhi external Python app, script, ya CI/CD pipeline se TracePilot ko trigger karna aur automatic `.md` RCA reports + `.json` / `.jsonl` logs save karna.

---

## 1. Python Library (`TracePilotClient`) Se Integrate Karna

[client.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/client.py) me `TracePilotClient` hai jo aapke project me 3 lines me lag jaata hai:

```python
from tracepilot.client import TracePilotClient

with TracePilotClient(base_url="http://127.0.0.1:8000", output_dir="triage_outputs") as client:
    result = client.trigger_alert(
        service="checkout-api",
        title="High 500 error rate on checkout-api",
        description="5xx jumped to 34% after v2.4.1 deploy",
        severity="critical",
    )
    print("Saved files:", result["artifacts"])
    print("Equivalent curl:", result["curl"])
```

Jab `trigger_alert()` chalta hai, toh `triage_outputs/` me **3 files automatically** banti hain:
1. `<incident_id>.md` — Human-readable Markdown RCA report (Summary, Root Cause, Verified Citations, HITL Actions)
2. `<incident_id>.json` — Full structured JSON snapshot
3. `triage_logs.jsonl` — Append-only JSON Lines log (har triage run ek nayi line me append hota hai)

### HITL Approve / Reject Python Se Karna
```python
client.approve("act-1", reviewer="parth", comment="Verified pool leak")
# ya
client.reject("act-1", reviewer="parth", comment="False alarm")
```

---

## 2. Terminal / `curl` Se Trigger Karna

Aap CLI se seedha `curl` command generate kar sakte ho ya directly trigger kar sakte ho:

```powershell
# Sirf ready-made curl command print karne ke liye:
.venv\Scripts\python.exe -m tracepilot.client --service checkout-api --title "500 spike" --description "DB timeout" --print-curl

# Seedha trigger karke triage_outputs/ me .md aur .json/.jsonl save karne ke liye:
.venv\Scripts\python.exe -m tracepilot.client --service checkout-api --title "500 spike" --description "DB timeout" --severity critical --out triage_outputs
```

Direct `curl` example:
```bash
curl -sS -X POST "http://127.0.0.1:8000/api/triage" \
  -H "Content-Type: application/json" \
  -d '{"alert_id":"alt-1","service":"checkout-api","severity":"critical","title":"High 500s","description":"QueuePool exhausted"}'
```
