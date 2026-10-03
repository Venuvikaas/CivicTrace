"""Signed export path + key-rotation test (F-12, Phase 11 task 5, §12.3).

Proves keypair generation, signing round-trip, and key rotation.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ["AUTH_MODE"] = "fake"

from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402 - env bootstrap must run first
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def _generate_keypair() -> tuple[str, str]:
    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes_raw().hex()
    private_hex = private.private_bytes_raw().hex()
    return private_hex, public_hex


def test_signing_round_trip() -> None:
    """Sign a digest and verify with the public key."""
    from civictrace.application.export import _sign_digest

    private_hex, public_hex = _generate_keypair()
    os.environ["CIVICTRACE_EXPORT_PRIVATE_KEY"] = private_hex

    digest_hex = "a" * 64
    signature = _sign_digest(digest_hex)

    assert signature.get("unsigned") is not True
    assert signature["alg"] == "Ed25519"
    assert signature["key_id"] == f"key-{public_hex[:12]}"
    assert len(signature["value"]) == 128

    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex))
    public.verify(
        bytes.fromhex(signature["value"]),
        bytes.fromhex(digest_hex),
    )

    del os.environ["CIVICTRACE_EXPORT_PRIVATE_KEY"]


def test_unsigned_package_warns() -> None:
    """Without a key, signing returns unsigned with a reason."""
    from civictrace.application.export import _sign_digest

    os.environ.pop("CIVICTRACE_EXPORT_PRIVATE_KEY", None)
    sig = _sign_digest("b" * 64)
    assert sig.get("unsigned") is True
    assert "reason" in sig


def test_malformed_key_fails_closed() -> None:
    """A malformed private key produces an unsigned package, not a crash."""
    from civictrace.application.export import _sign_digest

    os.environ["CIVICTRACE_EXPORT_PRIVATE_KEY"] = "not-hex"
    sig = _sign_digest("d" * 64)
    assert sig.get("unsigned") is True
    del os.environ["CIVICTRACE_EXPORT_PRIVATE_KEY"]


def test_key_rotation_registers_new_key() -> None:
    """Registering a new key returns a distinct key_id."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import civictrace.infrastructure.models_ai  # noqa: F401
    import civictrace.infrastructure.models_claims  # noqa: F401
    import civictrace.infrastructure.models_control  # noqa: F401
    import civictrace.infrastructure.models_corpus  # noqa: F401
    import civictrace.infrastructure.models_export  # noqa: F401
    import civictrace.infrastructure.models_processing  # noqa: F401
    import civictrace.infrastructure.models_reconcile  # noqa: F401
    import civictrace.infrastructure.models_retrieval  # noqa: F401
    import civictrace.infrastructure.models_review  # noqa: F401
    import civictrace.infrastructure.models_semantic  # noqa: F401
    from civictrace.application.authz import ActorContext
    from civictrace.application.export import register_key
    from civictrace.infrastructure.models_identity import Base, User

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    with factory() as session:
        user = User(id="test-user", issuer="test", subject="test", display_name="Test")
        session.add(user)

        from civictrace.infrastructure.models_identity import WorkspaceMembership

        ws = WorkspaceMembership(
            id="test-wm",
            user_id=user.id,
            workspace_id="test-ws",
            role="workspace_admin",
            status="active",
        )
        session.add(ws)
        session.commit()

        ctx = ActorContext(user_id=user.id, workspace_id="test-ws", case_id="test-case")

        _old_private, old_public = _generate_keypair()
        old_key = register_key(session, ctx, public_key_hex=old_public)

        _new_private, new_public = _generate_keypair()
        new_key = register_key(session, ctx, public_key_hex=new_public)

        assert old_key.key_id != new_key.key_id
        assert old_key.active is True
        assert new_key.active is True
