"""The capacity report's status logic (plans/TRANSFORM_BUDGET.md section 4): two limits, stricter one wins."""
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "capacity_report", Path(__file__).resolve().parent.parent / "scripts" / "capacity_report.py")
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)


@pytest.mark.parametrize("value,expected", [
    (749_999, "NORMAL"), (750_000, "MONITOR"), (849_999, "MONITOR"), (850_000, "REVIEW"),
    (899_999, "REVIEW"), (900_000, "BLOCK"), (1_000_000, "BLOCK"), (1_000_001, "OVER LIMIT"),
])
def test_byte_thresholds(value, expected):
    assert cr.status_of(value, cr.BYTE_THRESHOLDS) == expected


@pytest.mark.parametrize("value,expected", [
    (374, "NORMAL"), (375, "MONITOR"), (424, "MONITOR"), (425, "REVIEW"), (449, "REVIEW"),
    (450, "BLOCK"), (500, "BLOCK"), (501, "OVER LIMIT"),
])
def test_resource_thresholds(value, expected):
    assert cr.status_of(value, cr.RESOURCE_THRESHOLDS) == expected


def test_the_stricter_measure_sets_the_status():
    # Small template, many resources: the resource count must not be averaged away by the bytes.
    assert cr.overall_status({"bytes": 400_000, "resources": 460}) == "BLOCK"
    assert cr.overall_status({"bytes": 910_000, "resources": 100}) == "BLOCK"
    assert cr.overall_status({"bytes": 400_000, "resources": 100}) == "NORMAL"


def test_bytes_are_awss_count_not_compact_json():
    template = {"Resources": {"A": {"Type": "AWS::SNS::Topic"}}}
    # Default separators (", " / ": ") plus the 115 bytes AWS counts that get-template does not return.
    assert cr.measure(template) == {"bytes": len('{"Resources": {"A": {"Type": "AWS::SNS::Topic"}}}') + 115,
                                    "resources": 1}


@pytest.mark.parametrize("template", [{}, {"Resources": {}}, {"Resources": None}])
def test_an_empty_template_is_refused_not_reported_healthy(template):
    with pytest.raises(ValueError):
        cr.measure(template)
