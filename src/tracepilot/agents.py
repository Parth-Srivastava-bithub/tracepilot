"""Google ADK multi-agent SRE triage pipeline: ParallelInvestigator + TriageCoordinator."""  # Module docstring

from __future__ import annotations  # Enable modern type hint syntax cleanly

from collections.abc import AsyncGenerator  # Used for run_triage_stream() SSE event streaming
import json  # Used to format incoming AlertPayload as clean JSON for agent prompts
import time  # Used to measure end-to-end triage latency in milliseconds
from typing import Any  # Flexible types for runner and telemetry helpers

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent  # Core ADK agent building blocks
from google.adk.runners import InMemoryRunner  # Local in-memory runner that executes ADK agent pipelines
from google.genai import types  # ADK message wrapper (Content + Part)

from tracepilot.axiom_tools import get_axiom_schema, run_axiom_apl  # Dynamic Axiom APL tools
from tracepilot.config import Settings, get_settings  # Loads model settings and API keys
from tracepilot.github_tools import get_file_snippet, get_recent_commits  # Read-only GitHub correlation
from tracepilot.llm import build_fallback_llm  # Groq -> OpenAI -> Gemini -> Groq retry wrapper
from tracepilot.schemas import AlertPayload, RootCauseReport, TelemetrySummary  # Strict data contracts
from tracepilot.tools import (  # 5 custom diagnostic & RAG tools + trace capture context
    capture_tool_traces,
    check_service_health,
    get_latency_cpu_metrics,
    get_stack_trace,
    search_logs,
    search_runbooks,
)

# Rough blended token cost rate ($ per 1M tokens) for telemetry estimation
BLENDED_COST_PER_1M_TOKENS = 0.30


def build_triage_pipeline(settings: Settings | None = None) -> SequentialAgent:
    """Create the ADK pipeline: ParallelInvestigator (3 agents) -> TriageCoordinator."""
    cfg = settings or get_settings()  # Load configuration and export provider API keys
    shared_llm = build_fallback_llm(cfg)  # Shared fallback LLM (Groq -> OpenAI -> Gemini -> Groq retry)

    # Build LogAnalyzerAgent's toolset dynamically: always include core log tools, plus Axiom/GitHub if configured
    log_tools: list[Any] = [search_logs, get_stack_trace]
    if cfg.axiom_token and cfg.axiom_dataset:
        log_tools.extend([get_axiom_schema, run_axiom_apl])
    if cfg.github_repo:
        log_tools.extend([get_recent_commits, get_file_snippet])

    # Sub-agent 1: Investigates application logs, stack traces, Axiom APL, and recent commits
    log_analyzer = LlmAgent(
        name="LogAnalyzerAgent",  # Unique sub-agent name in ADK
        model=shared_llm,  # Uses our multi-provider fallback LLM
        description="Searches service logs, stack traces, Axiom APL, and recent GitHub commits.",
        instruction=(
            "You are a senior SRE log investigator. For the alerted service, call `search_logs` "
            "once and `get_stack_trace` once (do not loop repeatedly). If `run_axiom_apl` or "
            "`get_recent_commits` are available, use them to drill down into error spikes or recent "
            "code changes. Include each key log's exact raw `message` string and each exact traceback "
            "line inside quotes, without adding bullets, timestamps, or combining separate lines."
        ),
        tools=log_tools,  # Scoped to log, stack trace, and optional Axiom/GitHub tools
        output_key="log_findings",  # Saves summary into session state["log_findings"]
    )

    # Sub-agent 2: Investigates latency, CPU, memory, DB pool, and service health
    metrics_agent = LlmAgent(
        name="MetricsAgent",  # Unique sub-agent name in ADK
        model=shared_llm,  # Uses our multi-provider fallback LLM
        description="Checks CPU, memory, latency percentiles, and service dependency health.",
        instruction=(
            "You are a senior SRE metrics investigator. For the alerted service, call "
            "`get_latency_cpu_metrics` once and `check_service_health` once. Report exact JSON "
            "key-value pairs verbatim WITHOUT adding units or combining fields (write "
            "`p99_ms: 4820.0`, `error_rate_percent: 34.5`, `active_db_connections: 30`, "
            "`max_db_connections: 30`, `status: degraded`, `fraud-engine: unreachable`)."
        ),
        tools=[get_latency_cpu_metrics, check_service_health],  # Scoped strictly to metrics and health tools
        output_key="metrics_findings",  # Saves summary into session state["metrics_findings"]
    )

    # Sub-agent 3: Searches historical Markdown runbooks (SOPs) for matching fixes
    runbook_agent = LlmAgent(
        name="RunbookRAGAgent",  # Unique sub-agent name in ADK
        model=shared_llm,  # Uses our multi-provider fallback LLM
        description="Searches past incident runbooks (SOPs) for matching symptoms and fixes.",
        instruction=(
            "You are a senior SRE runbook specialist. Call `search_runbooks` once using keywords "
            "from the alert title, description, and service name. Quote exact verbatim lines from "
            "the matched runbook `content` and `filename`, and note if the runbook doesn't match "
            "when the service appears healthy."
        ),
        tools=[search_runbooks],  # Scoped strictly to runbook RAG search
        output_key="runbook_findings",  # Saves summary into session state["runbook_findings"]
    )

    # ParallelAgent runs all 3 specialists concurrently to cut triage latency
    parallel_investigator = ParallelAgent(
        name="ParallelInvestigator",  # ADK parallel orchestrator
        description="Runs LogAnalyzerAgent, MetricsAgent, and RunbookRAGAgent concurrently.",
        sub_agents=[log_analyzer, metrics_agent, runbook_agent],  # Executed in parallel branches
    )

    # Coordinator synthesizes all 3 parallel reports into one strict Pydantic RootCauseReport
    triage_coordinator = LlmAgent(
        name="TriageCoordinator",  # Final synthesizer agent
        model=shared_llm,  # Uses our multi-provider fallback LLM
        description="Correlates parallel investigation findings into a structured RootCauseReport.",
        instruction=(
            "You are the Lead SRE TriageCoordinator. Synthesize the three parallel investigation "
            "reports below into a single accurate RootCauseReport JSON.\n\n"
            "=== LOG FINDINGS ===\n{log_findings}\n\n"
            "=== METRICS & HEALTH FINDINGS ===\n{metrics_findings}\n\n"
            "=== RUNBOOK FINDINGS ===\n{runbook_findings}\n\n"
            "STRICT RULES:\n"
            "1. Output ONLY a valid JSON object matching the RootCauseReport schema (start with '{' and end with '}'). Do NOT include any preamble, reasoning text, or markdown fences.\n"
            "2. Every `citations[].raw_excerpt` MUST be a short, exact verbatim substring copied directly from the findings above:\n"
            "   - For logs/stack traces: copy ONLY the exact `message` or traceback line (no timestamps/prefixes).\n"
            "   - For metrics/health: copy ONLY one exact `key: value` pair per citation without units or slashes (e.g. `error_rate_percent: 34.5`, `active_db_connections: 30`, `status: degraded`, `payment-processor: unreachable`).\n"
            "   - For runbooks: copy one exact single line from the runbook text.\n"
            "3. In `root_cause`, include ALL specific technical details observed: exact dependency/code location/line, exact mechanism (e.g. CircuitBreaker OPEN, OOMKilled exit_code=137, memory limit, pool size, or release version).\n"
            "4. Choose `category` from: db_pool_exhaustion, oom_killed, jwt_expiry, upstream_502, bad_deploy, unknown.\n"
            "5. FALSE-ALARM / RED-HERRING RULE: If logs have NO ERROR entries, `error_rate_percent` is near 0% (< 1.0), and `check_service_health` reports `status: healthy`, you MUST set `category='unknown'`, state clearly in `root_cause` that there is NO active production failure (benign/red-herring alert), and do NOT propose risky mutations (`restart_service`, `rollback`, `scale_up`).\n"
            "6. For `recommended_remediations` on real outages, include safe `diagnostic` checks (`risk_level='safe'`, `requires_approval=false`, `status='pending_approval'`) and/or risky actions (`restart_service`, `rollback`, `scale_up`) with `risk_level='high'`, `requires_approval=true`, and `status='pending_approval'`. NEVER set `status='auto_executed'` for risky actions.\n"
            "7. Give every proposed action a clear `action_id` like 'act-1', 'act-2'."
        ),
        output_schema=RootCauseReport,  # Forces structured JSON matching our Pydantic schema
        disallow_transfer_to_parent=True,  # Prevents coordinator from delegating back up
        disallow_transfer_to_peers=True,  # Prevents coordinator from bouncing to sibling agents
    )

    # SequentialAgent guarantees ParallelInvestigator finishes before TriageCoordinator runs
    return SequentialAgent(
        name="TracePilotPipeline",  # Top-level runnable ADK workflow
        description="Concurrent 3-agent SRE investigation followed by structured RCA synthesis.",
        sub_agents=[parallel_investigator, triage_coordinator],  # Step 1: parallel -> Step 2: synthesize
    )


def _extract_json_object(raw_text: str) -> str:
    """Extract the RootCauseReport JSON object even if reasoning prose precedes it."""
    cleaned = raw_text.strip()  # Trim outer whitespace
    if cleaned.startswith("```"):  # Handle markdown code block output
        lines = cleaned.splitlines()  # Split into lines
        if lines and lines[0].startswith("```"):  # Drop opening ``` or ```json line
            lines = lines[1:]  # Remove first line
        if lines and lines[-1].strip() == "```":  # Drop closing ``` line
            lines = lines[:-1]  # Remove last line
        cleaned = "\n".join(lines).strip()  # Rejoin inner JSON text

    decoder = json.JSONDecoder()  # Standard JSON decoder that can parse one object starting at any '{'
    fallback_dict_json = ""  # Remember the largest valid dict in case schema validation raises a helpful error
    for idx, ch in enumerate(cleaned):  # Scan for JSON object start positions
        if ch == "{":  # Candidate JSON object start
            try:
                obj, _ = decoder.raw_decode(cleaned[idx:])  # Parse JSON object starting at '{'
                if isinstance(obj, dict):  # Only inspect JSON objects
                    serialized = json.dumps(obj)  # Re-serialize cleanly
                    if not fallback_dict_json:
                        fallback_dict_json = serialized
                    if "incident_id" in obj and "root_cause" in obj:  # Prefer the actual RootCauseReport payload
                        return serialized  # Found the full coordinator JSON object
            except json.JSONDecodeError:  # Ignore stray '{' inside reasoning text
                continue  # Keep scanning forward
    return fallback_dict_json or cleaned  # Fall back cleanly so Pydantic reports any real schema error


def _extract_token_usage(events: list[Any]) -> tuple[int, int, int]:
    """Sum prompt, completion, and total tokens across all ADK runner events."""
    prompt_tokens = 0  # Running input token sum
    completion_tokens = 0  # Running output token sum
    total_tokens = 0  # Running total token sum

    for event in events:  # Inspect every event emitted during pipeline execution
        usage = getattr(event, "usage_metadata", None)  # Read optional token usage metadata
        if not usage:  # Skip events that did not come from an LLM turn
            continue  # Move to next event
        prompt_tokens += int(getattr(usage, "prompt_token_count", 0) or 0)  # Add input tokens
        completion_tokens += int(getattr(usage, "candidates_token_count", 0) or 0)  # Add output tokens
        total_tokens += int(getattr(usage, "total_token_count", 0) or 0)  # Add total tokens

    if total_tokens == 0 and (prompt_tokens or completion_tokens):  # Compute total if provider omitted total_token_count
        total_tokens = prompt_tokens + completion_tokens  # Fallback sum
    return prompt_tokens, completion_tokens, total_tokens  # Return aggregated token counts


async def run_triage(
    alert: AlertPayload,  # Incoming alert triggering the investigation
    settings: Settings | None = None,  # Optional settings override for tests/evals
    incident_fixture: dict[str, Any] | None = None,  # Optional pinned eval scenario telemetry
) -> tuple[RootCauseReport, list[str]]:
    """Run the full ADK multi-agent triage pipeline and return (RootCauseReport, raw_tool_outputs)."""
    cfg = settings or get_settings()  # Ensure settings and API keys are ready
    pipeline = build_triage_pipeline(cfg)  # Build fresh ADK pipeline for this run
    runner = InMemoryRunner(agent=pipeline, app_name="tracepilot")  # In-memory ADK runner

    # Pre-seed state keys so TriageCoordinator template formatting never fails on missing keys
    session = await runner.session_service.create_session(
        app_name="tracepilot",  # Must match InMemoryRunner app_name
        user_id="sre-operator",  # Logical caller identity
        state={
            "log_findings": "No log findings captured.",  # Placeholder overwritten by LogAnalyzerAgent
            "metrics_findings": "No metrics findings captured.",  # Placeholder overwritten by MetricsAgent
            "runbook_findings": "No runbook findings captured.",  # Placeholder overwritten by RunbookRAGAgent
        },
    )

    alert_message = types.Content(
        role="user",  # User prompt containing the normalized alert JSON
        parts=[
            types.Part(
                text=(
                    "Triage this production incident alert and identify the root cause:\n"
                    f"{json.dumps(alert.model_dump(mode='json'), indent=2)}"
                )
            )
        ],
    )

    start_time = time.perf_counter()  # Start high-resolution timer for latency telemetry
    events: list[Any] = []  # Collect all ADK events emitted during the run
    coordinator_text = ""  # Will store TriageCoordinator's final JSON text

    with capture_tool_traces(incident=incident_fixture) as recorder:  # Capture tools & raw outputs (and pin eval fixture if given)
        async for event in runner.run_async(  # Execute ParallelInvestigator -> TriageCoordinator
            user_id=session.user_id,  # Session owner
            session_id=session.id,  # Created session ID
            new_message=alert_message,  # Incoming alert prompt
        ):
            events.append(event)  # Store event for token telemetry aggregation
            if event.author == "TriageCoordinator" and event.content and event.content.parts:
                # Capture text from the final TriageCoordinator response
                text_parts = [part.text for part in event.content.parts if getattr(part, "text", None)]
                if text_parts:  # Update latest coordinator output
                    coordinator_text = "".join(text_parts)  # Join text fragments cleanly

    duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)  # Compute elapsed milliseconds
    if not coordinator_text:  # Fail loudly if coordinator produced no text output
        raise RuntimeError("TriageCoordinator completed without producing a RootCauseReport.")

    parsed_json = _extract_json_object(coordinator_text)  # Extract valid JSON even if prose/fences exist
    report = RootCauseReport.model_validate_json(parsed_json)  # Validate strictly against RootCauseReport schema

    prompt_tokens, completion_tokens, total_tokens = _extract_token_usage(events)  # Sum token counts
    estimated_cost = round((total_tokens / 1_000_000.0) * BLENDED_COST_PER_1M_TOKENS, 6)  # Estimate USD cost

    # Attach exact measured telemetry (latency, tokens, cost, and tool trajectory)
    report.telemetry = TelemetrySummary(
        duration_ms=duration_ms,  # Exact runtime in ms
        prompt_tokens=prompt_tokens,  # Total prompt tokens
        completion_tokens=completion_tokens,  # Total completion tokens
        total_tokens=total_tokens,  # Total tokens across all 4 agents
        estimated_cost_usd=estimated_cost,  # Estimated dollar cost
        tool_calls=recorder.tool_names,  # Exact ordered tool calls captured by TraceRecorder
    )

    return report, recorder.raw_outputs  # Return validated report + raw tool outputs for grounding checks


async def run_triage_stream(
    alert: AlertPayload,
    settings: Settings | None = None,
    incident_fixture: dict[str, Any] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Stream live agent progress events (agent_start, tool_call, complete) for SSE UI."""
    cfg = settings or get_settings()
    pipeline = build_triage_pipeline(cfg)
    runner = InMemoryRunner(agent=pipeline, app_name="tracepilot")
    session = await runner.session_service.create_session(
        app_name="tracepilot",
        user_id="sre-operator",
        state={
            "log_findings": "No log findings captured.",
            "metrics_findings": "No metrics findings captured.",
            "runbook_findings": "No runbook findings captured.",
        },
    )
    alert_message = types.Content(
        role="user",
        parts=[
            types.Part(
                text=(
                    "Triage this production incident alert and identify the root cause:\n"
                    f"{json.dumps(alert.model_dump(mode='json'), indent=2)}"
                )
            )
        ],
    )

    yield {"type": "agent_start", "message": f"Starting ParallelInvestigator on {alert.service}..."}
    start_time = time.perf_counter()
    events: list[Any] = []
    coordinator_text = ""
    seen_agents: set[str] = set()

    with capture_tool_traces(incident=incident_fixture) as recorder:
        async for event in runner.run_async(
            user_id=session.user_id,
            session_id=session.id,
            new_message=alert_message,
        ):
            events.append(event)
            author = getattr(event, "author", "") or ""
            if author and author not in seen_agents:
                seen_agents.add(author)
                yield {"type": "agent_start", "agent": author, "message": f"{author} started"}

            if event.content and event.content.parts:
                for part in event.content.parts:
                    fc = getattr(part, "function_call", None)
                    if fc:
                        yield {
                            "type": "tool_call",
                            "agent": author,
                            "tool": fc.name,
                            "args": dict(fc.args or {}),
                        }
                if author == "TriageCoordinator":
                    text_parts = [p.text for p in event.content.parts if getattr(p, "text", None)]
                    if text_parts:
                        coordinator_text = "".join(text_parts)

    duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
    if not coordinator_text:
        raise RuntimeError("TriageCoordinator completed without producing a RootCauseReport.")

    report = RootCauseReport.model_validate_json(_extract_json_object(coordinator_text))
    prompt_tokens, completion_tokens, total_tokens = _extract_token_usage(events)
    estimated_cost = round((total_tokens / 1_000_000.0) * BLENDED_COST_PER_1M_TOKENS, 6)
    report.telemetry = TelemetrySummary(
        duration_ms=duration_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=estimated_cost,
        tool_calls=recorder.tool_names,
    )
    yield {"type": "complete", "report": report, "raw_outputs": recorder.raw_outputs}
