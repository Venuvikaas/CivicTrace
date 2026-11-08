"""Real ephemeral signatures, exhaustive tampering and bounded hostile input."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import stat
import struct
import subprocess
import sys
import warnings
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from civictrace.domain import package_integrity as integrity
from civictrace.domain.package_contract import (
    DISCLOSURE_POLICY,
    INVENTORY_VERSION,
    MAX_JSON_DEPTH,
    MAX_JSON_NODES,
    MAX_JSON_STRING,
    PACKAGE_FILES,
    PACKAGE_SCHEMA,
    SCHEMA_DOCUMENT,
    canonical_bytes,
    parse_json,
    validate_snapshot,
)
from civictrace.domain.package_integrity import (
    SIGNING_CONTEXT,
    AssembledPackage,
    assemble_package,
    load_trust_policy,
    parse_trust_policy,
    verify_package_bytes,
)
from civictrace.domain.reconcile import (
    CODE_VERSION,
    RECIPE_VERSIONS,
    canonical_digest,
    compute_amount_line,
    compute_identifier_equality,
    compute_milestone_variance,
    compute_quantity_variance,
)

REPO = Path(__file__).resolve().parents[1]
Snapshot = dict[str, Any]


@pytest.fixture
def private() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def snapshot() -> Snapshot:
    inputs = {
        role: {
            "raw": raw,
            "source_version_id": "sv1",
            "target_type": "table_cell",
            "target_id": target,
            "verification": "extracted_verified",
            "reviewer": "reviewer1",
            "verification_id": "verification1",
            "correction_annotation_id": "",
            "processing_run_id": "run1",
            "target_digest": "b" * 64,
            "control_decision_id": "control1",
        }
        for role, raw, target in (("permitted", "1200 m", "t1"), ("invoiced", "1260 m", "t2"))
    }
    tolerance = {"absolute": "10", "precedence": "absolute_first", "rounding": "ROUND_HALF_UP"}
    outputs = compute_quantity_variance("1200 m", "1260 m", tolerance, {})
    recipe = "quantity_permitted_vs_invoiced"
    return {
        "schema": PACKAGE_SCHEMA,
        "inventory_version": INVENTORY_VERSION,
        "disclosure_policy": DISCLOSURE_POLICY,
        "material_digest": "a" * 64,
        "review_snapshot_id": "review1",
        "package_profile": "standard",
        "case": {
            "id": "case1",
            "title": "Synthetic case",
            "purpose": "Bounded investigation",
            "period": ["2024-01-01", "2024-12-31"],
            "jurisdiction_pack": "demo-pack-v1",
            "access_basis": "Public records",
            "disclosure_status": "internal",
            "status": "active",
        },
        "corpus_manifest": [
            {
                "source_id": "source1",
                "source_type": "uploaded",
                "access_basis": "Public records",
                "original_filename": "source.pdf",
                "publisher_uri": "",
                "duplicate_bytes": False,
                "versions": [
                    {
                        "version_id": "sv1",
                        "version_no": 1,
                        "artifact_sha256": "c" * 64,
                        "size_bytes": 200,
                        "detected_mime": "application/pdf",
                        "acquired_at": "2026-01-01T00:00:00+00:00",
                        "asserted_publisher_date": None,
                        "asserted_effective_date": "2024-01-01",
                        "status": "accepted",
                        "processing_status": "succeeded",
                    }
                ],
            }
        ],
        "claims": [
            {
                "claim_id": "claim1",
                "title": "Quantity variance",
                "state": "approved_for_export",
                "version_no": 2,
                "wording": "A potential discrepancy remains under review.",
                "versions": [{"id": "cv1", "version_no": 1}, {"id": "cv2", "version_no": 2}],
                "requirements": [
                    {
                        "key": "schedule",
                        "expected_class": "quantity_schedule",
                        "required": True,
                        "rationale": "The controlling schedule is needed.",
                        "coverage": "present",
                        "search_scope": "Collected case corpus",
                    }
                ],
                "links": [
                    {
                        "id": "link1",
                        "role": "supports",
                        "status": "confirmed",
                        "target_type": "table_cell",
                        "target_id": "t1",
                        "source_version_id": "sv1",
                        "reviewer": "reviewer1",
                        "visual_verified": True,
                    }
                ],
                "computations": [
                    {
                        "id": "computation1",
                        "recipe": recipe,
                        "recipe_version": RECIPE_VERSIONS[recipe],
                        "code_version": CODE_VERSION,
                        "state": "complete",
                        "inputs": inputs,
                        "tolerance": tolerance,
                        "outputs": outputs,
                        "params": {},
                        "assumptions": ["Metres compared"],
                        "warnings": [],
                        "result_digest": canonical_digest(
                            RECIPE_VERSIONS[recipe], CODE_VERSION, inputs, outputs
                        ),
                    }
                ],
                "alternatives": [
                    {
                        "id": "alternative1",
                        "text": "Timing may explain part.",
                        "category": "timing",
                        "status": "plausible",
                    }
                ],
                "reviews": [
                    {
                        "id": "review-1",
                        "review_type": "challenge",
                        "decision": "challenge_approved",
                        "reviewer": "reviewer2",
                        "reasons": "Checked cited quantities",
                    }
                ],
                "disputes": [
                    {"id": "dispute1", "statement": "Scope questioned", "status": "resolved"}
                ],
            }
        ],
        "targets": {
            f"table_cell:{target}": {
                "target_type": "table_cell",
                "target_id": target,
                "source_version_id": "sv1",
                "text": raw,
                "confidence": 0.99,
                "row": 1,
                "col": col,
            }
            for target, raw, col in (("t1", "1200 m", 1), ("t2", "1260 m", 2))
        },
        "source_control": [
            {
                "id": "control1",
                "claim_id": "claim1",
                "input_role": "permitted",
                "status": "confirmed",
                "selected": "sv1",
                "reviewer": "reviewer1",
            }
        ],
        "redactions": [],
        "limitations": ["Integrity is not truth."],
        "provenance": {
            "processing_profile": "profile-v1",
            "router": "router-v1",
            "reconciliation_code": CODE_VERSION,
            "models": "No AI used",
        },
        "audit_excerpt": [],
        "corrections": [
            {"prior_version_id": "cv1", "new_version_id": "cv2", "reason": "Clarified"}
        ],
        "retractions": [
            {
                "id": "retraction-1",
                "target_type": "claim",
                "reason": "Historical correction",
                "authority": "Disclosure reviewer",
            }
        ],
        "supersedes": {"package_id": "package1", "package_hash": "d" * 64},
        "disclosure": {
            "policy": DISCLOSURE_POLICY,
            "redacted_fields": 0,
            "excluded": ["originals", "assertion", "audit_payloads"],
        },
    }


def _assemble(snapshot: Snapshot, private: Ed25519PrivateKey, **kwargs: Any) -> AssembledPackage:
    options: dict[str, Any] = {
        "html": b"<!doctype html><p>Passive report</p>",
        "pdf": b"%PDF-1.7\nopaque-test-bytes",
        "pdf_renderer": "pymupdf-native-text-v1",
        "signer_id": "workspace1",
        "key_id": "key1",
    }
    options.update(kwargs)
    return assemble_package(snapshot, private_key=private.private_bytes_raw(), **options)


@pytest.fixture
def package(snapshot: Snapshot, private: Ed25519PrivateKey) -> AssembledPackage:
    return _assemble(snapshot, private)


def _members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _zip(
    members: dict[str, bytes] | list[tuple[str, bytes]], compression: int = zipfile.ZIP_STORED
) -> bytes:
    out = io.BytesIO()
    entries = list(members.items()) if isinstance(members, dict) else members
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(out, "w", compression=compression) as archive:
            for name, data in entries:
                archive.writestr(name, data)
    return out.getvalue()


def _policy(package: AssembledPackage, status: str = "trusted") -> dict[str, Any]:
    return {
        "schema": "civictrace-trust-policy-v1",
        "keys": [{**package.manifest["signer"], "status": status}],
    }


def _refresh(members: dict[str, bytes], private: Ed25519PrivateKey | None = None) -> bytes:
    """Attacker repairs unsigned hashes; a supplied key simulates a malicious signer."""
    manifest = json.loads(members["manifest.json"])
    for entry in manifest["files"]:
        content = members[entry["path"]]
        entry.update(bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
    manifest["snapshot_digest"] = hashlib.sha256(members["snapshot.json"]).hexdigest()
    return _sign_manifest(members, manifest, private)


def _sign_manifest(
    members: dict[str, bytes], manifest: dict[str, Any], private: Ed25519PrivateKey | None
) -> bytes:
    encoded = canonical_bytes(manifest)
    signature = json.loads(members["signature.json"])
    signature["manifest_digest"] = hashlib.sha256(encoded).hexdigest()
    if private:
        signature["value"] = private.sign(SIGNING_CONTEXT + encoded).hex()
    members.update({"manifest.json": encoded, "signature.json": canonical_bytes(signature)})
    return _zip(members)


def _invalid(data: bytes, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    result = verify_package_bytes(data, trust_policy=policy)
    assert not result["ok"] and not result["trusted"] and result["status"] == "invalid"
    assert result["errors"] and any(not check["pass"] for check in result["checks"])
    assert "opaque-evil-secret" not in json.dumps(result)
    return result


def test_roundtrip_deterministic_full_inventory_and_signing_context(
    snapshot: Snapshot,
    private: Ed25519PrivateKey,
    package: AssembledPackage,
) -> None:
    assert _assemble(snapshot, private) == package
    result = verify_package_bytes(package.data)
    assert result["ok"] and not result["trusted"]
    assert result["status"] == "cryptographically_consistent"
    assert result["warnings"] == ["signer_not_externally_trusted"]
    contents = _members(package.data)
    assert set(contents) == set(PACKAGE_FILES) and len(contents) == 6
    assert package.manifest["authentication"] == ["manifest.json", "signature.json"]
    assert [entry["path"] for entry in package.manifest["files"]] == sorted(integrity.CONTENT_MEDIA)
    assert package.manifest_digest == hashlib.sha256(contents["manifest.json"]).hexdigest()
    assert package.snapshot_digest == hashlib.sha256(contents["snapshot.json"]).hexdigest()
    public = private.public_key()
    public.verify(
        bytes.fromhex(package.signature["value"]), SIGNING_CONTEXT + contents["manifest.json"]
    )
    with pytest.raises(InvalidSignature):
        public.verify(bytes.fromhex(package.signature["value"]), contents["manifest.json"])
    assert private.private_bytes_raw().hex().encode() not in package.data


@pytest.mark.parametrize(
    "member", ["report.html", "report.pdf", "snapshot.json", "schemas/disclosure-v2.json"]
)
@pytest.mark.parametrize("repair_unsigned_hashes", [False, True])
def test_all_content_tampering_requires_signature(
    package: AssembledPackage,
    member: str,
    repair_unsigned_hashes: bool,
) -> None:
    contents = _members(package.data)
    contents[member] += b"opaque-evil-secret"
    changed = _refresh(contents) if repair_unsigned_hashes else _zip(contents)
    _invalid(changed)


@pytest.mark.parametrize(
    "action",
    [
        "remove",
        "add",
        "duplicate",
        "rename",
        "unsafe",
        "nul",
        "case",
        "backslash",
        "absolute",
        "unicode",
    ],
)
def test_closed_zip_layout(package: AssembledPackage, action: str) -> None:
    entries = list(_members(package.data).items())
    if action == "remove":
        entries.pop()
    elif action == "add":
        entries.append(("opaque-evil-secret.txt", b"extra"))
    elif action == "duplicate":
        entries.append(entries[0])
    else:
        names = {
            "rename": "renamed.json",
            "unsafe": "../opaque-evil-secret",
            "nul": "snapshot.json\x00opaque-evil-secret",
            "case": "SNAPSHOT.JSON",
            "backslash": "schemas\\disclosure-v2.json",
            "absolute": "/snapshot.json",
            "unicode": "snаpshot.json",
        }
        # ZipFile itself truncates NUL names: patch the wire name below instead.
        name = names[action]
        if action == "nul":
            changed = package.data.replace(b"snapshot.json", b"snapshot\x00json")
            _invalid(changed)
            return
        entries[0] = (name, entries[0][1])
    _invalid(_zip(entries))


@pytest.mark.parametrize("member", ["manifest.json", "signature.json"])
@pytest.mark.parametrize(
    "mutation",
    [
        "pretty",
        "newline",
        "duplicate",
        "malformed",
        "array",
        "null",
        "extra",
        "bom",
        "float",
        "nonfinite",
        "legacy",
    ],
)
def test_strict_canonical_envelopes(package: AssembledPackage, member: str, mutation: str) -> None:
    contents = _members(package.data)
    value = json.loads(contents[member])
    if mutation == "pretty":
        changed = json.dumps(value, indent=2).encode()
    elif mutation == "newline":
        changed = contents[member] + b"\n"
    elif mutation == "duplicate":
        changed = b'{"schema":"opaque-evil-secret",' + contents[member][1:]
    elif mutation in ("malformed", "array", "null", "bom"):
        changed = {
            "malformed": b"{",
            "array": b"[]",
            "null": b"null",
            "bom": b"\xef\xbb\xbf" + contents[member],
        }[mutation]
    else:
        if mutation == "legacy":
            value["schema"] = "civictrace-evidence-package-v1"
        else:
            value["extra"] = {
                "extra": "opaque-evil-secret",
                "float": 1.0,
                "nonfinite": float("nan"),
            }[mutation]
        changed = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    contents[member] = changed
    _invalid(_zip(contents))


@pytest.mark.parametrize(
    "field,value",
    [
        ("inventory_version", "inventory-v1"),
        ("disclosure_policy", "other"),
        ("review_snapshot_id", "review2"),
        ("material_digest", "e" * 64),
        ("pdf_renderer", "other-renderer"),
        ("case_id", "case2"),
        ("claims", []),
        ("authentication", ["manifest.json"]),
    ],
)
def test_manifest_metadata_authenticated(package: AssembledPackage, field: str, value: Any) -> None:
    contents = _members(package.data)
    manifest = json.loads(contents["manifest.json"])
    manifest[field] = value
    _invalid(_sign_manifest(contents, manifest, None))


@pytest.mark.parametrize(
    "field,value",
    [
        ("review_snapshot_id", "different"),
        ("material_digest", "e" * 64),
        ("case_id", "different"),
        ("claims", [{"claim_id": "claim1", "version_id": "cv1", "version_no": 2}]),
    ],
)
def test_signed_manifest_identity_must_match_snapshot(
    package: AssembledPackage,
    private: Ed25519PrivateKey,
    field: str,
    value: Any,
) -> None:
    members = _members(package.data)
    manifest = json.loads(members["manifest.json"])
    manifest[field] = value
    assert _invalid(_sign_manifest(members, manifest, private))["errors"] == ["snapshot_identity"]


@pytest.mark.parametrize(
    "mutation",
    [
        "value",
        "signer_id",
        "key_id",
        "fingerprint",
        "key",
        "manifest_digest",
        "nonascii",
        "too_long",
        "reorder",
    ],
)
def test_signer_envelope_and_canonical_key_order(package: AssembledPackage, mutation: str) -> None:
    contents = _members(package.data)
    signature = json.loads(contents["signature.json"])
    if mutation in ("signer_id", "key_id", "fingerprint"):
        signature["signer"][mutation] = "a" * 64
    elif mutation == "key":
        signature["signer"]["public_key_hex"] = "a" * 64
    elif mutation == "manifest_digest":
        signature["manifest_digest"] = "a" * 64
    elif mutation == "nonascii":
        signature["signer"]["signer_id"] = "café"
    elif mutation == "too_long":
        signature["signer"]["key_id"] = "x" * 161
    elif mutation == "reorder":
        signature = dict(reversed(list(signature.items())))
        contents["signature.json"] = json.dumps(signature, separators=(",", ":")).encode()
        _invalid(_zip(contents))
        return
    else:
        signature["value"] = "0" * 128
    contents["signature.json"] = canonical_bytes(signature)
    _invalid(_zip(contents))


def test_full_fingerprint_recomputed_even_without_external_trust(
    package: AssembledPackage,
    private: Ed25519PrivateKey,
) -> None:
    contents = _members(package.data)
    manifest = json.loads(contents["manifest.json"])
    signature = json.loads(contents["signature.json"])
    manifest["signer"]["fingerprint"] = "0" * 64
    signature["signer"] = manifest["signer"]
    contents["signature.json"] = canonical_bytes(signature)
    result = _invalid(_sign_manifest(contents, manifest, private))
    assert result["errors"] == ["signer_fingerprint"]


def test_snapshot_and_embedded_schema_require_canonical_bytes(
    package: AssembledPackage,
    private: Ed25519PrivateKey,
) -> None:
    for member in ("snapshot.json", "schemas/disclosure-v2.json"):
        contents = _members(package.data)
        contents[member] += b"\n"
        _invalid(_refresh(contents, private))


@pytest.mark.parametrize("change", ["path", "media", "length", "hash", "duplicate", "omit"])
def test_signed_inventory_itself_is_exhaustive(
    package: AssembledPackage,
    private: Ed25519PrivateKey,
    change: str,
) -> None:
    contents = _members(package.data)
    manifest = json.loads(contents["manifest.json"])
    files = manifest["files"]
    if change == "duplicate":
        files[0] = files[1]
    elif change == "omit":
        files.pop()
    else:
        field, value = {
            "path": ("path", "snapshot.json"),
            "media": ("media_type", "text/plain"),
            "length": ("bytes", files[0]["bytes"] + 1),
            "hash": ("sha256", "e" * 64),
        }[change]
        files[0][field] = value
    _invalid(_sign_manifest(contents, manifest, private))


def test_unsigned_and_legacy_rejected(package: AssembledPackage) -> None:
    contents = _members(package.data)
    contents["signature.json"] = canonical_bytes({"unsigned": True})
    _invalid(_zip(contents))
    del contents["signature.json"]
    contents["schemas/package-v1.json"] = contents.pop("schemas/disclosure-v2.json")
    _invalid(_zip(contents))


def test_external_trust_and_revocation(package: AssembledPackage) -> None:
    policy = _policy(package)
    result = verify_package_bytes(package.data, trust_policy=policy)
    assert result["ok"] and result["trusted"] and result["status"] == "trusted_signer"
    assert not result["warnings"]
    _invalid(package.data, _policy(package, "revoked"))
    unknown = verify_package_bytes(
        package.data, trust_policy={"schema": "civictrace-trust-policy-v1", "keys": []}
    )
    assert unknown["status"] == "cryptographically_consistent"


def test_unknown_signer_rotation_and_identity_mismatch(
    snapshot: Snapshot,
    package: AssembledPackage,
) -> None:
    other = _assemble(snapshot, Ed25519PrivateKey.generate(), key_id="key2")
    assert verify_package_bytes(other.data, trust_policy=_policy(package))["status"] == (
        "cryptographically_consistent"
    )
    rotation = _policy(package)
    rotation["keys"] += _policy(other)["keys"]
    for current in (other, package):
        assert verify_package_bytes(current.data, trust_policy=rotation)["trusted"]
    replacement = _assemble(snapshot, Ed25519PrivateKey.generate())
    _invalid(replacement.data, _policy(package))
    for key in ("signer_id", "key_id"):
        mismatch = _policy(package)
        mismatch["keys"][0][key] = "different"
        _invalid(package.data, mismatch)


def test_package_cannot_supply_its_own_trust_policy(
    snapshot: Snapshot,
    package: AssembledPackage,
) -> None:
    impostor = _assemble(snapshot, Ed25519PrivateKey.generate())
    assert verify_package_bytes(impostor.data)["status"] == "cryptographically_consistent"
    _invalid(impostor.data, _policy(package))
    members = _members(impostor.data)
    members["trust-policy.json"] = canonical_bytes(_policy(impostor))
    _invalid(_zip(members))


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_status",
        "hash",
        "upper",
        "short",
        "extra",
        "duplicate",
        "conflict",
        "alias",
        "list",
        "boolean",
    ],
)
def test_malformed_or_conflicting_trust_policy(package: AssembledPackage, mutation: str) -> None:
    policy: Any = _policy(package)
    key = policy["keys"][0]
    if mutation == "duplicate":
        policy["keys"].append(copy.deepcopy(key))
    elif mutation == "conflict":
        policy["keys"].append({**key, "status": "revoked"})
    elif mutation == "alias":
        policy["keys"].append({**key, "key_id": "alias"})
    elif mutation in ("list", "boolean"):
        policy = [] if mutation == "list" else True
    else:
        field, value = {
            "unknown_status": ("status", "active"),
            "hash": ("fingerprint", "a" * 64),
            "upper": ("public_key_hex", key["public_key_hex"].upper()),
            "short": ("public_key_hex", "00"),
            "extra": ("unexpected", "secret"),
        }[mutation]
        key[field] = value
    with pytest.raises(ValueError, match="^trust_policy_invalid$"):
        parse_trust_policy(policy)
    _invalid(package.data, policy)


def test_trust_json_duplicate_keys_and_copy(package: AssembledPackage, tmp_path: Path) -> None:
    raw = canonical_bytes(_policy(package))
    with pytest.raises(ValueError, match="^trust_policy_invalid$"):
        parse_trust_policy(b'{"keys":[],' + raw[1:])
    original = _policy(package)
    parsed = parse_trust_policy(original)
    parsed["keys"].clear()
    assert original["keys"]
    path = tmp_path / "trust.json"
    path.write_bytes(raw)
    assert load_trust_policy(path) == original
    path.write_bytes(b"opaque-evil-secret")
    with pytest.raises(ValueError, match="^trust_policy_invalid$"):
        load_trust_policy(path)


def test_local_schema_is_valid_and_unicode_narrative_canonical(snapshot: Snapshot) -> None:
    Draft202012Validator.check_schema(SCHEMA_DOCUMENT)
    Draft202012Validator(SCHEMA_DOCUMENT).validate(snapshot)
    validate_snapshot(snapshot)
    snapshot["case"]["title"] = "Café — மனிதம்"
    assert "Café".encode() in canonical_bytes(snapshot)
    assert canonical_bytes({"z": 0, "a": "é"}) == b'{"a":"\xc3\xa9","z":0}'
    validate_snapshot(snapshot)


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        {"bad": float("-inf")},
        {"nonascii-é": 1},
        {1: "a"},
        (1, 2),
        2**64,
        "\ud800",
    ],
)
def test_canonical_rejects_non_json_and_nonfinite(value: Any) -> None:
    with pytest.raises(ValueError):
        canonical_bytes(value)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.update(unknown="opaque-evil-secret"),
        lambda s: s["case"].update(unknown="opaque-evil-secret"),
        lambda s: s["claims"][0].update(assertion={"opaque": "opaque-evil-secret"}),
        lambda s: s.update(audit_excerpt=[{"action": "private"}]),
        lambda s: s["claims"][0]["computations"][0].pop("params"),
        lambda s: s["claims"][0]["computations"][0].pop("assumptions"),
        lambda s: s.update(material_digest="A" * 64),
        lambda s: s.update(review_snapshot_id="bad/id"),
        lambda s: s["claims"][0].update(version_no=True),
        lambda s: s["claims"][0]["links"][0].update(status="approved"),
        lambda s: s["targets"]["table_cell:t1"].update(confidence=1.1),
        lambda s: s["claims"][0]["computations"][0]["params"].update(float=1.25),
        lambda s: s["claims"][0]["computations"][0]["inputs"]["permitted"].update(
            verification=True
        ),
        lambda s: s["claims"][0]["computations"][0]["inputs"]["permitted"].update(
            reviewer="bad/id"
        ),
        lambda s: s["claims"][0]["computations"][0]["inputs"]["permitted"].update(
            target_digest="bad"
        ),
        lambda s: s["claims"][0]["computations"][0]["inputs"]["permitted"].update(unknown="secret"),
    ],
)
def test_closed_projection_rejects_unknown_or_invalid_fields(
    snapshot: Snapshot,
    mutate: Callable[[Snapshot], Any],
) -> None:
    mutate(snapshot)
    with pytest.raises(ValueError) as exc:
        validate_snapshot(snapshot)
    assert "opaque-evil-secret" not in str(exc.value)
    assert not Draft202012Validator(SCHEMA_DOCUMENT).is_valid(snapshot)


@pytest.mark.parametrize(
    "mutation",
    [
        "target",
        "source",
        "target_identity",
        "version",
        "correction",
        "control",
        "duplicate_id",
        "duplicate_recipe",
        "input_source",
        "output",
        "digest",
        "redacted",
        "opaque",
        "nonfinite_tolerance",
        "huge_factor",
        "recipe_version",
        "params",
        "embedded_schema",
    ],
)
def test_malicious_signer_cannot_bypass_local_validation(
    package: AssembledPackage,
    private: Ed25519PrivateKey,
    mutation: str,
) -> None:
    contents = _members(package.data)
    snapshot = json.loads(contents["snapshot.json"])
    claim = snapshot["claims"][0]
    comp = claim["computations"][0]
    if mutation == "target":
        del snapshot["targets"]["table_cell:t1"]
    elif mutation == "source":
        snapshot["corpus_manifest"].clear()
    elif mutation == "target_identity":
        snapshot["targets"]["table_cell:t1"]["target_id"] = "different"
    elif mutation == "version":
        claim["versions"][1]["version_no"] = 3
    elif mutation == "correction":
        snapshot["corrections"][0]["prior_version_id"] = "unknown"
    elif mutation == "control":
        snapshot["source_control"][0]["selected"] = "unknown"
    elif mutation == "duplicate_id":
        claim["links"].append(claim["links"][0])
    elif mutation == "duplicate_recipe":
        claim["computations"].append({**comp, "id": "different"})
    elif mutation == "input_source":
        comp["inputs"]["permitted"]["source_version_id"] = "unknown"
    elif mutation == "output":
        comp["outputs"]["delta"] = "0"
        comp["result_digest"] = canonical_digest(
            comp["recipe_version"], CODE_VERSION, comp["inputs"], comp["outputs"]
        )
    elif mutation == "digest":
        comp["result_digest"] = "a" * 64
    elif mutation in ("redacted", "opaque"):
        comp["inputs"]["permitted"]["raw"] = "[REDACTED]" if mutation == "redacted" else "opaque"
    elif mutation == "nonfinite_tolerance":
        comp["tolerance"]["absolute"] = "NaN"
    elif mutation == "huge_factor":
        comp["params"]["conversion_rule"] = {
            "factor": "1e999999999",
            "authority": "a",
            "reviewer": "r",
        }
    elif mutation == "recipe_version":
        comp["recipe_version"] = RECIPE_VERSIONS["identifier_equality"]
    elif mutation == "params":
        comp["params"]["conversion_rule"] = []
    else:
        contents["schemas/disclosure-v2.json"] = canonical_bytes({"type": "object"})
    contents["snapshot.json"] = canonical_bytes(snapshot)
    _invalid(_refresh(contents, private))


@pytest.mark.parametrize("recipe", list(RECIPE_VERSIONS))
def test_replay_all_recipes_with_parameters(
    snapshot: Snapshot,
    private: Ed25519PrivateKey,
    recipe: str,
) -> None:
    comp = snapshot["claims"][0]["computations"][0]
    prototype = comp["inputs"]["permitted"]
    params: dict[str, Any] = {}
    if recipe == "quantity_permitted_vs_invoiced":
        raws = {"permitted": "1200 m", "invoiced": "1260000 mm"}
        outputs = compute_quantity_variance(
            raws["permitted"], raws["invoiced"], comp["tolerance"], {("mm", "m"): "0.001"}
        )
    elif recipe == "amount_line_recomputation":
        raws = {"quantity": "12 m", "rate": "INR 2.50", "tax": "INR 1.00"}
        outputs = compute_amount_line(raws["quantity"], raws["rate"], raws["tax"])
    elif recipe == "milestone_date_comparison":
        raws = {"planned": "2024-01-01", "actual": "2024-01-06"}
        params = {"calendar": "business-day-v1", "inclusive": True}
        outputs = compute_milestone_variance(
            raws["planned"], raws["actual"], params["calendar"], params["inclusive"]
        )
    else:
        raws = {"first": "CT-01", "second": "CT 01"}
        outputs = compute_identifier_equality(raws["first"], raws["second"])
    inputs = {role: {**prototype, "raw": raw} for role, raw in raws.items()}
    comp.update(
        recipe=recipe,
        recipe_version=RECIPE_VERSIONS[recipe],
        inputs=inputs,
        outputs=outputs,
        params=params,
        result_digest=canonical_digest(RECIPE_VERSIONS[recipe], CODE_VERSION, inputs, outputs),
    )
    package = _assemble(snapshot, private)
    assert verify_package_bytes(package.data)["ok"]
    if recipe == "milestone_date_comparison":
        contents = _members(package.data)
        comp["params"]["inclusive"] = False
        contents["snapshot.json"] = canonical_bytes(snapshot)
        _invalid(_refresh(contents, private))


def test_exact_integer_tolerance_is_replayable(
    snapshot: Snapshot,
    private: Ed25519PrivateKey,
) -> None:
    comp = snapshot["claims"][0]["computations"][0]
    comp["tolerance"]["absolute"] = 10
    assert verify_package_bytes(_assemble(snapshot, private).data)["ok"]


@pytest.mark.parametrize(
    "payload",
    [
        b"[" * (MAX_JSON_DEPTH + 1) + b"0" + b"]" * (MAX_JSON_DEPTH + 1),
        b"[" + b"0," * (MAX_JSON_NODES + 1) + b"0]",
        b'"' + b"x" * (MAX_JSON_STRING + 1) + b'"',
        b'{"nested":{"same":1,"same":2}}',
        b'{"number":NaN}',
        b'{"number":1e9999}',
    ],
)
def test_json_resource_bounds_before_recursive_use(payload: bytes) -> None:
    with pytest.raises(ValueError):
        parse_json(payload)


def test_recursive_python_input_is_bounded() -> None:
    value: dict[str, Any] = {}
    value["cycle"] = value
    with pytest.raises(ValueError, match="^json_limits$"):
        canonical_bytes(value)


@pytest.mark.parametrize(
    "mutation",
    [
        "count",
        "disk",
        "zip64",
        "tail",
        "comment",
        "preamble",
        "encrypted",
        "descriptor",
        "method",
        "symlink",
        "extra",
        "size",
        "ratio",
        "local_name",
        "overlap",
        "crc",
    ],
)
def test_hostile_zip_preflight(package: AssembledPackage, mutation: str) -> None:
    raw = bytearray(package.data)
    cd = struct.unpack_from("<L", raw, len(raw) - 6)[0]
    if mutation == "count":
        struct.pack_into("<HH", raw, len(raw) - 14, 65535, 65535)
    elif mutation == "disk":
        struct.pack_into("<H", raw, len(raw) - 18, 1)
    elif mutation == "zip64":
        struct.pack_into("<L", raw, len(raw) - 6, 0xFFFFFFFF)
    elif mutation == "tail":
        raw.extend(b"opaque-evil-secret")
    elif mutation == "comment":
        struct.pack_into("<H", raw, len(raw) - 2, 1)
    elif mutation == "preamble":
        raw[:0] = b"opaque-evil-secret"
    elif mutation in ("encrypted", "descriptor"):
        struct.pack_into("<H", raw, cd + 8, 1 if mutation == "encrypted" else 8)
    elif mutation == "method":
        struct.pack_into("<H", raw, cd + 10, zipfile.ZIP_BZIP2)
    elif mutation == "symlink":
        struct.pack_into("<L", raw, cd + 38, (stat.S_IFLNK | 0o777) << 16)
    elif mutation == "extra":
        struct.pack_into("<H", raw, cd + 30, 20)
    elif mutation == "size":
        struct.pack_into("<L", raw, cd + 24, integrity.MAX_MEMBER_BYTES + 1)
    elif mutation == "ratio":
        struct.pack_into("<LL", raw, cd + 20, 1, 500)
    elif mutation == "local_name":
        raw[30] = ord("x")
    elif mutation == "overlap":
        struct.pack_into("<L", raw, cd + 42, 1)
    elif mutation == "crc":
        name_len = struct.unpack_from("<H", raw, 26)[0]
        raw[30 + name_len] ^= 1
    _invalid(bytes(raw))


def test_preflight_count_and_size_before_decompressor_allocation(
    package: AssembledPackage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("decompression allocated before declaration check")

    monkeypatch.setattr(zlib, "decompressobj", forbidden)
    raw = bytearray(_zip(_members(package.data), zipfile.ZIP_DEFLATED))
    struct.pack_into("<HH", raw, len(raw) - 14, 7, 7)
    assert _invalid(bytes(raw))["errors"] == ["zip_member_count"]
    raw = bytearray(package.data)
    cd = struct.unpack_from("<L", raw, len(raw) - 6)[0]
    struct.pack_into("<L", raw, cd + 24, integrity.MAX_MEMBER_BYTES + 1)
    assert _invalid(bytes(raw))["errors"] == ["zip_member_limit"]


def test_compressed_total_and_member_limits_without_large_allocations(
    package: AssembledPackage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(integrity, "MAX_PACKAGE_BYTES", len(package.data) - 1)
        assert _invalid(package.data)["errors"] == ["zip_compressed_limit"]
    with monkeypatch.context() as patch:
        patch.setattr(integrity, "MAX_TOTAL_BYTES", 100)
        assert _invalid(package.data)["errors"] == ["zip_total_limit"]
    with monkeypatch.context() as patch:
        patch.setattr(integrity, "MAX_MEMBER_BYTES", 100)
        assert _invalid(package.data)["errors"] == ["zip_member_limit"]
    contents = _members(package.data)
    contents["report.html"] = b"x" * 30_000
    assert _invalid(_zip(contents, zipfile.ZIP_DEFLATED))["errors"] == ["zip_ratio_limit"]


def test_supported_deflate_and_actual_expansion_declaration_checks(
    package: AssembledPackage,
) -> None:
    raw = _zip(_members(package.data), zipfile.ZIP_DEFLATED)
    assert verify_package_bytes(raw)["ok"]
    # Lie consistently in both headers. ZipExtFile can silently truncate to this
    # declared size; our bounded raw decoder counts the actual expanded bytes.
    data = bytearray(raw)
    cd = struct.unpack_from("<L", data, len(data) - 6)[0]
    local = struct.unpack_from("<L", data, cd + 42)[0]
    struct.pack_into("<L", data, cd + 24, 1)
    struct.pack_into("<L", data, local + 22, 1)
    assert _invalid(bytes(data))["errors"] == ["zip_declaration"]


def test_stream_chunks_are_actually_bounded(
    package: AssembledPackage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = zlib.decompressobj
    lengths: list[int] = []

    class Decoder:
        def __init__(self, *args: Any) -> None:
            self.delegate = original(*args)

        def decompress(self, data: Any, maximum: int) -> bytes:
            assert maximum == 8192
            assert len(data) <= 8192
            out: bytes = self.delegate.decompress(data, maximum)
            lengths.append(len(out))
            return out

        def __getattr__(self, name: str) -> Any:
            return getattr(self.delegate, name)

    monkeypatch.setattr(zlib, "decompressobj", Decoder)
    assert verify_package_bytes(_zip(_members(package.data), zipfile.ZIP_DEFLATED))["ok"]
    assert lengths and max(lengths) <= 8192


def _raw_deflate_zip(
    contents: dict[str, bytes],
    *,
    declared_html: int | None = None,
    tail: bytes = b"",
    truncate: bool = False,
) -> bytes:
    """Tiny real raw archives with deliberately dishonest compression declarations."""
    local = bytearray()
    central = bytearray()
    for name, value in sorted(contents.items()):
        encoded = name.encode()
        payload = zlib.compress(value)[2:-4]
        size = len(value)
        if name == "report.html":
            payload = payload[:-1] if truncate else payload + tail
            size = declared_html if declared_html is not None else size
        crc = zlib.crc32(value)
        offset = len(local)
        local += (
            struct.pack(
                "<4s5H3L2H",
                b"PK\x03\x04",
                20,
                0,
                8,
                0,
                33,
                crc,
                len(payload),
                size,
                len(encoded),
                0,
            )
            + encoded
            + payload
        )
        central += (
            struct.pack(
                "<4s6H3L5H2L",
                b"PK\x01\x02",
                20,
                20,
                0,
                8,
                0,
                33,
                crc,
                len(payload),
                size,
                len(encoded),
                0,
                0,
                0,
                0,
                0,
                offset,
            )
            + encoded
        )
    return bytes(
        local
        + central
        + struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 6, 6, len(central), len(local), 0)
    )


@pytest.mark.parametrize("mutation", ["tail", "concatenated", "truncated"])
def test_deflate_stream_completeness_and_tails(package: AssembledPackage, mutation: str) -> None:
    tail = b"opaque-evil-secret" if mutation == "tail" else b""
    if mutation == "concatenated":
        tail = zlib.compress(b"opaque-evil-secret")[2:-4]
    _invalid(_raw_deflate_zip(_members(package.data), tail=tail, truncate=mutation == "truncated"))


def test_actual_stream_budget_with_forged_declared_length(
    package: AssembledPackage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = _members(package.data)
    maximum = max(map(len, members.values())) + 100
    members["report.html"] = bytes(range(256)) * 100
    monkeypatch.setattr(integrity, "MAX_MEMBER_BYTES", maximum)
    hostile = _raw_deflate_zip(members, declared_html=maximum)
    assert _invalid(hostile)["errors"] == ["zip_stream_limit"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"signer_id": "bad/id"},
        {"key_id": ""},
        {"pdf_renderer": ""},
        {"pdf_renderer": "é"},
        {"html": "not-bytes"},
        {"pdf": "not-bytes"},
    ],
)
def test_builder_configuration_fails_closed(
    snapshot: Snapshot,
    private: Ed25519PrivateKey,
    kwargs: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):
        _assemble(snapshot, private, **kwargs)


def test_no_unsigned_builder_mode(snapshot: Snapshot) -> None:
    for raw in (b"", b"bad", b"x" * 64):
        with pytest.raises(ValueError, match="^signing_configuration$"):
            assemble_package(
                snapshot,
                html=b"html",
                pdf=b"pdf",
                pdf_renderer="native",
                signer_id="s",
                key_id="k",
                private_key=raw,
            )


def _cli(path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    # Executed verifier must remain DB/application/PDF-parser independent even
    # though pytest's shared conftest imports the wider application separately.
    runner = (
        "import builtins,runpy,sys; original=builtins.__import__; "
        'exec("def guarded(name,*a,**kw):\\n '
        "assert not name.startswith(('sqlalchemy','civictrace.application','fitz','pymupdf'))\\n "
        'return original(name,*a,**kw)"); '
        "builtins.__import__=guarded; "
        "sys.argv=['scripts/verify_package.py']+sys.argv[1:]; "
        "runpy.run_path('scripts/verify_package.py',run_name='__main__')"
    )
    return subprocess.run(  # noqa: S603 — fixed local interpreter/script, no shell
        [sys.executable, "-c", runner, "--package", str(path), *arguments],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def test_cli_trusted_untrusted_invalid_and_external_policy(
    package: AssembledPackage,
    tmp_path: Path,
) -> None:
    path = tmp_path / "package.zip"
    path.write_bytes(package.data)
    result = _cli(path, "--json")
    assert result.returncode == 3, result.stderr
    assert json.loads(result.stdout)["status"] == "cryptographically_consistent"
    plain = _cli(path)
    assert plain.returncode == 3 and "VERIFIED" not in plain.stdout
    policy_path = tmp_path / "trust.json"
    policy_path.write_bytes(canonical_bytes(_policy(package)))
    trusted = _cli(path, "--json", "--trust-policy", str(policy_path))
    assert trusted.returncode == 0, trusted.stderr
    assert json.loads(trusted.stdout)["trusted"]
    policy_path.write_bytes(canonical_bytes(_policy(package, "revoked")))
    revoked = _cli(path, "--json", "--trust-policy", str(policy_path))
    assert revoked.returncode == 1 and not json.loads(revoked.stdout)["ok"]
    policy_path.write_bytes(b"opaque-evil-secret")
    malformed = _cli(path, "--json", "--trust-policy", str(policy_path))
    assert malformed.returncode == 1 and "opaque-evil-secret" not in malformed.stdout
    path.write_bytes(b"opaque-evil-secret")
    invalid = _cli(path, "--json")
    assert invalid.returncode == 1 and json.loads(invalid.stdout)["status"] == "invalid"
    missing = _cli(tmp_path / "opaque-evil-secret")
    assert missing.returncode == 1 and "opaque-evil-secret" not in missing.stdout


def test_cli_stat_limit_with_sparse_file(tmp_path: Path) -> None:
    path = tmp_path / "oversized.zip"
    with path.open("wb") as stream:
        stream.truncate(integrity.MAX_PACKAGE_BYTES + 1)
    result = _cli(path, "--json")
    assert result.returncode == 1
    assert json.loads(result.stdout)["errors"] == ["input_limits"]
