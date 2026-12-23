# 7-Day Project Timeline — TracePilot / AegisOps

> **Pace:** ~1 Hour / Day (100% project-focused deep dive — zero hello-world filler)  
> **Stack:** Google ADK + FastAPI + React (Vite) + 30–50 Eval Suite + Docker

```mermaid
flowchart LR
    D1["Day 1\nSchemas + Sandbox + Runbooks"] --> D2["Day 2\nTools + ParallelInvestigator"]
    D2 --> D3["Day 3\nTriageCoordinator + Telemetry"]
    D3 --> D4["Day 4\nHITL Guard + FastAPI + Pytest"]
    D4 --> D5["Day 5\nReact SRE Dashboard"]
    D5 --> D6["Day 6\n30-50 Eval Dataset + 4 Metrics"]
    D6 --> D7["Day 7\nBenchmark Tune + Docker + Deploy"]
```

---

## Day 1 (~1 hr) — Pydantic Contracts & Incident Sandbox
- [x] `pyproject.toml`, config/env loader, aur `schemas.py` (`AlertPayload`, `EvidenceCitation`, `RemediationProposal`, `RootCauseReport`)
- [x] Deterministic incident telemetry fixtures (`data/incidents/*.json`) + Markdown SOP corpus (`runbooks/*.md`) covering DB pool exhaustion, `OOMKilled`, JWT expiry, upstream 502, aur bad deploy

## Day 2 (~1 hr) — Diagnostic Tools, Runbook RAG & `ParallelInvestigator`
- [x] `tools.py` — `search_logs`, `get_stack_trace`, `get_latency_cpu_metrics`, `check_service_health`, `search_runbooks` (with raw tool-output capture for grounding checks)
- [x] `agents.py` (Part 1) — `LogAnalyzerAgent`, `MetricsAgent`, `RunbookRAGAgent` wired inside ADK `ParallelAgent` (`ParallelInvestigator`)

## Day 3 (~1 hr) — `TriageCoordinator` & End-to-End Pipeline
- [x] `agents.py` (Part 2) — `TriageCoordinator` (`LlmAgent`) correlating parallel findings, enforcing `RootCauseReport` `output_schema`
- [x] Trajectory, token usage & P95 latency capture + end-to-end verification across core incident categories

## Day 4 (~1 hr) — `RemediationGuard` (HITL) + FastAPI + Pytest
- [x] `guardrails.py` — Safe read-only checks auto-run; `restart_service`, `rollback`, `scale_up` gated behind `PENDING_APPROVAL` + audit trail
- [x] `api.py` + `tests/` — FastAPI (`POST /api/triage`, `GET /api/incidents`, `GET /api/incidents/{id}`, `POST /api/approvals/{action_id}/approve|reject`) + `pytest` unit/integration tests

## Day 5 (~1 hr) — React Frontend (`frontend/`)
- [x] Vite + React app: Incident trigger panel (presets + custom JSON), Root Cause summary, confidence score, aur parallel agent findings
- [x] Grounded Citations viewer + HITL **Approve / Reject** controls wired to FastAPI

## Day 6 (~1 hr) — Golden Eval Dataset & 4-Metric Runner (`eval/`)
- [x] `eval/dataset/` — 30–50 golden scenarios (including red-herrings/ambiguous cases) with ground-truth trajectories & citations
- [x] `eval/run_eval.py` — Tool Trajectory Accuracy, LLM-as-a-Judge Root-Cause Accuracy, deterministic Citation Grounding Check, Latency & Token Cost

## Day 7 (~1 hr) — Benchmark Tuning, Docker & Deployment
- [x] Full 30–50 scenario run, prompt/grounding tuning, baseline scorecard + deterministic eval checks in `pytest`
- [x] Multi-stage `Dockerfile` (React build + FastAPI), `README.md` with architecture & eval table, GitHub push + Cloud Run / GCP VM deploy (`triage.34-47-207-124.sslip.io`)
