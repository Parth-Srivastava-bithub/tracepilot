# Day 1 — Phase 1 (`p1-t1`): Scaffold Repo & Strict Pydantic Triage Contracts

> **Task:** `p1-t1` — Scaffold repo and define strict Pydantic triage contracts  
> **Estimated Time:** ~25–30 mins  
> **Goal:** Project ka clean Python skeleton banana aur aise strict data models (contracts) likhna jo agents, API, UI, aur evals ke beech common language ban sakein.

---

## 1. Is Phase Me Hum Kya Kar Rahe Hain (Why This First?)

Multi-agent system me 3–4 alag parts baat karte hain:
1. Incoming Alert (JSON)
2. Diagnostic Tools & Sub-Agents
3. `TriageCoordinator` ka final Root-Cause Report
4. `RemediationGuard` (HITL approval) aur FastAPI/React UI

Agar inka **exact data format** pehle se lock na ho, toh LLM kabhi string dega, kabhi missing field dega, ya risky action ko safe mark kar dega. Isliye sabse pehle humne **Repo Scaffold + `config.py` + `schemas.py`** banaya.

---

## 2. Files Covered in Phase 1

| File | Role |
| :--- | :--- |
| [pyproject.toml](file:///c:/Users/user/Documents/logger_agents/pyproject.toml) | Dependencies (`google-adk[extensions]`, `fastapi`, `pydantic`, `pytest`) aur `src/` package layout config |
| [.gitignore](file:///c:/Users/user/Documents/logger_agents/.gitignore) | `.env`, `.venv/`, `__pycache__/`, `frontend/node_modules/` ko GitHub pe jaane se rokta hai |
| [.env.example](file:///c:/Users/user/Documents/logger_agents/.env.example) | Team/GitHub ke liye safe template (bina real secret keys ke) |
| [__init__.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/__init__.py) | `tracepilot` package marker + `__version__` |
| [config.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/config.py) | `.env` se keys aur paths (`data_dir`, `runbooks_dir`) load karta hai |
| [schemas.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/schemas.py) | Strict Pydantic v2 contracts (enums, models, aur HITL safety validator) |
| [test_schemas.py](file:///c:/Users/user/Documents/logger_agents/tests/test_schemas.py) | 6 unit tests jo schemas aur config rules ko verify karte hain |

---

## 3. Step-by-Step Code Walkthrough

### A) [pyproject.toml](file:///c:/Users/user/Documents/logger_agents/pyproject.toml)
- `requires-python = ">=3.11"` (hum `.venv` me Python 3.12 use kar rahe hain).
- `google-adk[extensions]` — `[extensions]` isliye zaroori hai kyunki Groq call karne ke liye ADK ka `LiteLlm` wrapper `litellm` package maangta hai.
- `[tool.setuptools.packages.find] where = ["src"]` aur `pythonpath = ["src"]` — isse `from tracepilot.schemas import ...` kahin se bhi cleanly import hota hai.

### B) [config.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/config.py)
- `PROJECT_ROOT = Path(__file__).resolve().parents[2]` — automatically repo ka root path nikalta hai (Windows/Linux har jagah chalega).
- `Settings(BaseSettings)` — `.env` file se `GROQ_API_KEY`, `LLM_MODEL`, `JUDGE_MODEL` auto-load karta hai.
- `export_env_keys()` — ensure karta hai ki `GROQ_API_KEY` `os.environ` me set ho taaki Google ADK + LiteLLM use padh sakein.

### C) [schemas.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/schemas.py) — Sabse Important File

#### 1. Fixed Enums (`str, Enum`)
Typos aur random strings rokne ke liye fixed options:
- `Severity`: `low`, `medium`, `high`, `critical`
- `CitationSource`: `log`, `metric`, `runbook`, `health_check`
- `IncidentCategory`: `db_pool_exhaustion`, `oom_killed`, `jwt_expiry`, `upstream_502`, `bad_deploy`, `unknown`
- `ActionType`: `diagnostic`, `restart_service`, `rollback`, `scale_up`
- `RiskLevel`: `safe`, `high`
- `ApprovalStatus`: `auto_executed`, `pending_approval`, `approved`, `rejected`

#### 2. Input Contract — `AlertPayload`
- `model_config = ConfigDict(extra="forbid")` → agar koi unknown field bheje toh turant `ValidationError` aayega.
- Required fields: `alert_id`, `service`, `title`, `description`.
- Defaults: `environment="prod"`, `severity=Severity.HIGH`, `timestamp=UTC now`.

#### 3. Proof Contract — `EvidenceCitation`
- Har claim ke peeche exact `tool_name` aur `raw_excerpt` store hota hai.
- Day 6 ke `eval/` me deterministic **Grounding Check** verify karega ki `raw_excerpt` sach me tool ke output me tha ya AI ne hallucinate kiya.

#### 4. Safety Contract — `RemediationProposal` (Built-in Guardrail)
- `RISKY_ACTIONS = {RESTART_SERVICE, ROLLBACK, SCALE_UP}`
- `@model_validator(mode="after")` (`enforce_risk_policy`):
  - Agar `action_type` risky set me hai, toh model **khud** `risk_level = HIGH` aur `requires_approval = True` force kar deta hai.
  - Agar koi galti se (ya prompt injection se) `status = AUTO_EXECUTED` set karne ki koshish kare, toh Pydantic `ValueError` throw karke block kar deta hai!

#### 5. Final Output & API Contracts
- `TelemetrySummary` — latency (`duration_ms`), token counts, estimated cost, aur `tool_calls` list.
- `RootCauseReport` — `TriageCoordinator` ka final structured output (`confidence` strictly `0.0` se `1.0`).
- `ApprovalDecision` — human reviewer ka approve/reject payload.
- `TriageRecord` — alert + report ko ek saath store karne ke liye.

---

## 4. Verify Kaise Karein (Run Tests)

Apne terminal me `test_schemas.py` run karke dekho:

```powershell
.venv\Scripts\python.exe -m pytest tests/test_schemas.py -v
```

Isme 6 checks verify hote hain:
1. `AlertPayload` unknown extra fields reject karta hai.
2. Risky action (`rollback`) `AUTO_EXECUTED` hone se block hota hai.
3. Risky action (`restart_service`) automatically `HIGH` risk + `requires_approval=True` ban jaata hai.
4. `RootCauseReport` `confidence > 1.0` reject karta hai.
5. Valid `RootCauseReport` JSON round-trip cleanly pass hota hai.
6. `Settings` `GROQ_API_KEY` aur default `groq/...` model load karta hai.

---

## 5. Phase 1 Checklist
- [x] `pyproject.toml`, `.gitignore`, `.env.example` scaffolded
- [x] `config.py` with `GROQ_API_KEY` & paths ready
- [x] `schemas.py` strict contracts + `enforce_risk_policy` validator ready
- [x] `tests/test_schemas.py` (6/6 passing)

**Next:** `day_1/phase_2.md` — Incident Sandbox (`data/incidents/*.json`) & Markdown Runbooks (`runbooks/*.md`).
