"""Principal resolution: Keycloak OIDC in production, deterministic fake in dev/test.

Fake mode (`AUTH_MODE=fake`, the test default) accepts
`Authorization: Bearer fake:<issuer>:<subject>` or the `x-test-issuer` /
`x-test-subject` headers and maps `(issuer, subject)` to a local User,
auto-provisioning on first sight. Real mode validates a JWT against the
configured OIDC issuer (JWKS) — full Keycloak wiring lands with deploy docs;
the contract (issuer+subject stable identity) is identical.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from fastapi import Header, HTTPException
from sqlalchemy.orm import Session

from civictrace.domain import new_id
from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import User


@dataclass
class Principal:
    user_id: str
    issuer: str
    subject: str
    display_name: str


def _get_or_create_user(session: Session, issuer: str, subject: str) -> User:
    user = session.query(User).filter_by(issuer=issuer, subject=subject).one_or_none()
    if user is None:
        user = User(
            id=new_id(), issuer=issuer, subject=subject, display_name=subject, created_at=utcnow()
        )
        session.add(user)
        session.commit()
    if user.status != "active":
        raise HTTPException(status_code=403, detail="principal disabled")
    return user


def resolve_principal(
    session: Session,
    authorization: str | None = Header(default=None),
    x_test_issuer: str | None = Header(default=None),
    x_test_subject: str | None = Header(default=None),
) -> Principal:
    mode = os.environ.get("AUTH_MODE", "fake")
    if mode == "fake":
        issuer, subject = x_test_issuer or "test-issuer", x_test_subject or "anonymous"
        if authorization and authorization.startswith("Bearer fake:"):
            try:
                _, issuer, subject = authorization.split(" ", 1)[1].split(":", 2)
            except ValueError:
                raise HTTPException(status_code=401, detail="malformed fake bearer token") from None
        user = _get_or_create_user(session, issuer, subject)
        return Principal(user.id, issuer, subject, user.display_name)
    # Real OIDC path: validate JWT via issuer JWKS (requires network + Keycloak).
    from civictrace.infrastructure.oidc_real import validate_bearer_against_issuer

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    claims = validate_bearer_against_issuer(authorization.split(" ", 1)[1])
    user = _get_or_create_user(session, claims["iss"], claims["sub"])
    return Principal(user.id, claims["iss"], claims["sub"], user.display_name)
