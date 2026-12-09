"""
Supabase JWT middleware for FastAPI.

Verifies the Authorization: Bearer <jwt> header on every request.
Sets request.state.user (a UserClaims dataclass) when valid.
Returns 401 on missing/invalid tokens.

Supabase issues ES256 (ECDSA P-256) JWTs signed with a rotating key pair.
Verification uses the JWKS endpoint at <SUPABASE_URL>/auth/v1/.well-known/jwks.json.
HS256 is supported as a fallback for non-Supabase environments.

Unprotected paths (health checks, webhooks, root) bypass verification.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from core.config import load_auth_config

logger = logging.getLogger(__name__)

# Paths that skip JWT verification entirely.
_UNPROTECTED_PREFIXES = (
    "/webhooks/",
    "/docs",
    "/openapi.json",
    "/redoc",
)
_UNPROTECTED_EXACT = {
    "/",
    "/health",
    # Liveness probe — must answer before any credential is configured.
    "/health/live",
    # Public marketing home — news-driven 'Try Asking' suggestions, no user data.
    "/suggestions",
    # OAuth callbacks are browser redirects from brokers — no JWT header present.
    # User identity is verified via CSRF state stored in the connect flow.
    "/broker/zerodha/callback",
    "/broker/upstox/callback",
}


@dataclass
class UserClaims:
    id: str
    email: Optional[str]
    role: Optional[str]
    tier: str = "free"  # "free" | "pro" | "pro+" — from app_metadata.tier


def _is_unprotected(path: str) -> bool:
    if path in _UNPROTECTED_EXACT:
        return True
    return any(path.startswith(p) for p in _UNPROTECTED_PREFIXES)


_DEV_PLACEHOLDER_SECRETS = {"", "your-jwt-secret", "placeholder"}


def _resolve_tier(claim_tier: str) -> str:
    """Return effective tier, upgrading to pro+ when beta-open is set."""
    from core.config import is_beta_open
    if is_beta_open():
        return "pro+"
    return claim_tier


_DEV_USER = UserClaims(
    id="dev-user-local",
    email="dev@stoxy.local",
    role="authenticated",
    tier="pro",
)

# JWKS cache — refreshed every 24 h
_jwks_cache: Optional[Dict[str, Any]] = None
_jwks_fetched_at: float = 0.0
_jwks_lock = threading.Lock()
_JWKS_TTL = 86400  # 24 hours


def _fetch_jwks(supabase_url: str) -> Optional[Dict[str, Any]]:
    """Fetch and cache the Supabase JWKS public keys."""
    global _jwks_cache, _jwks_fetched_at
    now = time.time()
    with _jwks_lock:
        if _jwks_cache is not None and (now - _jwks_fetched_at) < _JWKS_TTL:
            return _jwks_cache
        try:
            import urllib.request
            url = f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
            with urllib.request.urlopen(url, timeout=5) as resp:
                import json
                data = json.loads(resp.read())
            _jwks_cache = data
            _jwks_fetched_at = now
            logger.debug("JWKS refreshed from %s (%d keys)", url, len(data.get("keys", [])))
            return data
        except Exception as exc:
            logger.warning("Failed to fetch JWKS from %s: %s", supabase_url, exc)
            return _jwks_cache  # return stale cache if available


class SupabaseJWTMiddleware(BaseHTTPMiddleware):
    """Verify Supabase-issued JWTs and populate request.state.user.

    Supports ES256 (Supabase default, JWKS-verified) and HS256 (legacy/fallback).

    Dev bypass: when SUPABASE_JWT_SECRET is blank or a placeholder value,
    all requests are accepted with a synthetic dev UserClaims (tier=pro).
    This lets the backend be used locally without a real Supabase project.
    Set a real secret before deploying to production.
    """

    def __init__(self, app, jwt_secret: str) -> None:
        super().__init__(app)
        self._secret = jwt_secret
        self._dev_mode = jwt_secret.strip() in _DEV_PLACEHOLDER_SECRETS

        # Supabase URL for JWKS lookup
        self._supabase_url = os.getenv("SUPABASE_URL", "").strip()

        if self._dev_mode:
            logger.warning(
                "SupabaseJWTMiddleware: SUPABASE_JWT_SECRET is a placeholder — "
                "running in DEV BYPASS mode. All requests accepted as dev-user-local (tier=pro). "
                "Set a real secret before deploying to production."
            )
        elif self._supabase_url:
            # Pre-warm the JWKS cache on startup
            _fetch_jwks(self._supabase_url)
            logger.info("SupabaseJWTMiddleware: ES256 JWKS mode active (url=%s)", self._supabase_url)
        else:
            logger.info("SupabaseJWTMiddleware: HS256 mode active (no SUPABASE_URL set)")

    async def dispatch(self, request: Request, call_next):
        if _is_unprotected(request.url.path):
            return await call_next(request)

        # Dev bypass — inject synthetic user so all routes work without Supabase
        if self._dev_mode:
            dev_user = UserClaims(
                id=_DEV_USER.id,
                email=_DEV_USER.email,
                role=_DEV_USER.role,
                tier=_resolve_tier(_DEV_USER.tier),
            )
            request.state.user = dev_user
            return await call_next(request)

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return _unauthorized("Missing or malformed Authorization header")

        token = auth_header[len("Bearer "):]

        try:
            from jose import jwt as jose_jwt

            payload = self._decode_token(token, jose_jwt)
        except Exception as exc:  # noqa: BLE001
            logger.debug("JWT verification failed: %s", exc)
            return _unauthorized("Invalid or expired token")

        if payload is None:
            return _unauthorized("Invalid or expired token")

        sub = payload.get("sub")
        if not sub:
            return _unauthorized("Token missing sub claim")

        app_meta = payload.get("app_metadata") or {}
        user_meta = payload.get("user_metadata") or {}
        claim_tier = (
            app_meta.get("tier")
            or user_meta.get("tier")
            or "free"
        )
        request.state.user = UserClaims(
            id=sub,
            email=payload.get("email"),
            role=payload.get("role"),
            tier=_resolve_tier(str(claim_tier)),
        )
        return await call_next(request)

    def _decode_token(self, token: str, jose_jwt) -> Optional[Dict[str, Any]]:
        """Try ES256 via JWKS first, then fall back to HS256."""
        # ES256 path — Supabase default
        if self._supabase_url:
            jwks = _fetch_jwks(self._supabase_url)
            if jwks:
                return jose_jwt.decode(
                    token,
                    jwks,
                    algorithms=["ES256", "RS256"],
                    options={"verify_aud": False},
                )

        # HS256 fallback — non-Supabase or legacy deployments
        return jose_jwt.decode(
            token,
            self._secret,
            algorithms=["HS256"],
            options={"verify_aud": False},
        )


def _unauthorized(message: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"error": {"code": "unauthorized", "message": message}},
    )


def build_middleware(jwt_secret: str) -> SupabaseJWTMiddleware:
    """Factory used by api/main.py to attach the middleware."""
    return SupabaseJWTMiddleware  # returned as class; FastAPI add_middleware takes the class
