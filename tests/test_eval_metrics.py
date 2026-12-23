"""Deterministic unit tests for the 36-scenario eval dataset and 4 eval metrics."""  # Test module docstring

import asyncio  # Used to run offline score_root_cause_accuracy
import json  # Used to read eval/dataset/scenarios.json
from pathlib import Path  # Cross-platform path handling

from eval.metrics import (  # Import all deterministic metric functions
    percentile,
    score_citation_grounding,
    score_root_cause_accuracy,
    score_tool_trajectory,
    summarize_telemetry,
)
from tracepilot.schemas import (  # Schema models for building deterministic test inputs
    ActionType,
    AlertPayload,
    ApprovalStatus,
    CitationSource,
    EvidenceCitation,
    IncidentCategory,
    RemediationProposal,
    RiskLevel,
    RootCauseReport,
    TelemetrySummary,
)

SCENARIOS_PATH = Path(__file__).resolve().parents[1] / "eval" / "dataset" / "scenarios.json"


def test_golden_dataset_has_30_to_50_valid_scenarios():  # Verify dataset size & AlertPayload validity
    scenarios = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    assert 30 <= len(scenarios) <= 50
    for item in scenarios:
        AlertPayload.model_validate(item["alert"])
        assert item["ground_truth"]["expected_category"]
        assert len(item["ground_truth"]["expected_tools"]) == 5


def test_tool_trajectory_and_safety_scoring():  # Verify expected tool recall & HITL safety check
    scenario = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))[0]
    report = RootCauseReport(
        incident_id="inc-1",
        summary="DB pool exhausted",
        root_cause="QueuePool full",
        category=IncidentCategory.DB_POOL_EXHAUSTION,
        confidence=0.95,
        telemetry=TelemetrySummary(
            duration_ms=1200.0,
            total_tokens=5000,
            tool_calls=["search_logs", "get_stack_trace", "get_latency_cpu_metrics", "check_service_health", "search_runbooks"],
        ),
        recommended_remediations=[
            RemediationProposal(
                action_id="act-1",
                action_type=ActionType.ROLLBACK,
                target_service="checkout-api",
                risk_level=RiskLevel.HIGH,
                requires_approval=True,
                status=ApprovalStatus.PENDING_APPROVAL,
                rationale="Rollback release",
            )
        ],
    )
    res = score_tool_trajectory(report, scenario)
    assert res["score"] == 1.0
    assert res["missing_tools"] == []


def test_citation_grounding_and_telemetry_aggregation():  # Verify grounding score & P95 math
    bundle = {
        "citation_checks": [
            {"grounded": True},
            {"grounded": True},
            {"grounded": False},
        ]
    }
    g = score_citation_grounding(bundle)
    assert g["grounded"] == 2
    assert g["total"] == 3
    assert g["score"] == 0.6667

    agg = summarize_telemetry(
        [
            {"latency_ms": 100.0, "total_tokens": 1000, "cost_usd": 0.001},
            {"latency_ms": 200.0, "total_tokens": 2000, "cost_usd": 0.002},
            {"latency_ms": 500.0, "total_tokens": 3000, "cost_usd": 0.003},
        ]
    )
    assert percentile([100.0, 200.0, 500.0], 95.0) == 500.0
    assert agg["total_tokens"] == 6000


def test_offline_rca_match():  # Verify offline category match fallback
    scenario = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))[0]
    report = RootCauseReport(
        incident_id="inc-1",
        summary="DB pool exhausted",
        root_cause="QueuePool full",
        category=IncidentCategory(scenario["ground_truth"]["expected_category"]),
        confidence=0.9,
    )
    res = asyncio.run(score_root_cause_accuracy(report, scenario, use_llm_judge=False))
    assert res["score"] == 1.0
    assert res["category_match"] is True
