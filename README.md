# TracePilot — Multi-Agent SRE Triage System

**TracePilot** is an AI-powered SRE incident triage system built with **Google ADK**, **FastAPI**, **React**, and a **36-scenario evaluation suite**. When an alert fires, it runs three specialist investigators in parallel (`LogAnalyzerAgent`, `MetricsAgent`, `RunbookRAGAgent`), synthesizes a strictly grounded Pydantic `RootCauseReport`, gates risky remediations (`restart_service`, `rollback`, `scale_up`) behind Human-in-the-Loop (HITL) approval, and benchmarks every prompt/model change across 4 core metrics.

---

## Architecture

```mermaid
flowchart LR
    UI["React Dashboard\n(Trigger, RCA, Citations, HITL)"] --> API["FastAPI (api.py)"]
    API --> PIPE["Google ADK SequentialAgent"]
    subgraph PIPE["ADK Multi-Agent Pipeline"]
        direction TB
        PI["ParallelInvestigator (ParallelAgent)\n1. LogAnalyzerAgent (logs + stack traces)\n2. MetricsAgent (latency/CPU + health)\n3. RunbookRAGAgent (Markdown SOP search)"] --> TC["TriageCoordinator (LlmAgent)\noutput_schema=RootCauseReport"]
    end
    PI --> TOOLS["Typed Tools + TraceRecorder"]
    TC --> GUARD["RemediationGuard (HITL)\nSafe -> AUTO_EXECUTED\nRisky -> PENDING_APPROVAL"]
    PIPE --> LLM["FallbackLlm\nGroq -> OpenAI -> Gemini -> Groq Retry"]
```

---

## Evaluation Benchmark (`eval/` — 36 Golden Scenarios)

Evaluated across 6 categories (`db_pool_exhaustion`, `oom_killed`, `jwt_expiry`, `upstream_502`, `bad_deploy`, and `unknown` red-herring alerts):

| Metric | Baseline | After Prompt Tuning | How It Is Measured |
| :--- | :---: | :---: | :--- |
| **Tool Trajectory Accuracy** | 97.8% | **100.0%** | Deterministic tool recall + zero unauthorized risky auto-execution |
| **Category Exact Match** | 97.2% | **100.0%** | Exact match across all 36 scenarios (`36/36`) |
| **Root-Cause Accuracy (LLM Judge)** | 87.2% | **93.6%** | LLM-as-a-Judge grading against ground-truth root causes |
| **Citation Grounding Rate** | 82.9% | **95.0%** | Deterministic substring verification against raw captured tool outputs |
| **Latency (P50 / P95)** | 4774ms / 9086ms | **5446ms / 6883ms** | End-to-end `InMemoryRunner` wall-clock latency |
| **Total Tokens / Est. Cost (36 runs)** | 751,373 / $0.225 | **583,123 / $0.175** | Aggregated from ADK `Event.usage_metadata` |

---

## Quick Start (Local Dev)

### 1. Backend (Python 3.12 + FastAPI)
```powershell
uv venv --python 3.12
uv pip install -e ".[dev]"
copy .env.example .env   # Add GROQ_API_KEY (plus optional OPENAI_API_KEY / GEMINI_API_KEY)
.venv\Scripts\uvicorn.exe tracepilot.api:app --reload --port 8000
```

### 2. Frontend (React + Vite)
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` (or Swagger API docs at `http://127.0.0.1:8000/docs`).

### 3. Tests & Evaluation Suite
```powershell
# Unit & integration tests (0 LLM calls)
.venv\Scripts\python.exe -m pytest -v

# Full 36-scenario benchmark (LLM Judge + Grounding + Latency/Cost)
.venv\Scripts\python.exe eval\run_eval.py
```

---

## Docker & Cloud Deployment

A single multi-stage `Dockerfile` compiles the React Vite bundle and serves both the UI (`/`) and FastAPI (`/api/*`, `/docs`) on port `8000`:

```powershell
docker build -t tracepilot:latest .
docker run --rm -p 8000:8000 --env-file .env tracepilot:latest
```

### Deploy to GCP Cloud Run
```bash
gcloud run deploy tracepilot \
  --source . \
  --region asia-south1 \
  --allow-unauthenticated \
  --set-env-vars "GROQ_API_KEY=..."
```
Or run on your GCP VM (`triage.34-47-207-124.sslip.io`) with `docker run -d -p 8000:8000 --env-file .env tracepilot:latest` behind Caddy/Nginx reverse proxy.
