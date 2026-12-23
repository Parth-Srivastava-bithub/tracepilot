"""Zero-LLM-cost Proactive Watchdog that detects unhealthy or restarting Docker containers."""  # Module docstring

from __future__ import annotations  # Clean type hints

from datetime import datetime, timezone  # Used to timestamp detected anomalies
from typing import Any  # Flexible JSON typing

from tracepilot.config import get_settings  # Checks TRACEPILOT_MODE
from tracepilot.docker_tools import list_docker_containers  # Reads container states via Docker socket


class WatchdogMonitor:
    """Polls container health with zero LLM calls and surfaces anomalies for morning/on-call review."""

    def scan_once(self, client: Any = None) -> list[dict[str, Any]]:
        """Scan containers in docker mode and return any non-running or unhealthy services."""
        if client is None and get_settings().tracepilot_mode.lower() != "docker":
            return []  # In sandbox mode, return empty list cleanly without touching Docker

        containers = list_docker_containers(client=client)  # Read container list via Docker socket
        anomalies: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc).isoformat()

        for item in containers:
            status = item.get("metadata", {}).get("status", "running")
            if status != "running":  # Flag exited, restarting, dead, or paused containers
                anomalies.append(
                    {
                        "detected_at": now,
                        "service": item["service"],
                        "status": status,
                        "severity": "critical",
                        "message": f"Container '{item['service']}' is in state '{status}'.",
                    }
                )
        return anomalies
