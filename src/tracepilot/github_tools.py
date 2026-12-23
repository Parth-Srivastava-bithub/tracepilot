"""Read-only GitHub commit and source snippet tools for TracePilot v2."""  # Module docstring

from __future__ import annotations  # Clean type hints

import base64  # Decodes GitHub Contents API base64 file payloads
from typing import Any  # Flexible JSON typing

import httpx  # HTTP client for GitHub REST API

from tracepilot.config import get_settings  # Reads GITHUB_TOKEN and GITHUB_REPO


def _github_headers(token: str) -> dict[str, str]:
    """Build GitHub REST API headers."""
    headers = {"Accept": "application/vnd.github+json"}  # Standard GitHub v3 JSON header
    if token:
        headers["Authorization"] = f"Bearer {token}"  # Optional PAT for private repos / higher rate limits
    return headers


def get_recent_commits(
    repo: str = "",
    limit: int = 5,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch recent commits for a GitHub repository to check if a recent deploy introduced a bug.

    Args:
        repo: GitHub 'owner/repo' string (defaults to GITHUB_REPO in .env).
        limit: Number of recent commits to return (1..10).
    """
    cfg = get_settings()
    target_repo = (repo or cfg.github_repo).strip()
    if not target_repo:
        return {"configured": False, "repo": "", "commits": [], "note": "GITHUB_REPO not configured."}

    per_page = max(1, min(limit, 10))
    url = f"https://api.github.com/repos/{target_repo}/commits"
    with httpx.Client(timeout=15.0, transport=transport) as client:
        resp = client.get(url, params={"per_page": per_page}, headers=_github_headers(cfg.github_token))
        resp.raise_for_status()
        raw_commits = resp.json()

    commits = [
        {
            "sha": c.get("sha", "")[:7],
            "message": c.get("commit", {}).get("message", "").splitlines()[0],
            "author": c.get("commit", {}).get("author", {}).get("name", ""),
            "date": c.get("commit", {}).get("author", {}).get("date", ""),
        }
        for c in raw_commits
    ]
    return {"configured": True, "repo": target_repo, "commits": commits}


def get_file_snippet(
    path: str,
    start_line: int = 1,
    end_line: int = 40,
    repo: str = "",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch a read-only line range from a file in GitHub when a stack trace points to a file/line.

    Args:
        path: Repository-relative file path (e.g. 'backend/app/routes.py').
        start_line: 1-based starting line number.
        end_line: 1-based ending line number.
        repo: Optional 'owner/repo' (defaults to GITHUB_REPO in .env).
    """
    cfg = get_settings()
    target_repo = (repo or cfg.github_repo).strip()
    if not target_repo:
        return {"configured": False, "path": path, "snippet": "", "note": "GITHUB_REPO not configured."}

    clean_path = path.lstrip("/")
    url = f"https://api.github.com/repos/{target_repo}/contents/{clean_path}"
    with httpx.Client(timeout=15.0, transport=transport) as client:
        resp = client.get(url, headers=_github_headers(cfg.github_token))
        resp.raise_for_status()
        body = resp.json()

    encoded = body.get("content", "")
    text = base64.b64decode(encoded).decode("utf-8", errors="replace") if encoded else ""
    lines = text.splitlines()
    s = max(1, start_line)
    e = min(len(lines), max(s, end_line))
    snippet = "\n".join(f"{idx}: {lines[idx - 1]}" for idx in range(s, e + 1))
    return {"configured": True, "repo": target_repo, "path": clean_path, "snippet": snippet}
