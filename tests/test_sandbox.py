"""Verify all sample incident JSONs and Markdown runbooks load cleanly."""  # Test module docstring

import json  # Used to parse JSON incident fixture files

from tracepilot.config import get_settings  # Helper to get data_dir and runbooks_dir paths
from tracepilot.schemas import AlertPayload  # Pydantic schema used to validate each incident's alert


def test_incident_fixtures_validate_against_alert_schema():  # Check every JSON file in data/incidents/
    incidents_dir = get_settings().data_dir / "incidents"  # Build path to data/incidents folder
    files = sorted(incidents_dir.glob("*.json"))  # List all .json files in alphabetical order
    assert len(files) >= 5  # Ensure we have at least our 5 core incident scenarios

    for file_path in files:  # Loop over each incident JSON file
        data = json.loads(file_path.read_text(encoding="utf-8"))  # Read file text and parse JSON into a dict
        alert = AlertPayload.model_validate(data["alert"])  # Validate the "alert" block against AlertPayload
        assert alert.service  # Confirm service name is present and non-empty
        assert len(data["logs"]) > 0  # Confirm the scenario has at least one log entry
        assert alert.service in data["metrics"]  # Confirm metrics exist for the alerted service
        assert alert.service in data["service_health"]  # Confirm health check data exists for the service


def test_runbooks_exist_and_are_non_empty():  # Check every Markdown SOP file in runbooks/
    runbooks_dir = get_settings().runbooks_dir  # Get path to runbooks folder
    files = sorted(runbooks_dir.glob("*.md"))  # List all .md runbook files
    assert len(files) >= 5  # Ensure we have at least 5 runbook documents

    for file_path in files:  # Loop over each Markdown file
        text = file_path.read_text(encoding="utf-8").strip()  # Read file contents and strip whitespace
        assert len(text) > 50  # Confirm runbook has meaningful content (not blank)
