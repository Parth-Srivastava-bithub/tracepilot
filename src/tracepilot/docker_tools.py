"""Live Docker Socket adapter for TracePilot (TRACEPILOT_MODE=docker)."""  # Module docstring

from __future__ import annotations  # Clean type hints

import re  # Used to extract tracebacks and error lines from container logs
from typing import Any  # Flexible JSON typing

import docker  # Official Docker Python SDK (talks to /var/run/docker.sock)


def _get_docker_client() -> docker.DockerClient:
    """Connect to the local Docker Engine via /var/run/docker.sock (or DOCKER_HOST)."""
    return docker.from_env()  # Reads /var/run/docker.sock automatically inside Linux containers


def _find_container(client: docker.DockerClient, service: str):
    """Find a running/stopped container matching service name (exact or substring)."""
    try:
        return client.containers.get(service)  # Exact container name match (e.g. "modeva-backend")
    except docker.errors.NotFound:
        for container in client.containers.list(all=True):  # Fallback substring match
            if service.lower() in container.name.lower():
                return container
    return None  # Not found


def list_docker_containers(client: docker.DockerClient | None = None) -> list[dict[str, Any]]:
    """Return AlertPayload-compatible presets for every container visible on this Docker host."""
    dk = client or _get_docker_client()
    presets: list[dict[str, Any]] = []
    for c in dk.containers.list(all=True):
        if "tracepilot" in c.name.lower():  # Skip self so operator focuses on app containers
            continue
        presets.append(
            {
                "alert_id": f"docker-{c.name}",
                "service": c.name,
                "environment": "prod",
                "severity": "high" if c.status != "running" else "medium",
                "title": f"Inspect live container {c.name} (status: {c.status})",
                "description": f"Analyze recent Docker logs, CPU/RAM stats, and health for container {c.name}.",
                "metadata": {"source": "docker", "status": c.status},
            }
        )
    return presets


def docker_search_logs(
    service: str,
    query: str = "",
    level: str = "",
    tail: int = 200,
    client: docker.DockerClient | None = None,
) -> dict[str, Any]:
    """Read last `tail` lines from a container's Docker logs and filter by query/level."""
    dk = client or _get_docker_client()
    container = _find_container(dk, service)
    if container is None:
        return {"service": service, "found": False, "logs": [], "note": f"Container '{service}' not found."}

    raw = container.logs(tail=tail, timestamps=True).decode("utf-8", errors="replace")
    lines = [line.strip() for line in raw.splitlines() if line.strip()]

    entries: list[dict[str, str]] = []
    for idx, line in enumerate(lines, start=1):
        detected_level = "ERROR" if re.search(r"\b(ERROR|CRITICAL|EXCEPTION|TRACEBACK|500|502)\b", line, re.I) else (
            "WARN" if re.search(r"\b(WARN|WARNING)\b", line, re.I) else "INFO"
        )
        entries.append(
            {
                "timestamp": line.split(" ", 1)[0] if line[:4].isdigit() else "",
                "level": detected_level,
                "service": container.name,
                "trace_id": f"line-{idx}",
                "message": line,
            }
        )

    filtered = entries
    if level:
        target = level.strip().upper()
        filtered = [e for e in filtered if e["level"] == target]
    if query:
        needle = query.strip().lower()
        filtered = [e for e in filtered if needle in e["message"].lower()]

    if not filtered and (query or level):
        filtered = entries[-50:]  # Keep recent context if strict filter matched nothing

    return {"service": container.name, "found": True, "count": len(filtered), "logs": filtered[-50:]}


def docker_get_stack_trace(
    service: str,
    trace_id: str = "",
    tail: int = 300,
    client: docker.DockerClient | None = None,
) -> dict[str, Any]:
    """Extract Python/runtime traceback blocks from a container's recent Docker logs."""
    dk = client or _get_docker_client()
    container = _find_container(dk, service)
    if container is None:
        return {"service": service, "found": False, "stack_traces": {}}

    raw = container.logs(tail=tail).decode("utf-8", errors="replace")
    matches = re.findall(r"(Traceback \(most recent call last\):.*?)(?:\n\n|\Z)", raw, flags=re.S)
    traces = {f"tb-{i}": block.strip() for i, block in enumerate(matches[-5:], start=1)}
    return {"service": container.name, "found": bool(traces), "stack_traces": traces}


def docker_get_metrics(
    service: str,
    time_window: str = "15m",
    client: docker.DockerClient | None = None,
) -> dict[str, Any]:
    """Read live CPU % and memory usage % from Docker Engine container.stats(stream=False)."""
    dk = client or _get_docker_client()
    container = _find_container(dk, service)
    if container is None:
        return {"service": service, "found": False, "metrics": {}}

    stats = container.stats(stream=False)
    # CPU percentage formula from Docker Engine API docs
    cpu_delta = stats.get("cpu_stats", {}).get("cpu_usage", {}).get("total_usage", 0) - stats.get(
        "precpu_stats", {}
    ).get("cpu_usage", {}).get("total_usage", 0)
    system_delta = stats.get("cpu_stats", {}).get("system_cpu_usage", 0) - stats.get(
        "precpu_stats", {}
    ).get("system_cpu_usage", 0)
    online_cpus = stats.get("cpu_stats", {}).get("online_cpus") or 1
    cpu_pct = round((cpu_delta / system_delta) * online_cpus * 100.0, 2) if system_delta > 0 else 0.0

    mem_stats = stats.get("memory_stats", {})
    mem_usage = float(mem_stats.get("usage", 0))
    mem_limit = float(mem_stats.get("limit", 1) or 1)
    mem_pct = round((mem_usage / mem_limit) * 100.0, 2)

    return {
        "service": container.name,
        "found": True,
        "time_window": time_window,
        "metrics": {
            "cpu_percent": cpu_pct,
            "memory_percent": mem_pct,
            "memory_usage_mb": round(mem_usage / (1024 * 1024), 1),
            "memory_limit_mb": round(mem_limit / (1024 * 1024), 1),
        },
    }


def docker_check_health(service: str, client: docker.DockerClient | None = None) -> dict[str, Any]:
    """Return live container state, image tag, restart count, and Docker healthcheck status."""
    dk = client or _get_docker_client()
    container = _find_container(dk, service)
    if container is None:
        return {"service": service, "found": False, "health": {}}

    attrs = container.attrs or {}
    state = attrs.get("State", {})
    health_status = state.get("Health", {}).get("Status", state.get("Status", "unknown"))
    # Read image name from container.attrs["Config"]["Image"] to avoid extra /images/<id>/json 404 calls
    image_name = attrs.get("Config", {}).get("Image") or "unknown"

    return {
        "service": container.name,
        "found": True,
        "health": {
            "status": health_status,
            "container_status": state.get("Status", "unknown"),
            "version": image_name,
            "restarts": int(attrs.get("RestartCount", 0) or 0),
        },
    }


def docker_restart_container(service: str, client: docker.DockerClient | None = None) -> str:
    """Restart a container via Docker socket (invoked ONLY by RemediationGuard after human Approve)."""
    dk = client or _get_docker_client()
    container = _find_container(dk, service)
    if container is None:
        raise RuntimeError(f"Container '{service}' not found on Docker host.")
    container.restart(timeout=15)  # Graceful restart with 15s timeout
    return f"Docker container '{container.name}' restarted via /var/run/docker.sock."
