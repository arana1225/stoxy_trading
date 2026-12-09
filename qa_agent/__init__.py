"""Importable shim for the hyphenated ``qa-agent/`` directory.

Python doesn't allow ``import qa-agent`` (hyphen is invalid in identifiers),
so this package re-exports the contents of ``qa-agent/`` under the
canonical ``qa_agent`` namespace promised by the QA agent dispatch.

Mechanism
---------
1. Insert the hyphenated directory onto ``sys.path`` so ``fakes``,
   ``fakes.fake_supabase_jwks`` etc. become importable as top-level
   modules.
2. Eagerly import the public submodules and alias them into
   ``sys.modules`` under the dotted ``qa_agent.<sub>`` path so callers
   can write the natural ``from qa_agent.fakes.fake_supabase_jwks
   import ...`` form documented in the dispatch.

This shim is the only acceptable workaround per the dispatch's
"do NOT rename the directory" rule. Single-source: real code lives
in ``qa-agent/``; this package contains zero behavior of its own.
"""

from __future__ import annotations

import sys
from pathlib import Path

_HYPHEN_DIR = Path(__file__).resolve().parent.parent / "qa-agent"
if str(_HYPHEN_DIR) not in sys.path:
    sys.path.insert(0, str(_HYPHEN_DIR))

# Eagerly import + alias submodules so ``qa_agent.fakes.*`` resolves.
import fakes as _fakes  # noqa: E402
import fakes.fake_supabase_jwks as _fake_jwks  # noqa: E402
import fakes.fake_kite_server as _fake_kite  # noqa: E402

sys.modules["qa_agent.fakes"] = _fakes
sys.modules["qa_agent.fakes.fake_supabase_jwks"] = _fake_jwks
sys.modules["qa_agent.fakes.fake_kite_server"] = _fake_kite

fakes = _fakes  # re-export for ``from qa_agent import fakes``

__all__ = ["fakes"]
