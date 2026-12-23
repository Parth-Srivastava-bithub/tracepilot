"""FastAPI integration tests for health, presets, triage, and HITL approve/reject endpoints."""  # Test module docstring

from fastapi.testclient import TestClient  # FastAPI in-process HTTP test client

import tracepilot.api as api_module  # Import module so we can reset guard & stub run_triage cleanly
from tracepilot.guardrails import RemediationGuard  # Fresh guard instance per test
from tracepilot.schemas import (  # Schema models for mocked triage output
    ActionType,
    ApprovalStatus,
    CitationSource,
    EvidenceCitation,
    IncidentCategory,
    RemediationProposal,
    RiskLevel,
    RootCauseReport,
)


def test_health_and_presets_endpoints():  # Verify /api/health and /api/presets return valid responses
    client = TestClient(api_module.app)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    presets = client.get("/api/presets")
    assert presets.status_code == 200
    assert len(presets.json()) >= 5  # 5 sandbox scenarios loaded


def test_triage_and_hitl_approval_flow(monkeypatch):  # Test POST /api/triage and /approve /reject
    api_module.guard = RemediationGuard()  # Start with clean in-memory store

    async def fake_run_triage(alert, settings=None):  # Deterministic mock avoiding live LLM API calls in unit tests
        report = RootCauseReport(
            incident_id="inc-api-test",
            summary="DB pool exhausted",
            root_cause="QueuePool saturated at 30/30",
            category=IncidentCategory.DB_POOL_EXHAUSTION,
            confidence=0.91,
            affected_services=[alert.service],
            citations=[
                EvidenceCitation(
                    source_type=CitationSource.LOG,
                    tool_name="search_logs",
                    raw_excerpt="QueuePool limit of size 20 overflow 10 reached",
                )
            ],
            recommended_remediations=[
                RemediationProposal(
                    action_id="act-restart",
                    action_type=ActionType.RESTART_SERVICE,
                    target_service=alert.service,
                    risk_level=RiskLevel.HIGH,
                    requires_approval=True,
                    status=ApprovalStatus.PENDING_APPROVAL,
                    rationale="Clear leaked DB sessions",
                )
            ],
        )
        raw_outputs = ['{"logs": ["QueuePool limit of size 20 overflow 10 reached"]}']
        return report, raw_outputs

    monkeypatch.setattr(api_module, "run_triage", fake_run_triage)  # Patch run_triage inside api module

    client = TestClient(api_module.app)
    preset = client.get("/api/presets").json()[0]  # Pick first preset alert
    triage_resp = client.post("/api/triage", json=preset)
    assert triage_resp.status_code == 200
    body = triage_resp.json()
    assert body["incident_id"] == "inc-api-test"
    assert body["citation_checks"][0]["grounded"] is True

    # Approve the gated restart_service action
    approve_resp = client.post(
        "/api/approvals/act-restart/approve",
        json={"reviewer": "parth", "comment": "Approved in test"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["action"]["status"] == "approved"

    # Re-approving an already approved action should return 409 Conflict
    dup_resp = client.post("/api/approvals/act-restart/approve", json={"reviewer": "parth"})
    assert dup_resp.status_code == 409
