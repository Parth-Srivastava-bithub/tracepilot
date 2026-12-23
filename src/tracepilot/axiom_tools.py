"""Axiom.co dynamic APL query tools for TracePilot v2."""  # Module docstring

from __future__ import annotations  # Clean type hints

from datetime import datetime, timedelta, timezone  # Used to build ISO-8601 time ranges for APL queries
import re  # Used to enforce read-only APL safety checks
from typing import Any  # Flexible JSON typing

import httpx  # HTTP client for Axiom REST API

from tracepilot.config import get_settings  # Reads AXIOM_TOKEN, AXIOM_DATASET, AXIOM_URL


def _axiom_headers(token: str) -> dict[str, str]:
    """Build authorization headers for Axiom REST API calls."""
    return {
        "Authorization": f"Bearer {token}",  # Axiom API bearer token
        "Content-Type": "application/json",  # JSON request/response
    }


def _sanitize_apl(apl: str) -> str:
    """Ensure APL query is read-only and capped at 50 rows so agent prompts stay bounded."""
    cleaned = apl.strip()  # Remove leading/trailing whitespace
    if not cleaned:
        raise ValueError("APL query cannot be empty.")
    # Block any accidental destructive or shell-like tokens
    if re.search(r"\b(drop|delete|truncate|alter|create)\b", cleaned, re.I):
        raise ValueError("Only read-only APL queries are permitted.")
    if "| take " not in cleaned.lower() and "| limit " not in cleaned.lower():
        cleaned = f"{cleaned} | take 50"  # Cap result rows to prevent token overflow
    return cleaned


def get_axiom_schema(dataset: str = "", transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """Fetch field names and types for an Axiom dataset so the agent writes accurate APL queries.

    Args:
        dataset: Optional Axiom dataset name (defaults to AXIOM_DATASET from .env).
    """
    cfg = get_settings()  # Load Axiom settings
    target_ds = dataset or cfg.axiom_dataset  # Use passed dataset or configured default
    if not cfg.axiom_token or not target_ds:  # Gracefully report when Axiom is not configured
        return {"configured": False, "dataset": target_ds, "fields": [], "note": "AXIOM_TOKEN/AXIOM_DATASET not set."}

    url = f"{cfg.axiom_url.rstrip('/')}/v1/datasets/{target_ds}/fields"  # Axiom fields endpoint
    with httpx.Client(timeout=15.0, transport=transport) as client:
        resp = client.get(url, headers=_axiom_headers(cfg.axiom_token))
        resp.raise_for_status()
        fields = resp.json()
    return {"configured": True, "dataset": target_ds, "fields": fields[:40]}  # Cap field list cleanly


def run_axiom_apl(
    apl: str,
    hours_back: int = 24,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Execute a read-only Axiom Processing Language (APL) query to investigate logs dynamically.

    Args:
        apl: APL query string, e.g. "['modeva'] | where level == 'error' | take 20".
        hours_back: Lookback window in hours (default 24, max 168).
    """
    cfg = get_settings()  # Load Axiom settings
    if not cfg.axiom_token:  # Gracefully return unconfigured status in sandbox/local mode
        return {"configured": False, "apl": apl, "matches": [], "note": "AXIOM_TOKEN not set."}

    safe_apl = _sanitize_apl(apl)  # Enforce read-only + row cap
    end_dt = datetime.now(timezone.utc)  # Query end time (now)
    start_dt = end_dt - timedelta(hours=max(1, min(hours_back, 168)))  # Clamp lookback 1h..7d

    url = f"{cfg.axiom_url.rstrip('/')}/v1/datasets/_apl"  # Axiom APL query endpoint
    payload = {
        "apl": safe_apl,
        "startTime": start_dt.isoformat(),
        "endTime": end_dt.isoformat(),
    }
    with httpx.Client(timeout=20.0, transport=transport) as client:
        resp = client.post(url, params={"format": "legacy"}, headers=_axiom_headers(cfg.axiom_token), json=payload)
        resp.raise_for_status()
        data = resp.json()

    matches = data.get("matches", [])[:50]  # Extract matched log rows
    return {
        "configured": True,
        "apl": safe_apl,
        "count": len(matches),
        "matches": matches,
    }
