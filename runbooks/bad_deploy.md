# Runbook: Bad Deploy / Missing Config

- **Category:** `bad_deploy`
- **Common Services:** `billing-service`, any recently deployed service

## Symptoms
- Immediate 100% or high error rate right after a new release (`vX.Y.Z`)
- `KeyError`, `ImportError`, or `/healthz` readiness probe failures

## Root Cause Pattern
- New version expects an environment variable or schema not present in production.

## Approved Remediation (Requires HITL)
1. **Immediate Fix:** `rollback` service to `previous_version`.
