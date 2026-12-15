from __future__ import annotations

import pytest

from backend.app.classification import (
    classify,
    classify_inspection,
    normalize_measurement,
    suspect_reason,
    validate_measurement,
)

PN_20417 = {
    "nominal": 25.0, "scrap_below": 24.960, "scrap_above": 25.015,
    "rework_min": 24.960, "rework_max": 24.984, "pass_min": 24.985, "pass_max": 25.015,
}
PN_20533 = {
    "nominal": 42.0, "scrap_below": 41.980, "scrap_above": 42.080,
    "rework_min": 42.021, "rework_max": 42.080, "pass_min": 41.980, "pass_max": 42.020,
}
PN_20901 = {
    "nominal": 0.0, "scrap_below": 0.0, "scrap_above": 0.060,
    "rework_min": 0.031, "rework_max": 0.060, "pass_min": 0.000, "pass_max": 0.030,
}


@pytest.mark.parametrize(
    "value,expected",
    [
        (25.000, "PASS"), (24.985, "PASS"), (25.015, "PASS"),
        (24.984, "REWORK"), (24.972, "REWORK"), (24.960, "REWORK"),
        (25.016, "SCRAP"), (24.959, "SCRAP"), (25.028, "SCRAP"), (250.04, "SCRAP"),
    ],
)
def test_pn20417_bands(value, expected):
    assert classify(value, PN_20417) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (42.000, "PASS"), (41.980, "PASS"), (42.020, "PASS"),
        (42.021, "REWORK"), (42.050, "REWORK"), (42.080, "REWORK"),
        (41.979, "SCRAP"), (42.081, "SCRAP"),
    ],
)
def test_pn20533_bands(value, expected):
    assert classify(value, PN_20533) == expected


@pytest.mark.parametrize(
    "value,expected",
    [(0.000, "PASS"), (0.030, "PASS"), (0.031, "REWORK"), (0.060, "REWORK"),
     (0.061, "SCRAP"), (0.500, "SCRAP")],
)
def test_pn20901_bands(value, expected):
    assert classify(value, PN_20901) == expected


def test_gap_between_bands_is_scrap_fail_safe():
    # A spec with a real gap between the rework and pass bands must never yield REWORK.
    gapped = {
        "nominal": 25.0, "scrap_below": 24.0, "scrap_above": 26.0,
        "rework_min": 24.900, "rework_max": 24.980, "pass_min": 25.010, "pass_max": 25.020,
    }
    assert classify(24.995, gapped) == "SCRAP"


def test_invalid_measurements_rejected():
    for bad in (-1, float("nan"), float("inf"), 20_000):
        with pytest.raises(ValueError):
            validate_measurement(bad)


def test_rounding_to_micrometer():
    assert normalize_measurement(24.9724) == 24.972
    assert normalize_measurement(24.9726) == 24.973


def test_rework_cap_forces_scrap():
    result = classify_inspection(24.972, PN_20417, rework_cycle=2)
    assert result["raw_classification"] == "REWORK"
    assert result["classification"] == "SCRAP"
    assert result["forced"] is True


def test_rework_allowed_below_cap():
    result = classify_inspection(24.972, PN_20417, rework_cycle=1)
    assert result["classification"] == "REWORK"
    assert result["forced"] is False


def test_typo_is_flagged_but_still_scrap():
    assert suspect_reason(250.04, PN_20417) is not None
    assert suspect_reason(25.004, PN_20417) is None
    assert classify(250.04, PN_20417) == "SCRAP"
