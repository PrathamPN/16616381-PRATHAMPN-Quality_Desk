from __future__ import annotations

import math
from typing import Mapping

CLASSES = ("PASS", "REWORK", "SCRAP")
DECIMALS = 3


def normalize_measurement(value: float) -> float:
    """Round to the plant's micrometer resolution (0.001 mm)."""
    return round(float(value), DECIMALS)


def validate_measurement(value: float) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError("Measured value is required")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Measured value must be a number") from exc
    if not math.isfinite(number):
        raise ValueError("Measured value must be a finite number")
    if number < 0:
        raise ValueError("Measured value cannot be negative")
    if number > 10_000:
        raise ValueError("Measured value is out of the supported range")
    return normalize_measurement(number)


def classify(measured: float, spec: Mapping) -> str:
    """Classify a normalized measurement against a part specification.

    Bands are evaluated explicitly: outside the scrap envelope -> SCRAP, inside the
    rework band -> REWORK, inside the pass band -> PASS. Any value that falls in a gap
    (rounding edge) is SCRAP: the fail-safe direction is never REWORK.
    """
    value = normalize_measurement(measured)
    if value < spec["scrap_below"] or value > spec["scrap_above"]:
        return "SCRAP"
    if spec["rework_min"] <= value <= spec["rework_max"]:
        return "REWORK"
    if spec["pass_min"] <= value <= spec["pass_max"]:
        return "PASS"
    return "SCRAP"


def suspect_reason(measured: float, spec: Mapping) -> str | None:
    """Advisory typo heuristic. Never changes classification; only warns the inspector.

    A reading that is wildly outside the dimension envelope (e.g. 250.04 for a 25 mm bore)
    is almost certainly a keying/unit error. We flag it, still classify it, and still let
    it count toward quarantine until a reasoned void is filed.
    """
    value = normalize_measurement(measured)
    nominal = float(spec["nominal"])
    span = abs(float(spec["scrap_above"]) - float(spec["scrap_below"]))
    threshold = max(0.5, 20.0 * span)
    if abs(value - nominal) > threshold:
        return (
            f"Reading {value:.3f} mm deviates from nominal {nominal:.3f} mm by more than "
            f"{threshold:.3f} mm - possible typo or unit error"
        )
    return None


def classify_inspection(measured: float, spec: Mapping, rework_cycle: int, rework_cap: int = 2) -> dict:
    """Full classification result for an inspection, including rework-cap coercion."""
    value = validate_measurement(measured)
    raw = classify(value, spec)
    forced = False
    classification = raw
    forced_reason = None
    if raw == "REWORK" and rework_cycle >= rework_cap:
        classification = "SCRAP"
        forced = True
        forced_reason = (
            f"Rework cap reached ({rework_cycle}/{rework_cap} passes): REWORK forced to SCRAP"
        )
    return {
        "measured_mm": value,
        "raw_classification": raw,
        "classification": classification,
        "forced": forced,
        "forced_reason": forced_reason,
        "suspect_reason": suspect_reason(value, spec),
    }
