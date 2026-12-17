"""Messages to the operator through the environment's alerts topic (plans/WEBINAR_SALES.md §23.20).

One kind today: a cancelled session's open checkouts could not be closed at Stripe and the sweep has
stopped trying. The topic is this environment's own (`PUBLISHING_ALERTS_TOPIC_ARN`, the one the
publishing alarms notify), and the function's grant is `sns:Publish` on that topic alone.

A message carries identifiers and counts. It never carries a registrant, an address, a token, a checkout
id or anything read from a credential.
"""
from __future__ import annotations

import os
from typing import Any


def checkout_expiry_exhausted(facts: dict[str, Any], *, client: Any = None, topic_arn: str | None = None,
                              environment: str | None = None) -> None:
    """Publish one notification. Raises when it could not be published: the caller keeps it pending."""
    topic_arn = topic_arn if topic_arn is not None else os.environ.get("PUBLISHING_ALERTS_TOPIC_ARN", "")
    if not topic_arn:
        raise RuntimeError("alerts topic not configured")
    environment = environment if environment is not None else os.environ.get("ENVIRONMENT", "")
    count, mode = int(facts.get("outstanding") or 0), str(facts.get("mode") or "")
    lines = [
        "A cancelled webinar session still has open Stripe checkouts. Automatic retries have stopped.",
        "",
        f"Environment:        {environment}",
        f"Stripe mode:        {mode}",
        f"Tenant:             {facts.get('tenant_id')}",
        f"Event:              {facts.get('event_id')}",
        f"Session:            {facts.get('occurrence_id')}",
        f"Open checkouts:     {count}",
        f"Failed attempts:    {int(facts.get('attempts') or 0)}",
        "",
        "What is already true: the session is cancelled, and registration and new checkouts for it are",
        "refused. Nothing has been refunded and no order has been changed.",
        "",
        "What to do: open the event in the dashboard (Events, in this Stripe mode), find the cancelled",
        'session and press "Try closing checkouts again". If that fails too, check the tenant\'s Stripe',
        "connection, or expire the open Checkout Sessions in their Stripe dashboard. An open checkout can",
        "still be paid until it is closed or lapses.",
        "",
        "This is sent once. A retry from the dashboard that fails 12 more times sends it again.",
    ]
    if client is None:
        import boto3
        client = boto3.client("sns")
    client.publish(TopicArn=topic_arn, Subject=f"[{environment}] Webinar checkouts not closed after cancellation ({mode})"[:100],
                   Message="\n".join(lines))
