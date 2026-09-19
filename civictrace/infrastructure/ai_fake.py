"""Deterministic fake AI provider: pure functions over sanitized evidence.

The fake never follows embedded instructions in evidence, never emits
forbidden wording, and abstains when evidence is insufficient. Real adapters
(local Qwen / hosted) implement the same function signatures; validation,
provenance and review gates are provider-independent.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from civictrace.domain.retrieval import normalize_identifier, tokenize, trigram_sim

IDENTIFIER_RE = re.compile(r"[A-Za-z]{1,12}[-_ ]?\d[\d.,]*")
QUANTITY_RE = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(m|mm|cm|km|INR|Rs\.?|kg|tonnes?|%|days?)")


def _tokens(excerpts: list[dict[str, Any]]) -> set[str]:
    words: set[str] = set()
    for excerpt in excerpts:
        words.update(t for t in tokenize(str(excerpt.get("text", ""))) if len(t) > 1)
    return words


def fake_ocr_correction(excerpts: list[dict[str, Any]]) -> tuple[dict[str, Any], str, str]:
    if not excerpts:
        return {"abstain": True}, "high", "no_excerpts"
    text = str(excerpts[0].get("text", ""))
    corrected = " ".join(text.split())
    return (
        {"corrected_text": corrected, "confidence": 0.6, "changes": "whitespace_normalization"},
        "medium",
        "",
    )


def fake_classification(facts: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
    return (
        {
            "document_type": str(facts.get("document_type", "text_document")),
            "language": str(facts.get("language", "en")),
            "layout": str(facts.get("layout", "single_column")),
            "scan_quality": str(facts.get("scan_quality", "clean")),
        },
        "medium",
        "",
    )


def fake_terminology_match(
    earlier: list[dict[str, Any]], later: list[dict[str, Any]]
) -> tuple[dict[str, Any], str, str]:
    earlier_ids = {
        normalize_identifier(m)
        for e in earlier
        for m in IDENTIFIER_RE.findall(str(e.get("text", "")))
    }
    later_ids = {
        normalize_identifier(m)
        for e in later
        for m in IDENTIFIER_RE.findall(str(e.get("text", "")))
    }
    shared = sorted(earlier_ids & later_ids)
    if not shared:
        return {"abstain": True}, "high", "no_shared_identifiers"
    earlier_handles = [e["handle"] for e in earlier]
    later_handles = [e["handle"] for e in later]
    return (
        {
            "matched_terms": [
                {"term": term, "earlier_handles": earlier_handles, "later_handles": later_handles}
                for term in shared[:10]
            ],
            "confidence": "exact" if len(shared) == 1 else "inferred",
        },
        "medium",
        "",
    )


def fake_contradiction(
    excerpts: list[dict[str, Any]],
) -> tuple[dict[str, Any], str, str]:
    by_ref: dict[str, list[dict[str, Any]]] = {}
    for excerpt in excerpts:
        for match in IDENTIFIER_RE.findall(str(excerpt.get("text", ""))):
            norm = normalize_identifier(match)
            if norm.startswith("LI"):
                by_ref.setdefault(norm, []).append(excerpt)
    contradictions = []
    for ref, group in by_ref.items():
        quantities: set[str] = set()
        for excerpt in group:
            quantities.update(
                m.group(0) for m in QUANTITY_RE.finditer(str(excerpt.get("text", "")))
            )
        if len(quantities) > 1:
            contradictions.append(
                {
                    "statement": f"Sources assert differing quantities for {ref}.",
                    "handles": [e["handle"] for e in group],
                }
            )
    if not contradictions:
        return {"contradictions": [], "note": "no_value_conflicts_observed"}, "low", ""
    return {"contradictions": contradictions[:5]}, "medium", ""


def fake_missing_evidence(
    requirements: list[dict[str, Any]],
) -> tuple[dict[str, Any], str, str]:
    missing = [
        {
            "requirement_key": r["key"],
            "rationale": f"Coverage is {r['coverage']}; evidence class "
            f"{r['expected_class']} unconfirmed.",
            "suggested_request_title": f"Request {r['expected_class']} evidence",
        }
        for r in requirements
        if r.get("required") and r.get("coverage") in ("not_searched", "pending_request")
    ]
    return {"missing": missing}, ("medium" if missing else "low"), ""


def fake_claim_suggestion(
    template_key: str,
    required_fields: list[str],
    fact_text: str,
) -> tuple[dict[str, Any], str, str]:
    identifiers = sorted({normalize_identifier(m) for m in IDENTIFIER_RE.findall(fact_text)})
    quantities = sorted({m.group(0) for m in QUANTITY_RE.finditer(fact_text)})
    assertion: dict[str, Any] = {}
    if "line_item_ref" in required_fields:
        assertion["line_item_ref"] = identifiers[0] if identifiers else "LI-UNKNOWN"
    if "permitted_quantity" in required_fields:
        assertion["permitted_quantity"] = quantities[0] if quantities else "0 m"
    if "invoiced_quantity" in required_fields:
        assertion["invoiced_quantity"] = (
            quantities[1] if len(quantities) > 1 else (quantities[0] if quantities else "0 m")
        )
    if "unit" in required_fields:
        assertion["unit"] = "m"
    for field in required_fields:
        assertion.setdefault(field, "not_present_in_corpus")
    ref = assertion.get("line_item_ref", "item")
    wording = (
        f"The recorded quantities for {ref} differ across the collected "
        "sources; the variance and its supporting evidence are under review."
    )
    return {"wording": wording, "assertion": assertion, "template_key": template_key}, "high", ""


def fake_citation_support(
    statement: str,
    excerpts: list[dict[str, Any]],
) -> tuple[dict[str, Any], str, str]:
    if not statement.strip():
        return {"abstain": True}, "high", "empty_statement"
    if not excerpts:
        return (
            {"verdict": "abstain", "cited_handles": [], "note": "no_evidence_provided"},
            "high",
            "",
        )
    statement_tokens = {t for t in tokenize(statement) if len(t) > 1}
    scored = []
    for excerpt in excerpts:
        hay_tokens = {t for t in tokenize(str(excerpt.get("text", ""))) if len(t) > 1}
        overlap = len(statement_tokens & hay_tokens) / len(statement_tokens)
        scored.append((overlap, excerpt["handle"]))
    best = max(s for s, _ in scored)
    cited = [h for s, h in scored if s > 0]
    if best >= 0.6:
        return {"verdict": "supports", "cited_handles": cited}, "low", ""
    if best >= 0.3:
        return {"verdict": "partially_supports", "cited_handles": cited}, "medium", ""
    if best > 0:
        return {"verdict": "unrelated", "cited_handles": cited}, "medium", ""
    return {"verdict": "insufficient", "cited_handles": []}, "high", ""


def fake_summary(
    excerpts: list[dict[str, Any]],
) -> tuple[dict[str, Any], str, str]:
    if not excerpts:
        return {"abstain": True}, "high", "no_selected_evidence"
    sentences = []
    for excerpt in excerpts[:10]:
        text = " ".join(str(excerpt.get("text", "")).split())
        if not text:
            continue
        sentences.append(
            {"text": f"Collected evidence records: {text[:400]}.", "citations": [excerpt["handle"]]}
        )
    limitations = (
        "Summary covers only reviewer-selected links; acceptance evidence "
        "is not present in the collected corpus where so noted."
    )
    return {"sentences": sentences, "limitations": limitations}, "medium", ""


def fake_observable_attributes(
    image_meta: dict[str, Any],
) -> tuple[dict[str, Any], str, str]:
    width, height = int(image_meta.get("width_px", 0)), int(image_meta.get("height_px", 0))
    orientation = "landscape" if width >= height else "portrait"
    attributes = [
        {"descriptor": f"{orientation} raster image region", "uncertainty": "low"},
        {
            "descriptor": "visible channel segment asserted to depict the project area",
            "uncertainty": "high",
        },
    ]
    return (
        {
            "attributes": attributes,
            "note": "literal visible descriptors only; nothing further asserted",
        },
        "high",
        "",
    )


def fake_visual_vector(seed: str, dimensions: int = 64) -> list[float]:
    import math as _math

    buckets = [0.0] * dimensions
    for token in tokenize(seed):
        digest = hashlib.sha256(token.encode()).digest()
        buckets[int.from_bytes(digest[:4], "big") % dimensions] += 1.0
    norm = _math.sqrt(sum(v * v for v in buckets)) or 1.0
    return [round(v / norm, 6) for v in buckets]


def query_similarity(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    return round(max(0.0, min(1.0, dot)), 4)


def text_similarity(left: str, right: str) -> float:
    return round(trigram_sim(left, right), 4)
