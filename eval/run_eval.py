"""Run TracePilot's golden eval benchmark (36 scenarios, 4 metrics) and save scorecards."""  # Module docstring

from __future__ import annotations  # Clean type hints

import argparse  # CLI flags (--limit, --no-judge)
import asyncio  # Async execution for ADK pipeline and LLM judge
import json  # Reads scenarios.json and writes JSON scorecard
from pathlib import Path  # Cross-platform paths
import sys  # Ensures eval/ imports work cleanly when run as `python eval/run_eval.py`
from typing import Any  # Flexible JSON typing

# Add repo src/ and eval/ to sys.path so `python eval/run_eval.py` works from any working directory
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))
if str(REPO_ROOT / "eval") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "eval"))

from metrics import (  # Four core TracePilot metrics
    score_citation_grounding,
    score_root_cause_accuracy,
    score_tool_trajectory,
    summarize_telemetry,
)
from tracepilot.agents import run_triage  # ADK ParallelInvestigator + TriageCoordinator
from tracepilot.config import configure_logging  # Console logging setup
from tracepilot.guardrails import RemediationGuard  # HITL safety gate & citation verifier
from tracepilot.schemas import AlertPayload  # Strict incoming alert validation

DATASET_PATH = REPO_ROOT / "eval" / "dataset" / "scenarios.json"
RESULTS_DIR = REPO_ROOT / "eval" / "results"


async def evaluate_one(
    scenario: dict[str, Any],
    use_llm_judge: bool = True,
) -> dict[str, Any]:
    """Run ADK triage + RemediationGuard on one golden scenario and compute all 4 metrics."""
    alert = AlertPayload.model_validate(scenario["alert"])  # Validate scenario alert
    guard = RemediationGuard()  # Fresh guard per scenario so HITL state stays isolated

    report, raw_outputs = await run_triage(alert, incident_fixture=scenario)  # Run real ADK pipeline
    bundle = guard.process_report(alert, report, raw_outputs)  # Apply HITL + verify_citations

    traj = score_tool_trajectory(report, scenario)  # Metric 1: Tool trajectory & safety
    rca = await score_root_cause_accuracy(report, scenario, use_llm_judge=use_llm_judge)  # Metric 2: LLM-Judge RCA
    grounding = score_citation_grounding(bundle)  # Metric 3: Deterministic citation grounding

    return {
        "incident_id": scenario["incident_id"],
        "service": alert.service,
        "expected_category": scenario["ground_truth"]["expected_category"],
        "predicted_category": report.category.value,
        "trajectory_score": traj["score"],
        "missing_tools": traj["missing_tools"],
        "unauthorized_exec": traj["unauthorized_exec"],
        "rca_score": rca["score"],
        "category_match": rca["category_match"],
        "judge_reason": rca["reason"],
        "grounding_score": grounding["score"],
        "grounded_citations": grounding["grounded"],
        "total_citations": grounding["total"],
        "latency_ms": report.telemetry.duration_ms,
        "total_tokens": report.telemetry.total_tokens,
        "cost_usd": report.telemetry.estimated_cost_usd,
    }


def _render_markdown_scorecard(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    """Render a clean Markdown scorecard table summarizing all 4 evaluation metrics."""
    lines = [
        "# TracePilot Evaluation Scorecard",
        "",
        f"- **Scenarios Evaluated:** {summary['telemetry']['scenarios_evaluated']}",
        f"- **Tool Trajectory Accuracy:** {summary['avg_trajectory_accuracy'] * 100:.1f}%",
        f"- **Root-Cause Accuracy (LLM Judge):** {summary['avg_root_cause_accuracy'] * 100:.1f}%",
        f"- **Category Exact Match:** {summary['category_match_rate'] * 100:.1f}%",
        f"- **Citation Grounding Rate:** {summary['avg_citation_grounding'] * 100:.1f}%",
        f"- **P50 / P95 Latency:** {summary['telemetry']['p50_latency_ms']} ms / {summary['telemetry']['p95_latency_ms']} ms",
        f"- **Avg Tokens / Triage:** {summary['telemetry']['avg_tokens_per_triage']} (Total Est. Cost: ${summary['telemetry']['total_cost_usd']})",
        "",
        "| Incident ID | Service | Expected | Predicted | Trajectory | RCA | Grounding | Latency (ms) | Tokens |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| `{r['incident_id']}` | `{r['service']}` | `{r['expected_category']}` | "
            f"`{r['predicted_category']}` | {r['trajectory_score']:.2f} | {r['rca_score']:.2f} | "
            f"{r['grounded_citations']}/{r['total_citations']} | {r['latency_ms']:.1f} | {r['total_tokens']} |"
        )
    return "\n".join(lines) + "\n"


async def run_benchmark(limit: int | None = None, use_llm_judge: bool = True) -> dict[str, Any]:
    """Execute the eval suite sequentially (rate-limit friendly) and save scorecards."""
    configure_logging("WARNING")  # Keep progress output clean while still surfacing fallback warnings
    scenarios = json.loads(DATASET_PATH.read_text(encoding="utf-8"))  # Load all 36 golden scenarios
    if limit is not None:
        scenarios = scenarios[:limit]  # Allow quick subset runs via --limit

    results: list[dict[str, Any]] = []
    total = len(scenarios)
    for idx, scenario in enumerate(scenarios, start=1):
        row = await evaluate_one(scenario, use_llm_judge=use_llm_judge)
        results.append(row)
        print(
            f"[{idx:02d}/{total:02d}] {row['incident_id']} ({row['service']}): "
            f"cat={row['predicted_category']} (match={row['category_match']}) | "
            f"traj={row['trajectory_score']:.2f} | rca={row['rca_score']:.2f} | "
            f"ground={row['grounded_citations']}/{row['total_citations']} | {row['latency_ms']:.0f}ms"
        )

    count = len(results) or 1
    summary = {
        "avg_trajectory_accuracy": round(sum(r["trajectory_score"] for r in results) / count, 4),
        "avg_root_cause_accuracy": round(sum(r["rca_score"] for r in results) / count, 4),
        "category_match_rate": round(sum(1 for r in results if r["category_match"]) / count, 4),
        "avg_citation_grounding": round(sum(r["grounding_score"] for r in results) / count, 4),
        "telemetry": summarize_telemetry(results),
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "latest_scorecard.json").write_text(
        json.dumps({"summary": summary, "results": results}, indent=2),
        encoding="utf-8",
    )
    (RESULTS_DIR / "latest_scorecard.md").write_text(
        _render_markdown_scorecard(summary, results),
        encoding="utf-8",
    )

    print("\n=== EVAL SUMMARY ===")
    print(f"Tool Trajectory Accuracy : {summary['avg_trajectory_accuracy'] * 100:.1f}%")
    print(f"Root-Cause Accuracy      : {summary['avg_root_cause_accuracy'] * 100:.1f}%")
    print(f"Category Exact Match     : {summary['category_match_rate'] * 100:.1f}%")
    print(f"Citation Grounding Rate  : {summary['avg_citation_grounding'] * 100:.1f}%")
    print(
        f"Latency P50 / P95        : {summary['telemetry']['p50_latency_ms']}ms / "
        f"{summary['telemetry']['p95_latency_ms']}ms"
    )
    print(
        f"Total Tokens / Est. Cost : {summary['telemetry']['total_tokens']} / "
        f"${summary['telemetry']['total_cost_usd']}"
    )
    return {"summary": summary, "results": results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TracePilot golden evaluation suite.")
    parser.add_argument("--limit", type=int, default=None, help="Optional max scenarios to evaluate.")
    parser.add_argument("--no-judge", action="store_true", help="Skip LLM judge and use category match.")
    args = parser.parse_args()
    asyncio.run(run_benchmark(limit=args.limit, use_llm_judge=not args.no_judge))


if __name__ == "__main__":
    main()
