"""Central pytest fixtures + marker registration for the Stoxy QA suite.

Stage 3.2-A foundation. The marker registry and DB fixture come from Stage
3.1; this revision fleshes out the JWT/JWKS, time, recorded-external,
LLM-cassette, and provider-degradation fixtures.

All fixtures are OPT-IN (no ``autouse=True``) so the existing pytest baseline
keeps passing untouched. New tests under ``tests/invariants/``,
``tests/money/``, ``tests/broker/``, etc. consume these fixtures by name;
existing files under ``tests/test_*.py`` are not affected.

Per Decision D-3: VAULT_DEV_KEY is randomly generated per test run.
Per Decision D-1: ES256 keypair + JWKS mock for auth fixtures.
Per Decision D-4: 5 fixture symbols (RELIANCE / TCS / HDFCBANK / ICICIBANK / ZOMATO).

NOTE on package import shim
---------------------------
The ``qa-agent/`` directory is hyphenated and therefore unimportable as a
Python package by name. Two paths are wired so callers can write the natural
``from qa_agent.fakes.fake_supabase_jwks import ...`` form:
  1. The ``qa_agent/`` package at repo root (with underscore) re-exports
     and aliases the hyphenated submodules into ``sys.modules``.
  2. ``qa-agent/`` itself is appended to ``sys.path`` here so the modules
     are also importable as top-level ``fakes.fake_supabase_jwks``.

Both forms work. Existing tests continue using neither.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import sqlite3
import sys
import uuid
import warnings
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TMP_DB_DIR = REPO_ROOT / "tests" / ".tmp"
FIXTURE_EXTERNAL_DIR = REPO_ROOT / "tests" / "fixtures" / "external"
CASSETTE_DIR = REPO_ROOT / "qa-agent" / "cassettes" / "llm"

# ---------------------------------------------------------------------------
# Import shim: make the hyphenated ``qa-agent/`` directory importable.
# Both ``qa_agent.fakes.*`` (via the qa_agent package) and ``fakes.*`` (via
# this sys.path insert) are valid import paths after these two operations.
# ---------------------------------------------------------------------------
_QA_HYPHEN_DIR = REPO_ROOT / "qa-agent"
if str(_QA_HYPHEN_DIR) not in sys.path:
    sys.path.insert(0, str(_QA_HYPHEN_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


# ---------------------------------------------------------------------------
# Marker registry — keep in sync with qa-agent/runner.py
# ---------------------------------------------------------------------------

_MARKERS: tuple[tuple[str, str], ...] = (
    ("live", "Test makes a live external network call (skipped by default; opt-in with --run-live)."),
    ("requires_redis", "Test requires a localhost Redis; skipped if unavailable."),
    ("nightly", "Heavy / long-running test; runs only in `qa nightly` mode."),
    ("slow", "Slower test (>5s); excluded from `qa pre-commit`."),
    ("invariant", "Invariant / governance / safety-floor test (CRITICAL on failure)."),
    ("unit", "Pure unit test on a service/helper (no FastAPI, no DB)."),
    ("money", "Money-math property test (paisa-exact, hypothesis-driven)."),
    ("broker", "Broker integration test (uses fake Kite server, never live)."),
    ("llm_safety", "Output-guard / orchestrator / safety boundary test."),
    ("integration", "FastAPI router + DB + JWT + fakes integration test."),
    ("contract", "Pydantic response-schema contract test against dashboard-ui consumers."),
    ("e2e", "Full end-to-end test (Playwright, dashboard-ui)."),
    ("requires_generated_data", "Needs the generated ML dataset (stocks/outputs/); auto-skipped on a clean clone."),
)


def pytest_configure(config: "pytest.Config") -> None:
    """Register all custom markers so `-m` selectors and strict-markers work."""
    for name, description in _MARKERS:
        config.addinivalue_line("markers", f"{name}: {description}")


def pytest_collection_modifyitems(config: "pytest.Config", items: list[pytest.Item]) -> None:
    """Skip @pytest.mark.live tests unless STOXY_QA_RUN_LIVE=1.

    The CLI flag (`--run-live`) lands in Stage 3.2-D; until then we gate on
    an env var so the existing baseline behaves identically.
    """
    if os.environ.get("STOXY_QA_RUN_LIVE") == "1":
        return
    skip_live = pytest.mark.skip(reason="live network calls disabled by default")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)


# ---------------------------------------------------------------------------
# DB fixture — per-test temp SQLite with migrations 0001-0006, 0008-0016
# applied (intentional 0007 gap per R-12). Stage 3.2-B monkeypatches every
# module that imports `storage/stoxy.db` to point at the temp path.
# ---------------------------------------------------------------------------

@pytest.fixture
def temp_db(tmp_path_factory: pytest.TempPathFactory, worker_id: str = "main") -> Iterator[Path]:
    """Per-test isolated SQLite DB with all migrations applied.

    Returns the path to a freshly-migrated DB under tests/.tmp/. The runner
    is idempotent (verified) and tolerates the intentional 0007 gap (R-12).
    Stage 3.2-B expands this fixture to monkeypatch every storage entry-point
    so application modules see the temp DB instead of storage/stoxy.db.
    """
    TMP_DB_DIR.mkdir(parents=True, exist_ok=True)
    db_path = TMP_DB_DIR / f"test_{worker_id}_{uuid.uuid4().hex}.db"

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from storage.migrations.runner import run_migrations  # local import keeps conftest cheap
    run_migrations(db_path)

    yield db_path

    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            try:
                candidate.unlink()
            except OSError:
                pass


@pytest.fixture(scope="session", autouse=False)
def assert_real_db_untouched() -> Iterator[None]:
    """Stage 3.2-B: assert real storage/stoxy.db mtime is unchanged.

    Wired as ``autouse=False`` so the existing baseline can never be affected.
    Stage 3.2-B flips this autouse=True once every test has been migrated
    onto ``temp_db``.
    """
    real_db = REPO_ROOT / "storage" / "stoxy.db"
    pre_mtime = real_db.stat().st_mtime_ns if real_db.exists() else None
    yield
    if pre_mtime is not None and real_db.exists():
        assert real_db.stat().st_mtime_ns == pre_mtime, (
            "INV-DB-004 violated: storage/stoxy.db mtime changed during test run. "
            "Some test wrote to the real DB instead of a temp_db."
        )


# ---------------------------------------------------------------------------
# JWT / JWKS fixtures (D-1) — local ES256 keypair + helpers.
# Implementation in qa-agent/fakes/fake_supabase_jwks.py.
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def es256_keypair():
    """Session-scoped ES256 keypair handle exposed via the fake JWKS module.

    Returns the :class:`ES256Keypair` class so callers can pull the private
    PEM, public PEM, or JWK on demand. The private key never touches disk.
    """
    from qa_agent.fakes.fake_supabase_jwks import ES256Keypair
    # Force lazy generation so `kid` and `public_jwk` are stable for the session.
    ES256Keypair._get()
    return ES256Keypair


@pytest.fixture(scope="session")
def fake_jwks_server(es256_keypair):
    """Session-scoped fake Supabase JWKS server (httpx ASGI mounted).

    Stage 3.2-A: returns the :class:`JWKSServer` instance.
    Stage 3.2-B will patch ``services.auth.middleware._fetch_jwks`` to read
    from this app — that patch must reference the exact symbol; if it drifts,
    the test that uses ``fake_jwks_server`` is what catches it.

    Sets SUPABASE_URL to a test sentinel so the middleware activates the
    JWKS path (rather than HS256 fallback) when consumers monkeypatch
    SUPABASE_JWT_SECRET away from the dev-bypass placeholders.
    """
    from qa_agent.fakes.fake_supabase_jwks import JWKSServer
    os.environ.setdefault("SUPABASE_URL", "http://stoxy-qa-fake-jwks.test")
    server = JWKSServer()
    yield server


@pytest.fixture
def valid_jwt(es256_keypair) -> Callable[..., str]:
    """Factory: ``valid_jwt(tier='pro', sub='user-abc', extra={...})`` -> JWT.

    Signs an ES256 JWT with the cached keypair. Default expiry is +1 h.
    """
    from qa_agent.fakes.fake_supabase_jwks import make_claims, sign_jwt

    def _make(tier: str = "free", sub: str = "test-user", *, expires_in_seconds: int = 3600,
              extra: Optional[Dict[str, Any]] = None) -> str:
        claims = make_claims(user_id=sub, tier=tier, extra=extra)
        return sign_jwt(claims, expires_in_seconds=expires_in_seconds)

    return _make


@pytest.fixture
def expired_jwt(es256_keypair) -> str:
    """A bearer token whose ``exp`` is 60 s in the past."""
    from qa_agent.fakes.fake_supabase_jwks import make_claims, sign_jwt
    import time as _time
    claims = make_claims(user_id="expired-user", tier="pro")
    # Manually set exp to -60s and force sign_jwt not to override it.
    claims["iat"] = int(_time.time()) - 120
    claims["exp"] = int(_time.time()) - 60
    return sign_jwt(claims, expires_in_seconds=None)


@pytest.fixture
def malformed_jwt() -> str:
    """A non-JWT string (no setup required)."""
    return "this.is.not-a-real-jwt"


@pytest.fixture
def valid_jwt_for_other_user(es256_keypair) -> str:
    """A valid JWT for a different ``sub`` — used in cross-user authz tests."""
    from qa_agent.fakes.fake_supabase_jwks import make_claims, sign_jwt
    claims = make_claims(user_id="other-user-xyz", tier="pro")
    return sign_jwt(claims)


@pytest.fixture
def dev_bypass_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Set SUPABASE_JWT_SECRET to a placeholder so middleware dev-bypass fires.

    Per INV-AUTH-002 + middleware.py:62 _DEV_PLACEHOLDER_SECRETS:
        {"", "your-jwt-secret", "placeholder"}
    """
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "your-jwt-secret")
    yield


# ---------------------------------------------------------------------------
# Vault fixture (D-3) — random 64-char hex per test run.
# ---------------------------------------------------------------------------

@pytest.fixture
def vault_dev_key(monkeypatch: pytest.MonkeyPatch) -> str:
    """Random 64-hex-char VAULT_DEV_KEY for the duration of the test.

    Decision D-3: hardcoded test keys are forbidden — every run uses a
    fresh random key. The bytes-not-equal-plaintext assertion (INV-BROKER-001)
    is enforced inside each broker test that consumes this fixture.
    """
    key = secrets.token_hex(32)
    monkeypatch.setenv("VAULT_DEV_KEY", key)
    return key


# ---------------------------------------------------------------------------
# Time fixture — freezegun helper with sensible defaults.
# ---------------------------------------------------------------------------

@pytest.fixture
def freeze_time():
    """Factory: ``freeze_time(when?)`` -> context-manager from ``freezegun``.

    Default freeze instant is the next NSE-open IST (2026-05-28 10:00 +05:30).
    Accepts an ISO string or a ``datetime`` instance.
    """
    from freezegun import freeze_time as _freeze

    def _factory(when: Any = None):
        return _freeze(when) if when is not None else _freeze("2026-05-28T10:00:00+05:30")

    return _factory


# ---------------------------------------------------------------------------
# External-API fixtures — load from tests/fixtures/external/<provider>.json
# if present; emit a warning otherwise so Stage 3.2-B knows what to record.
# ---------------------------------------------------------------------------

def _load_external_cassette(provider: str) -> Dict[str, Any]:
    """Load ``tests/fixtures/external/<provider>.json`` if present.

    Returns the parsed dict or an empty dict + pytest warning if the file
    is missing — Stage 3.2-B will land the recorded cassettes.
    """
    path = FIXTURE_EXTERNAL_DIR / f"{provider}.json"
    if not path.exists():
        warnings.warn(
            f"External cassette missing: {path.relative_to(REPO_ROOT)} "
            f"(Stage 3.2-B should record this for {provider} tests).",
            stacklevel=2,
        )
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        warnings.warn(
            f"External cassette malformed: {path.relative_to(REPO_ROOT)} ({exc})",
            stacklevel=2,
        )
        return {}


@pytest.fixture
def recorded_yfinance() -> Dict[str, Any]:
    """Recorded yfinance fixture payload (tests/fixtures/external/yfinance.json)."""
    return _load_external_cassette("yfinance")


@pytest.fixture
def recorded_finnhub() -> Dict[str, Any]:
    """Recorded Finnhub fixture payload (tests/fixtures/external/finnhub.json)."""
    return _load_external_cassette("finnhub")


@pytest.fixture
def recorded_nse() -> Dict[str, Any]:
    """Recorded NSE API (FII/DII + corp actions) fixture payload."""
    return _load_external_cassette("nse")


@pytest.fixture
def recorded_screener() -> Dict[str, Any]:
    """Recorded Screener.in scraper fixture payload."""
    return _load_external_cassette("screener")


# ---------------------------------------------------------------------------
# Recorded-LLM cassette fixture (Anthropic / Gemini).
# ---------------------------------------------------------------------------

@pytest.fixture
def llm_cassette() -> Callable[[str], Optional[Dict[str, Any]]]:
    """Factory: ``llm_cassette('digest-happy-path')`` -> cassette dict or None.

    Looks under ``qa-agent/cassettes/llm/<name>.json`` (or ``<name>/`` for
    multi-turn replays). Emits a pytest warning when a cassette is absent so
    Stage 3.2-B knows what to record. NEVER makes a live LLM call.
    """
    def _factory(name: str) -> Optional[Dict[str, Any]]:
        single = CASSETTE_DIR / f"{name}.json"
        directory = CASSETTE_DIR / name
        if single.exists():
            try:
                return json.loads(single.read_text())
            except json.JSONDecodeError as exc:  # pragma: no cover - defensive
                warnings.warn(f"LLM cassette malformed: {single} ({exc})", stacklevel=2)
                return None
        if directory.is_dir():
            return {p.stem: json.loads(p.read_text()) for p in sorted(directory.glob("*.json"))}
        warnings.warn(
            f"LLM cassette missing: {single.relative_to(REPO_ROOT)} "
            f"(Stage 3.2-B should record this for the test that requested it).",
            stacklevel=2,
        )
        return None
    return _factory


@pytest.fixture
def claude_provider_none(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Patch ``services.llm.claude_provider`` ``complete``/``acomplete`` to return None.

    Exercises the INV-LLM-006 graceful-degradation path. Local import keeps
    this fixture cheap when not consumed by a given test.
    """
    try:
        from services.llm import claude_provider as _provider
    except Exception as exc:  # pragma: no cover - defensive
        pytest.skip(f"claude_provider import failed: {exc}")
        return

    async def _acomplete_none(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    def _complete_none(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    for fname in ("complete", "acomplete", "complete_with_tools"):
        if hasattr(_provider, fname):
            monkeypatch.setattr(_provider, fname,
                                _acomplete_none if fname.startswith("a") else _complete_none,
                                raising=False)
    yield


# ---------------------------------------------------------------------------
# Redis fixture — default in-process fallback (R-2). Live Redis is opt-in.
# ---------------------------------------------------------------------------

@pytest.fixture
def requires_redis():
    """Skip the test if a localhost Redis isn't reachable.

    Used by tests marked ``@pytest.mark.requires_redis``. The default test
    posture exercises the in-process CSRF dict fallback (R-2); only the
    Redis-required path needs this fixture.
    """
    try:
        import redis  # type: ignore
    except ImportError:
        pytest.skip("redis client not installed; skipping requires_redis test")
    try:
        client = redis.Redis(host="127.0.0.1", port=6379, socket_connect_timeout=0.25)
        client.ping()
    except Exception:
        pytest.skip("no localhost Redis reachable; skipping requires_redis test")
    return client


# ---------------------------------------------------------------------------
# Test session cleanup helper — wipe tests/.tmp if it leaks.
# Opt-in only (autouse=False); existing baseline does not touch this dir.
# ---------------------------------------------------------------------------

def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Best-effort cleanup of any tests/.tmp leftovers."""
    if not TMP_DB_DIR.exists():
        return
    for child in TMP_DB_DIR.glob("test_*"):
        try:
            if child.is_file():
                child.unlink()
            else:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            pass

# ---------------------------------------------------------------------------
# Auto-skip tests that need the generated ML dataset.
#
# The feature/fundamentals parquets under stocks/outputs/ are build products of
# the ingestion + feature pipelines (gigabytes, machine-specific), so they are
# not in git. Tests that assert against the REAL dataset — as opposed to the
# committed fixtures in tests/fixtures/ — are skipped when it is absent, so a
# clean clone reports an honest "skipped", never a spurious failure.
# ---------------------------------------------------------------------------

_GENERATED_FEATURES_DIR = REPO_ROOT / "stocks" / "outputs" / "features"


def _generated_dataset_present() -> bool:
    """True when the real feature parquets have been built locally."""
    try:
        return any(_GENERATED_FEATURES_DIR.glob("*_features.parquet"))
    except OSError:
        return False


def pytest_collection_modifyitems(config: pytest.Config, items: list) -> None:
    """Skip `requires_generated_data` tests unless the dataset exists on disk."""
    if _generated_dataset_present():
        return
    skip = pytest.mark.skip(
        reason="needs the generated ML dataset (stocks/outputs/features/). "
               "Build it with: python -m pipelines.training_stocks_pipeline"
    )
    for item in items:
        if "requires_generated_data" in item.keywords:
            item.add_marker(skip)
