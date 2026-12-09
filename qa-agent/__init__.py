"""Stoxy QA agent (hyphenated directory; not directly importable).

This directory has a hyphen in its name and therefore cannot be imported
as ``qa-agent`` in Python (identifiers can't contain hyphens). The
canonical import path is ``qa_agent`` (underscore), provided by the
sibling ``qa_agent/`` shim package at the repository root, which:

1. Inserts this directory on ``sys.path`` so ``fakes.*`` is importable.
2. Aliases each ``fakes.*`` submodule into ``sys.modules`` under the
   dotted ``qa_agent.fakes.*`` name documented in the QA dispatch.

Tests should import as::

    from qa_agent.fakes.fake_supabase_jwks import JWKSServer, sign_jwt
    from qa_agent.fakes.fake_kite_server import make_fake_kite_app

Direct ``import qa-agent`` is not, and cannot be, supported.
"""
