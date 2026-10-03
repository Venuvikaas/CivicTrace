"""Real OIDC JWT validation against the configured issuer (production path).

Uses the issuer's JWKS (`<issuer>/.well-known/openid-configuration` →
`jwks_uri`), validates signature/expiry/audience, and returns the claims.
Document bytes are never involved; only the bearer token is validated here.
"""

from __future__ import annotations

import json as _json
import time
import urllib.request
from functools import lru_cache
from typing import Any, cast

from apps.api.config import settings

_ALLOWED_ISSUER_SCHEMES = ("https://", "http://localhost", "http://127.0.0.1", "http://keycloak")


def _checked_url(url: str) -> str:
    if not url.startswith(_ALLOWED_ISSUER_SCHEMES):
        raise ValueError(f"refusing non-allowlisted OIDC URL: {url}")
    return url


@lru_cache(maxsize=4)
def _jwks(issuer: str) -> dict[str, object]:
    base = _checked_url(issuer.rstrip("/"))
    # URL passed _checked_url (https-only except loopback/keycloak dev
    # hosts); the audit rule cannot see that control, hence the scoped
    # suppression on the immediately following line.
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with urllib.request.urlopen(base + "/.well-known/openid-configuration", timeout=10) as r:  # noqa: S310
        conf = cast(dict[str, Any], _json.loads(r.read().decode()))
    # jwks_uri passed _checked_url above; same scoped suppression rationale.
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with urllib.request.urlopen(_checked_url(str(conf["jwks_uri"])), timeout=10) as r:  # noqa: S310
        return cast(dict[str, object], _json.loads(r.read().decode()))


def validate_bearer_against_issuer(token: str) -> dict[str, str]:
    """Validate JWT signature via PyJWT if installed; else fail closed."""
    try:
        import jwt
    except ImportError as e:
        raise RuntimeError("real OIDC requires the 'pyjwt[crypto]' extra") from e
    issuer = settings.oidc_issuer
    jwks_client = jwt.PyJWKClient(str(_jwks(issuer).get("jwks_uri") or issuer))
    key = jwks_client.get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["RS256", "ES256"],
        issuer=issuer,
        audience=settings.oidc_client_id,
        leeway=30,
    )
    if int(claims.get("exp", 0)) < int(time.time()):
        raise ValueError("expired token")
    return {"iss": str(claims["iss"]), "sub": str(claims["sub"])}
