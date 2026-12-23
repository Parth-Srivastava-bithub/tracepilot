# TracePilot — Complete Overview & Step-by-Step Integration Guide

> **TracePilot** is a lightweight, self-hosted **Multi-Agent SRE Triage System** built with **Google ADK**, **FastAPI**, **React**, and **Docker**.  
> It inspects live Docker container logs, CPU/RAM metrics, health checks, and Markdown runbooks in parallel — produces a strictly grounded Root-Cause Analysis (RCA) with verified citations — and gates risky actions (`restart_service`, `rollback`, `scale_up`) behind Human-in-the-Loop (HITL) approval.

---

## 1. What We Built (Architecture Overview)

```text
  Your Website / App Containers (e.g. backend, frontend, worker)
         │
         │  (read logs / stats / health, restart ONLY after Approve)
         ▼
  ┌────────────────────────────────────────────────────────────────┐
  │                     TracePilot Container                       │
  │                                                                │
  │  1. React Diagnostic UI (/) — Light Frosted Industrial Theme   │
  │     • Tab 1: Summary & Fix (Verdict, Bugs Found, HITL Buttons) │
  │     • Tab 2: Logs & Raw Bugs (Telemetry + Verified Citations)  │
  │                                                                │
  │  2. FastAPI Backend (/api/*, /docs)                            │
  │     • GET  /api/health                                         │
  │     • GET  /api/presets  (live Docker containers or sandbox)   │
  │     • POST /api/triage                                         │
  │     • POST /api/approvals/{action_id}/approve | reject         │
  │                                                                │
  │  3. Google ADK Multi-Agent Pipeline (agents.py)                │
  │     ParallelInvestigator (3 agents running concurrently):      │
  │       • LogAnalyzerAgent  -> search_logs, get_stack_trace      │
  │       • MetricsAgent      -> get_latency_cpu_metrics, health   │
  │       • RunbookRAGAgent   -> search_runbooks (runbooks/*.md)   │
  │     -> TriageCoordinator (LlmAgent, output_schema=Pydantic)    │
  │                                                                │
  │  4. Multi-Provider Fallback LLM (llm.py)                       │
  │     Groq -> OpenAI -> Gemini -> Final Groq Retry -> Raise      │
  │                                                                │
  │  5. RemediationGuard HITL (guardrails.py)                      │
  │     • Safe diagnostics   -> AUTO_EXECUTED                      │
  │     • Risky mutations    -> PENDING_APPROVAL (Approve/Reject)  │
  │     • verify_citations() -> Deterministic grounding check      │
  └────────────────────────────────────────────────────────────────┘
```

---

## 2. Project Folder Structure

```text
tracepilot/
├── Dockerfile                 # Multi-stage build (React Vite + Python FastAPI)
├── pyproject.toml             # Dependencies (google-adk[extensions], fastapi, docker, httpx)
├── .env.example               # Safe API key & mode template
├── src/tracepilot/
│   ├── config.py              # Env loader + TRACEPILOT_MODE ("sandbox" | "docker")
│   ├── schemas.py             # Strict Pydantic v2 contracts & HITL safety validators
│   ├── llm.py                 # FallbackLlm (Groq -> OpenAI -> Gemini -> Groq retry)
│   ├── sandbox.py             # Deterministic JSON incident & runbook loader
│   ├── docker_tools.py        # Live /var/run/docker.sock adapter (logs, stats, health, restart)
│   ├── tools.py               # 5 typed ADK tools + TraceRecorder (ContextVar)
│   ├── agents.py              # ParallelInvestigator + TriageCoordinator + telemetry
│   ├── guardrails.py          # RemediationGuard HITL + verify_citations()
│   ├── api.py                 # FastAPI server serving both /api/* and built React UI
│   └── client.py              # Drop-in Python client + curl builder + .md/.json/.jsonl export
├── frontend/                  # Vite + React UI (Summary & Fix + Logs & Raw Bugs)
├── data/incidents/            # 5 sandbox incident fixtures for demos/tests
├── runbooks/                  # Markdown SOPs searched by RunbookRAGAgent
├── eval/                      # 36 golden scenarios + 4-metric benchmark runner
└── tests/                     # 28 pytest unit & integration tests
```

---

## 3. How Anyone Can Integrate TracePilot (3 Modes)

### Mode A: Drop-in for Any Docker Compose Website / VM (Recommended — 0 Code Change!)

Works for any app running on a GCP VM, AWS EC2, DigitalOcean, or local Docker host.

**Step 1:** Clone TracePilot next to your project folder:
```bash
git clone https://github.com/Parth-Srivastava-bithub/tracepilot.git
```

**Step 2:** Add the `tracepilot` service to your `docker-compose.yml`:
```yaml
  tracepilot:
    build:
      context: ../tracepilot
      dockerfile: Dockerfile
    container_name: tracepilot
    restart: unless-stopped
    environment:
      TRACEPILOT_MODE: docker
      TRACEPILOT_ENV: prod
      GROQ_API_KEY: ${GROQ_API_KEY}
      OPENAI_API_KEY: ${OPENAI_API_KEY:-}
      GEMINI_API_KEY: ${GEMINI_API_KEY:-}
      LLM_MODEL: groq/openai/gpt-oss-120b
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    networks:
      - your-app-network
```

**Step 3:** Expose it with Caddy (auto HTTPS) or Nginx:
```text
triage.your-domain.com {
    reverse_proxy tracepilot:8000
}
```

**Step 4:** Start `tracepilot` (your existing app containers stay untouched):
```bash
docker compose up -d --build tracepilot caddy
```

**Step 5:** Open `https://triage.your-domain.com`, pick any running container from the dropdown, and click **Run Triage**!
- Read-only checks (`docker logs`, `docker stats`, health) run automatically.
- Clicking **Approve & Execute** on `restart_service` executes a real graceful `docker restart <container>`.

---

### Mode B: Trigger from Python or `curl` (Saves `.md` & `.json` / `.jsonl` Logs)

**Python (`TracePilotClient`):**
```python
from tracepilot.client import TracePilotClient

with TracePilotClient(base_url="https://triage.your-domain.com", output_dir="triage_outputs") as client:
    res = client.trigger_alert(
        service="my-api",
        title="High 500 error rate",
        description="TimeoutError on /checkout",
        severity="critical",
    )
    print("Saved:", res["artifacts"])  # .md report, .json snapshot, triage_logs.jsonl
```

**CLI / `curl`:**
```bash
# Print ready-to-run curl command
python -m tracepilot.client --url https://triage.your-domain.com --service my-api --title "500 spike" --description "DB timeout" --print-curl

# Direct curl trigger
curl -sS -X POST "https://triage.your-domain.com/api/triage" \
  -H "Content-Type: application/json" \
  -d '{"alert_id":"alt-1","service":"my-api","severity":"critical","title":"500 spike","description":"DB timeout"}'
```

---

### Mode C: Local Demo & Evaluation (`TRACEPILOT_MODE=sandbox`)

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env   # Add GROQ_API_KEY
pytest -v              # 28 unit & integration tests (0 LLM calls)
python eval/run_eval.py  # 36-scenario benchmark across 4 metrics
```

---

## 4. Built-in Evaluation Results (36 Golden Scenarios)

| Metric | Baseline | After Prompt Tuning |
| :--- | :---: | :---: |
| **Tool Trajectory Accuracy** | 97.8% | **100.0%** |
| **Category Exact Match** | 97.2% | **100.0% (36/36)** |
| **Root-Cause Accuracy (LLM Judge)** | 87.2% | **93.6%** |
| **Citation Grounding Rate** | 82.9% | **95.0%** |
| **Latency (P50 / P95)** | 4774 ms / 9086 ms | **5446 ms / 6883 ms** |
| **Total Tokens / Est. Cost (36 runs)** | 751,373 / $0.225 | **583,123 / $0.175** |

---

## 5. Customizing Runbooks for Your Own Company

Drop your own Markdown SOPs / postmortems into `runbooks/*.md` (symptoms, root cause pattern, approved remediation steps). `RunbookRAGAgent` automatically indexes and cites them — no vector database setup required!
