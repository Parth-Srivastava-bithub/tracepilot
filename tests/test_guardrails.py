"""Unit tests for RemediationGuard HITL state machine and deterministic citation grounding."""  # Test module docstring

import pytest  # Used for pytest.raises assertions

from tracepilot.guardrails import RemediationGuard, verify_citations  # Guard and verifier under test
from tracepilot.schemas import (  # Schema models for building test reports
    ActionParam,
    ActionType,
    AlertPayload,
    ApprovalDecision,
    ApprovalStatus,
    CitationSource,
    EvidenceCitation,
    IncidentCategory,
    RemediationProposal,
    RiskLevel,
    RootCauseReport,
)


def _sample_alert() -> AlertPayload:
    return AlertPayload(
        alert_id="alt-db-001",
        service="checkout-api",
        title="High 500 error rate on checkout-api",
        description="5xx jumped to 34%",
    )


def _sample_report() -> RootCauseReport:
    return RootCauseReport(
        incident_id="inc-db-001",
        summary="DB connection pool exhausted on checkout-api",
        root_cause="Unclosed connections in v2.4.1 exhausted QueuePool (30/30).",
        category=IncidentCategory.DB_POOL_EXHAUSTION,
        confidence=0.95,
        affected_services=["checkout-api", "orders-db"],
        citations=[
            EvidenceCitation(
                source_type=CitationSource.LOG,
                tool_name="search_logs",
                raw_excerpt="sqlalchemy.exc.TimeoutError: QueuePool limit of size 20 overflow 10 reached",
            ),
            EvidenceCitation(
                source_type=CitationSource.LOG,
                tool_name="search_logs",
                raw_excerpt="HALLUCINATED_ERROR_LINE_NOT_IN_LOGS",
            ),
        ],
        recommended_remediations=[
            RemediationProposal(
                action_id="act-diag",
                action_type=ActionType.DIAGNOSTIC,
                target_service="checkout-api",
                risk_level=RiskLevel.SAFE,
                requires_approval=False,
                rationale="Verify DB dependency status",
            ),
            RemediationProposal(
                action_id="act-rollback",
                action_type=ActionType.ROLLBACK,
                target_service="checkout-api",
                parameters=[ActionParam(key="version", value="v2.4.0")],
                risk_level=RiskLevel.HIGH,
                requires_approval=True,
                rationale="Roll back v2.4.1 connection leak",
            ),
        ],
    )


def test_guard_auto_runs_safe_and_gates_risky():  # Safe diagnostics auto-run; rollback stays pending
    guard = RemediationGuard()
    raw_outputs = ['{"logs": [{"message": "sqlalchemy.exc.TimeoutError: QueuePool limit of size 20 overflow 10 reached"}]}']
    bundle = guard.process_report(_sample_alert(), _sample_report(), raw_outputs)

    remediations = bundle["record"]["report"]["recommended_remediations"]
    assert remediations[0]["status"] == ApprovalStatus.AUTO_EXECUTED.value  # Safe diagnostic auto-ran
    assert remediations[1]["status"] == ApprovalStatus.PENDING_APPROVAL.value  # Risky rollback held for HITL
    assert bundle["citation_checks"][0]["grounded"] is True  # Real excerpt verified
    assert bundle["citation_checks"][1]["grounded"] is False  # Hallucination caught


def test_guard_approve_and_reject_transitions():  # Verify PENDING_APPROVAL -> APPROVED / REJECTED
    guard = RemediationGuard()
    guard.process_report(_sample_alert(), _sample_report(), [])

    approved = guard.approve_action("act-rollback", ApprovalDecision(reviewer="parth", comment="LGTM"))
    assert approved["action"].status == ApprovalStatus.APPROVED
    assert approved["incident"]["record"]["report"]["recommended_remediations"][1]["status"] == "approved"

    with pytest.raises(ValueError, match="already 'approved'"):  # Cannot approve twice
        guard.approve_action("act-rollback", ApprovalDecision(reviewer="parth"))

    # Create a second incident to test reject flow
    report2 = _sample_report().model_copy(update={"incident_id": "inc-db-002"})
    bundle2 = guard.process_report(_sample_alert(), report2, [])
    rollback_id_2 = bundle2["record"]["report"]["recommended_remediations"][1]["action_id"]

    rejected = guard.reject_action(rollback_id_2, ApprovalDecision(reviewer="parth", comment="Hold"))
    assert rejected["action"].status == ApprovalStatus.REJECTED


def test_verify_citations_handles_escaped_multiline_stack_trace():  # Verify decoded JSON newlines match
    raw = ['{"stack_traces": {"tr-1": "line one\\nline two"}}']
    report = _sample_report().model_copy(
        update={
            "citations": [
                EvidenceCitation(
                    source_type=CitationSource.LOG,
                    tool_name="get_stack_trace",
                    raw_excerpt="line one\nline two",
                )
            ]
        }
    )
    checks = verify_citations(report, raw)
    assert checks[0]["grounded"] is True
