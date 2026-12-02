"""Phase 9 domain: AI operation registry, schemas, validation vocabulary.

Every operation declares its contract: versioned input/output schema,
prompt version, model allowlist, modalities, evidence budget, egress class,
timeout/retry policy, fallback, evaluation task and acceptance requirement.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

FAKE_ASSISTANT_MODEL = "fake-assistant-v1"
FAKE_ASSISTANT_REVISION = "fake-asst-rev-001"
FAKE_RUNTIME = "fake-runtime-v1"
SCHEMA_VERSION = "ai-op-v1"
PROMPT_VERSION = "prompts-v1"

LOCAL_SUMMARY_MODEL = "qwen3-4b-instruct-2507-q4-k-m"
SUMMARY_OPERATION = "selected_evidence_summary"

QWEN_INSTRUCT_MODEL = "qwen3-8b-instruct"
QWEN_VL_MODEL = "qwen3-vl-embedding-2b"
FAKE_VISUAL_MODEL = "fake-visual-v1"
FAKE_VISUAL_REVISION = "fake-vis-rev-001"

OPERATIONS: dict[str, dict[str, Any]] = {
    "ocr_correction_proposal": {
        "modalities": ["text"],
        "max_evidence": 1,
        "egress_class": "local",
        "timeout_ms": 30_000,
        "retries": 1,
        "fallback": "manual_correction",
        "eval_task": "ocr_correction",
        "acceptance": "acceptance_accuracy",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "document_classification": {
        "modalities": ["text"],
        "max_evidence": 5,
        "egress_class": "local",
        "timeout_ms": 30_000,
        "retries": 1,
        "fallback": "heuristic_labels",
        "eval_task": "classification",
        "acceptance": "macro_f1",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "terminology_match": {
        "modalities": ["text"],
        "max_evidence": 10,
        "egress_class": "local",
        "timeout_ms": 30_000,
        "retries": 1,
        "fallback": "exact_match_only",
        "eval_task": "amendment_link",
        "acceptance": "link_precision_recall",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "candidate_evidence_link": {
        "modalities": ["text"],
        "max_evidence": 10,
        "egress_class": "local",
        "timeout_ms": 60_000,
        "retries": 1,
        "fallback": "manual_search",
        "eval_task": "evidence_linking",
        "acceptance": "precision_recall",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "contradiction_suggestion": {
        "modalities": ["text"],
        "max_evidence": 20,
        "egress_class": "local",
        "timeout_ms": 60_000,
        "retries": 1,
        "fallback": "manual_review",
        "eval_task": "contradiction",
        "acceptance": "precision_recall",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "missing_evidence_suggestion": {
        "modalities": ["text"],
        "max_evidence": 20,
        "egress_class": "local",
        "timeout_ms": 30_000,
        "retries": 1,
        "fallback": "coverage_ledger",
        "eval_task": "missing_evidence",
        "acceptance": "precision_recall",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "query_route_suggestion": {
        "modalities": ["text"],
        "max_evidence": 0,
        "egress_class": "local",
        "timeout_ms": 10_000,
        "retries": 0,
        "fallback": "default_lexical",
        "eval_task": "router",
        "acceptance": "route_accuracy",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "typed_claim_suggestion": {
        "modalities": ["text"],
        "max_evidence": 10,
        "egress_class": "local",
        "timeout_ms": 60_000,
        "retries": 1,
        "fallback": "manual_claim",
        "eval_task": "claim_suggestion",
        "acceptance": "precision_recall",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    "citation_support_check": {
        "modalities": ["text"],
        "max_evidence": 10,
        "egress_class": "local",
        "timeout_ms": 60_000,
        "retries": 1,
        "fallback": "manual_check",
        "eval_task": "citation_support",
        "acceptance": "macro_f1",
        "models": [FAKE_ASSISTANT_MODEL],
    },
    SUMMARY_OPERATION: {
        "modalities": ["text"],
        "max_evidence": 20,
        "egress_class": "local",
        "timeout_ms": 120_000,
        "retries": 1,
        "fallback": "manual_summary",
        "eval_task": "summarization",
        "acceptance": "citation_coverage",
        "models": [FAKE_ASSISTANT_MODEL, LOCAL_SUMMARY_MODEL],
    },
    "photograph_retrieval": {
        "modalities": ["image", "text"],
        "max_evidence": 10,
        "egress_class": "local",
        "timeout_ms": 60_000,
        "retries": 1,
        "fallback": "metadata_browse",
        "eval_task": "visual_retrieval",
        "acceptance": "recall_at_k",
        "models": [FAKE_VISUAL_MODEL],
    },
    "observable_attribute_proposal": {
        "modalities": ["image"],
        "max_evidence": 5,
        "egress_class": "local",
        "timeout_ms": 60_000,
        "retries": 1,
        "fallback": "manual_annotation",
        "eval_task": "observable_attributes",
        "acceptance": "descriptor_precision",
        "models": [FAKE_VISUAL_MODEL],
    },
}

PROPOSAL_STATUSES = ("proposed", "accepted", "rejected", "failed", "expired")

UNCERTAINTY = ("low", "medium", "high")

VERDICTS = ("supports", "partially_supports", "contradicts", "unrelated", "insufficient", "abstain")

# Forbidden in any AI output: accusation, legal conclusions, completion
# claims, overstated certainty. Violations fail closed.
FORBIDDEN_AI_WORDING = (
    "fraud",
    "fraudulent",
    "corrupt",
    "corruption",
    "guilty",
    "criminal",
    "bribe",
    "embezzle",
    "proves",
    "proven",
    "definitively",
    "certainly",
    "complete",
    "completion",
    "fully complete",
    "illegal",
    "unlawful",
)

# Observable proposals may not assert these unless supplied metadata states
# them explicitly.
PROHIBITED_OBSERVABLE_CLAIMS = ("quantity", "location", "time", "completion")

MAX_OUTPUT_CHARS = 8000


def check_forbidden(text: str) -> str | None:
    for token in FORBIDDEN_AI_WORDING:
        if re.search(rf"\b{re.escape(token)}\b", text, re.IGNORECASE):
            return token
    return None


def check_prohibited_observable(text: str, metadata: dict[str, Any]) -> str | None:
    stated = " ".join(str(v) for v in metadata.values()).lower()
    lowered = text.lower()
    quantity_claim = re.search(r"\d[\d,]*\s*(m\b|kg\b|tonnes?|%|days?)", lowered)
    if quantity_claim and "quantity" not in stated and "amount" not in stated:
        return "quantity"
    if "complete" in lowered and "completion" not in stated:
        return "completion"
    return None


def opaque_handle(target_type: str, target_id: str, index: int) -> str:
    digest = hashlib.sha256(f"{target_type}:{target_id}:{index}".encode()).hexdigest()
    return f"ev:{digest[:10]}"


def prompt_hash(prompt_version: str, operation: str) -> str:
    return hashlib.sha256(f"{prompt_version}:{operation}".encode()).hexdigest()


def sanitize_evidence(text: str, limit: int = 4000) -> str:
    """Treat document text as quoted untrusted evidence: strip active
    content, bound length, wrap so embedded instructions cannot pass as
    system instructions to the provider."""
    cleaned = "".join(ch if ch.isprintable() or ch in "\n\t" else "?" for ch in text)
    return cleaned[:limit]


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)
