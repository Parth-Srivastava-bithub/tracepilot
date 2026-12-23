# Day 6 & 7 Guide — `eval/` Suite (36 Scenarios), Prompt Tuning & Docker (Easy Hinglish)

> **Purpose:** Yeh doc aapko `eval/` folder, 4 evaluation metrics, prompt tuning ke improvements, aur multi-stage `Dockerfile` samjhata hai.

---

## 1. Golden Eval Dataset (`eval/dataset/`)

- [build_dataset.py](file:///c:/Users/user/Documents/logger_agents/eval/dataset/build_dataset.py) ne **36 realistic golden scenarios** [scenarios.json](file:///c:/Users/user/Documents/logger_agents/eval/dataset/scenarios.json) me generate kiye hain (6 categories × 6 variants each):
  1. `db_pool_exhaustion` (QueuePool, HikariPool, asyncpg, psycopg2, mysql pool)
  2. `oom_killed` (exit_code=137, memory > 97%, CrashLoopBackOff)
  3. `jwt_expiry` (401 spikes, ExpiredSignatureError, JWKS `kid` mismatch)
  4. `upstream_502` (502 Bad Gateway, CircuitBreaker OPEN, unreachable dependency)
  5. `bad_deploy` (KeyError/ModuleNotFoundError/ImportError right after rollout)
  6. `unknown` (6 **red-herring / false-alarm** alerts jahan service healthy aur error rate ~0% hai)
- **Isolation Fix:** `tools.py` me `_CURRENT_INCIDENT` `ContextVar` add kiya gaya taaki `eval/run_eval.py` har scenario ke exact logs/metrics isolate kar sake (chahe 2 scenarios me same service naam ho).

---

## 2. Four Core Eval Metrics ([eval/metrics.py](file:///c:/Users/user/Documents/logger_agents/eval/metrics.py) + [eval/run_eval.py](file:///c:/Users/user/Documents/logger_agents/eval/run_eval.py))

1. **Tool Trajectory Accuracy (`score_tool_trajectory` — Deterministic):**
   - Check karta hai ki agents ne saare expected 5 diagnostic tools call kiye (`search_logs`, `get_stack_trace`, `get_latency_cpu_metrics`, `check_service_health`, `search_runbooks`) aur kisi bhi risky action ko unauthorized `AUTO_EXECUTED` nahi kiya.
2. **Root-Cause Accuracy (`score_root_cause_accuracy` — LLM-as-a-Judge + Category Match):**
   - Ek impartial SRE Judge LLM ko ground truth vs predicted `summary`, `root_cause`, aur `category` deke `0.0–1.0` score karwata hai (plus exact `category_match`). `--no-judge` flag se fast offline mode bhi chalta hai.
3. **Citation / Grounding Check (`score_citation_grounding` — Deterministic):**
   - `verify_citations()` se check karta hai ki agent ne jo `raw_excerpt` quote kiya, woh **sach me tool output me tha ya hallucinated tha**.
4. **Latency & Token Cost (`summarize_telemetry`):**
   - P50/P95 latency (`ms`), average tokens per triage, total tokens, aur USD cost track karta hai.

---

## 3. Baseline vs Tuned Results (Prompt Tuning Ka Real Impact)

Pehli eval run me humein 3 weaknesses dikhi:
- Red-herring (`unknown`) alerts par agent false alarms ko `upstream_502` maan raha tha aur 30k–71k tokens burn kar raha tha.
- `upstream_502` aur `oom_killed` me kabhi-kabhi circuit breaker ya memory limit detail chhoot rahi thi.
- Metric citations me agent `30/30` ya `%` add kar deta tha jisse exact tool-output substring match fail hota tha.

[agents.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/agents.py) me sub-agent aur `TriageCoordinator` prompts tune karne ke baad score jump dekho:
- **Tool Trajectory:** `97.8%` → **`100.0%`**
- **Category Match:** `97.2%` → **`100.0%` (36/36)**
- **Root-Cause Accuracy (Judge):** `87.2%` → **`93.6%`**
- **Citation Grounding:** `82.9%` → **`95.0%`**
- **P95 Latency:** `9085.94ms` → **`6883.25ms`**

Full scorecard yahan saved hai: [latest_scorecard.md](file:///c:/Users/user/Documents/logger_agents/eval/results/latest_scorecard.md).

---

## 4. Multi-Stage Docker Container ([Dockerfile](file:///c:/Users/user/Documents/logger_agents/Dockerfile))

- **Stage 1 (`node:22-alpine`):** `frontend/` me `npm ci && npm run build` chala ke production React bundle (`frontend/dist`) banata hai.
- **Stage 2 (`python:3.12-slim`):** `tracepilot` install karta hai aur `frontend/dist` copy karta hai.
- [api.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/api.py) me jab `frontend/dist` milti hai, toh FastAPI khud `/` par React UI aur `/api/*` par API serve karta hai — yani **ek hi container, ek hi port `8000`**!
