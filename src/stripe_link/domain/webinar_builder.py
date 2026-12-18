"""The Webinar Builder's ledger on an event, and who may write it (plans/WEBINAR_SALES.md §8.2).

The builder is a guided layer over the existing screens and owns no data of its own. What it needs to
remember lives on the event it is building, in `event.builder`:

    builder: {
      step,                                  the step to reopen on
      goal,                                  "sell" | "educate": which steps are shown by default
      pending: {...},                        answers not yet turned into documents
      run: {run_id, lease_until},            a creation run in progress, and until when it is believed
      resources: {name: {id, origin, done}}  what the builder made or was pointed at
    }

`resources` records ids and who made them, never configuration: reopening the builder reads the real
documents. `pending` is deleted once creation has finished.

Two tabs. Every ledger write is a save of the event on its revision, so a tab holding an older copy is
refused (`event_changes.review`). A creation run additionally holds `run`: while its lease is unexpired,
a save that does not carry the same `run_id` is refused, and the lease is stamped by the server on every
save the runner makes, so it lasts as long as the runner keeps working and no longer. The runner's last
save carries `run: {run_id, done: true}`, which removes the mark.

Pure: the handler reads and writes.
"""
from __future__ import annotations

import json
from typing import Any

from .event_changes import Refusal

RESOURCES = ("registration_product", "post_registration_product", "room_product", "registration_offer",
             "room_offer", "page", "site_route")
ORIGINS = ("created", "selected")
GOALS = ("sell", "educate")
STEPS = 6
# Long enough for the slowest single creation step (a product save and its Stripe sync), short enough
# that a closed tab does not hold the webinar for long. Renewed by every save the run makes.
RUN_LEASE_SECONDS = 120
PENDING_MAX_BYTES = 20_000
_KEYS = {"step", "goal", "pending", "run", "resources"}


class LedgerError(ValueError):
    pass


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_ledger(builder: Any) -> None:
    """The shape of `event.builder`. Absent is fine: most events were never near the builder."""
    if builder is None:
        return
    if not isinstance(builder, dict):
        raise LedgerError("Event builder must be an object.")
    unknown = set(builder) - _KEYS
    if unknown:
        raise LedgerError(f"Event builder has a field it does not keep: {sorted(unknown)[0]}.")
    step = builder.get("step")
    if step is not None and (not _whole(step) or not 1 <= step <= STEPS):
        raise LedgerError(f"Event builder step must be from 1 to {STEPS}.")
    if builder.get("goal") is not None and builder.get("goal") not in GOALS:
        raise LedgerError("Event builder goal must be sell or educate.")
    pending = builder.get("pending")
    if pending is not None:
        if not isinstance(pending, dict):
            raise LedgerError("Event builder pending must be an object.")
        if len(json.dumps(pending, default=str)) > PENDING_MAX_BYTES:
            raise LedgerError("Event builder pending is too large.")
    run = builder.get("run")
    if run is not None:
        if not isinstance(run, dict) or not isinstance(run.get("run_id"), str) or not run["run_id"].strip() \
                or len(run["run_id"]) > 64:
            raise LedgerError("Event builder run needs a run_id.")
        if run.get("lease_until") is not None and not _whole(run.get("lease_until")):
            raise LedgerError("Event builder run lease_until is kept by the server.")
        if set(run) - {"run_id", "lease_until"}:
            raise LedgerError("Event builder run keeps only its id and its lease.")
    resources = builder.get("resources")
    if resources is not None:
        if not isinstance(resources, dict):
            raise LedgerError("Event builder resources must be an object.")
        for name, entry in resources.items():
            if name not in RESOURCES:
                raise LedgerError(f"Event builder does not keep a resource called {name}.")
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"].strip():
                raise LedgerError(f"Event builder resource {name} needs an id.")
            if entry.get("origin") not in ORIGINS:
                raise LedgerError(f"Event builder resource {name} origin must be created or selected.")
            if entry.get("done") is not None and not isinstance(entry.get("done"), bool):
                raise LedgerError(f"Event builder resource {name} done must be true or false.")
            extra = set(entry) - {"id", "origin", "done", "slug"}
            if extra:
                raise LedgerError(f"Event builder resource {name} has a field it does not keep: {sorted(extra)[0]}.")


def active_run(event: Any, *, now: int) -> dict[str, Any] | None:
    """The creation run this event is held by right now, or None."""
    run = ((event or {}).get("builder") or {}).get("run")
    if not isinstance(run, dict) or not run.get("run_id"):
        return None
    try:
        until = int(run.get("lease_until") or 0)
    except (TypeError, ValueError):
        until = 0
    return run if until > int(now) else None


def with_run_lease(previous: Any, document: dict[str, Any], *, now: int) -> dict[str, Any]:
    """Decide a save against a creation run, and stamp the run it carries. Raises `Refusal`.

    While a run holds the stored event, only a save carrying that run's id is written; anything else is
    another tab, and is told when it may take over. A save that carries a run -- the same one, or a new
    one once the old lease has run out -- has its lease set from the server's clock, never the tab's.
    """
    held = active_run(previous, now=now)
    builder = document.get("builder") if isinstance(document.get("builder"), dict) else None
    carried = (builder or {}).get("run") if isinstance((builder or {}).get("run"), dict) else None
    if held and (not carried or str(carried.get("run_id") or "") != str(held.get("run_id") or "")):
        raise Refusal("creation_in_progress",
                      "This webinar is being created in another tab or window. Wait for it to finish; "
                      "nothing was saved here.",
                      extra={"lease_until": int(held.get("lease_until") or 0), "now": int(now)})
    if not carried:
        return document
    if carried.get("done") is True:
        # The run's last save: it names its run and says it is over. The mark is removed, not stored.
        return {**document, "builder": {key: value for key, value in builder.items() if key != "run"}}
    stamped = {**builder, "run": {"run_id": str(carried["run_id"]), "lease_until": int(now) + RUN_LEASE_SECONDS}}
    return {**document, "builder": stamped}
