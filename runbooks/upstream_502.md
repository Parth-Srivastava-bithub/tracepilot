# Runbook: Upstream 502 Bad Gateway

- **Category:** `upstream_502`
- **Common Services:** `orders-proxy`, API gateways

## Symptoms
- `502 Bad Gateway` or `upstream prematurely closed connection`
- `CircuitBreaker OPEN` messages in proxy logs
- Downstream dependency marked `unreachable` in health check

## Root Cause Pattern
- Upstream backend service crashed, restarted mid-request, or timed out.

## Approved Remediation (Requires HITL)
1. `restart_service` on the failing upstream service (`payment-processor`), or `scale_up` if overloaded.
