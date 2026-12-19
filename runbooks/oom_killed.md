# Runbook: OOMKilled (Exit Code 137)

- **Category:** `oom_killed`
- **Common Services:** `recommendation-worker`, batch ML workers

## Symptoms
- Logs contain `OOMKilled` or `exit_code=137`
- `memory_percent` spikes above 95%
- `restarts` count increases (`crash_loop_back_off`)

## Root Cause Pattern
- Large batch size or unbounded in-memory array allocation exceeding container cgroup limit.

## Approved Remediation (Requires HITL)
1. `scale_up` container memory or replicas if traffic/batch legitimately grew.
2. `rollback` if memory regression started right after a new version.
