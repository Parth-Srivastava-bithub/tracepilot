"""Strict Pydantic v2 triage data contracts for TracePilot."""  # Module docstring

from __future__ import annotations  # Enable modern type annotations cleanly

from datetime import datetime, timezone  # Used for UTC timestamps on alerts and records
from enum import Enum  # Lets us define fixed sets of allowed string values
from typing import Any  # Represents flexible JSON metadata values

from pydantic import BaseModel, ConfigDict, Field, model_validator  # Pydantic validation tools


class Severity(str, Enum):  # Allowed alert severity levels (behaves like both str and Enum)
    LOW = "low"  # Minor issue
    MEDIUM = "medium"  # Moderate issue
    HIGH = "high"  # Serious issue affecting traffic
    CRITICAL = "critical"  # Production outage / urgent


class CitationSource(str, Enum):  # Where a piece of evidence came from
    LOG = "log"  # From application/server logs
    METRIC = "metric"  # From CPU, memory, or latency metrics
    RUNBOOK = "runbook"  # From historical SOP Markdown docs
    HEALTH_CHECK = "health_check"  # From service health endpoint


class IncidentCategory(str, Enum):  # Known root-cause categories for classification and evals
    DB_POOL_EXHAUSTION = "db_pool_exhaustion"  # Database connection pool ran out
    OOM_KILLED = "oom_killed"  # Process killed due to Out Of Memory (exit 137)
    JWT_EXPIRY = "jwt_expiry"  # Auth tokens failing due to expired/mismatched keys
    UPSTREAM_502 = "upstream_502"  # Downstream/upstream dependency returning 502 Bad Gateway
    BAD_DEPLOY = "bad_deploy"  # Broken release / missing config right after deploy
    UNKNOWN = "unknown"  # Fallback if cause is unclear


class ActionType(str, Enum):  # Actions an agent can propose
    DIAGNOSTIC = "diagnostic"  # Safe read-only check (allowed automatically)
    RESTART_SERVICE = "restart_service"  # Risky: restarts a running service
    ROLLBACK = "rollback"  # Risky: reverts service to an older version
    SCALE_UP = "scale_up"  # Risky: increases replica/memory capacity


class RiskLevel(str, Enum):  # Safety classification of an action
    SAFE = "safe"  # Read-only, cannot break production
    HIGH = "high"  # Modifies state, requires human approval


class ApprovalStatus(str, Enum):  # Lifecycle state of a proposed action
    AUTO_EXECUTED = "auto_executed"  # Safe action ran automatically
    PENDING_APPROVAL = "pending_approval"  # Risky action paused waiting for human review
    APPROVED = "approved"  # Human clicked Approve
    REJECTED = "rejected"  # Human clicked Reject


# Set of actions that MUST ALWAYS pause behind Human-in-the-Loop (HITL) approval
RISKY_ACTIONS = {
    ActionType.RESTART_SERVICE,  # Restarting can drop active requests
    ActionType.ROLLBACK,  # Rolling back changes running code version
    ActionType.SCALE_UP,  # Scaling up changes infrastructure cost/capacity
}


class AlertPayload(BaseModel):
    """Normalized incoming alert / error event triggering triage."""

    model_config = ConfigDict(extra="forbid")  # Reject any unknown/unexpected JSON fields

    alert_id: str = Field(..., min_length=1, description="Unique alert identifier")  # Required non-empty ID
    service: str = Field(..., min_length=1, description="Primary affected service name")  # Required service name
    environment: str = Field(default="prod", min_length=1)  # Defaults to "prod" if not passed
    severity: Severity = Severity.HIGH  # Defaults to HIGH severity
    title: str = Field(..., min_length=1)  # Short alert headline
    description: str = Field(..., min_length=1)  # Detailed alert message
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))  # Current UTC time if omitted
    metadata: dict[str, Any] = Field(default_factory=dict)  # Optional extra key-value tags (version, region, etc.)


class ActionParam(BaseModel):
    """Key-value parameter pair (LLM structured-output compatible)."""

    key: str = Field(..., min_length=1)  # Parameter name (e.g. "version")
    value: str = Field(..., min_length=1)  # Parameter value (e.g. "v2.4.0")


class EvidenceCitation(BaseModel):
    """Verifiable proof excerpt directly observed in a diagnostic tool output."""

    source_type: CitationSource  # Where this proof came from (log, metric, runbook, etc.)
    tool_name: str = Field(..., min_length=1)  # Name of the tool that returned this proof
    raw_excerpt: str = Field(
        ...,
        min_length=1,  # Cannot be empty
        description="Exact log line, metric value, or runbook snippet returned by the tool",
    )
    timestamp: str | None = None  # Optional timestamp of the log/metric event


class RemediationProposal(BaseModel):
    """Proposed diagnostic or mutating remediation action gated by RemediationGuard."""

    action_id: str = Field(..., min_length=1)  # Unique ID for this proposed action
    action_type: ActionType  # Type of action (diagnostic, restart_service, rollback, scale_up)
    target_service: str = Field(..., min_length=1)  # Service that this action applies to
    parameters: list[ActionParam] = Field(default_factory=list)  # Optional parameters as key-value items
    risk_level: RiskLevel  # SAFE or HIGH
    requires_approval: bool  # True if a human must approve before running
    status: ApprovalStatus = ApprovalStatus.PENDING_APPROVAL  # Starts as PENDING_APPROVAL by default
    rationale: str = Field(..., min_length=1)  # Why the agent recommends this action

    @model_validator(mode="after")  # Runs automatically after fields are populated
    def enforce_risk_policy(self) -> "RemediationProposal":
        """Ensure risky mutating actions can never bypass HITL approval."""
        if self.action_type in RISKY_ACTIONS:  # Check if this action is in our risky set
            self.risk_level = RiskLevel.HIGH  # Force risk level to HIGH even if caller passed SAFE
            self.requires_approval = True  # Force human approval requirement to True
            if self.status == ApprovalStatus.AUTO_EXECUTED:  # Block illegal bypass attempt
                raise ValueError(
                    f"Action '{self.action_type.value}' requires HITL approval and cannot be auto_executed."
                )
        return self  # Return the validated proposal


class TelemetrySummary(BaseModel):
    """Latency, token usage, cost, and tool trajectory telemetry for one triage run."""

    duration_ms: float = Field(default=0.0, ge=0.0)  # Total time taken in milliseconds (>= 0)
    prompt_tokens: int = Field(default=0, ge=0)  # Input tokens sent to LLM (>= 0)
    completion_tokens: int = Field(default=0, ge=0)  # Output tokens generated by LLM (>= 0)
    total_tokens: int = Field(default=0, ge=0)  # Sum of prompt + completion tokens (>= 0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)  # Estimated dollar cost of the triage run
    tool_calls: list[str] = Field(default_factory=list)  # Ordered list of tools called during investigation


class RootCauseReport(BaseModel):
    """Structured final output returned by TriageCoordinator."""

    incident_id: str = Field(..., min_length=1)  # Unique ID for this triage incident
    summary: str = Field(..., min_length=1)  # Short human-readable summary of what happened
    root_cause: str = Field(..., min_length=1)  # Specific technical root cause identified
    category: IncidentCategory = IncidentCategory.UNKNOWN  # Classified failure category
    confidence: float = Field(..., ge=0.0, le=1.0)  # Confidence score strictly between 0.0 and 1.0
    affected_services: list[str] = Field(default_factory=list)  # List of impacted services
    citations: list[EvidenceCitation] = Field(default_factory=list)  # Grounded proof items from tool outputs
    recommended_remediations: list[RemediationProposal] = Field(default_factory=list)  # Proposed fixes / checks
    telemetry: TelemetrySummary = Field(default_factory=TelemetrySummary)  # Timing, token, and tool metrics


class ApprovalDecision(BaseModel):
    """Human operator decision payload for HITL remediation approval."""

    model_config = ConfigDict(extra="forbid")  # Reject unknown fields in API request body

    reviewer: str = Field(default="oncall-sre", min_length=1)  # Who approved or rejected the action
    comment: str = ""  # Optional reason or note from the human reviewer


class TriageRecord(BaseModel):
    """Persisted incident record combining the original alert and final RCA report."""

    model_config = ConfigDict(extra="forbid")  # Keep stored record schema strict

    alert: AlertPayload  # Original incoming alert
    report: RootCauseReport  # Generated root-cause analysis report
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))  # When record was saved
