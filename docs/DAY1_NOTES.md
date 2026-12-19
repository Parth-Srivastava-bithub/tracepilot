# Day 1 Notes — TracePilot (Easy Walkthrough)

Aaj humne **Phase 1 — Day 1 (`p1-t1` + `p1-t2`)** complete kiya. Is doc me simple language me likha hai ki kaunsi file kahan hai aur woh kya karti hai.

---

## 1. Aaj Kya-Kya Bana? (Files & Purpose)

| File | Kya karta hai (Simple Summary) |
| :--- | :--- |
| [pyproject.toml](file:///c:/Users/user/Documents/logger_agents/pyproject.toml) | Project ke saare Python packages (`google-adk[extensions]`, `fastapi`, `pydantic`, `pytest`) aur config list karta hai. |
| [.env](file:///c:/Users/user/Documents/logger_agents/.env) | Aapka `GROQ_API_KEY` aur default model (`groq/llama-3.3-70b-versatile`) yahan safe rakha hai (`.gitignore` me hai, GitHub pe nahi jayega). |
| [config.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/config.py) | `.env` se keys aur folder paths load karta hai taaki poore project me har file `get_settings()` se settings le sake. |
| [schemas.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/schemas.py) | Strict Pydantic data models — define karta hai ki Alert kaisa dikhega, Evidence kaisa hoga, aur Final Root Cause Report ka exact format kya hoga. |
| `data/incidents/*.json` | 5 realistic dummy incidents (DB pool full, `OOMKilled`, JWT expiry, Upstream 502, Bad deploy) jinpar agent aur `eval/` test honge. |
| `runbooks/*.md` | 5 chhote SOP / troubleshooting docs jo `RunbookRAGAgent` padhega. |
| `tests/` | `pytest` tests jo check karte hain ki schemas aur sample data bilkul sahi format me hain. |

---

## 2. Code Ko Samajhne Ke Key Concepts

### A) [schemas.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/schemas.py) — Data Ka Contract
Socho `schemas.py` ek **strict form** hai. Agar koi galat data bhejega toh Pydantic turant error de dega:
- **`AlertPayload`**: Jab error aata hai (e.g. `checkout-api` 500 de raha hai), toh alert isi format me aata hai (`extra="forbid"` matlab faltu unknown fields allowed nahi).
- **`EvidenceCitation`**: Agent jab bolega *"ye error log me mila"*, toh use `raw_excerpt` me exact log line/metric deni hogi. Isi se baad me hum **hallucination check** karenge.
- **`RemediationProposal`**: Agent jo fix suggest karega (`restart_service`, `rollback`, `scale_up`, ya safe `diagnostic`).
  - Isme ek special rule (`enforce_risk_policy`) laga hai: agar action risky hai (`restart_service`, `rollback`, `scale_up`), toh chahe koi kuch bhi pass kare, `requires_approval = True` ho jayega aur `AUTO_EXECUTED` status **block** ho jayega.
- **`RootCauseReport`**: TriageCoordinator ka final output — `summary`, `root_cause`, `category`, `confidence` (`0.0` se `1.0`), `citations`, `recommended_remediations`, aur `telemetry`.

### B) [config.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/config.py) — Groq + ADK Setup
- Hum Groq ke models use kar rahe hain (`groq/llama-3.3-70b-versatile`) Google ADK ke `LiteLlm` wrapper ke through.
- `get_settings()` `.env` read karta hai aur `os.environ["GROQ_API_KEY"]` set kar deta hai taaki ADK bina extra setup ke Groq call kar sake.

### C) `data/incidents/` + `runbooks/` — Agent Ka Sandbox
Har incident JSON file me 4 cheezein hain jo Day 2 ke custom tools padhenge:
1. `alert` — Alert ka payload
2. `logs` — Service ke `INFO` / `WARN` / `ERROR` logs
3. `stack_traces` — `trace_id` se linked traceback
4. `metrics` & `service_health` — CPU, memory, p95/p99 latency, DB connections, aur dependencies status

---

## 3. Aaj Kaise Run / Verify Karein?
Terminal me run karne ke liye:
```powershell
.venv\Scripts\python.exe -m pytest -v
```
Agla step (**Day 2**): `src/tracepilot/tools.py` me 5 simple custom tools likhna aur ADK `ParallelInvestigator` (3 sub-agents) banana!
