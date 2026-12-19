"""Unit tests for TracePilot configuration and strict Pydantic schemas."""  # Test module docstring

from datetime import datetime, timezone  # Used to build a sample UTC timestamp

import pytest  # Pytest testing framework (provides pytest.raises)
from pydantic import ValidationError  # Error raised when Pydantic schema validation fails

from tracepilot.config import Settings  # Settings class to test .env/key loading
from tracepilot.schemas import (  # Import all schema models and enums we want to test
    ActionParam,
    ActionType,
    AlertPayload,
    ApprovalStatus,
    CitationSource,
    EvidenceCitation,
    IncidentCategory,
    RemediationProposal,
    RiskLevel,
    RootCauseReport,
    Severity,
)


def test_alert_payload_rejects_extra_fields():  # Verify AlertPayload rejects unknown fields
    with pytest.raises(ValidationError):  # Expect Pydantic to raise ValidationError
        AlertPayload(
            alert_id="alt-001",  # Valid alert ID
            service="checkout-api",  # Valid service name
            title="500 spike",  # Valid title
            description="High 5xx rate",  # Valid description
            unexpected_field="nope",  # Extra field that should be blocked by extra="forbid"
        )


def test_risky_action_cannot_auto_execute():  # Verify risky action cannot bypass human approval
    with pytest.raises(ValidationError, match="requires HITL approval"):  # Expect error mentioning HITL
        RemediationProposal(
            action_id="act-1",  # Unique action ID
            action_type=ActionType.ROLLBACK,  # ROLLBACK is a risky action
            target_service="checkout-api",  # Service to roll back
            parameters=[ActionParam(key="version", value="v2.4.0")],  # Target rollback version
            risk_level=RiskLevel.SAFE,  # Attempt to spoof risk_level as SAFE
            requires_approval=False,  # Attempt to skip approval
            status=ApprovalStatus.AUTO_EXECUTED,  # Illegal status for a risky action
            rationale="Rollback bad release",  # Reason for rollback
        )


def test_risky_action_forces_high_risk_and_approval():  # Verify validator upgrades risky actions safely
    proposal = RemediationProposal(
        action_id="act-2",  # Unique action ID
        action_type=ActionType.RESTART_SERVICE,  # RESTART_SERVICE is in RISKY_ACTIONS
        target_service="auth-service",  # Service to restart
        risk_level=RiskLevel.SAFE,  # Even if caller passes SAFE...
        requires_approval=False,  # ...and False...
        rationale="Clear stuck workers",  # ...validator should override both
    )
    assert proposal.risk_level == RiskLevel.HIGH  # Confirm risk_level was forced to HIGH
    assert proposal.requires_approval is True  # Confirm approval was forced to True
    assert proposal.status == ApprovalStatus.PENDING_APPROVAL  # Confirm default status is PENDING_APPROVAL


def test_root_cause_report_validates_confidence_bounds():  # Verify confidence must stay within 0.0 to 1.0
    with pytest.raises(ValidationError):  # Expect error when confidence > 1.0
        RootCauseReport(
            incident_id="inc-1",  # Incident ID
            summary="DB pool exhausted",  # Summary text
            root_cause="Unclosed connections in v2.4.1",  # Root cause text
            confidence=1.5,  # Invalid confidence (> 1.0)
        )


def test_valid_root_cause_report_round_trip():  # Verify JSON serialization and deserialization work cleanly
    alert = AlertPayload(  # Build a valid incoming alert
        alert_id="alt-100",
        service="checkout-api",
        severity=Severity.CRITICAL,
        title="Checkout 500s",
        description="Error rate > 25%",
        timestamp=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )
    report = RootCauseReport(  # Build a valid RootCauseReport referencing that alert
        incident_id="inc-100",
        summary="DB connection pool saturated",
        root_cause="Connection leak introduced in v2.4.1",
        category=IncidentCategory.DB_POOL_EXHAUSTION,
        confidence=0.92,
        affected_services=[alert.service, "orders-db"],
        citations=[
            EvidenceCitation(
                source_type=CitationSource.LOG,
                tool_name="search_logs",
                raw_excerpt="ERROR PoolError: QueuePool limit of size 20 overflow 10 reached",
            )
        ],
    )
    dumped = report.model_dump_json()  # Convert report object to JSON string
    loaded = RootCauseReport.model_validate_json(dumped)  # Parse JSON string back into RootCauseReport
    assert loaded.category == IncidentCategory.DB_POOL_EXHAUSTION  # Check category survived round-trip
    assert loaded.confidence == 0.92  # Check confidence survived round-trip


def test_settings_loads_groq_key_and_model():  # Verify Settings accepts Groq key and sets Groq default model
    s = Settings(groq_api_key="gsk_test_123")  # Pass a dummy Groq API key
    assert s.groq_api_key == "gsk_test_123"  # Confirm key was stored
    assert s.llm_model.startswith("groq/")  # Confirm default model points to Groq via LiteLLM
