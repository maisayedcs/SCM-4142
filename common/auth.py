"""Signed JWT access tokens (HS256). The secret is supplied only at runtime."""
import os
import time

import jwt

ISSUER = os.getenv("JWT_ISSUER", "scm-4142-auth")
AUDIENCE = os.getenv("JWT_AUDIENCE", "scm-4142-api")


def secret() -> str:
    value = os.getenv("JWT_SECRET", "")
    if len(value) < 32:
        raise RuntimeError("JWT_SECRET must be set and at least 32 characters long")
    return value


def create_token(role: str, subject: str = "demo", ttl: int = 3600, *, key: str | None = None,
                 issuer: str = ISSUER, audience: str = AUDIENCE) -> str:
    now = int(time.time())
    claims = {"sub": subject, "role": role, "iss": issuer, "aud": audience, "iat": now, "exp": now + ttl}
    return jwt.encode(claims, key or secret(), algorithm="HS256")


def verify_header(header: str | None) -> dict:
    """Validate 'Bearer <token>': signature, expiry, issuer and audience."""
    scheme, _, token = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise jwt.InvalidTokenError("Missing bearer token")
    return jwt.decode(token, secret(), algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
                      options={"require": ["exp", "iss", "aud", "sub"]})
