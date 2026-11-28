"""Real disclosure-v2 signing, fail-closed configuration and key rotation."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from civictrace.domain.package_contract import canonical_bytes
from civictrace.domain.package_integrity import SIGNING_CONTEXT, verify_package_bytes
from tests.test_phase11_export import (
    A,
    C,
    _approved,
    _bootstrap,
    _build,
    _configure_signing_key,
    _download,
    _register_signing_key,
    _request_approve,
    _trust_policy,
    _users,
)


@pytest.fixture
def approved_case(client, store_dir, monkeypatch):  # type: ignore[no-untyped-def]
    private = _configure_signing_key(monkeypatch)
    ws, case = _bootstrap(client, A, "WS-P12-SIGNING")
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    return ws, case, ids["claim_id"], private


def test_signing_round_trip(client, approved_case):  # type: ignore[no-untyped-def]
    """The real build signs the complete canonical manifest, not a snapshot digest."""
    ws, case, claim_id, private = approved_case
    pkg_id = _request_approve(client, ws, case, A, C, claim_id)
    package = _build(client, ws, case, A, pkg_id)
    content = _download(client, ws, case, A, pkg_id)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        manifest_bytes = archive.read("manifest.json")
        signature = json.loads(archive.read("signature.json"))
        assert len(archive.namelist()) == 6
        entries = {name: archive.read(name) for name in archive.namelist()}
    assert signature == package["signature"]
    assert signature["schema"] == "civictrace-disclosure-signature-v2"
    assert signature["alg"] == "Ed25519"
    public = private.public_key().public_bytes_raw()
    expected_signer = {
        key: value
        for key, value in _trust_policy(private, ws)["keys"][0].items()
        if key != "status"
    }
    assert signature["signer"] == expected_signer
    assert signature["signer"]["key_id"] == "ed25519-" + hashlib.sha256(public).hexdigest()
    assert signature["manifest_digest"] == hashlib.sha256(manifest_bytes).hexdigest()
    Ed25519PublicKey.from_public_bytes(public).verify(
        bytes.fromhex(signature["value"]),
        SIGNING_CONTEXT + manifest_bytes,
    )
    result = verify_package_bytes(content)
    assert result["ok"] is True and result["trusted"] is False
    assert result["status"] == "cryptographically_consistent"
    trusted = verify_package_bytes(content, trust_policy=_trust_policy(private, ws))
    assert trusted["ok"] is True and trusted["trusted"] is True
    assert trusted["status"] == "trusted_signer"
    response = client.post(
        f"/api/v1/exports/verify?workspace_id={ws}",
        content=content,
        headers=A,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cryptographically_consistent"
    assert response.json()["trusted"] is False
    assert private.private_bytes_raw().hex().encode() not in content
    # Neither unsigned envelopes nor the former snapshot-only signature qualify as v2.
    weak_signature = {
        **signature,
        "value": private.sign(bytes.fromhex(package["snapshot_digest"])).hex(),
    }
    for obsolete in ({"unsigned": True}, weak_signature):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, payload in entries.items():
                archive.writestr(
                    name, canonical_bytes(obsolete) if name == "signature.json" else payload
                )
        invalid = verify_package_bytes(buffer.getvalue())
        assert invalid["ok"] is False and invalid["trusted"] is False
        assert invalid["status"] == "invalid"
        if obsolete == weak_signature:
            assert invalid["errors"] == ["signature_invalid"]
    # A legacy five-member v1 archive is historical, not an authenticated disclosure.
    legacy_snapshot = json.loads(entries["snapshot.json"])
    legacy_snapshot["schema"] = "civictrace-evidence-package-v1"
    legacy = io.BytesIO()
    with zipfile.ZipFile(legacy, "w") as archive:
        archive.writestr("snapshot.json", canonical_bytes(legacy_snapshot))
        archive.writestr(
            "manifest.json",
            canonical_bytes(
                {"schema": "civictrace-evidence-package-v1", "signature": weak_signature}
            ),
        )
        archive.writestr("report.html", entries["report.html"])
        archive.writestr("report.pdf", entries["report.pdf"])
        archive.writestr("schemas/package-v1.json", b"{}")
    invalid = verify_package_bytes(legacy.getvalue())
    assert invalid["ok"] is False and invalid["status"] == "invalid"
    assert invalid["errors"] == ["zip_member_count"]


@pytest.mark.parametrize("configured_key", [None, "not-hex"])
def test_missing_or_malformed_key_blocks_build(  # type: ignore[no-untyped-def]
    client,
    approved_case,
    monkeypatch,
    configured_key,
):
    """An approved snapshot cannot be built or downloaded unsigned."""
    ws, case, claim_id, _ = approved_case
    pkg_id = _request_approve(client, ws, case, A, C, claim_id)
    if configured_key is None:
        monkeypatch.delenv("CIVICTRACE_EXPORT_PRIVATE_KEY")
    else:
        monkeypatch.setenv("CIVICTRACE_EXPORT_PRIVATE_KEY", configured_key)
    built = client.post(
        f"/api/v1/exports/{pkg_id}/build?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert built.status_code == 200, built.text
    assert built.json()["status"] == "failed"
    assert built.json()["error_code"] == "signing_key_unavailable"
    assert built.json()["signature"] == {}
    assert not built.json()["package_hash"]
    download = client.get(
        f"/api/v1/exports/{pkg_id}/download?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert download.status_code == 404, download.text


def test_unregistered_key_blocks_build(client, approved_case, monkeypatch):  # type: ignore[no-untyped-def]
    ws, case, claim_id, _ = approved_case
    pkg_id = _request_approve(client, ws, case, A, C, claim_id)
    _configure_signing_key(monkeypatch)  # A valid private key without workspace registration.
    built = client.post(
        f"/api/v1/exports/{pkg_id}/build?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert built.status_code == 200, built.text
    assert built.json()["status"] == "failed"
    assert built.json()["error_code"] == "signing_key_unregistered"
    assert not built.json()["package_hash"]
    assert (
        client.get(
            f"/api/v1/exports/{pkg_id}/download?workspace_id={ws}&case_id={case}",
            headers=A,
        ).status_code
        == 404
    )


def test_key_rotation_registers_new_key(client, approved_case, monkeypatch):  # type: ignore[no-untyped-def]
    """Rotation preserves explicit historical trust; revocation blocks local download."""
    ws, case, claim_id, old_private = approved_case
    first_id = _request_approve(client, ws, case, A, C, claim_id)
    first = _build(client, ws, case, A, first_id)
    old_content = _download(client, ws, case, A, first_id)
    new_private = _configure_signing_key(monkeypatch)
    new_key = _register_signing_key(client, ws)
    second_id = _request_approve(client, ws, case, A, C, claim_id)
    second = _build(client, ws, case, A, second_id)
    new_content = _download(client, ws, case, A, second_id)
    assert first["signature"]["signer"]["key_id"] != new_key["key_id"]
    assert second["signature"]["signer"]["key_id"] == new_key["key_id"]
    assert first["snapshot_digest"] == second["snapshot_digest"]
    policy = _trust_policy(old_private, ws)
    unknown = verify_package_bytes(new_content, trust_policy=policy)
    assert unknown["ok"] is True and unknown["trusted"] is False
    assert unknown["status"] == "cryptographically_consistent"
    policy["keys"] += _trust_policy(new_private, ws)["keys"]
    for content in (old_content, new_content):
        result = verify_package_bytes(content, trust_policy=policy)
        assert result["ok"] is True and result["status"] == "trusted_signer"
    old_key_id = first["signature"]["signer"]["key_id"]
    revoked = client.post(
        f"/api/v1/export/keys/{old_key_id}/revoke?workspace_id={ws}",
        json={"reason": "Retire the previous synthetic demo signing key"},
        headers=A,
    )
    assert revoked.status_code == 200, revoked.text
    denied = client.get(
        f"/api/v1/exports/{first_id}/download?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert denied.status_code == 422, denied.text
    assert denied.json()["code"] == "signing_key_revoked"
    assert _download(client, ws, case, A, second_id) == new_content
    policy["keys"][0]["status"] = "revoked"
    invalid = verify_package_bytes(old_content, trust_policy=policy)
    assert invalid["ok"] is False and invalid["status"] == "invalid"
    assert invalid["errors"] == ["trust_key_revoked"]
    assert verify_package_bytes(new_content, trust_policy=policy)["trusted"] is True
