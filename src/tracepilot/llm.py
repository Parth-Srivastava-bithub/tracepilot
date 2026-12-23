"""Multi-provider LLM wrapper with Groq -> OpenAI -> Gemini -> Groq retry fallback."""  # Module docstring

from __future__ import annotations  # Enable modern type hint syntax cleanly

import logging  # Used to log which provider succeeded or failed during fallback
from collections.abc import AsyncGenerator, Callable  # Type hints for async response streams and factory callbacks
from typing import Any  # Flexible type hint for backend factory kwargs

from google.adk.models.base_llm import BaseLlm, LlmCapabilities  # ADK base class and capability declaration
from google.adk.models.lite_llm import LiteLlm  # ADK adapter that calls Groq, OpenAI, and Gemini via LiteLLM
from google.adk.models.llm_request import LlmRequest  # ADK request object sent to a model
from google.adk.models.llm_response import LlmResponse  # ADK response object returned by a model
from pydantic import Field  # Used to define Pydantic fields on BaseLlm subclasses

from tracepilot.config import Settings, get_settings  # Loads configured keys and model names

logger = logging.getLogger(__name__)  # Module logger for fallback warnings


def build_model_chain(settings: Settings | None = None) -> list[str]:
    """Build the ordered fallback chain: Groq -> OpenAI -> Gemini -> final Groq retry."""
    cfg = settings or get_settings()  # Load settings and export keys into os.environ
    chain: list[str] = []  # List that will hold model names in exact priority order

    if cfg.groq_api_key:  # Add primary Groq model if GROQ_API_KEY is configured
        chain.append(cfg.llm_model)  # Step 1: Primary Groq model
    if cfg.openai_api_key:  # Add secondary OpenAI model if OPENAI_API_KEY is configured
        chain.append(cfg.openai_model)  # Step 2: Secondary OpenAI fallback
    if cfg.gemini_api_key or cfg.google_api_key:  # Add tertiary Gemini model if a Gemini key is configured
        chain.append(cfg.gemini_fallback_model)  # Step 3: Tertiary Gemini fallback
    if cfg.groq_api_key:  # Add one final retry on Groq if Groq was configured
        chain.append(cfg.llm_model)  # Step 4: Final retry on primary Groq model

    if not chain:  # If no API keys are configured at all, still keep primary model so caller gets a clear error
        chain.append(cfg.llm_model)  # Default fallback entry
    return chain  # Return the ordered provider retry list


def _default_backend_factory(model_name: str) -> BaseLlm:
    """Create a LiteLlm backend instance for a given provider/model string."""
    return LiteLlm(model=model_name)  # LiteLLM handles groq/*, openai/*, and gemini/* uniformly


class FallbackLlm(BaseLlm):
    """Google ADK BaseLlm that tries Groq -> OpenAI -> Gemini -> Groq retry before failing."""

    model_chain: list[str] = Field(default_factory=list)  # Ordered list of models to try per LLM turn
    backend_factory: Callable[[str], BaseLlm] = Field(  # Factory to create each model client (swappable in tests)
        default=_default_backend_factory,
        exclude=True,  # Exclude callable from Pydantic serialization
    )

    @property
    def capabilities(self) -> LlmCapabilities:
        """Keep output_schema and tools separate across agents for cross-provider reliability."""
        return LlmCapabilities(output_schema_and_tools=False)  # Works cleanly across Groq, OpenAI, and Gemini

    async def generate_content_async(
        self,
        llm_request: LlmRequest,  # Incoming prompt/tools request from ADK
        stream: bool = False,  # Whether ADK asked for streaming chunks
    ) -> AsyncGenerator[LlmResponse, None]:
        """Try each model in model_chain until one succeeds, or raise the last error."""
        chain = self.model_chain or [self.model]  # Fall back to self.model if chain is empty
        last_error: Exception | None = None  # Track the most recent failure so we can crash with it

        for attempt_idx, candidate_model in enumerate(chain, start=1):  # Try each provider in exact order
            backend = self.backend_factory(candidate_model)  # Build a backend client for this model
            # Override llm_request.model so LiteLlm actually calls candidate_model instead of self.model
            scoped_request = llm_request.model_copy(update={"model": candidate_model})
            yielded_any = False  # Track whether this provider already streamed partial output

            try:
                async for response in backend.generate_content_async(scoped_request, stream=stream):  # Call provider
                    if getattr(response, "error_message", None) and not yielded_any:  # Treat immediate API error response as failure
                        raise RuntimeError(f"{candidate_model} error: {response.error_message}")  # Trigger fallback
                    yielded_any = True  # Mark that valid output has started
                    yield response  # Forward ADK LlmResponse to the runner
                return  # Success: stop trying remaining fallback providers
            except Exception as exc:  # Catch rate limits, auth errors, timeouts, or network failures
                last_error = exc  # Save exception in case all attempts fail
                logger.warning(
                    "LLM attempt %d/%d failed on %s: %s",
                    attempt_idx,
                    len(chain),
                    candidate_model,
                    exc,
                )  # Log failure clearly so fallback transitions are visible
                if yielded_any:  # If mid-stream failed after yielding chunks, do not mix two models' outputs
                    raise  # Crash immediately to avoid corrupted partial responses

        assert last_error is not None  # Chain always has >= 1 entry, so last_error is guaranteed here
        raise last_error  # All attempts (Groq -> OpenAI -> Gemini -> Groq retry) failed: crash clearly


def build_fallback_llm(settings: Settings | None = None, **overrides: Any) -> FallbackLlm:
    """Create a configured FallbackLlm ready to attach to ADK agents."""
    cfg = settings or get_settings()  # Load settings and export API keys
    chain = overrides.pop("model_chain", None) or build_model_chain(cfg)  # Build Groq -> OpenAI -> Gemini -> Groq chain
    return FallbackLlm(model=chain[0], model_chain=chain, **overrides)  # Primary label is chain[0]
