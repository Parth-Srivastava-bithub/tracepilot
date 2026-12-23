# Day 1 — Phase 2 (`p1-t2`): Deterministic Incident Sandbox & Runbook SOP Corpus

> **Task:** `p1-t2` — Build deterministic incident sandbox and Runbook SOP corpus  
> **Goal:** Agent ko test karne ke liye realistic logs, stack traces, metrics, health checks, aur historical SOP docs (runbooks) ready rakhna — taaki har run 100% repeatable rahe.

---

## 1. Is Phase Me Hum Kya Kar Rahe Hain (Why This Matters?)

Real production me SRE agents Kubernetes logs, Prometheus metrics, aur Confluence runbooks padhte hain. Agar hum sirf random data use karein, toh:
- Agent kabhi sahi aur kabhi galat output dega (debug karna mushkil hoga).
- Day 6 ke `eval/` suite me accuracy score measure nahi ho payega.

Isliye humne **Deterministic Incident Sandbox** banaya hai: same input alert dene par tools hamesha exact same logs, metrics, aur runbooks return karenge.

---

## 2. Files Covered in Phase 2

| File / Folder | Role |
| :--- | :--- |
| `data/incidents/*.json` | 5 realistic microservice failure scenarios (logs, stack traces, metrics, health) |
| `runbooks/*.md` | 5 Markdown SOP docs jo `RunbookRAGAgent` search karega |
| [sandbox.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/sandbox.py) | Clean Python loader functions jo JSON incidents aur Markdown runbooks read + validate karte hain |
| [test_sandbox.py](file:///c:/Users/user/Documents/logger_agents/tests/test_sandbox.py) | 3 pytest tests jo saare JSONs, runbooks, aur `sandbox.py` functions ko verify karte hain |

---

## 3. Incident Scenarios (`data/incidents/*.json`)

| File | Service | Category | Key Error / Metric Signal |
| :--- | :--- | :--- | :--- |
| [db_pool_exhaustion.json](file:///c:/Users/user/Documents/logger_agents/data/incidents/db_pool_exhaustion.json) | `checkout-api` | `db_pool_exhaustion` | `QueuePool limit of size 20 overflow 10 reached`, `active_db_connections: 30/30`, p99 `4820ms` |
| [oom_killed.json](file:///c:/Users/user/Documents/logger_agents/data/incidents/oom_killed.json) | `recommendation-worker` | `oom_killed` | `Kernel OOM killer... exit_code=137`, `memory_percent: 99.4%`, `restarts: 6` |
| [jwt_expiry.json](file:///c:/Users/user/Documents/logger_agents/data/incidents/jwt_expiry.json) | `auth-gateway` | `jwt_expiry` | `ExpiredSignatureError`, `error_rate_percent: 92.4%`, CPU/latency normal |
| [upstream_502.json](file:///c:/Users/user/Documents/logger_agents/data/incidents/upstream_502.json) | `orders-proxy` | `upstream_502` | `502 Bad Gateway`, `CircuitBreaker OPEN`, `payment-processor: unreachable` |
| [bad_deploy.json](file:///c:/Users/user/Documents/logger_agents/data/incidents/bad_deploy.json) | `billing-service` | `bad_deploy` | `KeyError: 'STRIPE_WEBHOOK_V2_SECRET'`, `100%` error rate right after `v4.0.0` |

### Har Incident JSON Ka Structure
```text
incident JSON
├── incident_id     -> Unique ID (e.g. "inc-db-001")
├── category        -> Expected root-cause category (eval ground truth ke liye)
├── alert           -> AlertPayload schema se match karta alert object
├── logs            -> List of {timestamp, level, service, trace_id, message}
├── stack_traces    -> trace_id -> detailed Python traceback string
├── metrics         -> service -> cpu, memory, p50/p95/p99 latency, DB connections
└── service_health  -> service -> status, version, restarts, dependencies
```

---

## 4. Runbook SOP Corpus (`runbooks/*.md`)

Har failure category ka ek chhota, structured SOP doc hai jisme **Symptoms**, **Root Cause Pattern**, aur **Approved Remediation (HITL)** likha hai:
- [db_pool_exhaustion.md](file:///c:/Users/user/Documents/logger_agents/runbooks/db_pool_exhaustion.md)
- [oom_killed.md](file:///c:/Users/user/Documents/logger_agents/runbooks/oom_killed.md)
- [jwt_expiry.md](file:///c:/Users/user/Documents/logger_agents/runbooks/jwt_expiry.md)
- [upstream_502.md](file:///c:/Users/user/Documents/logger_agents/runbooks/upstream_502.md)
- [bad_deploy.md](file:///c:/Users/user/Documents/logger_agents/runbooks/bad_deploy.md)

---

## 5. Step-by-Step Code Walkthrough — [sandbox.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/sandbox.py)

Is file me 4 simple helper functions hain jinhe Day 2 ke diagnostic tools (`tools.py`) call karenge:

1. **`load_incidents(incidents_dir=None)`**
   - `get_settings().data_dir / "incidents"` folder me saari `.json` files alphabetical order me read karta hai.
   - Har file ke `"alert"` block ko `AlertPayload.model_validate(...)` se check karta hai taaki galat format wala data load hi na ho.
   - Agar folder missing ho toh crash karne ke bajaye empty list `[]` return karta hai.

2. **`get_incident(incident_id=None, service=None, incidents_dir=None)`**
   - `load_incidents()` ke result me loop karke exact `incident_id` (e.g. `"inc-db-001"`) ya alerted `service` (e.g. `"checkout-api"`) match karta hai.
   - Milte hi woh poora incident dict return karta hai; na mile toh `None`.

3. **`list_incident_alerts(incidents_dir=None)`**
   - Har incident se `"alert"` nikaal ke validated `AlertPayload` objects ki list banata hai (API presets aur UI dropdown ke liye helpful).

4. **`load_runbooks(runbooks_dir=None)`**
   - `get_settings().runbooks_dir` folder me saari `.md` files read karta hai.
   - Har runbook ko `{ "name": "db_pool_exhaustion", "filename": "db_pool_exhaustion.md", "content": "..." }` dict me return karta hai.

---

## 6. Verify Kaise Karein (`tests/test_sandbox.py`)

```powershell
.venv\Scripts\python.exe -m pytest tests/test_sandbox.py -v
```

[test_sandbox.py](file:///c:/Users/user/Documents/logger_agents/tests/test_sandbox.py) 3 checks run karta hai:
1. `data/incidents/*.json` ki har file valid JSON hai, uska `alert` `AlertPayload` pass karta hai, aur logs, metrics, aur health data present hai.
2. `runbooks/*.md` me kam se kam 5 non-empty Markdown SOP files exist karti hain.
3. `sandbox.py` ke `load_incidents()`, `get_incident()`, `list_incident_alerts()`, aur `load_runbooks()` sahi data aur `None` edge-case handle karte hain.

---

## 7. Phase 2 Checklist
- [x] 5 realistic JSON incident scenarios created in `data/incidents/`
- [x] 5 Markdown runbooks created in `runbooks/`
- [x] `src/tracepilot/sandbox.py` loader functions built with line-by-line comments
- [x] `tests/test_sandbox.py` validates every fixture, runbook, & loader function (3/3 passing)

**Next (Day 2):** `src/tracepilot/tools.py` (5 diagnostic tools + raw trace capture) aur `src/tracepilot/agents.py` (`ParallelInvestigator` + `TriageCoordinator`) banana!
