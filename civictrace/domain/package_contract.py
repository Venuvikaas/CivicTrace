"""Trusted, closed disclosure-v2 projection and bounded canonical JSON.

No application, database, schema resolver, or network dependency. The small local
schema interpreter implements only the keywords used by SCHEMA_DOCUMENT; package
schemas are data to compare, never executable validation instructions.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from civictrace.domain.claims import (
    CLAIM_STATES,
    COVERAGE_STATES,
    EVIDENCE_ROLES,
    LINK_STATUSES,
    LINK_TARGETS,
)
from civictrace.domain.reconcile import CODE_VERSION, RECIPE_VERSIONS
from civictrace.domain.review import ALTERNATIVE_STATUSES, DISPUTE_STATUSES, REVIEW_TYPES

PACKAGE_SCHEMA = "civictrace-evidence-package-v2"
INVENTORY_VERSION = "disclosure-inventory-v2"
DISCLOSURE_POLICY = "whole-field-redaction-v2"
PACKAGE_FILES = (
    "manifest.json",
    "signature.json",
    "snapshot.json",
    "report.html",
    "report.pdf",
    "schemas/disclosure-v2.json",
)
MAX_JSON_DEPTH = 32
MAX_JSON_NODES = 100_000
MAX_JSON_STRING = 65_536
ID_PATTERN = r"^[A-Za-z0-9_:.-]{1,160}$"
HASH_PATTERN = r"^[a-f0-9]{64}$"


def bound_json(value: Any, *, floats: bool = True) -> None:
    """Iterative limits also reject non-JSON Python types and cycles."""
    pending = [(value, 0)]
    nodes = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if depth > MAX_JSON_DEPTH or nodes > MAX_JSON_NODES:
            raise ValueError("json_limits")
        if type(item) is dict:
            if len(item) > MAX_JSON_NODES:
                raise ValueError("json_limits")
            for key, child in item.items():
                if type(key) is not str or not key.isascii() or len(key) > 256:
                    raise ValueError("json_key")
                pending.append((child, depth + 1))
        elif type(item) is list:
            if len(item) > MAX_JSON_NODES:
                raise ValueError("json_limits")
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is str:
            if len(item) > MAX_JSON_STRING or any(0xD800 <= ord(c) <= 0xDFFF for c in item):
                raise ValueError("json_string")
        elif type(item) is int:
            if not -(2**63) <= item < 2**63:
                raise ValueError("json_integer")
        elif type(item) is float:
            if not floats or not math.isfinite(item):
                raise ValueError("json_number")
        elif item is not None and type(item) is not bool:
            raise ValueError("json_type")


def canonical_bytes(value: Any) -> bytes:
    """Compact UTF-8 JSON, ASCII sorted keys, no coercion or nonfinite values.

    Finite geometry floats may occur in snapshots; envelope schemas forbid them.
    Decimal arithmetic must always travel as strings.
    """
    bound_json(value)
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("json_duplicate_key")
        result[key] = value
    return result


def _constant(_value: str) -> Any:
    raise ValueError("json_number")


def parse_json(data: bytes, *, canonical: bool = False, floats: bool = True) -> Any:
    """Lexical bounds precede json.loads, which otherwise recurses unboundedly."""
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("json_limits")
    depth = tokens = string_size = 0
    quoted = escaped = False
    for byte in data:
        if quoted:
            string_size += 1
            if string_size > MAX_JSON_STRING * 6 + 2:
                raise ValueError("json_limits")
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted, string_size = True, 0
            tokens += 1
        elif byte in (91, 123):
            depth += 1
            tokens += 1
            if depth > MAX_JSON_DEPTH:
                raise ValueError("json_limits")
        elif byte in (93, 125):
            depth -= 1
        elif byte in (44, 58):
            tokens += 1
        if tokens > MAX_JSON_NODES * 2:
            raise ValueError("json_limits")
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        code = str(exc) if str(exc) in {"json_duplicate_key", "json_number"} else "json_parse"
        raise ValueError(code) from None
    bound_json(value, floats=floats)
    if canonical and canonical_bytes(value) != data:
        raise ValueError("json_noncanonical")
    return value


def _obj(properties: dict[str, Any], *, optional: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k not in optional],
        "additionalProperties": False,
    }


def _array(items: dict[str, Any], maximum: int = 4096) -> dict[str, Any]:
    return {"type": "array", "items": items, "maxItems": maximum}


def _enum(*values: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(values)}


def _ref(name: str) -> dict[str, str]:
    return {"$ref": f"#/$defs/{name}"}


ID = {"type": "string", "pattern": ID_PATTERN, "maxLength": 160}
EMPTY_ID = {"anyOf": [ID, {"const": ""}]}
SHA256 = {"type": "string", "pattern": HASH_PATTERN, "maxLength": 64}
TEXT = {"type": "string", "maxLength": 16_384}
ASCII = {"type": "string", "pattern": r"^[\x20-\x7e]*$", "maxLength": 256}
BOOL = {"type": "boolean"}
INT = {"type": "integer", "minimum": 0, "maximum": 2**53 - 1}
POS_INT = {**INT, "minimum": 1}
DATE = {"type": "string", "pattern": r"^(|[0-9]{4}-[0-9]{2}-[0-9]{2})$", "maxLength": 10}
NULL_DATE = {"anyOf": [DATE, {"type": "null"}]}
TIMESTAMP = {
    "type": "string",
    "maxLength": 40,
    "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+(Z|[+-][0-9]{2}:[0-9]{2})?$",
}
CONFIDENCE = {"type": "number", "minimum": 0, "maximum": 1}

_DEFS: dict[str, Any] = {
    "arithmetic": {
        "anyOf": [
            {"type": "null"},
            BOOL,
            {"type": "integer", "minimum": -(2**53), "maximum": 2**53},
            {"type": "string", "pattern": r"^[\x20-\x7e]*$", "maxLength": 512},
            _array(_ref("arithmetic"), 64),
            {
                "type": "object",
                "maxProperties": 64,
                "propertyNames": ID,
                "additionalProperties": _ref("arithmetic"),
            },
        ]
    },
    "arithmetic_map": {
        "type": "object",
        "maxProperties": 64,
        "propertyNames": ID,
        "additionalProperties": _ref("arithmetic"),
    },
    "case": _obj(
        {
            "id": ID,
            "title": TEXT,
            "purpose": TEXT,
            "period": {**_array(NULL_DATE, 2), "minItems": 2},
            "jurisdiction_pack": EMPTY_ID,
            "access_basis": TEXT,
            "disclosure_status": _enum("internal", "restricted", "public", "approved"),
            "status": _enum("draft", "active", "review", "closed"),
        }
    ),
    "source_version": _obj(
        {
            "version_id": ID,
            "version_no": POS_INT,
            "artifact_sha256": SHA256,
            "size_bytes": INT,
            "detected_mime": ASCII,
            "acquired_at": TIMESTAMP,
            "asserted_publisher_date": NULL_DATE,
            "asserted_effective_date": NULL_DATE,
            "status": _enum("current", "superseded", "possible_successor", "accepted", "rejected"),
            "processing_status": _enum(
                "pending",
                "queued",
                "running",
                "succeeded",
                "complete",
                "partial",
                "failed",
                "canceled",
                "not_started",
            ),
        }
    ),
    "source": _obj(
        {
            "source_id": ID,
            "source_type": _enum("uploaded", "publisher_fetched"),
            "access_basis": TEXT,
            "original_filename": TEXT,
            "publisher_uri": TEXT,
            "duplicate_bytes": BOOL,
            "versions": _array(_ref("source_version")),
        }
    ),
    "target": _obj(
        {
            "target_type": _enum(*LINK_TARGETS),
            "target_id": ID,
            "source_version_id": ID,
            "text": TEXT,
            "confidence": CONFIDENCE,
            "bbox": {
                **_array({"type": "number", "minimum": -1_000_000, "maximum": 1_000_000}, 4),
                "minItems": 4,
            },
            "row": INT,
            "col": INT,
            "perceptual_hash": {
                "type": "string",
                "pattern": r"^[a-f0-9]{0,128}$",
                "maxLength": 128,
            },
        },
        optional=("confidence", "bbox", "row", "col", "perceptual_hash"),
    ),
    "requirement": _obj(
        {
            "key": ID,
            "expected_class": ID,
            "required": BOOL,
            "rationale": TEXT,
            "coverage": _enum(*COVERAGE_STATES),
            "search_scope": TEXT,
        }
    ),
    "link": _obj(
        {
            "id": ID,
            "role": _enum(*EVIDENCE_ROLES),
            "status": _enum(*LINK_STATUSES),
            "target_type": _enum(*LINK_TARGETS),
            "target_id": ID,
            "source_version_id": ID,
            "reviewer": EMPTY_ID,
            "visual_verified": BOOL,
        }
    ),
    "computation_input": _obj(
        {
            "raw": {"type": "string", "pattern": r"^[\x20-\x7e]+$", "maxLength": 128},
            "source_version_id": ID,
            "target_type": _enum(*LINK_TARGETS),
            "target_id": ID,
            "verification": _enum(
                "extracted_verified", "extracted_unverified", "corrected", "manual"
            ),
            "reviewer": EMPTY_ID,
            "verification_id": EMPTY_ID,
            "correction_annotation_id": EMPTY_ID,
            "processing_run_id": EMPTY_ID,
            "target_digest": {"anyOf": [SHA256, {"const": ""}]},
            "control_decision_id": EMPTY_ID,
        },
        optional=(
            "reviewer",
            "verification_id",
            "correction_annotation_id",
            "processing_run_id",
            "target_digest",
            "control_decision_id",
        ),
    ),
    "computation": _obj(
        {
            "id": ID,
            "recipe": _enum(*RECIPE_VERSIONS),
            "recipe_version": _enum(*RECIPE_VERSIONS.values()),
            "code_version": {"const": CODE_VERSION},
            "state": _enum("complete", "provisional"),
            "inputs": {
                "type": "object",
                "maxProperties": 8,
                "propertyNames": ID,
                "additionalProperties": _ref("computation_input"),
            },
            "outputs": _ref("arithmetic_map"),
            "tolerance": _ref("arithmetic_map"),
            "params": _ref("arithmetic_map"),
            "assumptions": _array(TEXT, 128),
            "warnings": _array(TEXT, 128),
            "result_digest": SHA256,
        }
    ),
    "alternative": _obj(
        {"id": ID, "text": TEXT, "category": TEXT, "status": _enum(*ALTERNATIVE_STATUSES)}
    ),
    "review": _obj(
        {
            "id": ID,
            "review_type": _enum(*REVIEW_TYPES),
            "decision": _enum(
                "challenge_approved",
                "request_evidence",
                "citation_rejected",
                "role_changed",
                "wording_approved",
                "source_control_requested",
                "dispute_opened",
                "dispute_withdrawn",
                "dispute_resolved",
                "marked_unresolved",
                "export_approved",
                "corrected",
                "retracted",
                *(f"alternative_{status}" for status in ALTERNATIVE_STATUSES),
            ),
            "reviewer": ID,
            "reasons": TEXT,
        }
    ),
    "dispute": _obj({"id": ID, "statement": TEXT, "status": _enum(*DISPUTE_STATUSES)}),
    "claim": _obj(
        {
            "claim_id": ID,
            "title": TEXT,
            "state": _enum(*CLAIM_STATES),
            "version_no": POS_INT,
            "wording": TEXT,
            "versions": _array(_obj({"id": ID, "version_no": POS_INT})),
            **{
                key: _array(_ref(record))
                for key, record in (
                    ("requirements", "requirement"),
                    ("links", "link"),
                    ("computations", "computation"),
                    ("alternatives", "alternative"),
                    ("reviews", "review"),
                    ("disputes", "dispute"),
                )
            },
        }
    ),
    "source_control": _obj(
        {
            "id": ID,
            "claim_id": ID,
            "input_role": ID,
            "status": _enum("confirmed", "ambiguous", "stale", "cleared"),
            "selected": EMPTY_ID,
            "reviewer": EMPTY_ID,
        }
    ),
    "redaction": _obj(
        {
            "target_type": _enum(*LINK_TARGETS, "field", "inventory_field"),
            "target_id": ID,
            "pattern": ID,
            "approved_by": ID,
        }
    ),
    "correction": _obj({"prior_version_id": ID, "new_version_id": ID, "reason": TEXT}),
    "retraction": _obj(
        {
            "id": ID,
            "target_type": _enum("claim", "export", "export_package"),
            "reason": TEXT,
            "authority": TEXT,
        }
    ),
}

SCHEMA_DOCUMENT: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:civictrace:disclosure-v2",
    "title": PACKAGE_SCHEMA,
    "$defs": _DEFS,
    **_obj(
        {
            "schema": {"const": PACKAGE_SCHEMA},
            "inventory_version": {"const": INVENTORY_VERSION},
            "disclosure_policy": {"const": DISCLOSURE_POLICY},
            "material_digest": SHA256,
            "review_snapshot_id": ID,
            "package_profile": _enum("standard", "disputed", "unresolved"),
            "case": _ref("case"),
            "corpus_manifest": _array(_ref("source")),
            "claims": {**_array(_ref("claim"), 128), "minItems": 1},
            "targets": {
                "type": "object",
                "maxProperties": 4096,
                "propertyNames": {
                    "type": "string",
                    "pattern": r"^[A-Za-z0-9_:.-]{1,192}$",
                    "maxLength": 192,
                },
                "additionalProperties": _ref("target"),
            },
            "source_control": _array(_ref("source_control")),
            "redactions": _array(_ref("redaction")),
            "limitations": _array(TEXT, 128),
            "provenance": _obj(
                {"processing_profile": ID, "router": ID, "reconciliation_code": ID, "models": TEXT}
            ),
            "audit_excerpt": {"type": "array", "maxItems": 0},
            "corrections": _array(_ref("correction")),
            "retractions": _array(_ref("retraction")),
            "supersedes": {"anyOf": [_obj({}), _obj({"package_id": ID, "package_hash": SHA256})]},
            "disclosure": _obj(
                {
                    "policy": {"const": DISCLOSURE_POLICY},
                    "redacted_fields": INT,
                    "excluded": _array(ASCII, 128),
                }
            ),
        }
    ),
}


def validate_shape(value: Any, schema: dict[str, Any]) -> None:
    """Validate the trusted local schema subset; never include values in errors."""
    if "$ref" in schema:
        validate_shape(value, _DEFS[schema["$ref"].removeprefix("#/$defs/")])
        return
    if "anyOf" in schema:
        for choice in schema["anyOf"]:
            try:
                validate_shape(value, choice)
                return
            except ValueError:
                pass
        raise ValueError("schema_shape")
    if "const" in schema and (type(value) is not type(schema["const"]) or value != schema["const"]):
        raise ValueError("schema_constant")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("schema_enum")
    kind = schema.get("type")
    types = {
        "object": (dict,),
        "array": (list,),
        "string": (str,),
        "integer": (int,),
        "number": (int, float),
        "boolean": (bool,),
        "null": (type(None),),
    }
    if kind and type(value) not in types[kind]:
        raise ValueError("schema_type")
    if kind == "object":
        if len(value) > schema.get("maxProperties", 256):
            raise ValueError("schema_limits")
        properties = schema.get("properties", {})
        if any(k not in value for k in schema.get("required", [])):
            raise ValueError("schema_required")
        for key, child in value.items():
            if "propertyNames" in schema:
                validate_shape(key, schema["propertyNames"])
            if key in properties:
                validate_shape(child, properties[key])
            elif schema.get("additionalProperties", False) is False:
                raise ValueError("schema_extra_field")
            else:
                validate_shape(child, schema["additionalProperties"])
    elif kind == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 4096):
            raise ValueError("schema_limits")
        for child in value:
            validate_shape(child, schema["items"])
    elif kind == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", MAX_JSON_STRING):
            raise ValueError("schema_limits")
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            raise ValueError("schema_pattern")
    elif kind in ("integer", "number"):
        if not schema.get("minimum", -(2**63)) <= value <= schema.get("maximum", 2**63):
            raise ValueError("schema_number")


def validate_snapshot(snapshot: Any) -> None:
    """Closed public projection validation; reference/replay checks live in integrity."""
    bound_json(snapshot)
    validate_shape(snapshot, SCHEMA_DOCUMENT)
