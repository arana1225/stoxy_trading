"""
Multi-Provider LLM Abstraction — P1.8.4
-----------------------------------------
Thin ABC that future providers (Gemini-direct, DeepSeek) can implement.
At Wave 1 launch, only "anthropic" is registered — it delegates directly to
claude_provider.py (which already handles Gemini internally for dev/cost use).

Wave 2: wire gemini_provider.py and deepseek_provider.py properly.

Usage
-----
    from services.llm.multi_provider import get_provider

    provider = get_provider("anthropic")   # the only real provider at launch
    text = provider.complete("Tell me about RELIANCE")
    reply = provider.complete_with_tools(messages, tools, handler)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable, Optional


class LLMProvider(ABC):
    """Abstract base class all LLM providers must implement."""

    @abstractmethod
    def complete(
        self,
        prompt: str,
        *,
        system_suffix: str = "",
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
    ) -> Optional[str]:
        ...

    @abstractmethod
    def complete_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        tool_handler: Callable[[str, dict], Any],
        *,
        system: Optional[str] = None,
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        max_rounds: int = 10,
    ) -> Optional[str]:
        ...

    @abstractmethod
    def classify_advice(
        self,
        user_msg: str,
        draft_reply: str,
    ) -> dict:
        """Return AdviceClassification-like dict with is_advice, advice_signal, confidence."""
        ...


class _AnthropicProvider(LLMProvider):
    """
    Wave 1 provider — delegates to claude_provider.py (which itself supports
    both Anthropic and Gemini via LLM_PROVIDER env var).
    """

    def complete(self, prompt: str, **kwargs) -> Optional[str]:
        from services.llm.claude_provider import complete as _complete
        return _complete(prompt, **kwargs)

    def complete_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        tool_handler: Callable[[str, dict], Any],
        **kwargs,
    ) -> Optional[str]:
        from services.llm.claude_provider import complete_with_tools as _cwt
        return _cwt(messages, tools, tool_handler, **kwargs)

    def classify_advice(self, user_msg: str, draft_reply: str) -> dict:
        from services.llm.advice_classifier import classify_advice
        return classify_advice(user_msg, draft_reply).to_dict()


class _GeminiProvider(LLMProvider):
    """[DEFER W2] — stub; wire google-genai directly when ready."""

    def complete(self, prompt: str, **kwargs) -> Optional[str]:
        raise NotImplementedError("[DEFER W2] GeminiProvider.complete not yet wired")

    def complete_with_tools(self, messages, tools, tool_handler, **kwargs) -> Optional[str]:
        raise NotImplementedError("[DEFER W2] GeminiProvider.complete_with_tools not yet wired")

    def classify_advice(self, user_msg: str, draft_reply: str) -> dict:
        raise NotImplementedError("[DEFER W2] GeminiProvider.classify_advice not yet wired")


class _DeepSeekProvider(LLMProvider):
    """[DEFER W2] — stub; wire DeepSeek V3 API when ready."""

    def complete(self, prompt: str, **kwargs) -> Optional[str]:
        raise NotImplementedError("[DEFER W2] DeepSeekProvider.complete not yet wired")

    def complete_with_tools(self, messages, tools, tool_handler, **kwargs) -> Optional[str]:
        raise NotImplementedError("[DEFER W2] DeepSeekProvider.complete_with_tools not yet wired")

    def classify_advice(self, user_msg: str, draft_reply: str) -> dict:
        raise NotImplementedError("[DEFER W2] DeepSeekProvider.classify_advice not yet wired")


# Provider registry
_REGISTRY: dict[str, LLMProvider] = {
    "anthropic": _AnthropicProvider(),
    "gemini": _GeminiProvider(),
    "deepseek": _DeepSeekProvider(),
}


def get_provider(name: str = "anthropic") -> LLMProvider:
    """
    Return the named LLM provider.

    At Wave 1, only "anthropic" is fully wired. "gemini" and "deepseek" raise
    NotImplementedError on every call — their stubs exist so call sites can
    switch providers in Wave 2 without code changes.
    """
    provider = _REGISTRY.get(name)
    if provider is None:
        raise KeyError(f"Unknown LLM provider: {name!r}. Available: {list(_REGISTRY)}")
    return provider
