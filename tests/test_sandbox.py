"""Verify all sample incident JSONs, Markdown runbooks, and sandbox loader functions."""  # Test module docstring

import json  # Used to parse JSON incident fixture files

from tracepilot.config import get_settings  # Helper to get data_dir and runbooks_dir paths
from tracepilot.sandbox import (  # Import our sandbox loader functions to test them
    get_incident,
    list_incident_alerts,
    load_incidents,
    load_runbooks,
)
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


def test_sandbox_loader_functions():  # Test load_incidents, get_incident, list_incident_alerts, load_runbooks
    incidents = load_incidents()  # Load all incident scenarios via sandbox module
    assert len(incidents) >= 5  # Confirm at least 5 incidents loaded

    alerts = list_incident_alerts()  # Load all preset alerts as AlertPayload objects
    assert len(alerts) == len(incidents)  # One AlertPayload per incident

    by_service = get_incident(service="checkout-api")  # Look up incident by service name
    assert by_service is not None  # Should find the checkout-api DB pool incident
    assert by_service["incident_id"] == "inc-db-001"  # Verify exact incident ID matches

    by_id = get_incident(incident_id="inc-oom-002")  # Look up incident by incident_id
    assert by_id is not None  # Should find the OOMKilled incident
    assert by_id["alert"]["service"] == "recommendation-worker"  # Verify service name matches

    missing = get_incident(service="non-existent-service")  # Search for an unknown service
    assert missing is None  # Should cleanly return None instead of crashing

    runbooks = load_runbooks()  # Load all Markdown SOP runbooks
    assert len(runbooks) >= 5  # Confirm at least 5 runbooks loaded
    assert any(rb["name"] == "db_pool_exhaustion" for rb in runbooks)  # Check expected runbook exists
