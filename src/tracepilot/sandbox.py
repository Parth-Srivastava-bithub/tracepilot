"""Deterministic incident sandbox and Runbook SOP loader for TracePilot."""  # Module docstring

from __future__ import annotations  # Enable modern type hint syntax (e.g., Path | None)

import json  # Standard library to read JSON incident files
from pathlib import Path  # Cross-platform file and folder path helper
from typing import Any  # Represents parsed JSON dictionary values

from tracepilot.config import get_settings  # Provides data_dir and runbooks_dir paths
from tracepilot.schemas import AlertPayload  # Used to validate each incident's alert block


def load_incidents(incidents_dir: Path | None = None) -> list[dict[str, Any]]:
    """Load and validate all incident JSON fixtures from data/incidents/."""
    target_dir = incidents_dir or (get_settings().data_dir / "incidents")  # Use passed folder or default data/incidents
    if not target_dir.exists():  # Return empty list safely if folder does not exist
        return []  # No incidents found

    incidents: list[dict[str, Any]] = []  # List that will hold all parsed incident dicts
    for file_path in sorted(target_dir.glob("*.json")):  # Loop through every .json file in alphabetical order
        data = json.loads(file_path.read_text(encoding="utf-8"))  # Read file text and parse JSON into a Python dict
        AlertPayload.model_validate(data["alert"])  # Validate the alert section against our strict Pydantic schema
        incidents.append(data)  # Add validated incident dict to the result list
    return incidents  # Return all loaded incident scenarios


def get_incident(
    incident_id: str | None = None,  # Optional incident ID to search by (e.g., "inc-db-001")
    service: str | None = None,  # Optional service name to search by (e.g., "checkout-api")
    incidents_dir: Path | None = None,  # Optional custom folder (useful for evals/tests)
) -> dict[str, Any] | None:
    """Find one incident fixture by incident_id or service name."""
    for incident in load_incidents(incidents_dir):  # Scan through all loaded incidents
        if incident_id and incident.get("incident_id") == incident_id:  # Match by exact incident_id
            return incident  # Return matched incident immediately
        if service and incident.get("alert", {}).get("service") == service:  # Match by alerted service name
            return incident  # Return matched incident immediately
    return None  # Return None if no matching incident was found


def list_incident_alerts(incidents_dir: Path | None = None) -> list[AlertPayload]:
    """Return validated AlertPayload objects for every available sandbox incident."""
    alerts: list[AlertPayload] = []  # List to collect AlertPayload models
    for incident in load_incidents(incidents_dir):  # Loop through all validated incidents
        alerts.append(AlertPayload.model_validate(incident["alert"]))  # Convert alert dict to AlertPayload object
    return alerts  # Return list of all preset alerts


def load_runbooks(runbooks_dir: Path | None = None) -> list[dict[str, str]]:
    """Load all Markdown SOP runbooks from runbooks/."""
    target_dir = runbooks_dir or get_settings().runbooks_dir  # Use passed folder or default runbooks/
    if not target_dir.exists():  # Return empty list safely if folder is missing
        return []  # No runbooks found

    runbooks: list[dict[str, str]] = []  # List to store each runbook's metadata and text
    for file_path in sorted(target_dir.glob("*.md")):  # Loop through every .md file alphabetically
        content = file_path.read_text(encoding="utf-8").strip()  # Read Markdown text and trim leading/trailing spaces
        runbooks.append(
            {
                "name": file_path.stem,  # File name without .md extension (e.g., "db_pool_exhaustion")
                "filename": file_path.name,  # Full file name (e.g., "db_pool_exhaustion.md")
                "content": content,  # Full Markdown text of the runbook
            }
        )
    return runbooks  # Return all loaded runbooks
