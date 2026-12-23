"""Typed diagnostic and Runbook RAG tools with deterministic trace capture."""  # Module docstring

from __future__ import annotations  # Enable modern type hint syntax cleanly

import json  # Used to serialize tool outputs cleanly for raw grounding verification
import re  # Used to split runbook queries and text into clean lowercase keywords
from contextlib import contextmanager  # Lets us wrap one triage run inside a clean trace-capture block
from contextvars import ContextVar  # Async-safe per-request storage so parallel agents share the same recorder
from dataclasses import dataclass, field  # Lightweight classes to hold recorded tool calls
from typing import Any  # Flexible JSON types for tool arguments and outputs

from tracepilot.config import get_settings  # Checks TRACEPILOT_MODE ("sandbox" vs "docker")
from tracepilot.sandbox import get_incident, load_runbooks  # Reads sandbox JSON fixtures and Markdown runbooks


@dataclass
class ToolTraceEntry:
    """One recorded tool invocation and its exact serialized output."""

    tool_name: str  # Name of the diagnostic tool called (e.g. "search_logs")
    args: dict[str, Any]  # Arguments passed to the tool by the agent
    output: dict[str, Any]  # Exact dictionary returned by the tool
    raw_text: str  # Compact JSON text used later for deterministic citation grounding checks


@dataclass
class TraceRecorder:
    """Collects all tool calls made during a single triage run."""

    entries: list[ToolTraceEntry] = field(default_factory=list)  # Ordered list of recorded tool calls

    def record(self, tool_name: str, args: dict[str, Any], output: dict[str, Any]) -> dict[str, Any]:
        """Save a tool call + its raw output and return the output unchanged."""
        raw_text = json.dumps(output, ensure_ascii=False)  # Convert tool dict to JSON string for grounding lookup
        self.entries.append(
            ToolTraceEntry(
                tool_name=tool_name,  # Save tool name
                args=args,  # Save input args
                output=output,  # Save structured dict
                raw_text=raw_text,  # Save searchable raw string
            )
        )
        return output  # Return original dict to the ADK agent

    @property
    def tool_names(self) -> list[str]:
        """Return the ordered list of tool names called (the tool trajectory)."""
        return [entry.tool_name for entry in self.entries]  # Preserves exact call order

    @property
    def raw_outputs(self) -> list[str]:
        """Return all raw serialized tool outputs for citation grounding checks."""
        return [entry.raw_text for entry in self.entries]  # Used by verify_citations()


# ContextVar ensures concurrent asyncio triage runs do not mix up each other's tool traces
_CURRENT_RECORDER: ContextVar[TraceRecorder | None] = ContextVar("tracepilot_recorder", default=None)
# Optional pinned incident fixture used by eval/run_eval.py so multiple variants of the same service stay isolated
_CURRENT_INCIDENT: ContextVar[dict[str, Any] | None] = ContextVar("tracepilot_incident", default=None)


@contextmanager
def capture_tool_traces(incident: dict[str, Any] | None = None):
    """Context manager that captures every tool call (and optionally pins an eval incident fixture)."""
    recorder = TraceRecorder()  # Create a fresh recorder for this run
    rec_token = _CURRENT_RECORDER.set(recorder)  # Activate this recorder for current async context
    inc_token = _CURRENT_INCIDENT.set(incident)  # Pin eval scenario fixture if provided
    try:
        yield recorder  # Let the caller run tools/agents and inspect recorder afterwards
    finally:
        _CURRENT_INCIDENT.reset(inc_token)  # Restore previous pinned incident state cleanly
        _CURRENT_RECORDER.reset(rec_token)  # Restore previous ContextVar state cleanly


def _resolve_incident(service: str) -> dict[str, Any] | None:
    """Return pinned eval incident if its service matches, otherwise look up sandbox data/incidents/."""
    pinned = _CURRENT_INCIDENT.get()  # Check if an eval scenario is active in this async context
    if pinned is not None:  # In eval mode, strictly read only from the pinned scenario
        if pinned.get("alert", {}).get("service") == service or service in pinned.get("metrics", {}):
            return pinned  # Matched active eval scenario
        return None  # Unknown service for this eval scenario
    return get_incident(service=service)  # Normal mode: read from data/incidents/*.json


def _record(tool_name: str, args: dict[str, Any], output: dict[str, Any]) -> dict[str, Any]:
    """Record a tool call if capture_tool_traces() is active, then return output."""
    recorder = _CURRENT_RECORDER.get()  # Look up active recorder (None if called standalone)
    if recorder is not None:  # Only record when inside a capture_tool_traces() block
        recorder.record(tool_name, args, output)  # Save tool trajectory and raw output
    return output  # Always return the tool output dict


def _is_docker_mode() -> bool:
    """Return True when live Docker mode is enabled and no eval fixture is pinned."""
    return _CURRENT_INCIDENT.get() is None and get_settings().tracepilot_mode.lower() == "docker"


def search_logs(service: str, query: str = "", level: str = "") -> dict[str, Any]:
    """Search application logs for a service, optionally filtered by keyword query and log level.

    Args:
        service: Name of the service to inspect (for example, 'checkout-api').
        query: Optional case-insensitive substring to filter log messages.
        level: Optional log severity filter ('INFO', 'WARN', 'ERROR').
    """
    if _is_docker_mode():
        from tracepilot.docker_tools import docker_search_logs

        return _record(
            "search_logs",
            {"service": service, "query": query, "level": level},
            docker_search_logs(service=service, query=query, level=level),
        )
    incident = _resolve_incident(service)  # Look up pinned eval fixture or sandbox incident matching this service
    if not incident:  # If service does not exist in sandbox
        return _record(
            "search_logs",
            {"service": service, "query": query, "level": level},
            {"service": service, "found": False, "logs": [], "note": "No incident logs found for service."},
        )

    logs = incident.get("logs", [])  # Read all log entries for this incident
    if level:  # Filter by log level (INFO/WARN/ERROR) if provided
        target_level = level.strip().upper()  # Normalize level string to uppercase
        logs = [entry for entry in logs if entry.get("level", "").upper() == target_level]
    if query:  # Filter by message/trace keyword if provided
        needle = query.strip().lower()  # Normalize search text to lowercase
        logs = [
            entry
            for entry in logs
            if needle in entry.get("message", "").lower() or needle in entry.get("trace_id", "").lower()
        ]

    # If filters matched nothing, return all logs so the agent still gets real evidence instead of guessing
    if not logs and (query or level):
        logs = incident.get("logs", [])  # Fall back to full log list for this service

    return _record(
        "search_logs",
        {"service": service, "query": query, "level": level},
        {"service": service, "found": True, "count": len(logs), "logs": logs},
    )


def get_stack_trace(service: str, trace_id: str = "") -> dict[str, Any]:
    """Retrieve full stack trace details for a service and optional trace_id.

    Args:
        service: Name of the service to inspect.
        trace_id: Optional trace ID from logs (for example, 'tr-1003').
    """
    if _is_docker_mode():
        from tracepilot.docker_tools import docker_get_stack_trace

        return _record(
            "get_stack_trace",
            {"service": service, "trace_id": trace_id},
            docker_get_stack_trace(service=service, trace_id=trace_id),
        )
    incident = _resolve_incident(service)  # Load pinned eval fixture or sandbox incident for this service
    if not incident:  # Return cleanly if service is unknown
        return _record(
            "get_stack_trace",
            {"service": service, "trace_id": trace_id},
            {"service": service, "found": False, "stack_traces": {}},
        )

    traces = incident.get("stack_traces", {})  # Dictionary mapping trace_id -> traceback text
    if trace_id and trace_id in traces:  # Return exact requested trace_id if found
        selected = {trace_id: traces[trace_id]}  # Narrow down to the requested trace
    else:
        selected = traces  # Otherwise return all available stack traces for the service

    return _record(
        "get_stack_trace",
        {"service": service, "trace_id": trace_id},
        {"service": service, "found": bool(selected), "stack_traces": selected},
    )


def get_latency_cpu_metrics(service: str, time_window: str = "15m") -> dict[str, Any]:
    """Fetch CPU, memory, p50/p95/p99 latency, error rate, and DB pool metrics for a service.

    Args:
        service: Name of the service to inspect.
        time_window: Lookback window such as '15m' or '1h'.
    """
    if _is_docker_mode():
        from tracepilot.docker_tools import docker_get_metrics

        return _record(
            "get_latency_cpu_metrics",
            {"service": service, "time_window": time_window},
            docker_get_metrics(service=service, time_window=time_window),
        )
    incident = _resolve_incident(service)  # Find pinned eval fixture or sandbox incident matching this service
    metrics = incident.get("metrics", {}).get(service) if incident else None  # Extract metrics block for service
    if not metrics:  # Return empty result if no metrics exist
        return _record(
            "get_latency_cpu_metrics",
            {"service": service, "time_window": time_window},
            {"service": service, "found": False, "metrics": {}},
        )

    return _record(
        "get_latency_cpu_metrics",
        {"service": service, "time_window": time_window},
        {"service": service, "found": True, "time_window": time_window, "metrics": metrics},
    )


def check_service_health(service: str) -> dict[str, Any]:
    """Check current service health status, running version, restart count, and dependency states.

    Args:
        service: Name of the service to inspect.
    """
    if _is_docker_mode():
        from tracepilot.docker_tools import docker_check_health

        return _record(
            "check_service_health",
            {"service": service},
            docker_check_health(service=service),
        )
    incident = _resolve_incident(service)  # Load pinned eval fixture or sandbox incident for this service
    health = incident.get("service_health", {}).get(service) if incident else None  # Read health snapshot
    if not health:  # Return cleanly if service health is missing
        return _record(
            "check_service_health",
            {"service": service},
            {"service": service, "found": False, "health": {}},
        )

    return _record(
        "check_service_health",
        {"service": service},
        {"service": service, "found": True, "health": health},
    )


def _tokenize(text: str) -> set[str]:
    """Split text into lowercase alphanumeric keyword tokens for simple runbook matching."""
    return set(re.findall(r"[a-z0-9_]+", text.lower()))  # Extract clean words/numbers


def search_runbooks(query: str, service: str = "", top_k: int = 2) -> dict[str, Any]:
    """Search Markdown incident runbooks (SOPs) matching symptoms or service name.

    Args:
        query: Error message, symptom keywords, or failure description.
        service: Optional affected service name to boost matching runbooks.
        top_k: Maximum number of top matching runbooks to return.
    """
    runbooks = load_runbooks()  # Load all Markdown SOP files from runbooks/
    query_tokens = _tokenize(f"{query} {service}")  # Combine query + service into search tokens

    scored: list[tuple[int, dict[str, str]]] = []  # List of (overlap_score, runbook_dict)
    for rb in runbooks:  # Score each runbook by token overlap
        doc_tokens = _tokenize(f"{rb['name']} {rb['content']}")  # Tokenize runbook title + body
        overlap = len(query_tokens & doc_tokens)  # Count matching keywords
        if service and service.lower() in rb["content"].lower():  # Extra boost if service is explicitly named
            overlap += 3  # Prioritize service-specific runbooks
        scored.append((overlap, rb))  # Store score alongside runbook

    scored.sort(key=lambda item: item[0], reverse=True)  # Sort highest score first
    limit = max(1, top_k)  # Ensure at least 1 runbook is returned when available
    top_matches = [
        {"name": rb["name"], "filename": rb["filename"], "score": score, "content": rb["content"]}
        for score, rb in scored[:limit]
    ]  # Format top_k runbooks cleanly

    return _record(
        "search_runbooks",
        {"query": query, "service": service, "top_k": top_k},
        {"query": query, "service": service, "matches": top_matches},
    )
