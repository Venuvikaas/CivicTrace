"""Historical v1 constants and finding heuristics.

Current disclosure uses package_contract/package_integrity v2. These legacy
constants and string helpers never establish current disclosure or signer trust.
"""

from __future__ import annotations

import re
from typing import Any

PACKAGE_SCHEMA = "civictrace-evidence-package-v1"
PACKAGE_PROFILE_STANDARD = "standard"
PACKAGE_PROFILE_DISPUTED = "disputed"
PACKAGE_PROFILE_UNRESOLVED = "unresolved"

# Normalized timestamps: every packaged artifact uses this constant so two
# builds from the same snapshot are byte-identical.
SNAPSHOT_TIME = "2026-01-01T00:00:00Z"
ZIP_DATE = (2026, 1, 1, 0, 0, 0)

PACKAGE_FILES = (
    "manifest.json",
    "snapshot.json",
    "report.html",
    "report.pdf",
    "schemas/package-v1.json",
)

MAX_ZIP_FILES = 64
MAX_ZIP_TOTAL_BYTES = 256 * 1024 * 1024
MAX_ZIP_FILE_BYTES = 64 * 1024 * 1024

EXPORT_STATES = ("requested", "building", "failed", "ready", "superseded", "retracted")

REDACTION_PATTERNS: dict[str, str] = {
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "phone": r"\+?\d[\d\s\-.()]*\d",
}

DATE_SHAPED_RE = re.compile(r"\d{4}[-/]\d{2}[-/]\d{2}")

REDACTION_BLOCK = "\u2588\u2588"

REQUIRED_SNAPSHOT_KEYS = (
    "schema",
    "package_profile",
    "case",
    "corpus_manifest",
    "claims",
    "source_control",
    "redactions",
    "limitations",
    "provenance",
    "audit_excerpt",
    "corrections",
    "retractions",
    "supersedes",
)

CORPUS_ABSENCE_LABEL = "not present in the collected corpus"


def detect_redactions(text: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for name, pattern in REDACTION_PATTERNS.items():
        for match in re.finditer(pattern, text or ""):
            span_text = match.group(0)
            if name == "phone":
                digits = re.sub(r"\D", "", span_text)
                separators = re.sub(r"[\d+]", "", span_text)
                # Dates, amounts and bare quantities are not phone numbers.
                if len(digits) < 7 or not separators:
                    continue
                if DATE_SHAPED_RE.search(span_text):
                    continue
            findings.append({"pattern": name, "span": [match.start(), match.end()]})
    return findings


def apply_redactions(text: str, patterns: list[str], literals: list[str]) -> str:
    redacted = text or ""
    for name in patterns:
        pattern = REDACTION_PATTERNS.get(name)
        if pattern:
            redacted = re.sub(pattern, REDACTION_BLOCK, redacted)
    for literal in literals:
        if literal:
            redacted = redacted.replace(literal, REDACTION_BLOCK)
    return redacted


def rescan_clean(text: str, patterns: list[str]) -> list[str]:
    """Return pattern names that still match (must be empty after redaction)."""
    remaining = []
    for name in patterns:
        pattern = REDACTION_PATTERNS.get(name)
        if pattern and re.search(pattern, text or ""):
            remaining.append(name)
    return remaining
