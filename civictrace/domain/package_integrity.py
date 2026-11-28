"""Pure signed disclosure-v2 assembly and hostile, non-extracting verification.

The caller owns authorization, frozen approval, redaction and artifact inspection.
The verifier authenticates bytes and replays disclosed arithmetic, not truth or
human judgment. A package's public key never establishes external trust.
Compressed members require an explicit decoder port; the pure default never
executes an untrusted native decompressor in the caller's process.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import struct
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, DecimalException
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from civictrace.domain.claims import METADATA_FIELDS
from civictrace.domain.package_contract import (
    ASCII,
    DISCLOSURE_POLICY,
    ID,
    INVENTORY_VERSION,
    PACKAGE_FILES,
    PACKAGE_SCHEMA,
    SCHEMA_DOCUMENT,
    SHA256,
    bound_json,
    canonical_bytes,
    parse_json,
    validate_shape,
    validate_snapshot,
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

MAX_PACKAGE_BYTES = 16 * 1024 * 1024
MAX_MEMBER_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200
MAX_POLICY_BYTES = 256 * 1024
CHUNK_BYTES = 8192
SIGNING_CONTEXT = b"CivicTrace:disclosure-manifest:v2\x00"
DISCLAIMER = (
    "Cryptographic consistency is not factual truth, disclosure safety, or independent proof "
    "of human judgment or current approval/withdrawal status. "
    "Signer trust requires an external operator policy."
)
ENVELOPE_FILES = ("manifest.json", "signature.json")
CONTENT_MEDIA = {
    "snapshot.json": "application/json",
    "report.html": "text/html",
    "report.pdf": "application/pdf",
    "schemas/disclosure-v2.json": "application/json",
}
ZIP_DATE = (2026, 1, 1, 0, 0, 0)
SAFE_ERROR_CODES = frozenset(
    {
        "trust_policy_invalid",
        "zip_compressed_limit",
        "zip_eocd",
        "zip_member_count",
        "zip_directory",
        "zip_unsupported",
        "zip_layout",
        "zip_member_limit",
        "zip_ratio_limit",
        "zip_declaration",
        "zip_total_limit",
        "zip_local_header",
        "zip_overlap_or_hidden_data",
        "zip_stream_limit",
        "zip_compression_tail",
        "zip_compression_stream",
        "zip_processing_required",
        "json_limits",
        "json_key",
        "json_string",
        "json_integer",
        "json_number",
        "json_type",
        "json_parse",
        "json_duplicate_key",
        "json_noncanonical",
        "schema_shape",
        "schema_constant",
        "schema_enum",
        "schema_type",
        "schema_limits",
        "schema_required",
        "schema_extra_field",
        "schema_pattern",
        "schema_number",
        "envelope_identity",
        "signer_fingerprint",
        "manifest_digest",
        "inventory_layout",
        "inventory_content",
        "embedded_schema",
        "snapshot_identity",
        "snapshot_duplicate_identity",
        "citation_identity",
        "citation_source",
        "claim_version",
        "control_reference",
        "correction_reference",
        "citation_shape",
        "computation_replay",
        "trust_identity_mismatch",
        "trust_key_revoked",
    }
)


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


SIGNER_SHAPE = _object(
    {"signer_id": ID, "key_id": ID, "fingerprint": SHA256, "public_key_hex": SHA256}
)
MANIFEST_SHAPE = _object(
    {
        "schema": {"const": PACKAGE_SCHEMA},
        "inventory_version": {"const": INVENTORY_VERSION},
        "disclosure_policy": {"const": DISCLOSURE_POLICY},
        "snapshot_digest": SHA256,
        "material_digest": SHA256,
        "review_snapshot_id": ID,
        "case_id": ID,
        "claims": {
            "type": "array",
            "minItems": 1,
            "maxItems": 128,
            "items": _object(
                {"claim_id": ID, "version_id": ID, "version_no": {"type": "integer", "minimum": 1}}
            ),
        },
        "pdf_renderer": {**ASCII, "minLength": 1},
        "signer": SIGNER_SHAPE,
        "authentication": {"const": list(ENVELOPE_FILES)},
        "files": {
            "type": "array",
            "minItems": 4,
            "maxItems": 4,
            "items": _object(
                {
                    "path": {"type": "string", "enum": list(CONTENT_MEDIA)},
                    "media_type": ASCII,
                    "bytes": {"type": "integer", "minimum": 0, "maximum": MAX_MEMBER_BYTES},
                    "sha256": SHA256,
                }
            ),
        },
    }
)
SIGNATURE_SHAPE = _object(
    {
        "schema": {"const": "civictrace-disclosure-signature-v2"},
        "alg": {"const": "Ed25519"},
        "signer": SIGNER_SHAPE,
        "manifest_digest": SHA256,
        "value": {"type": "string", "pattern": r"^[a-f0-9]{128}$", "maxLength": 128},
    }
)
POLICY_SHAPE = _object(
    {
        "schema": {"const": "civictrace-trust-policy-v1"},
        "keys": {
            "type": "array",
            "maxItems": 256,
            "items": _object(
                {
                    "signer_id": ID,
                    "key_id": ID,
                    "public_key_hex": SHA256,
                    "fingerprint": SHA256,
                    "status": {"type": "string", "enum": ["trusted", "revoked"]},
                }
            ),
        },
    }
)


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class AssembledPackage:
    data: bytes
    manifest: dict[str, Any]
    signature: dict[str, Any]
    snapshot_digest: str
    manifest_digest: str


def parse_trust_policy(payload: Any) -> dict[str, Any]:
    """Accept a decoded object or JSON bytes/text; return an isolated validated copy."""
    try:
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        if isinstance(payload, bytes):
            if len(payload) > MAX_POLICY_BYTES:
                raise ValueError("trust_policy_invalid")
            payload = parse_json(payload, floats=False)
        bound_json(payload, floats=False)
        validate_shape(payload, POLICY_SHAPE)
        identities: set[tuple[str, str]] = set()
        fingerprints: set[str] = set()
        for key in payload["keys"]:
            identity = (key["signer_id"], key["key_id"])
            if identity in identities or key["fingerprint"] in fingerprints:
                raise ValueError("trust_policy_invalid")
            if _hash(bytes.fromhex(key["public_key_hex"])) != key["fingerprint"]:
                raise ValueError("trust_policy_invalid")
            identities.add(identity)
            fingerprints.add(key["fingerprint"])
        encoded = canonical_bytes(payload)
        if len(encoded) > MAX_POLICY_BYTES:
            raise ValueError("trust_policy_invalid")
        result: dict[str, Any] = parse_json(encoded, floats=False)
        return result
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("trust_policy_invalid") from None


def _bounded_read(path: str | os.PathLike[str], maximum: int) -> bytes:
    """Stat and fstat before bounded reads; do not consume FIFOs/devices."""
    try:
        target = Path(path)
        metadata = target.stat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > maximum:
            raise ValueError("input_limits")
        with target.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > maximum:
                raise ValueError("input_limits")
            data = stream.read(maximum + 1)
            if len(data) > maximum:
                raise ValueError("input_limits")
            return data
    except (OSError, TypeError):
        raise ValueError("input_unreadable") from None
    except ValueError as exc:
        if str(exc) == "input_limits":
            raise
        raise ValueError("input_unreadable") from None


def load_trust_policy(path: str | os.PathLike[str]) -> dict[str, Any]:
    try:
        return parse_trust_policy(_bounded_read(path, MAX_POLICY_BYTES))
    except ValueError:
        raise ValueError("trust_policy_invalid") from None


def read_package(path: str | os.PathLike[str]) -> bytes:
    """Offline CLI input boundary, also useful for non-HTTP callers."""
    return _bounded_read(path, MAX_PACKAGE_BYTES)


def _claim_identities(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(
        [
            {
                "claim_id": claim["claim_id"],
                "version_no": claim["version_no"],
                "version_id": next(
                    v["id"] for v in claim["versions"] if v["version_no"] == claim["version_no"]
                ),
            }
            for claim in snapshot["claims"]
        ],
        key=lambda item: item["claim_id"],
    )


def assemble_package(
    snapshot: dict[str, Any],
    *,
    html: bytes,
    pdf: bytes,
    pdf_renderer: str,
    private_key: bytes,
    signer_id: str,
    key_id: str,
) -> AssembledPackage:
    validate_snapshot(snapshot)
    _validate_references(snapshot)
    _validate_computations(snapshot)
    validate_shape(signer_id, ID)
    validate_shape(key_id, ID)
    validate_shape(pdf_renderer, ASCII)
    if not pdf_renderer or type(private_key) is not bytes or len(private_key) != 32:
        raise ValueError("signing_configuration")
    if type(html) is not bytes or type(pdf) is not bytes:
        raise ValueError("artifact_type")
    private = Ed25519PrivateKey.from_private_bytes(private_key)
    public = private.public_key().public_bytes_raw()
    signer = {
        "signer_id": signer_id,
        "key_id": key_id,
        "public_key_hex": public.hex(),
        "fingerprint": _hash(public),
    }
    contents = {
        "snapshot.json": canonical_bytes(snapshot),
        "report.html": html,
        "report.pdf": pdf,
        "schemas/disclosure-v2.json": canonical_bytes(SCHEMA_DOCUMENT),
    }
    snapshot_digest = _hash(contents["snapshot.json"])
    manifest = {
        "schema": PACKAGE_SCHEMA,
        "inventory_version": INVENTORY_VERSION,
        "disclosure_policy": DISCLOSURE_POLICY,
        "snapshot_digest": snapshot_digest,
        "material_digest": snapshot["material_digest"],
        "review_snapshot_id": snapshot["review_snapshot_id"],
        "case_id": snapshot["case"]["id"],
        "claims": _claim_identities(snapshot),
        "pdf_renderer": pdf_renderer,
        "signer": signer,
        "authentication": list(ENVELOPE_FILES),
        "files": [
            {
                "path": name,
                "media_type": CONTENT_MEDIA[name],
                "bytes": len(contents[name]),
                "sha256": _hash(contents[name]),
            }
            for name in sorted(contents)
        ],
    }
    bound_json(manifest, floats=False)
    validate_shape(manifest, MANIFEST_SHAPE)
    manifest_bytes = canonical_bytes(manifest)
    manifest_digest = _hash(manifest_bytes)
    signature = {
        "schema": "civictrace-disclosure-signature-v2",
        "alg": "Ed25519",
        "signer": signer,
        "manifest_digest": manifest_digest,
        "value": private.sign(SIGNING_CONTEXT + manifest_bytes).hex(),
    }
    contents.update({"manifest.json": manifest_bytes, "signature.json": canonical_bytes(signature)})
    if any(len(value) > MAX_MEMBER_BYTES for value in contents.values()):
        raise ValueError("zip_member_limit")
    if sum(map(len, contents.values())) > MAX_TOTAL_BYTES:
        raise ValueError("zip_total_limit")
    buffer = io.BytesIO()
    # Stored entries are deterministic and never make a highly repetitive but
    # legitimate disclosure fail our own decompression-ratio policy.
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name in sorted(contents):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            archive.writestr(info, contents[name])
    data = buffer.getvalue()
    if len(data) > MAX_PACKAGE_BYTES:
        raise ValueError("zip_compressed_limit")
    return AssembledPackage(data, manifest, signature, snapshot_digest, manifest_digest)


def _preflight(data: bytes) -> list[tuple[str, int, int, int, int, int]]:
    """Validate EOCD/count and all central/local declarations before ZipFile allocates.

    Closed layout: no preamble, descriptors, extras, comments, hidden local
    records, overlap, ZIP64, multidisk or trailing data. No member is read here.
    """
    if type(data) is not bytes or len(data) > MAX_PACKAGE_BYTES:
        raise ValueError("zip_compressed_limit")
    if len(data) < 22 or data[-22:-18] != b"PK\x05\x06":
        raise ValueError("zip_eocd")
    _, disk, cd_disk, disk_count, count, cd_size, cd_offset, comment = struct.unpack_from(
        "<4s4H2LH", data, len(data) - 22
    )
    if disk or cd_disk or disk_count != count or count != 6 or comment:
        raise ValueError("zip_member_count")
    if cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF or cd_offset + cd_size != len(data) - 22:
        raise ValueError("zip_directory")
    cursor, total = cd_offset, 0
    names: set[str] = set()
    ranges: list[tuple[int, int]] = []
    members: list[tuple[str, int, int, int, int, int]] = []
    for _ in range(count):
        if cursor + 46 > len(data) - 22:
            raise ValueError("zip_directory")
        record = struct.unpack_from("<4s6H3L5H2L", data, cursor)
        (
            magic,
            _made,
            version,
            flags,
            method,
            mtime,
            mdate,
            crc,
            compressed,
            size,
            name_len,
            extra_len,
            comment_len,
            start_disk,
            _attrs,
            external,
            offset,
        ) = record
        if (
            magic != b"PK\x01\x02"
            or cursor + 46 + name_len + extra_len + comment_len > len(data) - 22
        ):
            raise ValueError("zip_directory")
        if version > 20 or extra_len or comment_len or start_disk:
            raise ValueError("zip_unsupported")
        if flags & ~0x800 or method not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError("zip_unsupported")
        mode = external >> 16
        if stat.S_IFMT(mode) not in (0, stat.S_IFREG) or external & 0x10:
            raise ValueError("zip_unsupported")
        raw_name = data[cursor + 46 : cursor + 46 + name_len]
        try:
            name = raw_name.decode("ascii")
        except UnicodeError:
            raise ValueError("zip_layout") from None
        if name not in PACKAGE_FILES or name in names:
            raise ValueError("zip_layout")
        names.add(name)
        limit = 65_536 if name in ENVELOPE_FILES else MAX_MEMBER_BYTES
        if size > limit or compressed > MAX_PACKAGE_BYTES:
            raise ValueError("zip_member_limit")
        if size > max(1, compressed) * MAX_COMPRESSION_RATIO:
            raise ValueError("zip_ratio_limit")
        if method == zipfile.ZIP_STORED and compressed != size:
            raise ValueError("zip_declaration")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise ValueError("zip_total_limit")
        if offset + 30 > cd_offset:
            raise ValueError("zip_local_header")
        local = struct.unpack_from("<4s5H3L2H", data, offset)
        expected = (b"PK\x03\x04", version, flags, method, mtime, mdate, crc, compressed, size)
        if local[:9] != expected or local[9:] != (name_len, 0):
            raise ValueError("zip_local_header")
        begin = offset + 30 + name_len
        if data[offset + 30 : begin] != raw_name or begin + compressed > cd_offset:
            raise ValueError("zip_local_header")
        ranges.append((offset, begin + compressed))
        members.append((name, begin, compressed, size, method, crc))
        cursor += 46 + name_len + extra_len + comment_len
    if cursor != cd_offset + cd_size or names != set(PACKAGE_FILES):
        raise ValueError("zip_layout")
    end = 0
    for start, stop in sorted(ranges):
        if start != end:
            raise ValueError("zip_overlap_or_hidden_data")
        end = stop
    if end != cd_offset:
        raise ValueError("zip_overlap_or_hidden_data")
    return members


def _read_contents(
    data: bytes,
    *,
    inflate: Callable[[bytes], bytes] | None = None,
) -> dict[str, bytes]:
    members = _preflight(data)
    contents: dict[str, bytes] = {}
    total = 0
    view = memoryview(data)
    for name, begin, compressed, size, method, expected_crc in members:
        output = bytearray()
        crc = 0

        def accept(
            chunk: bytes | memoryview,
            *,
            out: bytearray = output,
            declared: int = size,
        ) -> None:
            nonlocal total, crc
            total += len(chunk)
            if len(out) + len(chunk) > MAX_MEMBER_BYTES or total > MAX_TOTAL_BYTES:
                raise ValueError("zip_stream_limit")
            if len(out) + len(chunk) > declared:
                raise ValueError("zip_declaration")
            crc = zlib.crc32(chunk, crc)
            out.extend(chunk)

        if method == zipfile.ZIP_DEFLATED:
            if inflate is None:
                raise ValueError("zip_processing_required")
            # Only an explicit trusted adapter can decode complex compressed bytes.
            # Length/CRC, signed digest, signature and external trust stay here.
            accept(inflate(bytes(view[begin : begin + compressed])))
        else:
            for cursor in range(begin, begin + compressed, CHUNK_BYTES):
                accept(view[cursor : min(cursor + CHUNK_BYTES, begin + compressed)])
        if len(output) != size or crc != expected_crc:
            raise ValueError("zip_declaration")
        contents[name] = bytes(output)
    return contents


def _unique(records: list[dict[str, Any]], key: str) -> set[Any]:
    values = [record[key] for record in records]
    if len(values) != len(set(values)):
        raise ValueError("snapshot_duplicate_identity")
    return set(values)


def _validate_references(snapshot: dict[str, Any]) -> None:
    claims = snapshot["claims"]
    claim_ids = _unique(claims, "claim_id")
    _unique(snapshot["corpus_manifest"], "source_id")
    versions: dict[str, Any] = {}
    for source in snapshot["corpus_manifest"]:
        _unique(source["versions"], "version_no")
        for version in source["versions"]:
            if version["version_id"] in versions:
                raise ValueError("snapshot_duplicate_identity")
            versions[version["version_id"]] = version
    targets = snapshot["targets"]
    for handle, target in targets.items():
        if handle != f"{target['target_type']}:{target['target_id']}":
            raise ValueError("citation_identity")
        if target["source_version_id"] not in versions:
            raise ValueError("citation_source")
        if target["target_type"] == "metadata_field" and target["target_id"] not in METADATA_FIELDS:
            raise ValueError("citation_identity")
    claim_versions: set[str] = set()
    for claim in claims:
        ids = _unique(claim["versions"], "id")
        numbers = _unique(claim["versions"], "version_no")
        if claim["version_no"] not in numbers or any(n > claim["version_no"] for n in numbers):
            raise ValueError("claim_version")
        if claim_versions & ids:
            raise ValueError("snapshot_duplicate_identity")
        claim_versions |= ids
        _unique(claim["requirements"], "key")
        _unique(claim["links"], "id")
        _unique(claim["computations"], "id")
        _unique(claim["computations"], "recipe")
        for link in claim["links"]:
            _citation(link, targets, versions)
    _unique(snapshot["source_control"], "id")
    for decision in snapshot["source_control"]:
        if decision["claim_id"] not in claim_ids or (
            decision["selected"] and decision["selected"] not in versions
        ):
            raise ValueError("control_reference")
    for correction in snapshot["corrections"]:
        if any(correction[k] not in claim_versions for k in ("prior_version_id", "new_version_id")):
            raise ValueError("correction_reference")


def _citation(citation: dict[str, Any], targets: dict[str, Any], versions: dict[str, Any]) -> None:
    for key in ("target_type", "target_id", "source_version_id"):
        if type(citation.get(key)) is not str:
            raise ValueError("citation_shape")
    target = targets.get(f"{citation['target_type']}:{citation['target_id']}")
    if (
        target is None
        or citation["source_version_id"] not in versions
        or target["source_version_id"] != citation["source_version_id"]
    ):
        raise ValueError("citation_source")


def _validate_computations(snapshot: dict[str, Any]) -> None:
    versions = {v["version_id"]: v for s in snapshot["corpus_manifest"] for v in s["versions"]}
    registry = {
        ("mm", "m"): "0.001",
        ("cm", "m"): "0.01",
        ("km", "m"): "1000",
        ("g", "kg"): "0.001",
        ("t", "kg"): "1000",
    }
    roles = {
        "quantity_permitted_vs_invoiced": ({"permitted", "invoiced"}, set()),
        "amount_line_recomputation": ({"quantity", "rate"}, {"tax", "retention"}),
        "milestone_date_comparison": ({"planned", "actual"}, set()),
        "identifier_equality": ({"first", "second"}, set()),
    }
    replay_days = runs = 0
    for claim in snapshot["claims"]:
        for computation in claim["computations"]:
            try:
                runs += 1
                if runs > 256:
                    raise ValueError("computation_limits")
                recipe, inputs = computation["recipe"], computation["inputs"]
                if computation["recipe_version"] != RECIPE_VERSIONS[recipe]:
                    raise ValueError("computation_version")
                required, optional = roles[recipe]
                if not required <= set(inputs) or set(inputs) - required - optional:
                    raise ValueError("computation_input")
                raws: dict[str, str] = {}
                for role, value in inputs.items():
                    if type(value) is not dict or type(value.get("raw")) is not str:
                        raise ValueError("computation_input")
                    _citation(value, snapshot["targets"], versions)
                    raw = value["raw"]
                    if not raw or "[redacted]" in raw.lower() or len(raw) > 128:
                        raise ValueError("computation_input")
                    raws[role] = raw
                tolerance, params = computation["tolerance"], computation["params"]
                for key in ("absolute", "relative"):
                    if key in tolerance:
                        raw_tolerance = tolerance[key]
                        if (
                            type(raw_tolerance) not in (str, int)
                            or re.fullmatch(r"[0-9]{1,32}(\.[0-9]{1,18})?", str(raw_tolerance))
                            is None
                        ):
                            raise ValueError("computation_input")
                if recipe == "quantity_permitted_vs_invoiced":
                    rule = params.get("conversion_rule")
                    if rule is not None and type(rule) is not dict:
                        raise ValueError("computation_input")
                    if rule and (
                        type(rule.get("factor")) not in (str, int)
                        or re.fullmatch(r"[0-9]{1,32}(\.[0-9]{1,18})?", str(rule["factor"])) is None
                        or Decimal(str(rule["factor"])) <= 0
                    ):
                        raise ValueError("computation_input")
                    outputs = compute_quantity_variance(
                        raws["permitted"], raws["invoiced"], tolerance, registry, rule
                    )
                elif recipe == "amount_line_recomputation":
                    outputs = compute_amount_line(
                        raws["quantity"],
                        raws["rate"],
                        raws.get("tax", "INR 0.00"),
                        raws.get("retention", "INR 0.00"),
                    )
                elif recipe == "milestone_date_comparison":
                    if type(params.get("inclusive", False)) is not bool:
                        raise ValueError("computation_input")
                    # Business-day replay loops in the existing engine: bound its work.
                    replay_days += abs(
                        (
                            date.fromisoformat(raws["actual"]) - date.fromisoformat(raws["planned"])
                        ).days
                    )
                    if replay_days > 36_600:
                        raise ValueError("computation_limits")
                    outputs = compute_milestone_variance(
                        raws["planned"],
                        raws["actual"],
                        params.get("calendar", "calendar-day-v1"),
                        params.get("inclusive", False),
                    )
                else:
                    outputs = compute_identifier_equality(raws["first"], raws["second"])
                if canonical_bytes(outputs) != canonical_bytes(computation["outputs"]):
                    raise ValueError("computation_outputs")
                digest = canonical_digest(
                    computation["recipe_version"], CODE_VERSION, inputs, outputs
                )
                if digest != computation["result_digest"]:
                    raise ValueError("computation_digest")
            except (ValueError, KeyError, TypeError, DecimalException, OverflowError):
                raise ValueError("computation_replay") from None


def _trusted(signer: dict[str, Any], policy: dict[str, Any] | None) -> bool:
    if policy is None:
        return False
    for key in policy["keys"]:
        identity = (key["signer_id"], key["key_id"])
        same_identity = identity == (signer["signer_id"], signer["key_id"])
        same_key = key["public_key_hex"] == signer["public_key_hex"]
        if same_identity or same_key or key["fingerprint"] == signer["fingerprint"]:
            if not (same_identity and same_key and key["fingerprint"] == signer["fingerprint"]):
                raise ValueError("trust_identity_mismatch")
            if key["status"] == "revoked":
                raise ValueError("trust_key_revoked")
            return True
    return False


def verify_package_bytes(
    data: bytes,
    *,
    trust_policy: dict[str, Any] | None = None,
    inflate: Callable[[bytes], bytes] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "status": "invalid",
        "trusted": False,
        "signer": {"signer_id": "", "key_id": "", "fingerprint": ""},
        "checks": [],
        "errors": [],
        "warnings": [],
        "disclaimer": DISCLAIMER,
    }
    stage = "trust_policy"
    try:
        policy = parse_trust_policy(trust_policy) if trust_policy is not None else None
        stage = "zip_safety"
        contents = _read_contents(data, inflate=inflate)
        result["checks"].append({"name": stage, "pass": True})
        stage = "envelope"
        manifest = parse_json(contents["manifest.json"], canonical=True, floats=False)
        signature = parse_json(contents["signature.json"], canonical=True, floats=False)
        validate_shape(manifest, MANIFEST_SHAPE)
        validate_shape(signature, SIGNATURE_SHAPE)
        if not manifest["pdf_renderer"] or signature["signer"] != manifest["signer"]:
            raise ValueError("envelope_identity")
        signer = manifest["signer"]
        if _hash(bytes.fromhex(signer["public_key_hex"])) != signer["fingerprint"]:
            raise ValueError("signer_fingerprint")
        if signature["manifest_digest"] != _hash(contents["manifest.json"]):
            raise ValueError("manifest_digest")
        public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(signer["public_key_hex"]))
        public.verify(
            bytes.fromhex(signature["value"]), SIGNING_CONTEXT + contents["manifest.json"]
        )
        result["signer"] = {key: signer[key] for key in ("signer_id", "key_id", "fingerprint")}
        result["checks"].append({"name": stage, "pass": True})
        stage = "exhaustive_inventory"
        entries = manifest["files"]
        if [entry["path"] for entry in entries] != sorted(CONTENT_MEDIA):
            raise ValueError("inventory_layout")
        for entry in entries:
            content = contents[entry["path"]]
            if (
                entry["media_type"] != CONTENT_MEDIA[entry["path"]]
                or entry["bytes"] != len(content)
                or entry["sha256"] != _hash(content)
            ):
                raise ValueError("inventory_content")
        result["checks"].append({"name": stage, "pass": True})
        stage = "snapshot_contract"
        if contents["schemas/disclosure-v2.json"] != canonical_bytes(SCHEMA_DOCUMENT):
            raise ValueError("embedded_schema")
        snapshot = parse_json(contents["snapshot.json"], canonical=True)
        validate_snapshot(snapshot)
        if (
            manifest["snapshot_digest"] != _hash(contents["snapshot.json"])
            or manifest["material_digest"] != snapshot["material_digest"]
            or manifest["review_snapshot_id"] != snapshot["review_snapshot_id"]
            or manifest["case_id"] != snapshot["case"]["id"]
        ):
            raise ValueError("snapshot_identity")
        _validate_references(snapshot)
        if manifest["claims"] != _claim_identities(snapshot):
            raise ValueError("snapshot_identity")
        result["checks"].append({"name": stage, "pass": True})
        stage = "computation_replay"
        _validate_computations(snapshot)
        result["checks"].append({"name": stage, "pass": True})
        stage = "external_trust"
        trusted = _trusted(signer, policy)
        result.update(
            ok=True,
            trusted=trusted,
            status="trusted_signer" if trusted else "cryptographically_consistent",
        )
        result["checks"].append({"name": stage, "pass": True, "trusted": trusted})
        if not trusted:
            result["warnings"].append("signer_not_externally_trusted")
    except ValueError as exc:
        # Only our fixed codes are allowed through; external parsers never echo data.
        code = str(exc)
        result["errors"].append(code if code in SAFE_ERROR_CODES else "invalid_package")
        result["checks"].append({"name": stage, "pass": False})
    except InvalidSignature:
        result["errors"].append("signature_invalid")
        result["checks"].append({"name": stage, "pass": False})
    except (
        zipfile.BadZipFile,
        RuntimeError,
        NotImplementedError,
        EOFError,
        struct.error,
        zlib.error,
        UnicodeError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
    ):
        result["errors"].append("invalid_package")
        result["checks"].append({"name": stage, "pass": False})
    return result
