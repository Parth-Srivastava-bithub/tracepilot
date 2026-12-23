"""Drop-in Python + curl integration client for TracePilot with Markdown & JSON log export."""  # Module docstring

from __future__ import annotations  # Enable modern type hint syntax cleanly

import argparse  # CLI entrypoint (`python -m tracepilot.client ...`)
from datetime import datetime, timezone  # Used to timestamp JSONL log entries
import json  # Used to serialize alert payloads, reports, and JSON logs
from pathlib import Path  # Cross-platform path handling for writing .md and .json/.jsonl files
from typing import Any  # Flexible JSON typing

import httpx  # Lightweight HTTP client (already installed via pyproject.toml)

from tracepilot.schemas import AlertPayload, ApprovalDecision, Severity  # Strict Pydantic contracts


def build_curl_command(
    alert: AlertPayload | dict[str, Any],  # Incoming alert payload or dict
    base_url: str = "http://127.0.0.1:8000",  # Target TracePilot API URL
) -> str:
    """Generate a ready-to-run curl command that triggers POST /api/triage."""
    payload = alert.model_dump(mode="json") if isinstance(alert, AlertPayload) else alert  # Normalize to dict
    compact_json = json.dumps(payload, separators=(",", ":"))  # Compact single-line JSON body
    escaped = compact_json.replace("'", "'\\''")  # Escape single quotes safely for shell
    return (
        f"curl -sS -X POST \"{base_url.rstrip('/')}/api/triage\" "
        f"-H \"Content-Type: application/json\" "
        f"-d '{escaped}'"
    )


def render_markdown_report(bundle: dict[str, Any]) -> str:
    """Format a TracePilot triage bundle into a clean, readable Markdown RCA report."""
    record = bundle.get("record", {})  # AlertPayload + RootCauseReport wrapper
    alert = record.get("alert", {})  # Original incoming alert
    report = record.get("report", {})  # Coordinator RootCauseReport
    checks = bundle.get("citation_checks", [])  # Deterministic grounding check list
    remediations = report.get("recommended_remediations", [])  # Proposed actions
    telemetry = report.get("telemetry", {})  # Latency, tokens, cost, tool calls

    lines = [
        f"# Incident RCA: {report.get('incident_id', 'unknown')} ({alert.get('service', 'unknown')})",
        "",
        f"- **Severity:** {alert.get('severity', 'unknown')}",
        f"- **Category:** `{report.get('category', 'unknown')}`",
        f"- **Confidence:** {round(float(report.get('confidence', 0.0)) * 100)}%",
        f"- **Latency / Tokens:** {telemetry.get('duration_ms', 0)} ms | {telemetry.get('total_tokens', 0)} tokens",
        f"- **Tool Trajectory:** `{' -> '.join(telemetry.get('tool_calls', []))}`",
        "",
        "## Summary",
        report.get("summary", ""),
        "",
        "## Root Cause",
        report.get("root_cause", ""),
        "",
        "## Grounded Citations",
    ]
    if not checks:
        lines.append("- None")
    for item in checks:
        status = "VERIFIED" if item.get("grounded") else "UNGROUNDED"
        lines.append(
            f"- **[{status}]** `{item.get('source_type')}` via `{item.get('tool_name')}`: "
            f"`{item.get('raw_excerpt')}`"
        )

    lines.extend(["", "## Recommended Remediations (HITL)"])
    if not remediations:
        lines.append("- None")
    for action in remediations:
        lines.append(
            f"- `{action.get('action_id')}` **{action.get('action_type')}** on "
            f"`{action.get('target_service')}` — risk=`{action.get('risk_level')}`, "
            f"status=`{action.get('status')}`: {action.get('rationale')}"
        )

    return "\n".join(lines) + "\n"


def write_triage_artifacts(
    bundle: dict[str, Any],  # Full response returned by POST /api/triage
    output_dir: str | Path = "triage_outputs",  # Folder where .md and .json/.jsonl files are saved
) -> dict[str, Path]:
    """Save one Markdown RCA report (.md), one JSON snapshot (.json), and append to triage_logs.jsonl."""
    out_path = Path(output_dir)  # Convert string/Path to Path object
    out_path.mkdir(parents=True, exist_ok=True)  # Create output directory if missing

    incident_id = str(bundle.get("incident_id") or "incident")  # Safe file stem
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in incident_id)  # Sanitize filename

    md_path = out_path / f"{safe_id}.md"  # Human-readable Markdown RCA file
    json_path = out_path / f"{safe_id}.json"  # Full structured JSON snapshot
    jsonl_path = out_path / "triage_logs.jsonl"  # Append-only JSON Lines log for log shippers

    md_path.write_text(render_markdown_report(bundle), encoding="utf-8")  # Write Markdown report
    json_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")  # Write formatted JSON file

    log_entry = {
        "logged_at": datetime.now(timezone.utc).isoformat(),  # Timestamp when log line was written
        "incident_id": incident_id,
        "service": bundle.get("record", {}).get("alert", {}).get("service"),
        "category": bundle.get("record", {}).get("report", {}).get("category"),
        "confidence": bundle.get("record", {}).get("report", {}).get("confidence"),
        "bundle": bundle,
    }
    with jsonl_path.open("a", encoding="utf-8") as fh:  # Append one JSON line per triage run
        fh.write(json.dumps(log_entry) + "\n")

    return {"markdown": md_path, "json": json_path, "jsonl": jsonl_path}


class TracePilotClient:
    """Simple Python client for integrating TracePilot into any service or script."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",  # TracePilot FastAPI base URL
        output_dir: str | Path | None = "triage_outputs",  # Auto-save .md + .json logs if set
        timeout: float = 60.0,  # HTTP request timeout in seconds
        transport: httpx.BaseTransport | None = None,  # Optional mock transport for unit tests
    ) -> None:
        self.base_url = base_url.rstrip("/")  # Normalize trailing slash
        self.output_dir = Path(output_dir) if output_dir else None  # Optional export directory
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport)

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._client.close()

    def __enter__(self) -> "TracePilotClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def trigger_alert(
        self,
        service: str,
        title: str,
        description: str,
        severity: Severity | str = Severity.HIGH,
        alert_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        save_artifacts: bool = True,
    ) -> dict[str, Any]:
        """Send an alert to POST /api/triage and optionally write .md + .json/.jsonl outputs."""
        resolved_id = alert_id or f"alt-{int(datetime.now(timezone.utc).timestamp())}"  # Generate ID if omitted
        alert = AlertPayload(
            alert_id=resolved_id,
            service=service,
            severity=Severity(severity),
            title=title,
            description=description,
            metadata=metadata or {},
        )
        resp = self._client.post("/api/triage", json=alert.model_dump(mode="json"))  # Call FastAPI triage
        resp.raise_for_status()  # Raise clear HTTPStatusError on 4xx/5xx
        bundle = resp.json()  # Parse response JSON

        artifacts: dict[str, str] = {}
        if save_artifacts and self.output_dir is not None:  # Save .md + .json + .jsonl if enabled
            paths = write_triage_artifacts(bundle, self.output_dir)
            artifacts = {k: str(v) for k, v in paths.items()}

        return {"bundle": bundle, "artifacts": artifacts, "curl": build_curl_command(alert, self.base_url)}

    def approve(self, action_id: str, reviewer: str = "oncall-sre", comment: str = "") -> dict[str, Any]:
        """Approve a pending risky remediation action via POST /api/approvals/{action_id}/approve."""
        decision = ApprovalDecision(reviewer=reviewer, comment=comment)
        resp = self._client.post(f"/api/approvals/{action_id}/approve", json=decision.model_dump(mode="json"))
        resp.raise_for_status()
        return resp.json()

    def reject(self, action_id: str, reviewer: str = "oncall-sre", comment: str = "") -> dict[str, Any]:
        """Reject a pending risky remediation action via POST /api/approvals/{action_id}/reject."""
        decision = ApprovalDecision(reviewer=reviewer, comment=comment)
        resp = self._client.post(f"/api/approvals/{action_id}/reject", json=decision.model_dump(mode="json"))
        resp.raise_for_status()
        return resp.json()


def main() -> None:
    """CLI wrapper to trigger TracePilot from terminal, print curl, and save .md/.json logs."""
    parser = argparse.ArgumentParser(description="Trigger TracePilot triage and export Markdown + JSON logs.")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="TracePilot API base URL")
    parser.add_argument("--service", required=True, help="Affected service name (e.g. checkout-api)")
    parser.add_argument("--title", required=True, help="Short alert title")
    parser.add_argument("--description", required=True, help="Detailed alert description")
    parser.add_argument("--severity", default="high", choices=["low", "medium", "high", "critical"])
    parser.add_argument("--out", default="triage_outputs", help="Output directory for .md and .json logs")
    parser.add_argument("--print-curl", action="store_true", help="Print equivalent curl command and exit")
    args = parser.parse_args()

    alert = AlertPayload(
        alert_id=f"alt-cli-{int(datetime.now(timezone.utc).timestamp())}",
        service=args.service,
        severity=Severity(args.severity),
        title=args.title,
        description=args.description,
    )
    if args.print_curl:  # Print curl command without hitting the server
        print(build_curl_command(alert, args.url))
        return

    with TracePilotClient(base_url=args.url, output_dir=args.out) as client:
        res = client.trigger_alert(
            service=args.service,
            title=args.title,
            description=args.description,
            severity=args.severity,
            alert_id=alert.alert_id,
        )
    print("Triage complete:", res["bundle"]["incident_id"])
    print("Saved files:", res["artifacts"])


if __name__ == "__main__":
    main()
