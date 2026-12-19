# Runbook: JWT Expiry & Signing Key Mismatch

- **Category:** `jwt_expiry`
- **Common Services:** `auth-gateway`

## Symptoms
- Sudden spike in HTTP `401 Unauthorized` (`error_rate_percent > 50%`)
- Logs show `ExpiredSignatureError` or JWKS key ID (`kid`) mismatch
- CPU and latency stay low and normal

## Root Cause Pattern
- Signing key rotation completed before downstream caches refreshed, or expired service token.

## Approved Remediation (Requires HITL)
1. `restart_service` on `auth-gateway` to force fresh JWKS key cache reload after verifying key store.
