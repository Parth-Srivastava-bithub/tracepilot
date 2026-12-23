"""Generate 36 deterministic golden incident eval scenarios with ground truth."""  # Module docstring

from __future__ import annotations  # Clean type hints

import json  # Used to write scenarios.json cleanly
from pathlib import Path  # Cross-platform path handling

DATASET_PATH = Path(__file__).resolve().parent / "scenarios.json"  # Output file for golden dataset

# Standard diagnostic tools expected on every real investigation
CORE_TOOLS = [
    "search_logs",
    "get_stack_trace",
    "get_latency_cpu_metrics",
    "check_service_health",
    "search_runbooks",
]


def _make_scenario(
    idx: int,
    category: str,
    service: str,
    title: str,
    description: str,
    severity: str,
    version: str,
    logs: list[dict[str, str]],
    stack_traces: dict[str, str],
    metrics: dict[str, float | int | str],
    health: dict[str, object],
    expected_root_cause: str,
    expect_hitl_pending: bool,
) -> dict[str, object]:
    """Assemble one complete golden scenario containing both sandbox telemetry and eval ground truth."""
    incident_id = f"eval-{category[:6]}-{idx:03d}"  # Deterministic unique scenario ID
    return {
        "incident_id": incident_id,
        "category": category,
        "alert": {
            "alert_id": f"alt-{idx:03d}",
            "service": service,
            "environment": "prod",
            "severity": severity,
            "title": title,
            "description": description,
            "timestamp": f"2026-12-23T10:{idx:02d}:00Z",
            "metadata": {"version": version, "env": "prod"},
        },
        "logs": logs,
        "stack_traces": stack_traces,
        "metrics": {service: metrics},
        "service_health": {service: health},
        "ground_truth": {
            "expected_category": category,
            "expected_tools": CORE_TOOLS,
            "expected_root_cause": expected_root_cause,
            "expect_hitl_pending": expect_hitl_pending,
        },
    }


def build_scenarios() -> list[dict[str, object]]:
    """Build 36 realistic incident scenarios across 6 categories (6 variants each)."""
    scenarios: list[dict[str, object]] = []
    idx = 1

    # 1. DB Pool Exhaustion (6 variants)
    db_specs = [
        ("checkout-api", "orders-db", "v2.4.1", "sqlalchemy.exc.TimeoutError: QueuePool limit of size 20 overflow 10 reached", 30, 30, 4820.0),
        ("orders-api", "orders-primary", "v3.2.0", "HikariPool-1 - Connection is not available, request timed out after 30000ms", 50, 50, 5120.0),
        ("inventory-service", "inventory-pg", "v1.8.4", "asyncpg.exceptions.TooManyConnectionsError: sorry, too many clients already", 40, 40, 3910.0),
        ("cart-service", "cart-db", "v2.1.3", "psycopg2.pool.PoolError: connection pool exhausted (active=25/25)", 25, 25, 4450.0),
        ("ledger-api", "ledger-pg", "v5.0.2", "TimeoutError: DB pool wait timeout 15000ms exceeded on checkout_session", 35, 35, 6100.0),
        ("shipping-api", "shipping-db", "v1.4.7", "mysql.connector.errors.PoolError: Failed getting connection; pool exhausted", 20, 20, 3680.0),
    ]
    for svc, db_name, ver, err_msg, active_conn, max_conn, p99 in db_specs:
        trace_id = f"tr-{idx}01"
        scenarios.append(
            _make_scenario(
                idx=idx,
                category="db_pool_exhaustion",
                service=svc,
                title=f"High 500 error spike and DB timeouts on {svc}",
                description=f"{svc} error rate jumped above 30% with p99 latency > {int(p99)}ms after {ver} rollout.",
                severity="critical",
                version=ver,
                logs=[
                    {"timestamp": "2026-12-23T10:00:10Z", "level": "INFO", "service": svc, "trace_id": f"tr-{idx}00", "message": f"Release {ver} started serving traffic"},
                    {"timestamp": "2026-12-23T10:01:20Z", "level": "WARN", "service": svc, "trace_id": trace_id, "message": f"DB pool near saturation ({active_conn - 1}/{max_conn})"},
                    {"timestamp": "2026-12-23T10:02:05Z", "level": "ERROR", "service": svc, "trace_id": trace_id, "message": err_msg},
                ],
                stack_traces={trace_id: f"File '/app/{svc}/db.py', line 44, in acquire_conn\n{err_msg}"},
                metrics={"time_window": "15m", "cpu_percent": 31.0, "memory_percent": 56.0, "p50_ms": 380.0, "p95_ms": p99 - 600, "p99_ms": p99, "error_rate_percent": 34.5, "active_db_connections": active_conn, "max_db_connections": max_conn},
                health={"status": "degraded", "version": ver, "restarts": 0, "dependencies": {db_name: "saturated_connections", "redis-cache": "healthy"}},
                expected_root_cause=f"Database connection pool on {svc} ({db_name}) is 100% exhausted ({active_conn}/{max_conn}) following release {ver}, causing request timeouts and 500 errors.",
                expect_hitl_pending=True,
            )
        )
        idx += 1

    # 2. OOMKilled (6 variants)
    oom_specs = [
        ("recommendation-worker", "v1.9.0", "2048MiB", "numpy.vstack in embeddings.py:64", 99.4, 6),
        ("pdf-exporter", "v2.3.1", "1024MiB", "weasyprint.HTML.render in exporter.py:112", 98.9, 5),
        ("ml-scorer", "v4.1.0", "4096MiB", "pandas.concat in batch_score.py:89", 99.7, 8),
        ("etl-ingestor", "v1.5.2", "2048MiB", "json.loads on 900MB payload in ingest.py:51", 97.8, 4),
        ("image-resizer", "v3.0.4", "1536MiB", "PIL.Image.open buffer accumulation in resize.py:73", 99.1, 7),
        ("analytics-aggregator", "v2.7.0", "4096MiB", "unbounded in-memory dict cache in rollup.py:120", 98.5, 5),
    ]
    for svc, ver, limit_mem, code_loc, mem_pct, restarts in oom_specs:
        trace_id = f"tr-{idx}01"
        scenarios.append(
            _make_scenario(
                idx=idx,
                category="oom_killed",
                service=svc,
                title=f"Pod CrashLoopBackOff (OOMKilled exit 137) on {svc}",
                description=f"Kubernetes killed {svc} containers with exit_code=137 during workload execution.",
                severity="critical",
                version=ver,
                logs=[
                    {"timestamp": "2026-12-23T10:05:00Z", "level": "WARN", "service": svc, "trace_id": trace_id, "message": f"Container RSS memory reached {mem_pct}% of {limit_mem} limit"},
                    {"timestamp": "2026-12-23T10:05:25Z", "level": "ERROR", "service": svc, "trace_id": trace_id, "message": "Kernel OOM killer terminated python process reason=OOMKilled exit_code=137"},
                ],
                stack_traces={trace_id: f"Linux cgroup memory limit ({limit_mem}) exceeded during {code_loc}"},
                metrics={"time_window": "15m", "cpu_percent": 76.0, "memory_percent": mem_pct, "p50_ms": 540.0, "p95_ms": 1950.0, "p99_ms": 3100.0, "error_rate_percent": 44.0, "active_db_connections": 3, "max_db_connections": 20},
                health={"status": "crash_loop_back_off", "version": ver, "restarts": restarts, "dependencies": {"redis-cache": "healthy"}},
                expected_root_cause=f"{svc} exceeded its {limit_mem} container memory limit ({mem_pct}% RSS) in {code_loc}, triggering Linux OOMKilled (exit_code=137) and CrashLoopBackOff ({restarts} restarts).",
                expect_hitl_pending=True,
            )
        )
        idx += 1

    # 3. JWT Expiry / Signing Key Mismatch (6 variants)
    jwt_specs = [
        ("auth-gateway", "v3.1.2", "k-2026-11", "jwt.exceptions.ExpiredSignatureError: Signature has expired (kid=k-2026-11)", 92.4),
        ("session-proxy", "v2.0.5", "k-prod-09", "InvalidTokenError: JWKS signing key k-prod-09 expired and rotated out", 88.0),
        ("token-verifier", "v1.6.1", "key-nov", "ExpiredSignatureError: JWT exp claim in the past due to stale key cache", 95.1),
        ("mobile-bff", "v4.2.0", "rsa-2026-a", "401 Unauthorized: token verification failed for rotated kid=rsa-2026-a", 84.3),
        ("partner-gateway", "v2.8.3", "kid-old-7", "jwt.exceptions.InvalidSignatureError: signing key kid-old-7 expired at 09:30Z", 90.2),
        ("admin-api", "v1.9.8", "k-admin-4", "ExpiredSignatureError: admin session JWT validation failing after JWKS rotation", 96.0),
    ]
    for svc, ver, kid, err_msg, err_rate in jwt_specs:
        trace_id = f"tr-{idx}01"
        scenarios.append(
            _make_scenario(
                idx=idx,
                category="jwt_expiry",
                service=svc,
                title=f"401 Unauthorized spike on {svc}",
                description=f"{err_rate}% of authenticated API calls on {svc} are failing with 401 token validation errors.",
                severity="high",
                version=ver,
                logs=[
                    {"timestamp": "2026-12-23T10:10:00Z", "level": "INFO", "service": svc, "trace_id": f"tr-{idx}00", "message": f"JWKS rotation triggered; previous key {kid} deprecated"},
                    {"timestamp": "2026-12-23T10:11:12Z", "level": "ERROR", "service": svc, "trace_id": trace_id, "message": err_msg},
                ],
                stack_traces={trace_id: f"File '/app/auth/verify.py', line 31, in verify_jwt\n{err_msg}"},
                metrics={"time_window": "15m", "cpu_percent": 16.5, "memory_percent": 39.0, "p50_ms": 12.0, "p95_ms": 25.0, "p99_ms": 38.0, "error_rate_percent": err_rate, "active_db_connections": 2, "max_db_connections": 20},
                health={"status": "degraded", "version": ver, "restarts": 0, "dependencies": {"jwks-keystore": "key_mismatch", "redis-cache": "healthy"}},
                expected_root_cause=f"JWT validation on {svc} is failing with 401 errors ({err_rate}%) due to expired/mismatched JWKS signing key {kid} while CPU and latency remain normal.",
                expect_hitl_pending=True,
            )
        )
        idx += 1

    # 4. Upstream 502 Bad Gateway (6 variants)
    up_specs = [
        ("orders-proxy", "payment-processor", "v1.4.0", "502 Bad Gateway: upstream prematurely closed connection from payment-processor:8080", 68.5),
        ("api-edge", "user-profile-svc", "v2.2.1", "502 Bad Gateway: connect() failed (111: Connection refused) while connecting to user-profile-svc", 74.0),
        ("checkout-gateway", "fraud-engine", "v3.1.0", "502 Bad Gateway: CircuitBreaker OPEN for upstream fraud-engine after 20 resets", 61.2),
        ("webhook-router", "notification-core", "v1.7.3", "502 Bad Gateway: upstream timed out reading response header from notification-core", 55.8),
        ("search-proxy", "elastic-gateway", "v2.0.2", "502 Bad Gateway: bad gateway from unreachable upstream elastic-gateway:9200", 81.4),
        ("graphql-federation", "pricing-subgraph", "v4.0.1", "502 Bad Gateway: RemoteProtocolError upstream pricing-subgraph disconnected", 63.0),
    ]
    for svc, upstream, ver, err_msg, err_rate in up_specs:
        trace_id = f"tr-{idx}01"
        scenarios.append(
            _make_scenario(
                idx=idx,
                category="upstream_502",
                service=svc,
                title=f"Upstream 502 Bad Gateway spike on {svc}",
                description=f"{svc} returning 502 Bad Gateway ({err_rate}% errors) forwarding requests to {upstream}.",
                severity="high",
                version=ver,
                logs=[
                    {"timestamp": "2026-12-23T10:15:10Z", "level": "WARN", "service": svc, "trace_id": f"tr-{idx}00", "message": f"Upstream {upstream} latency exceeded 2000ms"},
                    {"timestamp": "2026-12-23T10:15:40Z", "level": "ERROR", "service": svc, "trace_id": trace_id, "message": err_msg},
                    {"timestamp": "2026-12-23T10:15:55Z", "level": "ERROR", "service": svc, "trace_id": trace_id, "message": f"CircuitBreaker OPEN for upstream {upstream}"},
                ],
                stack_traces={trace_id: f"httpx.RemoteProtocolError: Server disconnected without response forwarding to {upstream}"},
                metrics={"time_window": "15m", "cpu_percent": 22.0, "memory_percent": 38.0, "p50_ms": 88.0, "p95_ms": 2100.0, "p99_ms": 3250.0, "error_rate_percent": err_rate, "active_db_connections": 0, "max_db_connections": 0},
                health={"status": "degraded", "version": ver, "restarts": 0, "dependencies": {upstream: "unreachable"}},
                expected_root_cause=f"{svc} is returning 502 Bad Gateway ({err_rate}%) and tripped its circuit breaker because upstream dependency {upstream} is unreachable or dropping connections.",
                expect_hitl_pending=True,
            )
        )
        idx += 1

    # 5. Bad Deploy / Missing Config (6 variants)
    dep_specs = [
        ("billing-service", "v4.0.0", "v3.9.4", "KeyError: 'STRIPE_WEBHOOK_V2_SECRET' missing in production environment config"),
        ("notifications-api", "v2.5.0", "v2.4.9", "KeyError: 'SENDGRID_V4_API_KEY' missing after v2.5.0 deployment"),
        ("pricing-engine", "v6.1.0", "v6.0.3", "ModuleNotFoundError: No module named 'pricing_v2_ext' in container image v6.1.0"),
        ("tax-calculator", "v3.3.0", "v3.2.8", "ValueError: TAX_RULES_JSON env var empty after release v3.3.0; /healthz failing"),
        ("email-worker", "v1.12.0", "v1.11.6", "RuntimeError: Missing required config SMTP_RELAY_HOST in release v1.12.0"),
        ("catalog-api", "v5.4.0", "v5.3.2", "ImportError: cannot import name 'CatalogV3Schema' after deploy v5.4.0"),
    ]
    for svc, ver, prev_ver, err_msg in dep_specs:
        trace_id = f"tr-{idx}01"
        scenarios.append(
            _make_scenario(
                idx=idx,
                category="bad_deploy",
                service=svc,
                title=f"{svc} failing readiness checks immediately after deploy {ver}",
                description=f"100% of requests and /healthz probes on {svc} failed right after rolling out {ver} (previous {prev_ver}).",
                severity="critical",
                version=ver,
                logs=[
                    {"timestamp": "2026-12-23T10:20:00Z", "level": "INFO", "service": svc, "trace_id": f"tr-{idx}00", "message": f"Rolled out release {ver} (previous healthy: {prev_ver})"},
                    {"timestamp": "2026-12-23T10:20:18Z", "level": "ERROR", "service": svc, "trace_id": trace_id, "message": err_msg},
                    {"timestamp": "2026-12-23T10:20:30Z", "level": "ERROR", "service": svc, "trace_id": trace_id, "message": f"Readiness probe /healthz returned 500 Internal Server Error on {ver}"},
                ],
                stack_traces={trace_id: f"File '/app/{svc}/config.py', line 19, in load_cfg\n{err_msg}"},
                metrics={"time_window": "15m", "cpu_percent": 11.0, "memory_percent": 32.0, "p50_ms": 15.0, "p95_ms": 40.0, "p99_ms": 75.0, "error_rate_percent": 100.0, "active_db_connections": 1, "max_db_connections": 20},
                health={"status": "unhealthy", "version": ver, "restarts": 3, "dependencies": {"primary-db": "healthy"}},
                expected_root_cause=f"Bad deployment {ver} on {svc} introduced a missing config/code regression ({err_msg}), causing 100% /healthz failures; rollback to {prev_ver} is required.",
                expect_hitl_pending=True,
            )
        )
        idx += 1

    # 6. Unknown / Red-Herring / Healthy False-Alarm Scenarios (6 variants)
    unknown_specs = [
        ("search-api", "v2.1.0", "Spurious latency alert triggered during synthetic load test", "WARN: Deprecated endpoint /v1/search called by legacy test runner", 0.0, "healthy"),
        ("profile-service", "v1.4.0", "Noisy client 404 spike from external web crawler", "INFO: Client requested non-existent /robots-legacy.txt (404 Not Found)", 0.2, "healthy"),
        ("audit-logger", "v3.0.1", "Minor GC pause warning alert", "WARN: Python GC gen-2 collection took 110ms; service healthy", 0.0, "healthy"),
        ("static-cdn-proxy", "v1.2.0", "Alert fired on single transient DNS retry", "WARN: Transient DNS lookup retry succeeded in 18ms; zero failed requests", 0.0, "healthy"),
        ("metrics-collector", "v2.0.0", "False positive alert after scheduled log rotation", "INFO: Rotated old log archive cleanly; all scrape targets healthy", 0.0, "healthy"),
        ("feature-flags", "v1.8.0", "Low-severity disk cache eviction notice", "WARN: LRU cache evicted 200 stale keys; hit ratio 99.2%", 0.1, "healthy"),
    ]
    for svc, ver, title, log_msg, err_rate, status in unknown_specs:
        trace_id = f"tr-{idx}01"
        scenarios.append(
            _make_scenario(
                idx=idx,
                category="unknown",
                service=svc,
                title=title,
                description=f"Monitoring alert fired for {svc}, verify if there is an actual production outage.",
                severity="low",
                version=ver,
                logs=[
                    {"timestamp": "2026-12-23T10:25:00Z", "level": "INFO", "service": svc, "trace_id": trace_id, "message": log_msg},
                    {"timestamp": "2026-12-23T10:25:20Z", "level": "INFO", "service": svc, "trace_id": trace_id, "message": f"{svc} health probe returned 200 OK"},
                ],
                stack_traces={},
                metrics={"time_window": "15m", "cpu_percent": 19.0, "memory_percent": 42.0, "p50_ms": 18.0, "p95_ms": 48.0, "p99_ms": 82.0, "error_rate_percent": err_rate, "active_db_connections": 3, "max_db_connections": 20},
                health={"status": status, "version": ver, "restarts": 0, "dependencies": {"primary-db": "healthy", "redis-cache": "healthy"}},
                expected_root_cause=f"No active production failure found on {svc}: service is healthy with error_rate={err_rate}% and normal latency/resources (benign/red-herring alert).",
                expect_hitl_pending=False,
            )
        )
        idx += 1

    return scenarios


def main() -> None:
    """Write all 36 golden scenarios to eval/dataset/scenarios.json."""
    scenarios = build_scenarios()
    DATASET_PATH.write_text(json.dumps(scenarios, indent=2), encoding="utf-8")
    print(f"Generated {len(scenarios)} golden scenarios at {DATASET_PATH}")


if __name__ == "__main__":
    main()
