"""Unit tests for TracePilot v2 agentic modules: Axiom APL, GitHub, Memory, and Watchdog."""

import base64
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import tracepilot.api as api_module
from tracepilot.axiom_tools import _sanitize_apl, run_axiom_apl
from tracepilot.github_tools import get_file_snippet, get_recent_commits
from tracepilot.memory import save_learned_incident
from tracepilot.schemas import AlertPayload, IncidentCategory, RootCauseReport
from tracepilot.watchdog import WatchdogMonitor


def test_sanitize_apl_blocks_mutations_and_adds_take_cap():
    assert _sanitize_apl("['modeva'] | where level == 'error'") == "['modeva'] | where level == 'error' | take 50"
    with pytest.raises(ValueError, match="read-only"):
        _sanitize_apl("['modeva'] | drop table")


def test_run_axiom_apl_with_mock_transport(monkeypatch):
    monkeypatch.setenv("AXIOM_TOKEN", "xaat-test")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"matches": [{"_time": "2026-12-23T10:00:00Z", "msg": "500 error"}]})

    res = run_axiom_apl("['modeva'] | where level == 'error'", transport=httpx.MockTransport(handler))
    assert res["configured"] is True
    assert res["count"] == 1
    assert res["matches"][0]["msg"] == "500 error"


def test_github_tools_commits_and_snippet(monkeypatch):
    monkeypatch.setenv("GITHUB_REPO", "owner/repo")
    encoded = base64.b64encode(b"line1\nline2\nline3\n").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/commits"):
            return httpx.Response(
                200,
                json=[{"sha": "abcdef123456", "commit": {"message": "fix: pool", "author": {"name": "parth", "date": "2026-12-23"}}}],
            )
        return httpx.Response(200, json={"content": encoded})

    transport = httpx.MockTransport(handler)
    commits = get_recent_commits(transport=transport)
    assert commits["commits"][0]["sha"] == "abcdef1"

    snippet = get_file_snippet("app.py", start_line=1, end_line=2, transport=transport)
    assert "1: line1" in snippet["snippet"] and "2: line2" in snippet["snippet"]


def test_save_learned_incident_appends_markdown(tmp_path: Path):
    alert = AlertPayload(alert_id="a1", service="checkout-api", title="500", description="DB full")
    report = RootCauseReport(
        incident_id="inc-mem-1",
        summary="DB pool full",
        root_cause="QueuePool exhausted",
        category=IncidentCategory.DB_POOL_EXHAUSTION,
        confidence=0.95,
    )
    out = save_learned_incident(alert, report, resolution_note="Restarted checkout-api", runbooks_dir=tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "checkout-api" in text and "QueuePool exhausted" in text


def test_watchdog_and_api_endpoint():
    class _FakeDocker:
        def __init__(self):
            self.containers = self

        def list(self, all=True):
            from types import SimpleNamespace

            return [
                SimpleNamespace(name="modeva-backend", status="running"),
                SimpleNamespace(name="modeva-scraper", status="exited"),
            ]

    alerts = WatchdogMonitor().scan_once(client=_FakeDocker())
    assert len(alerts) == 1 and alerts[0]["service"] == "modeva-scraper"

    client = TestClient(api_module.app)
    resp = client.get("/api/watchdog/alerts")
    assert resp.status_code == 200
