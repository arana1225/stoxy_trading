"""Fake Supabase JWKS endpoint + JWT signing helpers (D-1).

Stage 3.2-A foundation. Provides:

- ``ES256Keypair`` — session-cached ES256 (P-256) keypair generator
  using ``cryptography.hazmat.primitives.asymmetric.ec``.
- ``JWKSServer`` — minimal FastAPI app exposing
  ``GET /.well-known/jwks.json`` returning the public key as a JWK.
- ``sign_jwt(payload, *, algorithm='ES256', expires_in_seconds=3600)``
  — signs a JWT with the cached private key using PyJWT.
- ``make_claims(user_id='test-user', tier='free')`` — returns a
  Supabase-shape claims payload.

Used by ``tests/conftest.py`` fixtures (``es256_keypair``,
``fake_jwks_server``, ``valid_jwt``, ``expired_jwt``, ...). The
keypair lives in-process; the private half is never written to disk.
"""

from __future__ import annotations

import base64
import time
import uuid
from typing import Any, Dict, Optional, Tuple

import jwt as pyjwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI

# ---------------------------------------------------------------------------
# Keypair (cached per-process)
# ---------------------------------------------------------------------------

_KID = "stoxy-qa-es256-test-key"


class ES256Keypair:
    """Lazy-cached ES256 (P-256) keypair for the QA suite.

    A single keypair is sufficient for the test session — JWTs and the
    JWKS endpoint must agree on the public-key half, which they do via
    the module-level ``_get()`` accessor.
    """

    _private_key: Optional[ec.EllipticCurvePrivateKey] = None

    @classmethod
    def _get(cls) -> ec.EllipticCurvePrivateKey:
        if cls._private_key is None:
            cls._private_key = ec.generate_private_key(ec.SECP256R1())
        return cls._private_key

    @classmethod
    def reset(cls) -> None:
        """Drop the cached keypair (test helper; rarely needed)."""
        cls._private_key = None

    @classmethod
    def private_pem(cls) -> bytes:
        return cls._get().private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )

    @classmethod
    def public_pem(cls) -> bytes:
        return cls._get().public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )

    @classmethod
    def public_jwk(cls, *, kid: str = _KID) -> Dict[str, Any]:
        """Return the public key as a JWK dict (RFC 7517)."""
        public_numbers = cls._get().public_key().public_numbers()
        # P-256 coordinates are 32 bytes; left-pad and base64url-encode.
        x_bytes = public_numbers.x.to_bytes(32, "big")
        y_bytes = public_numbers.y.to_bytes(32, "big")
        return {
            "kty": "EC",
            "crv": "P-256",
            "use": "sig",
            "alg": "ES256",
            "kid": kid,
            "x": _b64url(x_bytes),
            "y": _b64url(y_bytes),
        }


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------


def make_claims(
    user_id: str = "test-user",
    *,
    tier: str = "free",
    email: Optional[str] = None,
    role: str = "authenticated",
    aud: str = "authenticated",
    iss: str = "stoxy-qa-fake-supabase",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return a Supabase-shaped JWT claims payload.

    Mirrors the fields the middleware reads:
    ``sub``, ``email``, ``role``, ``app_metadata.tier``,
    ``user_metadata.tier``, plus the standard ``aud``, ``iss``,
    ``exp``, ``iat`` registered claims.

    The caller is expected to apply ``exp``/``iat`` via
    :func:`sign_jwt`; if ``extra`` already contains those they win.
    """
    payload: Dict[str, Any] = {
        "sub": user_id,
        "aud": aud,
        "iss": iss,
        "role": role,
        "email": email or f"{user_id}@stoxy.test",
        "app_metadata": {"tier": tier, "provider": "email"},
        "user_metadata": {"tier": tier},
    }
    if extra:
        payload.update(extra)
    return payload


def sign_jwt(
    payload: Dict[str, Any],
    *,
    algorithm: str = "ES256",
    expires_in_seconds: Optional[int] = 3600,
    kid: str = _KID,
) -> str:
    """Sign ``payload`` with the cached ES256 keypair.

    If ``expires_in_seconds`` is not None and ``payload`` lacks an
    ``exp`` claim, ``iat`` and ``exp`` are populated relative to the
    current wall-clock time.

    Returns the encoded JWT as a string.
    """
    now = int(time.time())
    body = dict(payload)
    body.setdefault("iat", now)
    if expires_in_seconds is not None and "exp" not in body:
        body["exp"] = now + int(expires_in_seconds)

    headers = {"kid": kid, "alg": algorithm, "typ": "JWT"}
    if algorithm != "ES256":
        raise ValueError(f"Only ES256 is supported by the fake keypair (got {algorithm!r})")

    private_pem = ES256Keypair.private_pem()
    return pyjwt.encode(body, private_pem, algorithm="ES256", headers=headers)


# ---------------------------------------------------------------------------
# JWKS FastAPI app
# ---------------------------------------------------------------------------


class JWKSServer:
    """FastAPI app exposing the fake JWKS document.

    Usage::

        server = JWKSServer()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://jwks.test") as client:
            r = await client.get("/auth/v1/.well-known/jwks.json")

    Two routes are exposed for compatibility:

    - ``GET /.well-known/jwks.json``      (canonical / generic)
    - ``GET /auth/v1/.well-known/jwks.json`` (Supabase-style path)

    Both return the same payload: ``{"keys": [<public_jwk>]}``.
    """

    def __init__(self, *, kid: str = _KID) -> None:
        self._kid = kid
        self.app = FastAPI(
            title="Stoxy QA Fake Supabase JWKS",
            docs_url=None,
            redoc_url=None,
            openapi_url=None,
        )
        self._register_routes()

    def _register_routes(self) -> None:
        @self.app.get("/.well-known/jwks.json")
        async def well_known_jwks() -> Dict[str, Any]:  # pragma: no cover - tiny
            return {"keys": [ES256Keypair.public_jwk(kid=self._kid)]}

        @self.app.get("/auth/v1/.well-known/jwks.json")
        async def supabase_jwks() -> Dict[str, Any]:  # pragma: no cover - tiny
            return {"keys": [ES256Keypair.public_jwk(kid=self._kid)]}

    def jwks_document(self) -> Dict[str, Any]:
        """Synchronous access for tests that don't want to run httpx."""
        return {"keys": [ES256Keypair.public_jwk(kid=self._kid)]}


__all__ = [
    "ES256Keypair",
    "JWKSServer",
    "make_claims",
    "sign_jwt",
]
