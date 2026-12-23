"""RemediationGuard HITL state machine and deterministic citation grounding verifier."""  # Module docstring

from __future__ import annotations  # Enable modern type hint syntax cleanly

from datetime import datetime, timezone  # Used to timestamp every audit log entry
import json  # Used to unescape JSON strings when verifying citations against raw tool outputs
import re  # Used to normalize whitespace during citation matching
from typing import Any  # Flexible JSON types for audit records and grounding results

from tracepilot.schemas import (  # Strict Pydantic models and enums
    RISKY_ACTIONS,
    ActionType,
    AlertPayload,
    ApprovalDecision,
    ApprovalStatus,
    RemediationProposal,
    RiskLevel,
    RootCauseReport,
    TriageRecord,
)


def _normalize(text: str) -> str:
    """Normalize punctuation separators (:, =) and whitespace for resilient verbatim matching."""
    unquoted = text.replace('"', " ").replace("'", " ").replace("`", " ")  # Ignore quote wrappers
    separators_norm = re.sub(r"[:=]+", " ", unquoted)  # Treat key: val, key=val, and JSON key val uniformly
    return re.sub(r"\s+", " ", separators_norm).strip().lower()  # Collapse repeated whitespace and lowercase


def _collect_searchable_blobs(raw_tool_outputs: list[str]) -> str:
    """Combine raw JSON strings and decoded string values so escaped newlines don't break checks."""
    parts: list[str] = []  # Holds all text extracted from tool outputs
    for raw in raw_tool_outputs:  # Loop over every tool output recorded during triage
        parts.append(raw)  # Include raw JSON text directly
        try:
            parsed = json.loads(raw)  # Parse JSON so strings like "\n" become real newlines
            parts.append(_flatten_strings(parsed))  # Include decoded text values
        except json.JSONDecodeError:  # If raw output wasn't JSON, raw text alone is fine
            pass  # Ignore decode errors safely
    return _normalize(" ".join(parts))  # Return one normalized searchable haystack


def _flatten_strings(value: Any) -> str:
    """Recursively extract all scalar values (strings, numbers, booleans) from a dict/list."""
    if isinstance(value, dict):  # Recurse into dictionary keys and values
        return " ".join(f"{k} {_flatten_strings(v)}" for k, v in value.items())
    if isinstance(value, list):  # Recurse into list items
        return " ".join(_flatten_strings(item) for item in value)
    return str(value)  # Convert numbers/booleans/strings to plain text


def verify_citations(report: RootCauseReport, raw_tool_outputs: list[str]) -> list[dict[str, Any]]:
    """Deterministically verify whether each cited excerpt actually appeared in tool outputs."""
    haystack = _collect_searchable_blobs(raw_tool_outputs)  # Build searchable tool-output corpus
    results: list[dict[str, Any]] = []  # List of per-citation verification results

    for citation in report.citations:  # Check every citation claimed by TriageCoordinator
        needle = _normalize(citation.raw_excerpt)  # Normalize cited excerpt
        grounded = bool(needle) and needle in haystack  # True only if excerpt was genuinely in tool output
        results.append(
            {
                "source_type": citation.source_type.value,  # e.g. "log", "metric", "runbook"
                "tool_name": citation.tool_name,  # Tool cited by the agent
                "raw_excerpt": citation.raw_excerpt,  # Exact excerpt claimed
                "grounded": grounded,  # Deterministic pass/fail grounding flag
            }
        )
    return results  # Return verification breakdown for API, UI, and evals


class RemediationGuard:
    """Safety gate that auto-runs read-only checks and holds risky mutations for HITL approval."""

    def __init__(self) -> None:
        """Initialize in-memory stores for triaged incidents, gated actions, and audit logs."""
        self.incidents: dict[str, TriageRecord] = {}  # incident_id -> TriageRecord
        self.citation_checks: dict[str, list[dict[str, Any]]] = {}  # incident_id -> grounding results
        self.actions: dict[str, RemediationProposal] = {}  # action_id -> RemediationProposal
        self.action_to_incident: dict[str, str] = {}  # action_id -> owning incident_id
        self.audit_log: list[dict[str, Any]] = []  # Chronological audit trail of guard decisions

    def _log_audit(
        self,
        incident_id: str,  # Related incident ID
        action: RemediationProposal,  # Action being processed
        event: str,  # Event name (e.g. "auto_executed", "gated_pending_approval", "approved", "rejected")
        reviewer: str = "system",  # Who triggered the event ("system" or human reviewer name)
        comment: str = "",  # Optional note or simulated output
    ) -> dict[str, Any]:
        """Append a structured entry to the HITL audit log."""
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),  # UTC timestamp
            "incident_id": incident_id,  # Incident ID
            "action_id": action.action_id,  # Action ID
            "action_type": action.action_type.value,  # Action type string
            "target_service": action.target_service,  # Target service
            "status": action.status.value,  # Resulting status
            "event": event,  # Event label
            "reviewer": reviewer,  # Actor name
            "comment": comment,  # Details or simulated execution result
        }
        self.audit_log.append(entry)  # Save entry to chronological audit log
        return entry  # Return created audit record

    def process_report(
        self,
        alert: AlertPayload,  # Original incoming alert
        report: RootCauseReport,  # Report produced by TriageCoordinator
        raw_tool_outputs: list[str] | None = None,  # Raw tool outputs for deterministic grounding check
    ) -> dict[str, Any]:
        """Apply HITL safety policy to proposed remediations and persist the triage record."""
        incident_id = report.incident_id  # Unique incident identifier
        processed_actions: list[RemediationProposal] = []  # Holds gated/executed proposals

        for idx, proposal in enumerate(report.recommended_remediations, start=1):  # Inspect each proposal
            # Ensure action_id is globally unique in the store across multiple incidents
            unique_action_id = proposal.action_id
            if not unique_action_id or unique_action_id in self.actions:
                unique_action_id = f"{incident_id}-act-{idx}"  # Namespace colliding IDs cleanly

            if proposal.action_type == ActionType.DIAGNOSTIC:  # Safe read-only diagnostic check
                updated = proposal.model_copy(
                    update={
                        "action_id": unique_action_id,  # Unique action ID
                        "risk_level": RiskLevel.SAFE,  # Mark explicitly safe
                        "requires_approval": False,  # No human gate needed
                        "status": ApprovalStatus.AUTO_EXECUTED,  # Execute immediately
                    }
                )
                self._log_audit(
                    incident_id,
                    updated,
                    event="auto_executed",
                    comment=f"Safe diagnostic check completed on {updated.target_service}.",
                )
            else:
                # Risky mutating actions (restart_service, rollback, scale_up) ALWAYS pause for human approval
                is_risky = proposal.action_type in RISKY_ACTIONS  # Verify against RISKY_ACTIONS policy
                updated = RemediationProposal(
                    action_id=unique_action_id,  # Unique action ID
                    action_type=proposal.action_type,  # Keep requested action type
                    target_service=proposal.target_service,  # Keep target service
                    parameters=proposal.parameters,  # Keep parameters
                    risk_level=RiskLevel.HIGH if is_risky else proposal.risk_level,  # Force HIGH risk
                    requires_approval=True,  # Always require HITL approval
                    status=ApprovalStatus.PENDING_APPROVAL,  # Block execution until human approves
                    rationale=proposal.rationale,  # Preserve rationale
                )
                self._log_audit(
                    incident_id,
                    updated,
                    event="gated_pending_approval",
                    comment="Blocked automatic execution; awaiting human operator decision.",
                )

            self.actions[updated.action_id] = updated  # Register action for approve/reject lookup
            self.action_to_incident[updated.action_id] = incident_id  # Link action back to its incident
            processed_actions.append(updated)  # Add updated proposal to report

        # Replace report's proposals with the guard-enforced versions
        report = report.model_copy(update={"recommended_remediations": processed_actions})
        record = TriageRecord(alert=alert, report=report)  # Bundle alert + report into one record
        self.incidents[incident_id] = record  # Store incident in memory

        # Run deterministic grounding check against captured raw tool outputs
        checks = verify_citations(report, raw_tool_outputs or [])
        self.citation_checks[incident_id] = checks  # Store grounding verification results

        return self.get_incident_bundle(incident_id)  # Return complete bundle for API/UI

    def approve_action(self, action_id: str, decision: ApprovalDecision) -> dict[str, Any]:
        """Approve a PENDING_APPROVAL action and simulate its execution."""
        action = self._get_pending_action(action_id)  # Validate action exists and is pending
        incident_id = self.action_to_incident[action_id]  # Look up owning incident

        # Transition state from PENDING_APPROVAL -> APPROVED
        approved = action.model_copy(update={"status": ApprovalStatus.APPROVED})
        self.actions[action_id] = approved  # Update stored action state
        self._sync_incident_action(incident_id, approved)  # Reflect updated status inside TriageRecord

        exec_note = f"Executed {approved.action_type.value} on {approved.target_service}."
        from tracepilot.config import get_settings

        if (
            get_settings().tracepilot_mode.lower() == "docker"
            and approved.action_type == ActionType.RESTART_SERVICE
        ):
            from tracepilot.docker_tools import docker_restart_container

            exec_note = docker_restart_container(approved.target_service)  # Live restart via Docker socket

        audit_entry = self._log_audit(
            incident_id,
            approved,
            event="approved_and_executed",
            reviewer=decision.reviewer,
            comment=decision.comment or exec_note,
        )
        return {"action": approved, "audit": audit_entry, "incident": self.get_incident_bundle(incident_id)}

    def reject_action(self, action_id: str, decision: ApprovalDecision) -> dict[str, Any]:
        """Reject a PENDING_APPROVAL action so it never executes."""
        action = self._get_pending_action(action_id)  # Validate action exists and is pending
        incident_id = self.action_to_incident[action_id]  # Look up owning incident

        # Transition state from PENDING_APPROVAL -> REJECTED
        rejected = action.model_copy(update={"status": ApprovalStatus.REJECTED})
        self.actions[action_id] = rejected  # Update stored action state
        self._sync_incident_action(incident_id, rejected)  # Reflect updated status inside TriageRecord

        audit_entry = self._log_audit(
            incident_id,
            rejected,
            event="rejected",
            reviewer=decision.reviewer,
            comment=decision.comment or "Rejected by human operator.",
        )
        return {"action": rejected, "audit": audit_entry, "incident": self.get_incident_bundle(incident_id)}

    def _get_pending_action(self, action_id: str) -> RemediationProposal:
        """Fetch an action and ensure it is currently in PENDING_APPROVAL state."""
        if action_id not in self.actions:  # Unknown action ID
            raise KeyError(f"Action '{action_id}' not found.")  # Caller maps to HTTP 404
        action = self.actions[action_id]  # Retrieve action object
        if action.status != ApprovalStatus.PENDING_APPROVAL:  # Prevent double-approve or approving auto-run checks
            raise ValueError(f"Action '{action_id}' is already '{action.status.value}', not pending_approval.")
        return action  # Safe to transition

    def _sync_incident_action(self, incident_id: str, updated_action: RemediationProposal) -> None:
        """Update the matching proposal inside the stored TriageRecord so GET /incidents stays in sync."""
        record = self.incidents[incident_id]  # Retrieve stored TriageRecord
        updated_list = [
            updated_action if item.action_id == updated_action.action_id else item
            for item in record.report.recommended_remediations
        ]  # Replace matching action in list
        updated_report = record.report.model_copy(update={"recommended_remediations": updated_list})
        self.incidents[incident_id] = record.model_copy(update={"report": updated_report})  # Save updated record

    def get_incident_bundle(self, incident_id: str) -> dict[str, Any]:
        """Return incident record, citation grounding checks, and audit entries for one incident."""
        if incident_id not in self.incidents:  # Unknown incident ID
            raise KeyError(f"Incident '{incident_id}' not found.")  # Caller maps to HTTP 404
        record = self.incidents[incident_id]  # Fetch TriageRecord
        checks = self.citation_checks.get(incident_id, [])  # Fetch citation grounding checks
        audit = [entry for entry in self.audit_log if entry["incident_id"] == incident_id]  # Filter audit log
        return {
            "incident_id": incident_id,  # Convenience top-level ID
            "record": record.model_dump(mode="json"),  # Serialized AlertPayload + RootCauseReport
            "citation_checks": checks,  # Grounded vs ungrounded citation status
            "audit_log": audit,  # Chronological HITL audit events
        }

    def list_incidents(self) -> list[dict[str, Any]]:
        """Return all stored incident bundles ordered newest-first."""
        ids = list(reversed(list(self.incidents.keys())))  # Reverse insertion order so newest comes first
        return [self.get_incident_bundle(inc_id) for inc_id in ids]  # Return full bundle list
