"""M-a — personal behavioral context must not bleed into generic questions.

Bug (QA aggressive retest 2026-06-17): a generic educational question
("SIP vs lumpsum?") opened with "considering your behavioral pattern of
'oversizing'…". The behavioral model is only useful when the user asks about
their OWN trading behavior (Y19 "biggest driver of losses" used it correctly);
it must never be injected into a how-does-X-work question.

Root cause: behavioral context only reaches an answer if the LLM calls
`get_behavioral_model`, and (a) the tool description actively invited broad use
("contextualise a user's decision") with no exclusion for generic questions, and
(b) the system prompt had no scoping rule at all.

The discriminator between "SIP vs lumpsum" (impersonal) and "what drives my
losses" (personal) is semantic, so a deterministic output filter would regress
the good Y19 behaviour. The durable fix is therefore at the prompt + tool-contract
layer; these contract tests lock those rules in so a refactor cannot silently
drop them.
"""

from __future__ import annotations

import pytest

from services.assistant import orchestrator as orch
from services.llm.tool_catalog import TOOL_DEFINITIONS

pytestmark = [pytest.mark.contract, pytest.mark.llm_safety]


def _behavioral_tool_description() -> str:
    for t in TOOL_DEFINITIONS:
        if t["name"] == "get_behavioral_model":
            return t["description"].lower()
    raise AssertionError("get_behavioral_model tool not found in TOOL_DEFINITIONS")


# --- 1. The system prompt scopes behavioral context to personal questions -----

def test_system_prompt_scopes_behavioral_context():
    p = orch._CHAT_SYSTEM_PROMPT_V2.lower()
    assert "behavioral" in p, "system prompt must address the behavioral model"
    # It must name the exclusion: generic / educational questions.
    assert "generic" in p or "educational" in p
    # It must mention the behavioral tool by name so the rule is unambiguous.
    assert "get_behavioral_model" in p


# --- 2. The tool description tells the LLM NOT to call it for generic Qs ------

def test_behavioral_tool_description_excludes_generic_questions():
    desc = _behavioral_tool_description()
    # The description must contain an explicit "do not call for generic" exclusion.
    assert "do not call" in desc or "only call" in desc
    assert "generic" in desc or "educational" in desc


# --- 3. The scoping language ties usage to the user's OWN behavior ------------

def test_scoping_is_about_users_own_behavior():
    p = orch._CHAT_SYSTEM_PROMPT_V2.lower()
    # Must tie the behavioral model to the user's OWN behavior, not just any "own".
    assert "own trading" in p or "their own" in p or "user's own" in p
