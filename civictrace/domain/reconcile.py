"""Phase 8 domain: pure deterministic reconciliation over Decimal/date.

No binary floats, no implicit currency conversion, no unknown units, no
model arithmetic. Every computation is a pure function of canonical inputs
plus a pinned recipe version and code version; the SHA-256 digest replays
identically across environments.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

CODE_VERSION = "reconcile-code-v1"

RECIPE_VERSIONS = {
    "quantity_permitted_vs_invoiced": "quantity-variance-v1",
    "amount_line_recomputation": "amount-line-v1",
    "milestone_date_comparison": "milestone-date-v1",
    "identifier_equality": "identifier-equality-v1",
}

# UCUM-ish reviewed dimensions (subset; registry conversions only).
UNIT_DIMENSIONS = {
    "m": "length",
    "mm": "length",
    "cm": "length",
    "km": "length",
    "kg": "mass",
    "g": "mass",
    "t": "mass",
    "day": "time",
    "days": "time",
    "pcs": "count",
    "%": "ratio",
}

CURRENCIES = {"INR", "USD", "EUR", "GBP", "JPY", "AED", "SAR", "BDT", "LKR", "NPR"}

QUANTITY_RE = re.compile(r"^\s*([+-]?[\d,]+(?:\.\d+)?)\s*([A-Za-z%]+)\s*$")
MONEY_RE = re.compile(r"^\s*([A-Z]{3})\s*([+-]?[\d,]+(?:\.\d+)?)\s*$")
DATE_RE = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})\s*$")


class ReconcileError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def _reject_float(value: Any, role: str) -> str:
    if isinstance(value, float):
        raise ReconcileError(
            "float_rejected", f"{role}: binary floats forbidden; send decimal strings"
        )
    if not isinstance(value, str):
        raise ReconcileError("invalid_value", f"{role}: expected a string, got {type(value)}")
    return value


def parse_quantity(raw: Any, role: str) -> tuple[Decimal, str]:
    text = _reject_float(raw, role)
    match = QUANTITY_RE.match(text.replace("−", "-"))
    if not match:
        raise ReconcileError("invalid_quantity", f"{role}: cannot parse {text!r}")
    try:
        number = Decimal(match.group(1).replace(",", ""))
    except InvalidOperation:
        raise ReconcileError("invalid_quantity", f"{role}: bad number {text!r}") from None
    unit = match.group(2)
    if unit not in UNIT_DIMENSIONS:
        raise ReconcileError("unknown_unit", f"{role}: unknown unit {unit!r}")
    return number, unit


def parse_money(raw: Any, role: str) -> tuple[Decimal, str]:
    text = _reject_float(raw, role)
    match = MONEY_RE.match(text)
    if not match:
        raise ReconcileError("invalid_money", f"{role}: cannot parse {text!r}")
    currency = match.group(1)
    if currency not in CURRENCIES:
        raise ReconcileError("unknown_currency", f"{role}: unknown currency {currency!r}")
    try:
        amount = Decimal(match.group(2).replace(",", ""))
    except InvalidOperation:
        raise ReconcileError("invalid_money", f"{role}: bad amount {text!r}") from None
    return amount, currency


def parse_local_date(raw: Any, role: str) -> date:
    text = _reject_float(raw, role)
    match = DATE_RE.match(text)
    if not match:
        raise ReconcileError("invalid_date", f"{role}: expected YYYY-MM-DD, got {text!r}")
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        raise ReconcileError("invalid_date", f"{role}: impossible date {text!r}") from None


def normalize_identifier(raw: Any, role: str) -> str:
    text = _reject_float(raw, role)
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def quantize(value: Decimal, places: int) -> Decimal:
    quantum = Decimal(1).scaleb(-places)
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def decimal_places(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def convert(
    value: Decimal,
    from_unit: str,
    to_unit: str,
    registry: dict[tuple[str, str], str],
    human_rule: dict[str, Any] | None = None,
) -> tuple[Decimal, dict[str, Any]]:
    if from_unit == to_unit:
        return value, {"factor": "1", "authority": "identity", "rule_version": "-"}
    if UNIT_DIMENSIONS.get(from_unit) != UNIT_DIMENSIONS.get(to_unit):
        raise ReconcileError("incompatible_dimensions", f"cannot convert {from_unit} to {to_unit}")
    factor_text = registry.get((from_unit, to_unit))
    provenance: dict[str, Any] = {}
    if factor_text is None:
        if not human_rule or not human_rule.get("factor"):
            raise ReconcileError(
                "unsupported_conversion",
                f"no reviewed conversion {from_unit} -> {to_unit}; supply a human-reviewed rule",
            )
        factor_text = str(human_rule["factor"])
        provenance = {
            "authority": str(human_rule.get("authority", "")),
            "reviewer": str(human_rule.get("reviewer", "")),
            "rule_version": "human-supplied-v1",
        }
        if not provenance["authority"] or not provenance["reviewer"]:
            raise ReconcileError(
                "unsupported_conversion", "human rule needs authority and reviewer"
            )
    else:
        provenance = {
            "authority": "demo-pack-v1 (fixture, non-jurisdictional)",
            "rule_version": "unit-registry-v1",
        }
    try:
        factor = Decimal(factor_text)
    except InvalidOperation:
        raise ReconcileError("invalid_factor", f"bad factor {factor_text!r}") from None
    converted = value * factor
    return converted, {
        "factor": factor_text,
        "before": f"{value} {from_unit}",
        "after": f"{converted} {to_unit}",
        **provenance,
    }


def apply_tolerance(
    delta: Decimal, permitted: Decimal, tolerance: dict[str, Any]
) -> tuple[bool, dict[str, Any]]:
    absolute = tolerance.get("absolute")
    relative = tolerance.get("relative")
    if absolute is None and relative is None:
        raise ReconcileError("invalid_tolerance", "tolerance needs absolute and/or relative")
    within_absolute: bool | None = None
    within_relative: bool | None = None
    detail: dict[str, Any] = {
        "precedence": tolerance.get("precedence", "absolute_first"),
        "rounding": tolerance.get("rounding", "ROUND_HALF_UP"),
    }
    if absolute is not None:
        absolute_dec = Decimal(str(absolute))
        within_absolute = abs(delta) <= absolute_dec
        detail["absolute"] = str(absolute_dec)
        detail["within_absolute"] = within_absolute
    if relative is not None:
        relative_dec = Decimal(str(relative))
        if permitted == 0:
            within_relative = delta == 0
        else:
            within_relative = abs(delta / permitted) <= relative_dec
        detail["relative"] = str(relative_dec)
        detail["within_relative"] = within_relative
    checks = [c for c in (within_absolute, within_relative) if c is not None]
    return any(checks), detail


def compute_quantity_variance(
    permitted_raw: Any,
    invoiced_raw: Any,
    tolerance: dict[str, Any],
    registry: dict[tuple[str, str], str],
    human_rule: dict[str, Any] | None = None,
) -> dict[str, Any]:
    permitted_value, permitted_unit = parse_quantity(permitted_raw, "permitted")
    invoiced_value, invoiced_unit = parse_quantity(invoiced_raw, "invoiced")
    invoiced_converted, conversion = convert(
        invoiced_value, invoiced_unit, permitted_unit, registry, human_rule
    )
    scale = max(decimal_places(permitted_value), decimal_places(invoiced_converted), 0)
    delta = quantize(invoiced_converted - permitted_value, scale)
    relative: str | None = None
    if permitted_value != 0:
        relative = str(quantize(delta / permitted_value, 4))
    within, tolerance_detail = apply_tolerance(delta, permitted_value, tolerance)
    return {
        "permitted": f"{permitted_value} {permitted_unit}",
        "invoiced": f"{invoiced_converted} {permitted_unit}",
        "delta": str(delta),
        "delta_unit": permitted_unit,
        "relative": relative,
        "exceeds_tolerance": not within,
        "tolerance": tolerance_detail,
        "conversion": conversion,
    }


def compute_amount_line(
    quantity_raw: Any,
    rate_raw: Any,
    tax_raw: Any = "INR 0.00",
    retention_raw: Any = "INR 0.00",
) -> dict[str, Any]:
    quantity_value, quantity_unit = parse_quantity(quantity_raw, "quantity")
    rate_value, rate_currency = parse_money(rate_raw, "rate")
    tax_value, tax_currency = parse_money(tax_raw, "tax")
    retention_value, retention_currency = parse_money(retention_raw, "retention")
    for currency in (tax_currency, retention_currency):
        if currency != rate_currency:
            raise ReconcileError(
                "currency_mismatch",
                f"no implicit currency conversion: {currency} vs {rate_currency}",
            )
    gross = quantize(quantity_value * rate_value, 2)
    net = quantize(gross - tax_value - retention_value, 2)
    return {
        "quantity": f"{quantity_value} {quantity_unit}",
        "rate": f"{rate_value} {rate_currency}",
        "gross": str(gross),
        "tax": str(tax_value),
        "retention": str(retention_value),
        "net": str(net),
        "currency": rate_currency,
    }


def _business_days_between(start: date, end: date) -> int:
    step = 1 if end >= start else -1
    count, current = 0, start
    while current != end:
        current = date.fromordinal(current.toordinal() + step)
        if current.weekday() < 5:
            count += step
    return count


def compute_milestone_variance(
    planned_raw: Any,
    actual_raw: Any,
    calendar: str = "calendar-day-v1",
    inclusive: bool = False,
) -> dict[str, Any]:
    planned = parse_local_date(planned_raw, "planned")
    actual = parse_local_date(actual_raw, "actual")
    if calendar == "calendar-day-v1":
        days = (actual - planned).days
    elif calendar == "business-day-v1":
        days = _business_days_between(planned, actual)
    else:
        raise ReconcileError("unknown_calendar", f"unknown calendar {calendar!r}")
    if inclusive and days != 0:
        days += 1 if days > 0 else -1
    return {
        "planned": planned.isoformat(),
        "actual": actual.isoformat(),
        "variance_days": days,
        "calendar": calendar,
        "inclusive": inclusive,
    }


def compute_identifier_equality(first_raw: Any, second_raw: Any) -> dict[str, Any]:
    first = normalize_identifier(first_raw, "first")
    second = normalize_identifier(second_raw, "second")
    return {"first": first, "second": second, "equal": first == second}


def canonical_digest(
    recipe_version: str, code_version: str, inputs: dict[str, Any], outputs: dict[str, Any]
) -> str:
    canonical = json.dumps(
        {"recipe": recipe_version, "code": code_version, "inputs": inputs, "outputs": outputs},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()
