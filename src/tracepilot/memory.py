"""Episodic Incident Memory: saves resolved triages into runbooks/learned_incidents.md."""  # Module docstring

from __future__ import annotations  # Clean type hints

from datetime import datetime, timezone  # Used to timestamp learned postmortems
from pathlib import Path  # Cross-platform path handling

from tracepilot.config import get_settings  # Resolves runbooks_dir
from tracepilot.schemas import AlertPayload, RootCauseReport  # Triage data contracts


def save_learned_incident(
    alert: AlertPayload,
    report: RootCauseReport,
    resolution_note: str = "",
    runbooks_dir: Path | None = None,
) -> Path:
    """Append a concise postmortem entry to runbooks/learned_incidents.md for future RAG recall."""
    target_dir = runbooks_dir or get_settings().runbooks_dir  # Default to <repo>/runbooks/
    target_dir.mkdir(parents=True, exist_ok=True)  # Ensure folder exists
    memory_file = target_dir / "learned_incidents.md"  # Shared learned-incidents SOP file

    if not memory_file.exists():  # Add clean Markdown header on first write
        memory_file.write_text("# Learned Incidents Memory\n\n", encoding="utf-8")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    entry = (
        f"## {alert.service} — {report.category.value} ({stamp})\n"
        f"- **Incident ID:** `{report.incident_id}`\n"
        f"- **Summary:** {report.summary}\n"
        f"- **Root Cause:** {report.root_cause}\n"
        f"- **Resolution:** {resolution_note or 'Approved by operator'}\n\n"
    )
    with memory_file.open("a", encoding="utf-8") as fh:  # Append without overwriting past incidents
        fh.write(entry)
    return memory_file
