"""Operational counters an alarm watches (plans/WEBINAR_SALES.md §7.3, §14.11).

Each is one log line in CloudWatch Embedded Metric Format, so it becomes a metric with no metric
filter and no extra resource. One dimension, the environment: an alarm asks "did this happen at all",
not "in which function".

A metric must never take down the thing it measures, so emitting cannot raise.
"""
from __future__ import annotations

import json
import os
import time

NAMESPACE = "JuniorBay/Publishing"
# A page's stream record was dropped for good: the save succeeded and the published page did not change.
RENDER_DROPPED = "RenderDroppedPermanently"
# A page showing a recurring event is running out of baked sessions and its re-render did not happen.
HORIZON_NOT_RENEWED = "HorizonNotRenewed"


def emit(name: str, value: int = 1) -> None:
    try:
        print(json.dumps({
            "_aws": {
                "Timestamp": int(time.time() * 1000),
                "CloudWatchMetrics": [{"Namespace": NAMESPACE, "Dimensions": [["Environment"]],
                                       "Metrics": [{"Name": name, "Unit": "Count"}]}],
            },
            "Environment": os.environ.get("ENVIRONMENT", "dev"),
            name: int(value),
        }))
    except Exception:  # noqa: BLE001
        pass
