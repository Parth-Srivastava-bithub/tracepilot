# TracePilot — Backend, ADK Agents, HITL & React UI Study Guide (Easy Hinglish)

> **Purpose:** Yeh doc aapko poora system aasani se padhne aur samajhne ke liye banaya gaya hai. Har file chhoti rakhi gayi hai aur uski har line par comments likhe gaye hain.

---

## 1. Poora Flow Ek Nazar Me (End-to-End Picture)

Jab aap React UI me **"Run Triage"** dabate ho, toh request is raste se jaati hai:

```text
React UI (App.jsx + api.js)
   │  POST /api/triage
   ▼
FastAPI (api.py)
   │  run_triage(alert)
   ▼
ADK SequentialAgent (agents.py)
   ├── Step 1: ParallelInvestigator (3 agents ek saath)
   │     ├── LogAnalyzerAgent  ──► search_logs, get_stack_trace (tools.py)
   │     ├── MetricsAgent      ──► get_latency_cpu_metrics, check_service_health
   │     └── RunbookRAGAgent   ──► search_runbooks
   │         (har tool call + raw JSON TraceRecorder me save hota hai)
   │
   └── Step 2: TriageCoordinator (LlmAgent)
         └── {log_findings}, {metrics_findings}, {runbook_findings} padh ke
             strict Pydantic RootCauseReport JSON banata hai
   │
   ▼  (Har LLM call FallbackLlm ke through jaata hai:
   │   Groq -> OpenAI -> Gemini -> Groq Retry -> Crash)
   ▼
RemediationGuard (guardrails.py)
   ├── Safe diagnostic check  ──► AUTO_EXECUTED ✅
   ├── Risky fix (restart/rollback/scale_up) ──► PENDING_APPROVAL 🛑
   └── verify_citations()     ──► Har citation ko raw tool output se match karta hai
   │
   ▼
React UI wapas bundle dikhata hai:
   • RCA Summary + Telemetry (Latency, Tokens, Tool Trajectory)
   • Grounded Citations (VERIFIED IN TOOL OUTPUT vs UNGROUNDED)
   • HITL Approve / Reject buttons + Audit Log
```

---

## 2. Har File Kya Karti Hai? (Study Checklist)

### A) [config.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/config.py) & [llm.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/llm.py) — **Multi-Provider Fallback**
- `config.py` `.env` se teeno API keys load karke `os.environ` me export karta hai (`GROQ_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`).
- `llm.py` me `build_model_chain()` exact priority list banata hai:
  1. **Primary:** `groq/openai/gpt-oss-120b`
  2. **Secondary:** `openai/gpt-4o-mini`
  3. **Tertiary:** `gemini/gemini-2.5-flash`
  4. **Final Retry:** `groq/openai/gpt-oss-120b`
- `FallbackLlm(BaseLlm)` har LLM turn par is chain me loop karta hai. Agar Groq fail ho (rate limit/outage), toh automatically OpenAI, phir Gemini, phir ek aakhri baar Groq try karta hai — aur agar chaaron fail hon toh error raise ("crash") kar deta hai.

---

### B) [tools.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/tools.py) — **5 Diagnostic & RAG Tools + Trace Capture**
- **5 Typed Functions** (ADK inke docstrings & argument types padh ke decide karta hai kaise call karna hai):
  1. `search_logs(service, query, level)` — sandbox logs filter karta hai.
  2. `get_stack_trace(service, trace_id)` — exact Python traceback nikalta hai.
  3. `get_latency_cpu_metrics(service, time_window)` — CPU, memory, latency (`p50`/`p95`/`p99`), aur DB pool usage deta hai.
  4. `check_service_health(service)` — service status, version, restarts, aur dependency states batata hai.
  5. `search_runbooks(query, service, top_k)` — `runbooks/*.md` me keyword overlap score karke top matching SOPs laata hai.
- **`TraceRecorder` (`ContextVar`):**
  - Jab `with capture_tool_traces() as recorder:` chalta hai, toh har tool call ka naam (`recorder.tool_names`) aur uska exact JSON output (`recorder.raw_outputs`) automatically record ho jaata hai.
  - Isse humein **Tool Trajectory** aur **Citation Grounding Check** ke liye 100% deterministic proof milta hai.

---

### C) [agents.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/agents.py) — **ParallelInvestigator + TriageCoordinator**
- **3 Sub-Agents (`ParallelAgent`):**
  - `LogAnalyzerAgent` → `output_key="log_findings"`
  - `MetricsAgent` → `output_key="metrics_findings"`
  - `RunbookRAGAgent` → `output_key="runbook_findings"`
  - `ParallelInvestigator` teenon ko concurrent run karta hai aur unki findings session state me save karta hai.
- **`TriageCoordinator` (`LlmAgent`):**
  - State se `{log_findings}`, `{metrics_findings}`, `{runbook_findings}` padhta hai.
  - Is agent ke paas koi tool nahi hai, sirf `output_schema=RootCauseReport` hai — isliye Groq, OpenAI, aur Gemini teenon par bina tool+schema conflict ke cleanly structured JSON deta hai!
- **`run_triage(alert)`:**
  - `SequentialAgent([ParallelInvestigator, TriageCoordinator])` ko `InMemoryRunner` se chalata hai.
  - Timer se `duration_ms` aur ADK `Event.usage_metadata` se tokens + estimated USD cost nikal ke `report.telemetry` me attach karta hai.

---

### D) [guardrails.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/guardrails.py) — **RemediationGuard (HITL) + Citation Verifier**
- **`verify_citations(report, raw_tool_outputs)`:**
  - Har `citation.raw_excerpt` ko normalize karke check karta hai ki woh string sach me kisi tool ke raw output me aayi thi ya nahi (`grounded: True/False`).
- **`RemediationGuard` State Machine:**
  - `ActionType.DIAGNOSTIC` → immediately `AUTO_EXECUTED`.
  - `RESTART_SERVICE`, `ROLLBACK`, `SCALE_UP` → execution block karke `PENDING_APPROVAL` me hold karta hai.
  - `approve_action(action_id, decision)` → `PENDING_APPROVAL` → `APPROVED` + audit log entry.
  - `reject_action(action_id, decision)` → `PENDING_APPROVAL` → `REJECTED` + audit log entry.

---

### E) [api.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/api.py) — **FastAPI Endpoints**
- `GET /api/health` — Backend alive check
- `GET /api/presets` — 5 sandbox incident alerts load karta hai
- `POST /api/triage` — `run_triage` + `guard.process_report` chalata hai
- `GET /api/incidents` & `GET /api/incidents/{incident_id}` — Triaged incidents dikhata hai
- `POST /api/approvals/{action_id}/approve` & `/reject` — HITL decision endpoints

---

### F) `frontend/src/` ([api.js](file:///c:/Users/user/Documents/logger_agents/frontend/src/api.js) & [App.jsx](file:///c:/Users/user/Documents/logger_agents/frontend/src/App.jsx)) — **React Dashboard**
- **`api.js`:** FastAPI endpoints ke liye chhote `fetch` wrapper functions (`/api/*` Vite proxy ke through FastAPI par jaate hain).
- **`App.jsx`:** 4 clean sections:
  1. **Incident Trigger:** Preset dropdown + editable JSON + **Run Triage** button
  2. **RCA Dashboard:** Category, severity, confidence %, summary, root cause, aur latency/tokens/trajectory cards
  3. **Grounded Citations Viewer:** Har citation ke saath `VERIFIED IN TOOL OUTPUT` (green) ya `UNGROUNDED` (red) badge
  4. **RemediationGuard HITL Panel:** Risky actions ke liye **Approve & Execute** / **Reject** buttons + live HITL Audit Log

---

## 3. Locally Run Kaise Karein?

### Terminal 1 — FastAPI Backend Start Karna
```powershell
.venv\Scripts\uvicorn.exe tracepilot.api:app --reload --port 8000
```
*(Swagger UI check karne ke liye: `http://127.0.0.1:8000/docs`)*

### Terminal 2 — React Frontend Start Karna
```powershell
cd frontend
npm run dev
```
*(Browser me kholein: `http://localhost:5173`)*

### Tests & Live Pipeline Verification
```powershell
# Fast unit tests (no LLM calls)
.venv\Scripts\python.exe -m pytest -v

# Live multi-incident verification across all 5 sandbox scenarios
.venv\Scripts\python.exe scripts\verify_pipeline.py
```
