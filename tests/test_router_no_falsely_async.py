"""Concurrency invariant — no API route handler may be 'falsely async'.

A handler declared `async def` that contains no `await` (nor `async for`/`async with`)
runs its blocking I/O (DB, parquet, LLM, broker HTTP) directly on the event loop.
Under single-process uvicorn that serializes EVERY concurrent request behind the slow
one — the head-of-line stall observed in the 2026-06-25 benchmark (one hung /strategies
+ /chat blocked all requests). Blocking handlers must be plain `def` so Starlette runs
them in its threadpool, where one slow call no longer freezes the loop.

This meta-test scans every router and fails on any falsely-async route handler.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit]

_ROUTERS_DIR = Path(__file__).parent.parent / "api" / "routers"
_HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options"}


def _is_route_decorator(dec: ast.expr) -> bool:
    """True if decorator looks like @router.get(...) / @app.post(...) etc."""
    target = dec.func if isinstance(dec, ast.Call) else dec
    return isinstance(target, ast.Attribute) and target.attr in _HTTP_METHODS


def _has_await(node: ast.AsyncFunctionDef) -> bool:
    """True if the function body genuinely needs to be async."""
    for child in ast.walk(node):
        if isinstance(child, (ast.Await, ast.AsyncFor, ast.AsyncWith)):
            return True
    return False


def _falsely_async_handlers() -> list[str]:
    offenders: list[str] = []
    for path in sorted(_ROUTERS_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            if not any(_is_route_decorator(d) for d in node.decorator_list):
                continue
            if not _has_await(node):
                offenders.append(f"{path.name}::{node.name}")
    return offenders


def test_no_falsely_async_route_handlers():
    offenders = _falsely_async_handlers()
    assert offenders == [], (
        "These route handlers are `async def` with no await — they block the event "
        "loop on blocking I/O and serialize all concurrent requests. Make them `def`:\n"
        + "\n".join(offenders)
    )
