# ADR 008 — Decimals/units: Decimal + UCUM, strings on the wire

**Implementation decision:** money/quantity as `Decimal` internally, ISO 4217
currency, UCUM unit codes; serialized as strings (never binary float).
Authority conversions only from reviewed pack registry with factor + rule
version + before/after. Unknown/nonlinear conversion requires human-supplied
reviewed rule; no LLM conversion.

Alternative: float storage (rejected: rounding authority risk).
