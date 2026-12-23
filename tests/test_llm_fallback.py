"""Unit tests verifying Groq -> OpenAI -> Gemini -> Groq retry fallback chain."""  # Test module docstring

import asyncio  # Used to run async generate_content_async in pytest without extra plugins

import pytest  # Pytest assertion helpers
from google.adk.models.base_llm import BaseLlm  # Base class for fake test backends
from google.adk.models.llm_request import LlmRequest  # ADK request object
from google.adk.models.llm_response import LlmResponse  # ADK response object
from google.genai import types  # Used to build a minimal LlmResponse text part

from tracepilot.config import Settings  # Used to test build_model_chain order
from tracepilot.llm import FallbackLlm, build_model_chain  # Fallback logic under test


class _FakeBackend(BaseLlm):
    """Test double that either raises a simulated error or returns a valid response."""

    should_fail: bool = False  # Whether this backend raises an exception

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False):
        if self.should_fail:  # Simulate provider failure (e.g., 429 rate limit or outage)
            raise RuntimeError(f"Simulated failure on {llm_request.model}")
        yield LlmResponse(  # Yield a valid ADK text response on success
            content=types.Content(role="model", parts=[types.Part(text=f"ok:{llm_request.model}")])
        )


def test_build_model_chain_order():  # Confirm Groq -> OpenAI -> Gemini -> Groq retry order
    cfg = Settings(
        groq_api_key="gsk-test",
        openai_api_key="sk-test",
        gemini_api_key="AIza-test",
        llm_model="groq/openai/gpt-oss-120b",
        openai_model="openai/gpt-4o-mini",
        gemini_fallback_model="gemini/gemini-2.5-flash",
    )
    assert build_model_chain(cfg) == [
        "groq/openai/gpt-oss-120b",
        "openai/gpt-4o-mini",
        "gemini/gemini-2.5-flash",
        "groq/openai/gpt-oss-120b",
    ]


def test_fallback_succeeds_on_gemini_and_retries_groq_last():  # Verify exact fallback & final Groq retry
    attempts: list[str] = []  # Records every provider attempt in exact sequence
    fail_set = {"groq/primary", "openai/secondary"}  # Force Groq and OpenAI to fail so Gemini runs

    def factory(model_name: str) -> BaseLlm:
        attempts.append(model_name)  # Record the exact model name attempted
        return _FakeBackend(model=model_name, should_fail=model_name in fail_set)

    llm = FallbackLlm(
        model="groq/primary",
        model_chain=["groq/primary", "openai/secondary", "gemini/third", "groq/primary"],
        backend_factory=factory,
    )
    req = LlmRequest(model="groq/primary", contents=[types.Content(role="user", parts=[types.Part(text="hi")])])

    async def _run():
        return [resp async for resp in llm.generate_content_async(req)]

    responses = asyncio.run(_run())  # Execute async generator
    assert attempts == ["groq/primary", "openai/secondary", "gemini/third"]  # Stopped at Gemini on success
    assert responses[0].content.parts[0].text == "ok:gemini/third"


def test_fallback_retries_groq_once_more_then_crashes():  # Verify final Groq retry then crash when all fail
    attempts: list[str] = []  # Records all 4 attempts

    def factory(model_name: str) -> BaseLlm:
        attempts.append(model_name)  # Record the exact model name attempted
        return _FakeBackend(model=model_name, should_fail=True)  # All providers fail

    llm = FallbackLlm(
        model="groq/primary",
        model_chain=["groq/primary", "openai/secondary", "gemini/third", "groq/primary"],
        backend_factory=factory,
    )
    req = LlmRequest(model="groq/primary", contents=[types.Content(role="user", parts=[types.Part(text="hi")])])

    async def _run():
        return [resp async for resp in llm.generate_content_async(req)]

    with pytest.raises(RuntimeError, match="Simulated failure on groq/primary"):  # Crashes after final Groq retry
        asyncio.run(_run())

    assert attempts == ["groq/primary", "openai/secondary", "gemini/third", "groq/primary"]
