"""End-to-end live verification across multiple sandbox incidents (Groq/OpenAI/Gemini pipeline)."""  # Script docstring

from __future__ import annotations  # Clean type annotations

import asyncio  # Runs async run_triage() sequentially across incidents

from tracepilot.agents import run_triage  # Real ADK ParallelInvestigator + TriageCoordinator pipeline
from tracepilot.config import configure_logging  # Console logging setup
from tracepilot.guardrails import RemediationGuard  # HITL safety gate + citation grounding verifier
from tracepilot.sandbox import load_incidents  # Loads all 5 realistic sandbox scenarios


async def main() -> None:
    """Run live ADK triage across our sandbox incidents and verify category, tools, grounding, and HITL."""
    configure_logging()  # Show provider fallback / agent logs clearly
    incidents = load_incidents()  # Load all 5 incident fixtures
    guard = RemediationGuard()  # Create HITL guard to process each report

    print(f"Running live multi-incident verification on {len(incidents)} scenarios...\n")
    for item in incidents:  # Loop over db_pool, oom_killed, jwt_expiry, upstream_502, bad_deploy
        from tracepilot.schemas import AlertPayload  # Validate alert payload cleanly

        alert = AlertPayload.model_validate(item["alert"])  # Build AlertPayload
        expected_cat = item["category"]  # Ground-truth category from fixture

        report, raw_outputs = await run_triage(alert)  # Execute real ADK multi-agent triage
        bundle = guard.process_report(alert, report, raw_outputs)  # Run RemediationGuard + verify_citations

        checks = bundle["citation_checks"]  # Per-citation grounding results
        grounded_count = sum(1 for c in checks if c["grounded"])  # Count verified citations
        pending_count = sum(
            1
            for a in bundle["record"]["report"]["recommended_remediations"]
            if a["status"] == "pending_approval"
        )

        print(
            f"- [{alert.service}] expected={expected_cat} | predicted={report.category.value} "
            f"| conf={report.confidence:.2f} | tools={len(report.telemetry.tool_calls)} "
            f"| grounded={grounded_count}/{len(checks)} | hitl_pending={pending_count} "
            f"| latency={report.telemetry.duration_ms}ms | tokens={report.telemetry.total_tokens}"
        )


if __name__ == "__main__":
    asyncio.run(main())  # Execute verification script
