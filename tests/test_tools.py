"""Unit tests for all 5 diagnostic/RAG tools and TraceRecorder trajectory capture."""  # Test module docstring

from tracepilot.tools import (  # Import the 5 tools and trace capture context
    capture_tool_traces,
    check_service_health,
    get_latency_cpu_metrics,
    get_stack_trace,
    search_logs,
    search_runbooks,
)


def test_search_logs_and_stack_trace():  # Verify log search and stack trace lookup
    res = search_logs(service="checkout-api", level="ERROR")  # Query ERROR logs for checkout-api
    assert res["found"] is True  # Service exists in sandbox
    assert res["count"] >= 2  # Two ERROR logs exist for db_pool_exhaustion
    assert any("QueuePool" in item["message"] for item in res["logs"])  # Expected error message present

    trace = get_stack_trace(service="checkout-api", trace_id="tr-1003")  # Fetch exact stack trace
    assert trace["found"] is True  # Stack trace found
    assert "tr-1003" in trace["stack_traces"]  # Exact trace_id returned
    assert "TimeoutError" in trace["stack_traces"]["tr-1003"]  # Python traceback included


def test_metrics_and_service_health():  # Verify metrics and health check tools
    metrics = get_latency_cpu_metrics(service="recommendation-worker", time_window="15m")  # Fetch OOM metrics
    assert metrics["found"] is True  # Metrics block exists
    assert metrics["metrics"]["memory_percent"] > 95.0  # Memory saturation visible

    health = check_service_health(service="orders-proxy")  # Fetch upstream 502 health snapshot
    assert health["found"] is True  # Health snapshot exists
    assert health["health"]["dependencies"]["payment-processor"] == "unreachable"  # Dependency state visible


def test_search_runbooks_ranks_best_match_first():  # Verify Runbook RAG keyword ranking
    res = search_runbooks(query="QueuePool limit TimeoutError orders-db", service="checkout-api", top_k=2)
    assert len(res["matches"]) == 2  # Returned requested top_k matches
    assert res["matches"][0]["name"] == "db_pool_exhaustion"  # Best match ranked first


def test_trace_recorder_captures_calls_and_raw_outputs():  # Verify TraceRecorder captures trajectory & text
    with capture_tool_traces() as recorder:  # Activate trace capture for this block
        search_logs(service="auth-gateway", query="ExpiredSignatureError")  # Call tool 1
        check_service_health(service="auth-gateway")  # Call tool 2
        search_runbooks(query="ExpiredSignatureError 401", service="auth-gateway")  # Call tool 3

    assert recorder.tool_names == ["search_logs", "check_service_health", "search_runbooks"]  # Exact order
    assert len(recorder.raw_outputs) == 3  # One serialized raw output per tool call
    assert any("ExpiredSignatureError" in raw for raw in recorder.raw_outputs)  # Raw output has exact error
