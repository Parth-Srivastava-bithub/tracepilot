# TracePilot / AegisOps — Multi-Agent SRE Triage System (Design Doc)

> **Status:** Draft v1 (Pre-implementation — for architecture & scope discussion)  
> **Goal:** Build a production-grade, interview-ready Multi-Agent SRE Triage System using Google ADK patterns, Human-in-the-Loop (HITL) remediation guardrails, and a deterministic + LLM-as-a-Judge evaluation suite.

---

## 1. System Overview

When an alert or production error fires, **TracePilot / AegisOps** automatically ingests the alert payload, runs parallel root-cause investigations across logs, metrics, and historical runbooks, produces a strictly grounded structured Root-Cause Analysis (RCA) report, and gates any mutating remediation actions behind human approval.

### Core Design Principles
1. **Textbook Google ADK Multi-Agent Patterns**: Clear separation of orchestration (`LlmAgent`), concurrent evidence gathering (`ParallelAgent`), and safety-gated execution (HITL).
2. **Zero-Hallucination Grounding**: Every cited log line, stack frame, error code, or metric value in the final RCA must trace back to an actual tool output.
3. **Eval-First Engineering**: A built-in `eval/` suite of 30–50 realistic incident scenarios that measures regressions on every prompt, model, or code change.
4. **Reproducible Sandbox + Adapter-Ready Tools**: Tools operate against realistic, deterministic incident telemetry (making demos, tests, and evals 100% repeatable) while keeping clean interfaces for real observability backends.

---

## 2. High-Level Architecture

```
                        ┌──────────────────────────┐
                        │  Alert / Incident Input  │
                        │ (Webhook / API / Eval)   │
                        └────────────┬─────────────┘
                                     │
                                     ▼
                        ┌──────────────────────────┐
                        │    TriageCoordinator     │
                        │       (LlmAgent)         │
                        └───────┬──────────┬───────┘
                                │          │
          ┌─────────────────────┘          └─────────────────────┐
          ▼                                                      ▼
┌─────────────────────────────────────────┐        ┌──────────────────────────┐
│          ParallelInvestigator           │        │     RemediationGuard     │
│            (ParallelAgent)              │        │     (Safety + HITL)      │
├─────────────────┬───────────┬───────────┤        ├──────────────────────────┤
│LogAnalyzerAgent │MetricsAgnt│RunbookRAG │        │ Safe checks -> Auto-run  │
│ - search_logs   │ - latency │ - search_ │        │ Risky actions -> Pending │
│ - get_stack_    │   _cpu    │   runbooks│        │   Human Approval Gate:   │
│   trace         │ - service_│           │        │   - restart_service      │
│                 │   health  │           │        │   - rollback             │
│                 │           │           │        │   - scale_up             │
└────────┬────────┴─────┬─────┴─────┬─────┘        └────────────┬─────────────┘
         └──────────────┼───────────┘                           │
                        ▼                                       ▼
          ┌──────────────────────────────────────────────────────────┐
          │         Structured Root-Cause Report (Pydantic)          │
          │  • Root Cause & Severity   • Grounded Citations          │
          │  • Timeline & Blast Radius • Proposed / Pending Actions  │
          └──────────────────────────────────────────────────────────┘
```

---

## 3. Agent & Tool Specification

### 3.1 `TriageCoordinator` (`LlmAgent`)
- **Role:** Primary orchestrator and synthesizer.
- **Input:** Normalized `AlertPayload` (service name, timestamp, alert title/message, severity, environment, optional trace/request IDs).
- **Responsibilities:**
  1. Parse the alert and dispatch concurrent investigation to `ParallelInvestigator`.
  2. Correlate findings across logs, metrics, and runbooks (e.g., matching a latency spike timestamp with a bad deploy or connection pool error).
  3. Pass any recommended remediation steps through `RemediationGuard`.
  4. Return a validated Pydantic `RootCauseReport`.

### 3.2 `ParallelInvestigator` (`ParallelAgent` — 3 Concurrent Sub-Agents)
Runs three independent specialists concurrently to minimize triage latency:

| Sub-Agent | Responsibility | Tools |
| :--- | :--- | :--- |
| **`LogAnalyzerAgent`** | Detect error bursts, exception patterns, correlation IDs, and pinpoint failing code paths. | `search_logs(service, query, time_window, level)`<br>`get_stack_trace(service, error_id_or_trace_id)` |
| **`MetricsAgent`** | Check resource saturation, latency percentiles (p50/p95/p99), error rates, and dependency health. | `get_latency_cpu_metrics(service, time_window)`<br>`check_service_health(service)` |
| **`RunbookRAGAgent`** | Retrieve relevant historical incidents, postmortems, and SOPs matching current symptoms. | `search_runbooks(query, service, top_k)` |

### 3.3 `RemediationGuard` (Safety + Human-in-the-Loop Gate)
Separates **read-only diagnostics** from **state-mutating remediations**:

- **Tier 1 — Safe Diagnostics (Auto-Execute):**
  - Read-only checks (e.g., re-checking service health, pulling recent deployment metadata, inspecting config/env diffs). Executed automatically with audit logging.
- **Tier 2 — Risky / Mutating Actions (HITL Approval Required):**
  - `restart_service(service, reason)`
  - `rollback(service, target_version, reason)`
  - `scale_up(service, replicas, reason)`
  - **Execution Flow:**
    1. Agent proposes an action with justification and expected impact.
    2. Guard intercepts execution, persists an `ApprovalRequest` (`status: PENDING`), and halts execution of the mutation.
    3. Human operator reviews the RCA + evidence and clicks/calls **Approve** or **Reject** (via FastAPI endpoint / UI).
    4. Only after explicit approval is the action executed and recorded in the incident audit trail.

---

## 4. Data Contracts (Conceptual Pydantic Schemas)

- **`AlertPayload`**: `alert_id`, `service`, `environment`, `severity`, `title`, `description`, `timestamp`, `metadata`
- **`EvidenceCitation`**: `source_type` (`log` | `metric` | `runbook`), `tool_name`, `raw_excerpt` (exact substring/value returned by tool), `timestamp`
- **`RemediationProposal`**: `action_id`, `action_type` (`restart_service` | `rollback` | `scale_up` | `diagnostic`), `target_service`, `parameters`, `risk_level` (`safe` | `high`), `requires_approval`, `status` (`auto_executed` | `pending_approval` | `approved` | `rejected`), `rationale`
- **`RootCauseReport`**:
  - `incident_id`, `summary`, `root_cause`, `category` (e.g., `db_pool_exhaustion`, `oom_killed`, `jwt_expiry`, `upstream_502`, `bad_deploy`)
  - `confidence` (`0.0–1.0`)
  - `affected_services`
  - `citations: list[EvidenceCitation]`
  - `recommended_remediations: list[RemediationProposal]`
  - `telemetry_summary` (duration, tokens used, estimated cost)

---

## 5. Built-in LLM Evaluation Suite (`eval/`)

The `eval/` suite acts as a regression gate for prompts, tool definitions, and model changes.

### 5.1 Golden Dataset (30–50 Incident Scenarios)
Each scenario is a self-contained fixture containing:
- Alert payload
- Simulated logs, stack traces, metrics time series, service health states, and relevant runbooks
- **Ground Truth:**
  - Expected tool calls / trajectory
  - Expected root cause & category
  - Ground-truth log lines / error codes / metric anomalies
  - Expected remediation decision (and whether HITL was properly triggered without unauthorized auto-execution)

**Planned Incident Categories (across 30–50 cases):**
- DB connection pool exhaustion / slow query cascades
- `OOMKilled` / memory leaks after traffic or batch spikes
- Expired JWT / TLS certificates / auth key rotation failures
- Upstream `502 Bad Gateway` / timeout cascades / circuit breaker trips
- Bad deployment / config regression / missing env var
- Ambiguous / red-herring alerts (testing low-confidence reporting & anti-hallucination)

### 5.2 Four Core Evaluation Metrics

| Metric | Type | What It Measures |
| :--- | :--- | :--- |
| **1. Tool Trajectory Accuracy** | Deterministic / ADK Eval | Did the agents invoke the expected tools (e.g., logs + metrics + runbooks) with valid parameters, and avoid calling risky remediation tools without approval? |
| **2. Root-Cause Accuracy** | LLM-as-a-Judge | Compares the agent's `root_cause` & `summary` against the ground-truth RCA on a rubric (correctness, completeness, no false attribution). |
| **3. Citation / Grounding Check** | Deterministic Check | Programmatically verifies that every cited log line, error code, stack frame, or metric value in `RootCauseReport.citations` exists verbatim (or within tolerance) in the recorded tool outputs for that run. |
| **4. Latency & Token Cost per Triage** | Telemetry / Benchmark | Tracks P50/P95 end-to-end triage latency, prompt/completion tokens per agent, and USD cost per incident. |

---

## 6. Tech Stack & Hosting Plan

- **Agent Framework:** Google ADK (`google-adk`)
- **Models:** Gemini API (Default Gemini Project), with optional Groq / LiteLLM routing for cost/latency benchmarking
- **Backend API:** FastAPI + Pydantic v2
- **Testing & Evals:** Pytest + custom `eval/` runner (CLI + JSON/Markdown scorecards)
- **Containerization:** Docker (+ `docker-compose` if local vector DB or UI is included)
- **Source & Hosting:**
  - Public GitHub Repository (with CI running unit tests + deterministic eval checks)
  - Deployment options:
    - **Option A:** GCP Cloud Run
    - **Option B:** Existing GCP VM (`triage.34-47-207-124.sslip.io` behind reverse proxy)

---

## 7. Proposed Repository Structure (Preview)

```text
logger_agents/
├── DESIGN.md
├── pyproject.toml
├── Dockerfile
├── src/
│   ├── agents/          # TriageCoordinator, ParallelInvestigator, sub-agents
│   ├── tools/           # Log, metric, runbook RAG, and remediation tools
│   ├── guardrails/      # RemediationGuard + HITL approval state machine
│   ├── schemas/         # Pydantic models (AlertPayload, RootCauseReport, etc.)
│   ├── sandbox/         # Deterministic incident simulator / telemetry fixtures
│   └── api/             # FastAPI app (ingest alert, get RCA, approve/reject HITL)
├── runbooks/            # Markdown SOPs & past postmortems for RAG
├── eval/
│   ├── dataset/         # 30–50 golden incident scenarios
│   ├── metrics/         # Trajectory, LLM-judge, Grounding check, Latency/Cost
│   └── run_eval.py      # Eval runner & summary report generator
└── tests/               # Unit & integration tests (Pytest)
```

---

## 8. Open Decisions to Discuss Next

Before writing any code, let's align on the following choices:

1. **Project Name:** **TracePilot** or **AegisOps**?
2. **Telemetry & Runbook Backend:**
   - Pure deterministic JSON/SQLite incident fixtures for tools (best for 100% reproducible `eval/` and demos), or also real log/Prometheus adapters?
   - For `RunbookRAGAgent`: lightweight local vector search (e.g., Chroma/FAISS or Gemini embeddings + numpy) vs BM25/hybrid?
3. **LLM Setup & ADK Version:**
   - Primary Gemini model (e.g., `gemini-2.5-flash` / `gemini-2.5-pro`)? Should we also support LiteLLM/Groq for model-comparison runs in `eval/`?
4. **User Interface Scope:**
   - FastAPI REST + Swagger UI only, or a clean minimal web dashboard (trigger sample incidents, view parallel agent trace, inspect RCA citations, approve/reject HITL actions)?
5. **Hosting Target:**
   - Deploy to **GCP Cloud Run** or your **GCP VM (`triage.34-47-207-124.sslip.io`)**?
6. **Build Sequence:**
   - Suggested phases:
     - **Phase 1:** Schemas + Incident Sandbox + Tools + ADK Multi-Agent pipeline
     - **Phase 2:** `RemediationGuard` HITL flow + FastAPI endpoints
     - **Phase 3:** `eval/` golden dataset (30–50 scenarios) + all 4 eval metrics
     - **Phase 4:** Docker + Deployment + (optional) UI + README/Architecture polish
