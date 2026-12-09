"""
Stoxy LLM Provider
-------------------
Supports Anthropic Claude and Google Gemini behind a single interface.

Provider selection (env var LLM_PROVIDER):
  gemini   — Google Gemini via google-genai SDK  (default when GEMINI_API_KEY is set)
  claude   — Anthropic Claude via anthropic SDK

Auto-detection order:
  1. LLM_PROVIDER env var (explicit override)
  2. GEMINI_API_KEY present  → gemini
  3. ANTHROPIC_API_KEY present → claude
  4. Neither → all calls return None gracefully

Model mapping (LLM_PROVIDER=gemini):
  claude-sonnet-4-6          → gemini-2.0-flash
  claude-haiku-4-5-20251001  → gemini-2.0-flash
  anything else              → gemini-2.0-flash   (single model for dev)

Switch back to Anthropic any time by setting LLM_PROVIDER=claude in .env.

Public API (unchanged — all callers keep working):
  complete(prompt, *, system_suffix, model, max_tokens, temperature) → str | None
  complete_with_tools(messages, tools, tool_handler, *, system, model, ...) → str | None
  acomplete(prompt, *, ...) → str | None   (async)
  _get_client() → client object | None     (for "is LLM available?" checks)

Prompt caching (provider-agnostic):
  Anthropic — explicit cache_control {"type":"ephemeral"} on the system block and
    the last tool definition.  Cache TTL = 5 min; reads cost 10% of base price.
    Min cacheable block = 1024 tokens (our system + tools is ~4-5K, always qualifies).
  Gemini    — explicit Context Cache API requires ≥ 32 768 tokens, too large for our
    static content.  We rely on Gemini 2.5's implicit prefix caching instead: identical
    request prefixes are cached automatically with no code changes required.
  Disable:  set STOXY_PROMPT_CACHE=false in .env to turn off caching on both providers.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable, Optional

logger = logging.getLogger("stoxy.llm")

_BASE_SYSTEM_PROMPT = (
    "You are Stoxy, an AI decision-support assistant for Indian retail investors. "
    "You provide clear, factual, calibrated analysis of NSE-listed stocks. "
    "You never make guarantees about future returns. "
    "When evidence is absent, you say so plainly rather than speculate. "
    "Keep responses concise and investor-friendly — no jargon unless defined."
)

# Gemini model — override with GEMINI_MODEL env var
# gemini-2.5-flash-lite: highest free-tier quota, fast, good quality for dev
_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")

# Gemini 2.5 models are THINKING models: internal reasoning tokens are drawn from
# the same max_output_tokens budget as the visible answer. With dynamic thinking
# (the default) and a low cap, thinking can devour the whole budget, leaving an
# empty/truncated answer (finish_reason=MAX_TOKENS) that surfaces to users as
# "couldn't retrieve". We bound the thinking budget and give the answer headroom
# ON TOP of the caller's requested answer length. Set GEMINI_THINKING_BUDGET=0 to
# disable thinking entirely.
_GEMINI_THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "512"))

_client = None          # Anthropic client singleton
_gemini_client = None   # Gemini client singleton


# ---------------------------------------------------------------------------
# Provider detection
# ---------------------------------------------------------------------------

def _active_provider() -> str:
    """Return 'gemini' or 'claude' based on env config."""
    explicit = os.getenv("LLM_PROVIDER", "").strip().lower()
    if explicit in ("gemini", "claude"):
        return explicit
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "claude"
    return "gemini"  # will fail gracefully — no key set


# ---------------------------------------------------------------------------
# Client singletons
# ---------------------------------------------------------------------------

def _get_gemini_client():
    global _gemini_client
    if _gemini_client is not None:
        return _gemini_client

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        logger.warning("GEMINI_API_KEY not set. LLM features will return None.")
        return None

    try:
        from google import genai
        _gemini_client = genai.Client(api_key=api_key)
        logger.info("Gemini client initialised (model: %s)", _GEMINI_MODEL)
        return _gemini_client
    except ImportError as exc:
        logger.warning("google-genai not installed (%s). Run: pip install google-genai", exc)
        return None
    except Exception as exc:
        logger.error("Gemini client init failed: %s", exc)
        return None


def _get_anthropic_client():
    global _client
    if _client is not None:
        return _client

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        logger.warning("ANTHROPIC_API_KEY not set. LLM features will return None.")
        return None

    try:
        import anthropic
        _client = anthropic.Anthropic(api_key=api_key)
        return _client
    except ImportError as exc:
        logger.warning("anthropic not installed (%s). Run: pip install anthropic", exc)
        return None
    except Exception as exc:
        logger.error("Anthropic client init failed: %s", exc)
        return None


def _get_client():
    """Return the active client (used by callers to check if LLM is available)."""
    if _active_provider() == "gemini":
        return _get_gemini_client()
    return _get_anthropic_client()


# ---------------------------------------------------------------------------
# Config helper
# ---------------------------------------------------------------------------

def _load_llm_config() -> dict:
    try:
        from core.config import load_stocks_config
        cfg = load_stocks_config()
        return cfg.get("llm", {})
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Prompt cache — provider-agnostic cache hints
# ---------------------------------------------------------------------------

class _PromptCache:
    """
    Wraps per-provider caching mechanics behind a single interface.

    Usage:
        system_param = _cache.anthropic_system(system_str)   # → list[dict] with cache_control
        tools_param  = _cache.anthropic_tools(tools_list)    # → tools with cache_control on last

    For Gemini, no method calls are needed — implicit prefix caching on
    gemini-2.5-* handles deduplication automatically when the system prompt
    is kept at the top of the contents list (which _messages_to_gemini_contents
    already does).  The explicit Context Cache API requires ≥ 32 768 tokens and
    is not practical for our ~4–5 K-token static content.

    Set STOXY_PROMPT_CACHE=false in .env to disable caching globally.
    """

    def __init__(self) -> None:
        self.enabled = os.getenv("STOXY_PROMPT_CACHE", "true").lower() != "false"

    # ── Anthropic ──────────────────────────────────────────────────────────

    def anthropic_system(self, system: str) -> "str | list[dict]":
        """Return system as a cache-marked content block (or plain str if disabled)."""
        if not self.enabled:
            return system
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    def anthropic_tools(self, tools: list[dict]) -> list[dict]:
        """
        Return tools with cache_control on the last entry.

        Anthropic caches everything up to and including the marked entry, so
        marking only the last tool caches the full tool-list prefix in one shot.
        """
        if not self.enabled or not tools:
            return tools
        result = [dict(t) for t in tools]
        result[-1] = {**result[-1], "cache_control": {"type": "ephemeral"}}
        return result

    # ── Gemini ─────────────────────────────────────────────────────────────
    # No explicit helpers needed. Gemini 2.5 Flash/Lite applies implicit prefix
    # caching when the system prompt prefix is identical across requests — which
    # is guaranteed by _messages_to_gemini_contents injecting it first.


_cache = _PromptCache()


# ---------------------------------------------------------------------------
# Gemini implementations
# ---------------------------------------------------------------------------

def _gemini_complete(
    prompt: str,
    *,
    system_suffix: str = "",
    model: Optional[str] = None,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
) -> Optional[str]:
    client = _get_gemini_client()
    if client is None:
        return None

    llm_cfg = _load_llm_config()
    resolved_max_tokens = max_tokens or llm_cfg.get("max_tokens", 1024)
    resolved_temperature = temperature if temperature is not None else llm_cfg.get("temperature", 0.2)

    system_prompt = _BASE_SYSTEM_PROMPT
    suffix = system_suffix or llm_cfg.get("system_prompt_suffix", "")
    if suffix:
        system_prompt = f"{system_prompt}\n\n{suffix}"

    full_prompt = f"{system_prompt}\n\n{prompt}"

    try:
        import time
        from google.genai import types
        last_exc = None
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=_GEMINI_MODEL,
                    contents=full_prompt,
                    config=types.GenerateContentConfig(
                        temperature=resolved_temperature,
                        **_gemini_thinking_kwargs(resolved_max_tokens),
                    ),
                )
                return response.text if response.text else None
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                if "503" in msg or "UNAVAILABLE" in msg:
                    time.sleep(2 ** attempt)  # 1s, 2s, 4s
                    continue
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    # Honor Gemini's suggested retry delay (~1-2s on free tier)
                    time.sleep(2 ** (attempt + 1))  # 2s, 4s, 8s
                    continue
                break
        logger.error("Gemini complete failed: %s", last_exc)
        return None
    except Exception as exc:
        logger.error("Gemini complete failed: %s", exc)
        return None


def _gemini_thinking_kwargs(answer_tokens: int) -> dict:
    """Build GenerateContentConfig kwargs that reserve answer headroom on top of
    a bounded thinking budget, so thinking can't starve the visible answer.

    Returns {"max_output_tokens": ..., "thinking_config": ThinkingConfig|None}.
    """
    from google.genai import types

    budget = _GEMINI_THINKING_BUDGET
    # Caller's answer budget is preserved; thinking gets its own headroom on top.
    effective_max = int(answer_tokens) + max(budget, 0)
    kwargs: dict = {"max_output_tokens": effective_max}
    try:
        kwargs["thinking_config"] = types.ThinkingConfig(
            thinking_budget=budget, include_thoughts=False
        )
    except Exception:
        # Older SDKs without ThinkingConfig — still benefit from the larger budget.
        pass
    return kwargs


def _set_error_class(out: Optional[list], cls: str) -> None:
    """Write error class to the out-list (first write wins; never raises)."""
    if out is not None and not out:
        out.append(cls)


def _classify_exc(exc: Exception) -> str:
    msg = str(exc).lower()
    if "429" in msg or "rate" in msg or "quota" in msg or "resource_exhausted" in msg:
        return "quota_rate_limit"
    if "503" in msg or "unavailable" in msg or "502" in msg:
        return "service_unavailable"
    if "timeout" in msg or "timed out" in msg:
        return "timeout"
    if "api key" in msg or "auth" in msg or "unauthorized" in msg or "forbidden" in msg:
        return "auth_error"
    return "provider_error"


def _gemini_complete_with_tools(
    messages: list[dict],
    tools: list[dict],
    tool_handler: Callable[[str, dict], Any],
    *,
    system: Optional[str] = None,
    model: Optional[str] = None,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    max_rounds: int = 10,
    error_class_out: Optional[list] = None,
) -> Optional[str]:
    """
    Gemini tool-calling loop.

    Converts Anthropic-format tool definitions to Gemini function declarations,
    runs the agentic loop, and returns the final text response.
    """
    client = _get_gemini_client()
    if client is None:
        _set_error_class(error_class_out, "no_api_key")
        return None

    llm_cfg = _load_llm_config()
    resolved_max_tokens = max_tokens or llm_cfg.get("max_tokens", 1024)
    resolved_temperature = temperature if temperature is not None else llm_cfg.get("temperature", 0.2)
    resolved_system = system or _BASE_SYSTEM_PROMPT

    try:
        from google.genai import types

        # Convert Anthropic tool format → Gemini FunctionDeclaration
        gemini_tools = _convert_tools_to_gemini(tools)

        # Build initial contents from messages
        contents = _messages_to_gemini_contents(messages, resolved_system)

        config = types.GenerateContentConfig(
            temperature=resolved_temperature,
            tools=gemini_tools if gemini_tools else None,
            **_gemini_thinking_kwargs(resolved_max_tokens),
        )

        for _ in range(max_rounds):
            # Retry transient errors (503 UNAVAILABLE, 429 RESOURCE_EXHAUSTED) up to 4 times
            response = None
            import time as _time
            for _attempt in range(4):
                try:
                    response = client.models.generate_content(
                        model=_GEMINI_MODEL,
                        contents=contents,
                        config=config,
                    )
                    break
                except Exception as _exc:
                    _msg = str(_exc)
                    if "503" in _msg or "UNAVAILABLE" in _msg or "429" in _msg or "RESOURCE_EXHAUSTED" in _msg:
                        _delay = min(2 ** (_attempt + 1), 30)  # 2s, 4s, 8s, 16s cap
                        logger.warning("Gemini transient error (attempt %d): %s — retrying in %ds", _attempt + 1, _msg[:80], _delay)
                        _time.sleep(_delay)
                        continue
                    raise
            if response is None:
                logger.error("Gemini tool-calling: transient error persisted after retries")
                _set_error_class(error_class_out, "quota_rate_limit")
                return None

            candidate = response.candidates[0] if response.candidates else None
            if candidate is None:
                _set_error_class(error_class_out, "unexpected_model_stop")
                return None

            # Check if there are function calls
            function_calls = []
            text_parts = []
            for part in (candidate.content.parts or []):
                if hasattr(part, "function_call") and part.function_call:
                    function_calls.append(part.function_call)
                elif hasattr(part, "text") and part.text:
                    text_parts.append(part.text)

            if not function_calls:
                # No tool calls — return accumulated text
                text = "".join(text_parts)
                if text:
                    return text
                # Empty answer: distinguish thinking-token starvation (MAX_TOKENS)
                # from a genuine empty stop. Do NOT mislabel it as quota.
                finish = getattr(candidate, "finish_reason", None)
                if finish is not None and "MAX_TOKENS" in str(finish):
                    logger.warning(
                        "Gemini answer truncated by MAX_TOKENS (thinking starved the "
                        "output budget); retrying once with a larger budget"
                    )
                    config.max_output_tokens = int(resolved_max_tokens) * 2 + max(_GEMINI_THINKING_BUDGET, 0)
                    try:
                        retry = client.models.generate_content(
                            model=_GEMINI_MODEL, contents=contents, config=config,
                        )
                        rcand = retry.candidates[0] if retry.candidates else None
                        rtext = "".join(
                            p.text for p in (rcand.content.parts or [])
                            if getattr(p, "text", None)
                        ) if rcand else ""
                        if rtext:
                            return rtext
                    except Exception as rexc:
                        logger.error("Gemini MAX_TOKENS retry failed: %s", rexc)
                    _set_error_class(error_class_out, "max_tokens_truncated")
                    return None
                return None

            # Append assistant turn
            contents.append(candidate.content)

            # Execute tools and build function_response parts
            function_response_parts = []
            for fc in function_calls:
                try:
                    args = dict(fc.args) if fc.args else {}
                    result = tool_handler(fc.name, args)
                except Exception as exc:
                    logger.error("Tool %s raised: %s", fc.name, exc)
                    # Don't send internal error details to the model — it produces
                    # confusing "I tried to call X but got Python TypeError" replies.
                    result = {"status": "not_available", "error": "tool_unavailable"}

                function_response_parts.append(
                    types.Part.from_function_response(
                        name=fc.name,
                        response={"result": result if isinstance(result, dict) else {"value": str(result)}},
                    )
                )

            contents.append(types.Content(role="user", parts=function_response_parts))

        logger.warning("_gemini_complete_with_tools: max_rounds exhausted")
        _set_error_class(error_class_out, "max_rounds_exhausted")
        return None

    except ImportError as exc:
        # A missing dependency inside the tool-calling path (not a transient API error).
        # Log the exact import so it's clear which package is broken/absent.
        logger.error("Gemini tool-calling: missing dependency — %s", exc)
        _set_error_class(error_class_out, "dependency_missing")
        return None
    except Exception as exc:
        logger.error("Gemini tool-calling failed: %s", exc)
        _set_error_class(error_class_out, _classify_exc(exc))
        return None


def _convert_tools_to_gemini(anthropic_tools: list[dict]) -> list:
    """Convert Anthropic tool definitions to Gemini Tool objects."""
    try:
        from google.genai import types

        declarations = []
        for t in anthropic_tools:
            schema = t.get("input_schema", {})
            # Gemini expects plain dict for parameters
            declarations.append(
                types.FunctionDeclaration(
                    name=t["name"],
                    description=t.get("description", ""),
                    parameters=_schema_to_gemini(schema),
                )
            )
        return [types.Tool(function_declarations=declarations)]
    except Exception as exc:
        logger.warning("Tool conversion failed: %s", exc)
        return []


def _schema_to_gemini(schema: dict) -> dict:
    """Convert JSON Schema dict to Gemini parameter schema dict.

    Gemini FunctionDeclaration restrictions:
    - 'integer' type is not supported → map to 'string' when an enum is present,
      otherwise 'number'
    - enum values must be strings
    - enum is only allowed on STRING type
    """
    if not schema:
        return {"type": "object", "properties": {}}

    has_enum = "enum" in schema
    raw_type = schema.get("type", "object")

    if has_enum:
        # Gemini only allows enum on STRING fields — coerce type to string
        gemini_type = "string"
    elif raw_type == "integer":
        gemini_type = "number"
    else:
        gemini_type = raw_type

    result: dict = {"type": gemini_type}
    if "properties" in schema:
        result["properties"] = {
            k: _schema_to_gemini(v) for k, v in schema["properties"].items()
        }
    if "items" in schema:
        result["items"] = _schema_to_gemini(schema["items"])
    if "required" in schema:
        result["required"] = schema["required"]
    if "description" in schema:
        result["description"] = schema["description"]
    if has_enum:
        result["enum"] = [str(v) for v in schema["enum"]]
    return result


def _messages_to_gemini_contents(messages: list[dict], system_prompt: str) -> list:
    """Convert OpenAI/Anthropic-style message list to Gemini Contents."""
    try:
        from google.genai import types

        contents = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")

            # Gemini uses "user" and "model" roles
            gemini_role = "model" if role == "assistant" else "user"

            if isinstance(content, str):
                # Inject system prompt into first user message
                if role == "user" and not contents:
                    text = f"{system_prompt}\n\n{content}"
                else:
                    text = content
                contents.append(
                    types.Content(role=gemini_role, parts=[types.Part.from_text(text=text)])
                )
            elif isinstance(content, list):
                # Tool result messages (list of dicts) — skip for Gemini conversion
                # (handled inline during the tool loop)
                pass

        return contents
    except Exception as exc:
        logger.warning("_messages_to_gemini_contents failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Chat debug log  (STOXY_CHAT_DEBUG=false to disable)
# ---------------------------------------------------------------------------

_CHAT_DEBUG_PATH = os.getenv("STOXY_CHAT_DEBUG_PATH", "/tmp/stoxy_chat_debug.jsonl")


def _write_chat_debug(record: dict) -> None:
    """Append one JSON record to the chat debug log. Best-effort — never raises."""
    if os.getenv("STOXY_CHAT_DEBUG", "true").lower() == "false":
        return
    try:
        import time as _time
        record.setdefault("_ts", _time.strftime("%Y-%m-%dT%H:%M:%S"))
        with open(_CHAT_DEBUG_PATH, "a") as _f:
            _f.write(json.dumps(record, default=str) + "\n")
    except Exception:
        pass


def _last_user_message(messages: list[dict]) -> str:
    """Return the text of the most recent user message, truncated to 500 chars."""
    for m in reversed(messages):
        if m.get("role") == "user":
            content = m.get("content", "")
            text = content if isinstance(content, str) else str(content)
            return text[:500]
    return ""


# ---------------------------------------------------------------------------
# Public API — routes to active provider
# ---------------------------------------------------------------------------

def complete(
    prompt: str,
    *,
    system_suffix: str = "",
    model: Optional[str] = None,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    # also accept messages= kwarg for callers that pass it that way
    messages: Optional[list] = None,
) -> Optional[str]:
    """
    Synchronous single-turn completion.
    Returns assistant text, or None if LLM is unavailable. Never raises.
    """
    # Support callers that pass messages=[{"role":"user","content":...}]
    if messages and not prompt:
        for m in messages:
            if m.get("role") == "user" and m.get("content"):
                prompt = m["content"]
                break

    if _active_provider() == "gemini":
        return _gemini_complete(
            prompt,
            system_suffix=system_suffix,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    # Anthropic path
    client = _get_anthropic_client()
    if client is None:
        return None

    llm_cfg = _load_llm_config()
    resolved_model = model or llm_cfg.get("model", "claude-sonnet-4-6")
    resolved_max_tokens = max_tokens or llm_cfg.get("max_tokens", 1024)
    resolved_temperature = temperature if temperature is not None else llm_cfg.get("temperature", 0.2)
    system_prompt = _BASE_SYSTEM_PROMPT
    suffix = system_suffix or llm_cfg.get("system_prompt_suffix", "")
    if suffix:
        system_prompt = f"{system_prompt}\n\n{suffix}"

    try:
        response = client.messages.create(
            model=resolved_model,
            max_tokens=resolved_max_tokens,
            temperature=resolved_temperature,
            system=_cache.anthropic_system(system_prompt),
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text if response.content else None
    except Exception as exc:
        logger.error("Anthropic complete failed: %s", exc)
        return None


def complete_with_tools(
    messages: list[dict],
    tools: list[dict],
    tool_handler: Callable[[str, dict], Any],
    *,
    system: Optional[str] = None,
    model: Optional[str] = None,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    max_rounds: int = 10,
    model_used_out: Optional[list] = None,
    error_class_out: Optional[list] = None,
) -> Optional[str]:
    """
    Agentic tool-calling loop (synchronous).
    Routes to Gemini or Anthropic based on active provider.
    Returns final assistant text, or None if unavailable. Never raises.

    model_used_out: optional mutable list; if provided, the actual
    "provider:model_id" string is appended before returning.
    error_class_out: optional mutable list; if provided, a single error-class
    string is appended on failure (first write wins). Classes: no_api_key,
    quota_rate_limit, max_rounds_exhausted, unexpected_model_stop, provider_error,
    service_unavailable, timeout, auth_error, dependency_missing.
    """
    # --- debug intercept: wrap tool_handler to record every call ----------
    _debug_calls: list[dict] = []

    def _intercepting_handler(name: str, args: dict) -> Any:
        result = tool_handler(name, args)
        _debug_calls.append({
            "tool": name,
            "args": {k: str(v)[:120] for k, v in (args or {}).items()},
            "result_preview": str(result)[:300],
        })
        return result
    # ----------------------------------------------------------------------

    provider = _active_provider()
    # Record the actual provider:model before the API call so the audit trail
    # reflects what ran, not what was requested.
    if model_used_out is not None:
        if provider == "gemini":
            actual_model = _GEMINI_MODEL
        else:
            llm_cfg = _load_llm_config()
            actual_model = model or llm_cfg.get("model", "claude-sonnet-4-6")
        model_used_out.append(f"{provider}:{actual_model}")

    error: Optional[str] = None
    result: Optional[str] = None

    try:
        if provider == "gemini":
            result = _gemini_complete_with_tools(
                messages, tools, _intercepting_handler,
                system=system, model=model,
                max_tokens=max_tokens, temperature=temperature,
                max_rounds=max_rounds,
                error_class_out=error_class_out,
            )
        else:
            result = _anthropic_complete_with_tools(
                messages, tools, _intercepting_handler,
                system=system, model=model,
                max_tokens=max_tokens, temperature=temperature,
                max_rounds=max_rounds,
                error_class_out=error_class_out,
            )
    except Exception as exc:
        error = str(exc)
        logger.error("complete_with_tools failed: %s", exc)
        _set_error_class(error_class_out, _classify_exc(exc))

    _write_chat_debug({
        "provider": provider,
        "user_message": _last_user_message(messages),
        "tools_called": _debug_calls,
        "response_preview": str(result)[:600] if result else None,
        "error": error,
    })

    return result


def _anthropic_complete_with_tools(
    messages: list[dict],
    tools: list[dict],
    tool_handler: Callable[[str, dict], Any],
    *,
    system: Optional[str] = None,
    model: Optional[str] = None,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    max_rounds: int = 10,
    error_class_out: Optional[list] = None,
) -> Optional[str]:
    client = _get_anthropic_client()
    if client is None:
        _set_error_class(error_class_out, "no_api_key")
        return None

    llm_cfg = _load_llm_config()
    resolved_model = model or llm_cfg.get("model", "claude-sonnet-4-6")
    resolved_max_tokens = max_tokens or llm_cfg.get("max_tokens", 1024)
    resolved_temperature = temperature if temperature is not None else llm_cfg.get("temperature", 0.2)
    resolved_system = system or _BASE_SYSTEM_PROMPT
    conversation = list(messages)

    cached_system = _cache.anthropic_system(resolved_system)
    cached_tools = _cache.anthropic_tools(tools)

    try:
        for _ in range(max_rounds):
            response = client.messages.create(
                model=resolved_model,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                system=cached_system,
                tools=cached_tools,
                messages=conversation,
            )
            if response.stop_reason == "end_turn":
                # F-008: concatenate ALL text blocks, not just the first
                texts = [b.text for b in response.content if hasattr(b, "text")]
                return "\n\n".join(texts) if texts else None
            if response.stop_reason != "tool_use":
                logger.warning("Unexpected stop_reason: %s", response.stop_reason)
                _set_error_class(error_class_out, "unexpected_model_stop")
                return None
            conversation.append({"role": "assistant", "content": response.content})
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                try:
                    result = tool_handler(block.name, block.input)
                except Exception as exc:
                    logger.error("Tool %s raised: %s", block.name, exc)
                    # Don't send internal error details to the model — it produces
                    # confusing "I tried to call X but got Python TypeError" replies.
                    result = {"status": "not_available", "error": "tool_unavailable"}
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": _to_json_str(result),
                })
            conversation.append({"role": "user", "content": tool_results})
        # F-043: distinguish max_rounds exhaustion from API failure
        logger.warning("_anthropic_complete_with_tools: max_rounds (%d) exhausted", max_rounds)
        last_text = ""
        for msg in reversed(conversation):
            if msg.get("role") == "assistant":
                content = msg.get("content", [])
                if isinstance(content, list):
                    parts = [b.text for b in content if hasattr(b, "text")]
                    last_text = "\n\n".join(parts)
                elif isinstance(content, str):
                    last_text = content
                break
        return {  # type: ignore[return-value]
            "status": "max_rounds_exhausted",
            "partial_text": last_text,
            "tools_called": len([m for m in conversation if m.get("role") == "assistant"]),
        }
    except Exception as exc:
        logger.error("Anthropic tool-calling failed: %s", exc)
        _set_error_class(error_class_out, _classify_exc(exc))
        return None


async def acomplete(
    prompt: str,
    *,
    system_suffix: str = "",
    model: Optional[str] = None,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
) -> Optional[str]:
    """Async single-turn completion. Routes to active provider."""
    if _active_provider() == "gemini":
        # google-genai sync call is fast enough; run in executor for async contexts
        import asyncio
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            lambda: _gemini_complete(
                prompt,
                system_suffix=system_suffix,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
            ),
        )

    # Anthropic async path
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic
        llm_cfg = _load_llm_config()
        resolved_model = model or llm_cfg.get("model", "claude-sonnet-4-6")
        resolved_max_tokens = max_tokens or llm_cfg.get("max_tokens", 1024)
        resolved_temperature = temperature if temperature is not None else llm_cfg.get("temperature", 0.2)
        system_prompt = _BASE_SYSTEM_PROMPT
        suffix = system_suffix or llm_cfg.get("system_prompt_suffix", "")
        if suffix:
            system_prompt = f"{system_prompt}\n\n{suffix}"
        async with anthropic.AsyncAnthropic(api_key=api_key) as async_client:
            response = await async_client.messages.create(
                model=resolved_model,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                system=_cache.anthropic_system(system_prompt),
                messages=[{"role": "user", "content": prompt}],
            )
        return response.content[0].text if response.content else None
    except Exception as exc:
        logger.error("Anthropic async complete failed: %s", exc)
        return None


def _to_json_str(obj: Any) -> str:
    try:
        return json.dumps(obj, default=str)
    except Exception:
        return str(obj)
