"""Unit tests for TracePilot's live Docker adapter (using a lightweight fake Docker client)."""  # Test docstring

from types import SimpleNamespace  # Used to create minimal fake container/image objects

from tracepilot.docker_tools import (  # Docker adapter functions under test
    docker_check_health,
    docker_get_metrics,
    docker_get_stack_trace,
    docker_restart_container,
    docker_search_logs,
    list_docker_containers,
)


class _FakeContainer:
    """Minimal stand-in for docker.models.containers.Container."""

    def __init__(self, name: str, status: str = "running") -> None:
        self.name = name
        self.status = status
        self.restarted = False
        self.image = SimpleNamespace(tags=[f"{name}:latest"])
        self.attrs = {
            "State": {"Status": status, "Health": {"Status": "healthy"}},
            "RestartCount": 2,
        }

    def logs(self, tail: int = 200, timestamps: bool = False) -> bytes:
        text = (
            "2026-12-23T12:00:00Z INFO Server started\n"
            "2026-12-23T12:01:00Z ERROR Database timeout on /gpus\n"
            "Traceback (most recent call last):\n"
            '  File "/app/main.py", line 42, in fetch\n'
            "TimeoutError: pool full\n"
        )
        return text.encode("utf-8")

    def stats(self, stream: bool = False) -> dict:
        return {
            "cpu_stats": {"cpu_usage": {"total_usage": 200}, "system_cpu_usage": 1000, "online_cpus": 2},
            "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 500},
            "memory_stats": {"usage": 100 * 1024 * 1024, "limit": 500 * 1024 * 1024},
        }

    def restart(self, timeout: int = 15) -> None:
        self.restarted = True


class _FakeDockerClient:
    """Minimal stand-in for docker.DockerClient."""

    def __init__(self, containers: list[_FakeContainer]) -> None:
        self._map = {c.name: c for c in containers}
        self.containers = self

    def get(self, name: str) -> _FakeContainer:
        return self._map[name]

    def list(self, all: bool = True) -> list[_FakeContainer]:
        return list(self._map.values())


def test_docker_tools_end_to_end_with_fake_client():  # Verify list, logs, trace, metrics, health, restart
    backend = _FakeContainer("modeva-backend")
    self_c = _FakeContainer("tracepilot")
    client = _FakeDockerClient([backend, self_c])

    presets = list_docker_containers(client=client)
    assert len(presets) == 1 and presets[0]["service"] == "modeva-backend"  # Skips self

    logs = docker_search_logs("modeva-backend", level="ERROR", client=client)
    assert logs["found"] is True and logs["count"] >= 1
    assert any("Database timeout" in item["message"] for item in logs["logs"])

    trace = docker_get_stack_trace("modeva-backend", client=client)
    assert trace["found"] is True and "TimeoutError" in trace["stack_traces"]["tb-1"]

    metrics = docker_get_metrics("modeva-backend", client=client)
    assert metrics["metrics"]["cpu_percent"] == 40.0
    assert metrics["metrics"]["memory_percent"] == 20.0

    health = docker_check_health("modeva-backend", client=client)
    assert health["health"]["status"] == "healthy"
    assert health["health"]["restarts"] == 2

    msg = docker_restart_container("modeva-backend", client=client)
    assert backend.restarted is True and "modeva-backend" in msg
