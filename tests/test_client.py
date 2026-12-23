"""Unit tests for TracePilotClient, curl command builder, and Markdown/JSON log export."""  # Test docstring

import json  # Used to verify JSON & JSONL output files
from pathlib import Path  # Temp directory fixture type

import httpx  # Used to mock HTTP transport without a live server

from tracepilot.client import TracePilotClient, build_curl_command  # Client & helper under test
from tracepilot.schemas import AlertPayload  # Used to test curl builder


def test_build_curl_command_contains_endpoint_and_payload():  # Verify generated curl command format
    alert = AlertPayload(
        alert_id="alt-curl-1",
        service="checkout-api",
        title="500 error spike",
        description="High 5xx rate",
    )
    cmd = build_curl_command(alert, base_url="http://localhost:8000")
    assert cmd.startswith('curl -sS -X POST "http://localhost:8000/api/triage"')
    assert '"service":"checkout-api"' in cmd


def test_client_trigger_writes_md_json_and_jsonl(tmp_path: Path):  # Verify client trigger + file exports
    sample_bundle = {
        "incident_id": "inc-client-1",
        "record": {
            "alert": {"alert_id": "alt-1", "service": "checkout-api", "severity": "critical"},
            "report": {
                "incident_id": "inc-client-1",
                "summary": "DB pool full",
                "root_cause": "QueuePool exhausted at 30/30",
                "category": "db_pool_exhaustion",
                "confidence": 0.96,
                "telemetry": {
                    "duration_ms": 4200.0,
                    "total_tokens": 15000,
                    "tool_calls": ["search_logs", "get_latency_cpu_metrics"],
                },
                "recommended_remediations": [
                    {
                        "action_id": "act-1",
                        "action_type": "rollback",
                        "target_service": "checkout-api",
                        "risk_level": "high",
                        "status": "pending_approval",
                        "rationale": "Rollback v2.4.1",
                    }
                ],
            },
        },
        "citation_checks": [
            {
                "source_type": "log",
                "tool_name": "search_logs",
                "raw_excerpt": "QueuePool limit reached",
                "grounded": True,
            }
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/triage":
            return httpx.Response(200, json=sample_bundle)
        if request.url.path == "/api/approvals/act-1/approve":
            return httpx.Response(200, json={"action": {"status": "approved"}})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with TracePilotClient(base_url="http://testserver", output_dir=tmp_path, transport=transport) as client:
        res = client.trigger_alert(
            service="checkout-api",
            title="500 spike",
            description="DB timeout",
            severity="critical",
        )
        approved = client.approve("act-1", reviewer="parth", comment="Ship it")

    md_file = Path(res["artifacts"]["markdown"])
    json_file = Path(res["artifacts"]["json"])
    jsonl_file = Path(res["artifacts"]["jsonl"])

    assert md_file.exists() and "# Incident RCA: inc-client-1 (checkout-api)" in md_file.read_text(encoding="utf-8")
    assert "[VERIFIED]" in md_file.read_text(encoding="utf-8")
    assert json_file.exists() and json.loads(json_file.read_text(encoding="utf-8"))["incident_id"] == "inc-client-1"
    assert jsonl_file.exists() and len(jsonl_file.read_text(encoding="utf-8").strip().splitlines()) == 1
    assert approved["action"]["status"] == "approved"
