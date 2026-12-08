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


# --- Phase 7: the gates deploy.sh and CI rely on --------------------------------------------------------

def test_an_estimate_is_judged_with_the_calibration_margin():
    """749,000 confirmed is NORMAL; the same number as a local estimate is within 0.5% of 750,000, so it
    must not be reported as comfortably NORMAL."""
    assert cr.overall_status({"bytes": 749_000, "resources": 1}) == "NORMAL"
    assert cr.overall_status({"bytes": 749_000, "resources": 1, "estimated": True}) == "MONITOR"
    assert cr.overall_status({"bytes": 896_000, "resources": 1, "estimated": True}) == "BLOCK"


BLOCKED = {"bytes": 950_000, "resources": 300}


def test_growth_at_block_fails():
    assert cr.fails({**BLOCKED, "bytes": 950_001}, BLOCKED, None, "block")
    assert cr.fails({**BLOCKED, "resources": 301}, BLOCKED, None, "block")


def test_a_deploy_that_shrinks_a_blocked_stack_is_allowed():
    """The remediation itself has to be deployable."""
    assert not cr.fails({**BLOCKED, "bytes": 940_000}, BLOCKED, None, "block")
    assert not cr.fails(BLOCKED, BLOCKED, None, "block")


def test_growth_below_block_is_allowed():
    assert not cr.fails({"bytes": 800_000, "resources": 400}, {"bytes": 700_000, "resources": 300}, None, "block")


def test_no_baseline_at_block_counts_as_growth():
    """Nothing proves it shrinks, so it fails closed."""
    assert cr.fails(BLOCKED, None, None, "block")


def test_fail_on_ignores_the_baseline():
    assert cr.fails({**BLOCKED, "bytes": 940_000}, BLOCKED, "block", None)
    assert not cr.fails({"bytes": 600_000, "resources": 300}, None, "block", None)
