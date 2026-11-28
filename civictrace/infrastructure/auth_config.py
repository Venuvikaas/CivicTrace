"""Explicit runtime identity policy; no implicit development fallback (ADR 025)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit


class AuthConfigurationError(ValueError):
    """Static messages only: environment values may contain secrets."""


@dataclass(frozen=True)
class AuthSettings:
    profile: str
    mode: str
    issuer: str = ""
    audience: str = ""

    def checked_url(self, value: str) -> str:
        try:
            url = urlsplit(value)
            port = url.port
            allowed = url.scheme == "https" or (
                self.profile in {"development", "test"}
                and url.scheme == "http"
                and url.hostname in {"localhost", "127.0.0.1", "::1", "keycloak"}
            )
            if (
                not allowed
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
                or "\\" in value
                or any(ord(c) <= 32 or ord(c) > 126 for c in value)
                or port == 0
            ):
                raise ValueError
        except ValueError:
            raise AuthConfigurationError(
                "OIDC endpoints must be trusted absolute secure URLs"
            ) from None
        return value


def auth_settings() -> AuthSettings:
    profile = os.environ.get("CIVICTRACE_ENV", "production")
    mode = os.environ.get("AUTH_MODE", "oidc")
    if profile not in {"production", "development", "test"} or mode not in {"fake", "oidc"}:
        raise AuthConfigurationError("Select a supported explicit runtime authentication profile")
    if mode == "fake" and profile == "production":
        raise AuthConfigurationError("Production cannot enable development authentication")
    settings = AuthSettings(
        profile, mode, os.environ.get("OIDC_ISSUER", ""), os.environ.get("OIDC_CLIENT_ID", "")
    )
    if mode == "oidc":
        if (
            not settings.issuer
            or not settings.audience
            or len(settings.audience) > 256
            or len(settings.issuer) > 512
        ):
            raise AuthConfigurationError(
                "OIDC_ISSUER and OIDC_CLIENT_ID must be explicitly configured"
            )
        settings.checked_url(settings.issuer)
        if settings.issuer.endswith("/"):
            raise AuthConfigurationError("Configure the exact OIDC issuer without a trailing slash")
    return settings
