"""Bounded discovery/JWKS validation against operator configuration, never token URLs."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

import jwt

from civictrace.infrastructure.auth_config import (
    AuthConfigurationError,
    AuthSettings,
    auth_settings,
)

ALGORITHMS = ("RS256", "ES256")
CACHE_SECONDS = 300
REFRESH_SECONDS = 5
NETWORK_TIMEOUT = 2
MAX_TOKEN_BYTES = 16_384


class InvalidCredential(ValueError):
    pass


class IdentityProviderUnavailable(ValueError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def _json_url(url: str, maximum: int) -> dict[str, Any]:
    # URLs have passed the configured issuer/origin policy. Ignore proxy env and
    # reject redirects rather than following an IdP-controlled arbitrary URL.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    deadline = time.monotonic() + 6
    try:
        with opener.open(url, timeout=NETWORK_TIMEOUT) as response:  # noqa: S310 -- checked trusted URL
            if response.status != 200:
                raise ValueError
            declared = response.headers.get("Content-Length")
            if declared is not None and not 0 <= int(declared) <= maximum:
                raise ValueError
            content = bytearray()
            while True:
                if time.monotonic() > deadline:
                    raise ValueError
                chunk = response.read1(min(4096, maximum + 1 - len(content)))
                content.extend(chunk)
                if len(content) > maximum:
                    raise ValueError
                if not chunk:
                    break

        def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in items:
                if key in result:
                    raise ValueError
                result[key] = value
            return result

        result = json.loads(content, object_pairs_hook=pairs)
        if type(result) is not dict:
            raise ValueError
        return result
    except (OSError, ValueError, RecursionError, UnicodeError, urllib.error.URLError):
        raise IdentityProviderUnavailable("Identity provider unavailable") from None


class IssuerVerifier:
    def __init__(self, settings: AuthSettings) -> None:
        self.settings = settings
        self.keys: dict[str, jwt.PyJWK] = {}
        self.expires = 0.0
        self.refreshed = float("-inf")
        self.lock = threading.Lock()

    def _refresh(self) -> None:
        # Set cooldown even on failure: unknown kids must not amplify an outage.
        self.refreshed = time.monotonic()
        config = self.settings
        metadata = _json_url(config.issuer + "/.well-known/openid-configuration", 65_536)
        endpoint = metadata.get("jwks_uri")
        try:
            if metadata.get("issuer") != config.issuer or not isinstance(endpoint, str):
                raise ValueError
            config.checked_url(endpoint)
            issuer_url, keys_url = urlsplit(config.issuer), urlsplit(endpoint)
            if (issuer_url.scheme, issuer_url.hostname, issuer_url.port) != (
                keys_url.scheme,
                keys_url.hostname,
                keys_url.port,
            ):
                raise ValueError
            payload = _json_url(endpoint, 262_144)
            keys = payload.get("keys")
            if not isinstance(keys, list) or not 1 <= len(keys) <= 64:
                raise ValueError
            parsed: dict[str, jwt.PyJWK] = {}
            for key in keys:
                if not isinstance(key, dict):
                    raise ValueError
                if key.get("use", "sig") != "sig":
                    continue
                kid, alg = key.get("kid"), key.get("alg")
                if not isinstance(kid, str) or not 1 <= len(kid) <= 128 or kid in parsed:
                    raise ValueError
                if alg not in ALGORITHMS or key.get("kty") != {"RS256": "RSA", "ES256": "EC"}[alg]:
                    raise ValueError
                if "key_ops" in key and key["key_ops"] != ["verify"]:
                    raise ValueError
                if any(name in key for name in ("d", "p", "q", "dp", "dq", "qi", "oth", "k")):
                    raise ValueError
                parsed[kid] = jwt.PyJWK.from_dict(key, algorithm=alg)
                public = parsed[kid].key
                if alg == "RS256" and not 2048 <= public.key_size <= 8192:
                    raise ValueError
                if alg == "ES256" and key.get("crv") != "P-256":
                    raise ValueError
            if not parsed:
                raise ValueError
        except (ValueError, KeyError, TypeError, jwt.PyJWTError, AuthConfigurationError):
            raise IdentityProviderUnavailable("Identity provider unavailable") from None
        self.keys, self.expires = parsed, time.monotonic() + CACHE_SECONDS

    def validate(self, token: str) -> dict[str, str]:
        try:
            if not token or len(token) > MAX_TOKEN_BYTES or not token.isascii():
                raise ValueError
            header = jwt.get_unverified_header(token)
            kid, alg = header.get("kid"), header.get("alg")
            if (
                alg not in ALGORITHMS
                or not isinstance(kid, str)
                or not 1 <= len(kid) <= 128
                or any(name in header for name in ("jku", "jwk", "x5u", "x5c", "crit"))
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError, jwt.PyJWTError):
            raise InvalidCredential("Invalid bearer credentials") from None
        with self.lock:
            now = time.monotonic()
            if now >= self.expires or (
                kid not in self.keys and now - self.refreshed >= REFRESH_SECONDS
            ):
                if now - self.refreshed < REFRESH_SECONDS:
                    raise IdentityProviderUnavailable("Identity provider unavailable")
                self._refresh()
            key = self.keys.get(kid)
        try:
            if key is None or key.algorithm_name != alg:
                raise ValueError
            claims = jwt.decode(
                token,
                key.key,
                algorithms=[alg],
                issuer=self.settings.issuer,
                audience=self.settings.audience,
                leeway=0,
                options={"require": ["iss", "sub", "aud", "exp", "iat"]},
            )
            if (
                not isinstance(claims["sub"], str)
                or not 1 <= len(claims["sub"]) <= 512
                or any(type(claims.get(name)) not in (int, float) for name in ("exp", "iat"))
                or ("nbf" in claims and type(claims["nbf"]) not in (int, float))
            ):
                raise ValueError
            return {"iss": claims["iss"], "sub": claims["sub"]}
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError, jwt.PyJWTError):
            raise InvalidCredential("Invalid bearer credentials") from None


@lru_cache(maxsize=8)
def issuer_verifier(settings: AuthSettings) -> IssuerVerifier:
    return IssuerVerifier(settings)


def validate_bearer_against_issuer(token: str) -> dict[str, str]:
    return issuer_verifier(auth_settings()).validate(token)
