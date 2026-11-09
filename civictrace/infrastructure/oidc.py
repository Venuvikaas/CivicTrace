"""Principal resolution: Keycloak OIDC in production, deterministic fake in dev/test.

Fake mode (explicit `CIVICTRACE_ENV=development|test`, `AUTH_MODE=fake`) accepts
`Authorization: Bearer fake:<issuer>:<subject>` or the `x-test-issuer` /
`x-test-subject` headers and maps `(issuer, subject)` to a local User,
auto-provisioning on first sight. Real mode validates a JWT against the
configured OIDC issuer (JWKS) — full Keycloak wiring lands with deploy docs;
the contract (issuer+subject stable identity) is identical.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy.orm import Session

from civictrace.domain import new_id
from civictrace.domain.identity import utcnow
from civictrace.infrastructure.auth_config import AuthConfigurationError, auth_settings
from civictrace.infrastructure.models_identity import User
from civictrace.infrastructure.postgres_context import authorization_session


@dataclass(frozen=True)
class Principal:
    user_id: str
    issuer: str
    subject: str
    display_name: str


def _get_or_create_user(session: Session, issuer: str, subject: str) -> User:
    with authorization_session(session) as metadata:
        return _resolve_user(metadata, issuer, subject)


def _resolve_user(session: Session, issuer: str, subject: str) -> User:
    matches = session.query(User).filter_by(issuer=issuer, subject=subject).limit(2).all()
    if len(matches) > 1:
        raise HTTPException(status_code=503, detail="Identity mapping unavailable")
    user = matches[0] if matches else None
    if user is None:
        user = User(
            id=new_id(),
            issuer=issuer,
            subject=subject,
            display_name=subject[:200],
            created_at=utcnow(),
        )
        session.add(user)
        session.commit()
    if user.status != "active":
        raise HTTPException(status_code=403, detail="principal disabled")
    return user


def resolve_principal(
    session: Session,
    authorization: str | None = None,
    x_test_issuer: str | None = None,
    x_test_subject: str | None = None,
) -> Principal:
    try:
        config = auth_settings()
    except AuthConfigurationError:
        raise HTTPException(
            status_code=503, detail="Authentication configuration unavailable"
        ) from None
    if config.mode == "fake":
        issuer, subject = x_test_issuer or "test-issuer", x_test_subject or "anonymous"
        if authorization:
            try:
                if not authorization.startswith("Bearer fake:"):
                    raise ValueError
                _, issuer, subject = authorization.split(" ", 1)[1].split(":", 2)
            except ValueError:
                raise HTTPException(status_code=401, detail="malformed fake bearer token") from None
        if not issuer or not subject or len(issuer) > 512 or len(subject) > 512:
            raise HTTPException(status_code=401, detail="Invalid development identity")
        user = _get_or_create_user(session, issuer, subject)
        return Principal(user.id, issuer, subject, user.display_name)
    # Real OIDC path: validate JWT via issuer JWKS (requires network + Keycloak).
    from civictrace.infrastructure.oidc_real import (
        IdentityProviderUnavailable,
        InvalidCredential,
        validate_bearer_against_issuer,
    )

    if x_test_issuer is not None or x_test_subject is not None:
        raise HTTPException(status_code=401, detail="Development identity is disabled")
    scheme, separator, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not separator or not token:
        raise HTTPException(status_code=401, detail="missing bearer token")
    try:
        claims = validate_bearer_against_issuer(token)
    except InvalidCredential:
        raise HTTPException(status_code=401, detail="Invalid bearer credentials") from None
    except IdentityProviderUnavailable:
        raise HTTPException(status_code=503, detail="Identity provider unavailable") from None
    user = _get_or_create_user(session, claims["iss"], claims["sub"])
    return Principal(user.id, claims["iss"], claims["sub"], user.display_name)
