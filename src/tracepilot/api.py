"""FastAPI REST backend exposing TracePilot triage, presets, citations, and HITL approvals."""  # Module docstring

from __future__ import annotations  # Enable modern type hint syntax cleanly

import json  # Used to serialize SSE stream events
from typing import Any  # Flexible JSON response typing

from fastapi import FastAPI, Header, HTTPException  # FastAPI web framework, headers, and HTTP errors
from fastapi.middleware.cors import CORSMiddleware  # Allows React dev server (localhost:5173) to call API
from fastapi.responses import FileResponse, StreamingResponse  # Serves built React UI and SSE streams
from fastapi.staticfiles import StaticFiles  # Serves built JS/CSS assets from frontend/dist/assets

from tracepilot.agents import run_triage, run_triage_stream  # ADK pipeline + live SSE stream
from tracepilot.config import PROJECT_ROOT, configure_logging  # Configures logging and resolves repo paths
from tracepilot.guardrails import RemediationGuard  # HITL safety gate and in-memory incident store
from tracepilot.memory import save_learned_incident  # Saves approved postmortems to runbooks/learned_incidents.md
from tracepilot.sandbox import list_incident_alerts  # Loads preset sample alerts from data/incidents/
from tracepilot.schemas import AlertPayload, ApprovalDecision  # Strict Pydantic request contracts
from tracepilot.watchdog import WatchdogMonitor  # Zero-LLM-cost Docker health poller

configure_logging()  # Initialize logging format when FastAPI module loads

app = FastAPI(
    title="TracePilot API",  # Swagger UI title
    version="0.1.0",  # API version
    description="Multi-Agent SRE Triage System (Google ADK + HITL RemediationGuard)",  # Swagger description
)

# Allow local Vite React frontend to make requests during development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],  # Vite default dev origins
    allow_credentials=True,  # Allow cookies/headers if needed
    allow_methods=["*"],  # Allow GET, POST, OPTIONS, etc.
    allow_headers=["*"],  # Allow Content-Type and custom headers
)

# Single guard instance holding active incidents, HITL pending actions, and audit log
guard = RemediationGuard()
watchdog = WatchdogMonitor()


@app.get("/api/health")
def health() -> dict[str, str]:
    """Simple liveness endpoint for backend health checks."""
    return {"status": "ok", "service": "tracepilot"}  # Return 200 OK JSON


@app.get("/api/presets")
def get_presets() -> list[dict[str, Any]]:
    """Return live Docker containers in docker mode, or sandbox alerts in sandbox mode."""
    from tracepilot.config import get_settings

    if get_settings().tracepilot_mode.lower() == "docker":
        from tracepilot.docker_tools import list_docker_containers

        return list_docker_containers()
    return [alert.model_dump(mode="json") for alert in list_incident_alerts()]  # Convert AlertPayloads to JSON dicts


@app.post("/api/triage")
async def trigger_triage(
    alert: AlertPayload,
    x_tracepilot_model: str | None = Header(default=None),
    x_tracepilot_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    """Run ADK multi-agent triage on an incoming alert with optional BYOK model & API key headers."""
    from tracepilot.config import get_settings

    settings = get_settings()
    if x_tracepilot_model or x_tracepilot_api_key:
        model_choice = (x_tracepilot_model or settings.llm_model).strip()
        updates: dict[str, Any] = {"llm_model": model_choice}
        if x_tracepilot_api_key and x_tracepilot_api_key.strip():
            key = x_tracepilot_api_key.strip()
            if model_choice.startswith("openai/"):
                updates["openai_api_key"] = key
                updates["openai_model"] = model_choice
            elif model_choice.startswith("gemini/"):
                updates["gemini_api_key"] = key
                updates["gemini_fallback_model"] = model_choice
            else:
                updates["groq_api_key"] = key
        settings = settings.model_copy(update=updates)
        settings.export_env_keys()

    try:
        report, raw_outputs = await run_triage(alert, settings=settings)  # Execute 3 parallel sub-agents + coordinator
    except Exception as exc:  # Surface model/pipeline errors cleanly to API caller
        raise HTTPException(status_code=502, detail=f"Triage pipeline failed: {exc}") from exc
    return guard.process_report(alert, report, raw_outputs)  # Gate risky actions and return incident bundle


@app.post("/api/triage/stream")
async def stream_triage(
    alert: AlertPayload,
    x_tracepilot_model: str | None = Header(default=None),
    x_tracepilot_api_key: str | None = Header(default=None),
) -> StreamingResponse:
    """Stream live agent thinking, tool calls, and final incident bundle via SSE."""
    from tracepilot.config import get_settings

    settings = get_settings()
    if x_tracepilot_model or x_tracepilot_api_key:
        model_choice = (x_tracepilot_model or settings.llm_model).strip()
        updates: dict[str, Any] = {"llm_model": model_choice}
        if x_tracepilot_api_key and x_tracepilot_api_key.strip():
            key = x_tracepilot_api_key.strip()
            if model_choice.startswith("openai/"):
                updates["openai_api_key"] = key
                updates["openai_model"] = model_choice
            elif model_choice.startswith("gemini/"):
                updates["gemini_api_key"] = key
                updates["gemini_fallback_model"] = model_choice
            else:
                updates["groq_api_key"] = key
        settings = settings.model_copy(update=updates)
        settings.export_env_keys()

    async def event_generator():
        try:
            async for item in run_triage_stream(alert, settings=settings):
                if item["type"] == "complete":
                    bundle = guard.process_report(alert, item["report"], item["raw_outputs"])
                    yield f"data: {json.dumps({'type': 'complete', 'bundle': bundle})}\n\n"
                else:
                    yield f"data: {json.dumps(item)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'detail': str(exc)})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/api/watchdog/alerts")
def get_watchdog_alerts() -> list[dict[str, Any]]:
    """Zero-LLM-cost scan of running containers for crashes or unhealthy states."""
    return watchdog.scan_once()


@app.get("/api/incidents")
def list_incidents() -> list[dict[str, Any]]:
    """List all triaged incidents stored in memory (newest first)."""
    return guard.list_incidents()  # Return serialized incident bundles


@app.get("/api/incidents/{incident_id}")
def get_incident_detail(incident_id: str) -> dict[str, Any]:
    """Fetch one triaged incident bundle including RCA, citation checks, and audit trail."""
    try:
        return guard.get_incident_bundle(incident_id)  # Look up incident in guard store
    except KeyError as exc:  # Map missing incident to HTTP 404
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/approvals/{action_id}/approve")
def approve_remediation(action_id: str, decision: ApprovalDecision | None = None) -> dict[str, Any]:
    """Human operator approves a PENDING_APPROVAL risky remediation action."""
    payload = decision or ApprovalDecision()  # Use default reviewer/comment if body omitted
    try:
        result = guard.approve_action(action_id, payload)  # Transition state and record audit log
        # Save resolved incident to episodic memory (runbooks/learned_incidents.md)
        bundle = result["incident"]
        rec = guard.incidents[bundle["incident_id"]]
        save_learned_incident(rec.alert, rec.report, resolution_note=payload.comment or result["audit"]["comment"])
        return {
            "action": result["action"].model_dump(mode="json"),  # Updated action JSON
            "audit": result["audit"],  # New audit entry
            "incident": result["incident"],  # Full refreshed incident bundle
        }
    except KeyError as exc:  # Action ID not found
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:  # Action was not in PENDING_APPROVAL state
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# Serve the built React SPA when frontend/dist exists (used in Docker / Cloud Run production)
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"  # Compiled Vite JS/CSS bundles
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")  # Serve static assets

    @app.get("/")
    def serve_frontend() -> FileResponse:
        """Serve the compiled React dashboard at '/' in containerized/production deployments."""
        return FileResponse(str(FRONTEND_DIST / "index.html"))  # Return SPA entry HTML


@app.post("/api/approvals/{action_id}/reject")
def reject_remediation(action_id: str, decision: ApprovalDecision | None = None) -> dict[str, Any]:
    """Human operator rejects a PENDING_APPROVAL risky remediation action."""
    payload = decision or ApprovalDecision()  # Use default reviewer/comment if body omitted
    try:
        result = guard.reject_action(action_id, payload)  # Transition state and record audit log
        return {
            "action": result["action"].model_dump(mode="json"),  # Updated action JSON
            "audit": result["audit"],  # New audit entry
            "incident": result["incident"],  # Full refreshed incident bundle
        }
    except KeyError as exc:  # Action ID not found
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:  # Action was not in PENDING_APPROVAL state
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# Serve the built React SPA when frontend/dist exists (used in Docker / Cloud Run production)
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"  # Compiled Vite JS/CSS bundles
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")  # Serve static assets

    @app.get("/")
    def serve_frontend() -> FileResponse:
        """Serve the compiled React dashboard at '/' in containerized/production deployments."""
        return FileResponse(str(FRONTEND_DIST / "index.html"))  # Return SPA entry HTML
