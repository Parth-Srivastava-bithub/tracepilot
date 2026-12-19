# Runbook: DB Connection Pool Exhaustion

- **Category:** `db_pool_exhaustion`
- **Common Services:** `checkout-api`, `orders-api`

## Symptoms
- `sqlalchemy.exc.TimeoutError: QueuePool limit of size ... reached`
- `active_db_connections` equals `max_db_connections` (100% saturation)
- High `p95_ms` / `p99_ms` latency while CPU remains moderate

## Root Cause Pattern
- Unclosed DB sessions or long-running transactions introduced by a recent release.

## Safe Checks
- `check_service_health` on the service and downstream DB status.

## Approved Remediation (Requires HITL)
1. **Preferred:** `rollback` to the previous healthy version if a deploy just happened.
2. **Temporary relief:** `restart_service` to drop leaked idle connections.
