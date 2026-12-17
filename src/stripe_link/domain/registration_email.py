"""The confirmation a registrant receives (plans/WEBINAR.md P2).

Pure: builds the subject and both bodies and returns them. Nothing here sends, so the wording can be
tested without a mailbox and the handler stays a handler.

Written for someone who just gave up their email address and wants one thing confirmed — that they are in,
and when. So the **date is in the subject line**, where it survives a notification preview, and the join
link appears before any explanation of what the session is. A confirmation that buries the time under a
paragraph of marketing is a confirmation nobody reads.

The time is given in the HOST's zone, matching the page, and the `.ics` carries UTC so the registrant's own
calendar does the conversion. We do not guess their zone from a browser: being wrong about a time is worse
than being explicit about someone else's.
"""
from __future__ import annotations

from html import escape
from typing import Any


def _when(event: dict[str, Any], occurrence: dict[str, Any]) -> str:
    from ..runtime.html import format_event_date
    from .events import starts_at

    moment = starts_at(occurrence)
    if not moment:
        return ""
    return format_event_date(moment, str(occurrence.get("timezone") or ""), with_time=True)


def registration_confirmation(
    event: dict[str, Any],
    occurrence: dict[str, Any],
    *,
    name: str = "",
    brand: str = "",
    watch_url: str = "",
) -> dict[str, str]:
    """`{subject, html, text}` for one registration. Empty subject means there is nothing worth sending.

    `watch_url` is where an AUTO-webinar is watched: the registration page itself, carrying the ids that
    tell it who this is. An auto event has no `join_url` and never will, so without this the confirmation
    promised a link that was never coming -- the one failure a confirmation email cannot afford, because
    the registrant has no way to tell it from an oversight until the session has already run.
    """
    title = str(event.get("title") or "").strip() or "the session"
    when = _when(event, occurrence)
    if not when:
        return {"subject": "", "html": "", "text": ""}

    # The watch link wins where both exist: an event that plays a recording does not also want the
    # registrant in somebody's meeting room.
    join_url = str(watch_url or "").strip() or str(event.get("join_url") or "").strip()
    greeting = f"Hi {name.strip()}," if str(name or "").strip() else "Hi,"
    host = str(brand or "").strip()

    # The date in the SUBJECT, because a phone shows the subject and the first line and nothing else.
    subject = f"You're registered: {title} — {when}"

    lines = [greeting, "", f"You're registered for {title}.", "", f"When: {when}"]
    if join_url:
        lines += ["", f"Join here: {join_url}"]
    else:
        # Said plainly rather than left blank: a confirmation with no link and no explanation reads as a
        # broken email, and the registrant cannot tell whether to expect another one.
        lines += ["", "We'll email you the link before the session starts."]
    lines += ["", "The attached calendar file will put it in your diary."]
    if host:
        lines += ["", f"— {host}"]
    text = "\n".join(lines)

    join_html = (
        f'<p style="margin:24px 0"><a href="{escape(join_url)}" '
        f'style="background:#4f46e5;color:#fff;padding:12px 20px;border-radius:8px;'
        f'text-decoration:none;display:inline-block">Join the session</a></p>'
        if join_url else
        "<p>We'll email you the link before the session starts.</p>"
    )
    html = "".join([
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:16px;line-height:1.5">',
        f"<p>{escape(greeting)}</p>",
        f"<p>You're registered for <strong>{escape(title)}</strong>.</p>",
        f'<p style="font-size:18px"><strong>{escape(when)}</strong></p>',
        join_html,
        "<p>The attached calendar file will put it in your diary.</p>",
        (f"<p>— {escape(host)}</p>" if host else ""),
        "</div>",
    ])
    return {"subject": subject, "html": html, "text": text}


def watch_url(event: dict[str, Any], page_url: str, lead_id: str, attend_token: str,
              occurrence_id: str = "") -> str:
    """Where an AUTO-webinar is watched: the page they registered on, carrying who they are.

    "" for a live event, which has a join link of its own, and "" when anything is missing -- a half-built
    link is worse than none, because the mail then promises something that does not work.

    The page URL is the address the registration was made from, which beats reconstructing one from a slug
    and a custom domain and being wrong for exactly the tenants who set a domain up. It came from a
    browser, so it is accepted only when it is an https URL and is rebuilt from its parts rather than
    concatenated.

    Lives here, not in the lead handler where it began, because TWO mails need it: the confirmation and
    the reminder. The reminder was left building its link from `join_url` alone, which an auto event never
    has, so it told every registrant "we'll send the link shortly" and nothing ever did (2026-12-14).
    """
    from urllib.parse import urlencode, urlsplit, urlunsplit

    from .events import DELIVERY_AUTO, delivery

    if delivery(event) != DELIVERY_AUTO:
        return ""
    if not lead_id or not attend_token or not page_url:
        return ""
    parts = urlsplit(str(page_url).strip())
    if parts.scheme != "https" or not parts.netloc:
        return ""
    # `o` names the sitting, so the page can tell a registrant WHEN theirs is rather than guessing the
    # next one. Last and optional: a link without it still works.
    query = urlencode({"r": lead_id, "k": attend_token, **({"o": occurrence_id} if occurrence_id else {})})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def registration_reminder(
    event: dict[str, Any],
    occurrence: dict[str, Any],
    lead_minutes: int,
    *,
    name: str = "",
    watch_url: str = "",
) -> dict[str, str]:
    """The nudge before a session. `{subject, html, text}`; empty subject means nothing worth sending.

    Shorter than the confirmation on purpose. The registrant already knows what this is -- they signed up
    -- so the whole job is the link and how soon. Re-explaining the session here is how a reminder becomes
    another marketing email to ignore.

    `watch_url` is the same link the confirmation carried, and wins over `join_url` for the same reason.
    Without either, what the mail says depends on WHY there is no link. A live event's host may yet post
    one, so "we'll send it" is a promise somebody can keep. An auto event has no link to post -- it plays
    on the page -- so the registrant is sent back there instead of being told to wait for a mail that is
    not coming.
    """
    from .events import DELIVERY_AUTO, delivery

    title = str(event.get("title") or "").strip() or "your session"
    when = _when(event, occurrence)
    if not when:
        return {"subject": "", "html": "", "text": ""}

    soon = "tomorrow" if int(lead_minutes) >= 720 else "in about an hour"
    join_url = str(watch_url or "").strip() or str(event.get("join_url") or "").strip()
    no_link = ("It plays on the page you registered on. Open that page when it starts."
               if delivery(event) == DELIVERY_AUTO else "We'll send the link shortly.")
    greeting = f"Hi {name.strip()}," if str(name or "").strip() else "Hi,"
    subject = f"{title} starts {soon}"

    lines = [greeting, "", f"{title} starts {soon}.", "", f"When: {when}"]
    lines += ["", f"Join here: {join_url}"] if join_url else ["", no_link]
    text = "\n".join(lines)

    join_html = (
        f'<p style="margin:24px 0"><a href="{escape(join_url)}" '
        f'style="background:#4f46e5;color:#fff;padding:12px 20px;border-radius:8px;'
        f'text-decoration:none;display:inline-block">Join the session</a></p>'
        if join_url else f"<p>{escape(no_link)}</p>"
    )
    html = "".join([
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:16px;line-height:1.5">',
        f"<p>{escape(greeting)}</p>",
        f"<p><strong>{escape(title)}</strong> starts {escape(soon)}.</p>",
        f'<p style="font-size:18px"><strong>{escape(when)}</strong></p>',
        join_html,
        "</div>",
    ])
    return {"subject": subject, "html": html, "text": text}


def registration_cancelled(
    event: dict[str, Any],
    occurrence: dict[str, Any],
    *,
    name: str = "",
    replacement: dict[str, Any] | None = None,
) -> dict[str, str]:
    """A session has been called off. `{subject, html, text}`.

    The one email here that nobody wants to receive, so it says the thing itself in the subject line and
    does not bury it. If the tenant has another sitting still open, it is offered -- that is the difference
    between "cancelled" and "cancelled, and here is what to do about it", and it is the only reason to
    mention the event again at all.
    """
    title = str(event.get("title") or "").strip() or "Your session"
    when = _when(event, occurrence)
    if not when:
        return {"subject": "", "html": "", "text": ""}

    greeting = f"Hi {name.strip()}," if str(name or "").strip() else "Hi,"
    subject = f"Cancelled: {title} — {when}"
    alternative = _when(event, replacement) if replacement else ""

    lines = [greeting, "", f"{title} on {when} has been cancelled.", ""]
    lines += [f"We're running it again on {alternative} — your seat is not transferred automatically, so "
              "register again if you'd like to come.", ""] if alternative else \
             ["Sorry for the change of plan.", ""]
    text = "\n".join(lines).rstrip()

    html = "".join([
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:16px;line-height:1.5">',
        f"<p>{escape(greeting)}</p>",
        f"<p><strong>{escape(title)}</strong> on {escape(when)} has been <strong>cancelled</strong>.</p>",
        (f"<p>We're running it again on <strong>{escape(alternative)}</strong>. Your seat is not "
         "transferred automatically, so register again if you'd like to come.</p>"
         if alternative else "<p>Sorry for the change of plan.</p>"),
        "</div>",
    ])
    return {"subject": subject, "html": html, "text": text}


def session_time_changed(event: dict[str, Any], occurrence: dict[str, Any], *, name: str = "") -> dict[str, str]:
    """A booked session now ends at a different time. `{subject, html, text}`.

    Sent with a calendar file that updates the entry the registrant already has. The start has not
    moved -- a booked session's start never does -- and the message says so, because "your session
    changed" is otherwise read as "check whether you can still make it".
    """
    from .events import duration_minutes

    title = str(event.get("title") or "").strip() or "Your session"
    when = _when(event, occurrence)
    if not when:
        return {"subject": "", "html": "", "text": ""}
    greeting = f"Hi {name.strip()}," if str(name or "").strip() else "Hi,"
    minutes = duration_minutes(event)
    subject = f"Updated: {title} — {when}"
    line = (f"{title} on {when} still starts at the same time. It now runs for about {minutes} minutes, "
            "and the attached calendar file updates your entry.")
    text = "\n".join([greeting, "", line])
    html = "".join([
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:16px;line-height:1.5">',
        f"<p>{escape(greeting)}</p>",
        f"<p><strong>{escape(title)}</strong> on {escape(when)} still starts at the same time. It now runs "
        f"for about {minutes} minutes, and the attached calendar file updates your entry.</p>",
        "</div>",
    ])
    return {"subject": subject, "html": html, "text": text}


def next_sitting_announced(
    event: dict[str, Any],
    occurrence: dict[str, Any],
    *,
    name: str = "",
) -> dict[str, str]:
    """`{subject, html, text}` for somebody who asked to hear about the next sitting of this event.

    They are NOT registered -- they asked to be told, which is a different thing and must read like one.
    The whole email is the date and a way to take a seat; implying a seat they do not have would be the
    one mistake that matters here, because they would discover it by turning up.

    Empty subject when the sitting has no usable date, like every other message in this module.
    """
    title = str(event.get("title") or "").strip() or "the session"
    when = _when(event, occurrence)
    if not when:
        return {"subject": "", "html": "", "text": ""}

    greeting = f"Hi {name.strip()}," if str(name or "").strip() else "Hi,"
    subject = f"{title} is running again — {when}"

    lines = [
        greeting, "",
        f"You asked to hear when {title} was running again.",
        "", f"The next one is {when}.",
        "", "You're not registered yet — take a seat on the page you signed up from.",
    ]
    text = "\n".join(lines)

    html = "".join([
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:16px;line-height:1.5">',
        f"<p>{escape(greeting)}</p>",
        f"<p>You asked to hear when <strong>{escape(title)}</strong> was running again.</p>",
        f'<p style="font-size:18px"><strong>{escape(when)}</strong></p>',
        "<p>You're not registered yet — take a seat on the page you signed up from.</p>",
        "</div>",
    ])
    return {"subject": subject, "html": html, "text": text}
