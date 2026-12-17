"""Transactional email via Amazon SES v2.

Sends from a platform address chosen by PURPOSE (app_config.email, `platform_config.email_config`): a tenant's
mail to its customers from `transactional_from` (notifications@juniorbay.com), mail Junior Bay itself writes
from `support_from`. The tenant's business name is the display name and the tenant's reply address is
Reply-To -- so replies reach the merchant without requiring per-tenant domain verification.

**The identity is resolved HERE**, not by callers. It used to be each emitter's job, and the result was
exactly what you would predict: four of nine senders passed a display name, three passed a Reply-To, and
the two that did resolve a name read different fields, so one shop was "Poliaxis Nutrition" on its review
invite and a bare "support@juniorbay.net" on its receipt (reported 2026-09-23). A caller may still pass
either explicitly -- platform-authored mail does, and explicit always wins -- but a tenant message that
says nothing now gets the tenant's identity instead of the platform's.
"""

import os
import re
from email.utils import formataddr
from typing import Any

from stripe_link.domain.business_email import email_identity, is_undeliverable
from stripe_link.platform_config import email_config
from stripe_link.domain.platform_signature import (
    shows_platform_signature,
    signature_html,
    signature_text,
)


class EmailError(RuntimeError):
    pass


# What each kind of mail is sent as. A tenant's mail to its customers is TRANSACTIONAL; mail Junior Bay writes
# itself (a verification code) is SUPPORT. send_email infers it from whether a tenant is named.
PURPOSES = {"transactional": "transactional_from", "support": "support_from", "alerts": "alerts_from"}


def _ses_client():
    import boto3

    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-west-2"
    return boto3.client("sesv2", region_name=region)


def from_email_address(display_name: str = "", purpose: str = "transactional") -> str:
    """`Business Name <notifications@juniorbay.com>`, correctly quoted.

    The display name is a TENANT-typed business name, so it routinely contains the characters RFC 5322
    calls specials -- "Acme, Inc." being the ordinary case. Pasted in raw, the comma reads as an address
    separator and SES rejects the whole message, which surfaces to a visitor as a failed download with no
    explanation. formataddr quotes when it must and RFC 2047-encodes a non-ASCII name.
    """
    config = email_config()
    address = config[PURPOSES.get(purpose, "transactional_from")]
    name = str(display_name or "").strip() or config["default_display_name"]
    return formataddr((name, address)) if name else address


def tenant_email_identity(tenant_id: str, profiles_repo: Any | None = None,
                          organization: Any = None) -> dict[str, str]:
    """The `{business_name, reply_to}` behind one message, from the OWNER's profile and an optional Site.

    The owner's `user_id` equals their `tenant_id` (verified against every profile in dev and prod,
    2026-09-23), so this is one keyed read.

    Prefer `sending_identity`, which resolves the Site for you. This stays as the NO-SITE answer: the
    mailer's own last-resort fallback for a caller that passed no display name, and platform-authored mail,
    which has no Site by definition.

    Never raises: an identity lookup must not be the reason a receipt fails to send. A failure costs the
    branding, which is recoverable; a failure that loses the message is not.
    """
    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        return email_identity({}, organization)
    try:
        if profiles_repo is None:
            from stripe_link.repositories.documents import user_profiles_repository

            profiles_repo = user_profiles_repository()
        return email_identity(profiles_repo.get(tenant_id, tenant_id) or {}, organization)
    except Exception:  # noqa: BLE001 - branding is worth less than delivery
        return email_identity({}, organization)


def _tenant_shows_signature(tenant_id: str, profiles_repo: Any | None = None) -> bool:
    """Read the tenant's tier. Unreadable means free: a lookup failure must not hand out the premium perk."""
    try:
        if profiles_repo is None:
            from stripe_link.repositories.documents import tenant_profiles_repository

            profiles_repo = tenant_profiles_repository()
        return shows_platform_signature(profiles_repo.get(tenant_id, tenant_id))
    except Exception:  # noqa: BLE001 - a footer must never be the reason a message fails to send
        return True


def _tag(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_.@-]", "_", str(value))[:256]


def _raw_message(*, sender: str, recipient: str, subject: str, html: str, text: str,
                 reply_to: str, calendar: str, filename: str) -> bytes:
    """The same message as MIME, with the calendar file attached.

    Attached as `text/calendar` AND given a filename: the first is what makes Gmail and Outlook offer an
    "add to calendar" control inline, the second is what lets everyone else save a file their client
    understands. One part serves both because the alternative is sending it twice.
    """
    from email.mime.application import MIMEApplication
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText

    message = MIMEMultipart("mixed")
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    if reply_to:
        message["Reply-To"] = reply_to

    alternative = MIMEMultipart("alternative")
    if text:
        alternative.attach(MIMEText(text, "plain", "utf-8"))
    if html:
        alternative.attach(MIMEText(html, "html", "utf-8"))
    message.attach(alternative)

    invite = MIMEApplication(calendar.encode("utf-8"), _subtype="octet-stream")
    invite.set_type("text/calendar")
    # The MIME parameter must agree with the file's own METHOD, or a client that reads one ignores the other.
    invite.set_param("method", "CANCEL" if "\r\nMETHOD:CANCEL\r\n" in calendar else "PUBLISH")
    invite.set_param("charset", "UTF-8")
    invite.add_header("Content-Disposition", "attachment", filename=filename)
    message.attach(invite)
    return message.as_bytes()


def send_email(
    *,
    to: str,
    subject: str,
    html: str = "",
    text: str = "",
    from_name: str = "",
    reply_to: str = "",
    tenant_id: str = "",
    signature: bool | None = None,
    profiles_repo: Any | None = None,
    user_profiles_repo: Any | None = None,
    calendar_invite: str = "",
    calendar_filename: str = "invite.ics",
    purpose: str = "",
    tags: dict[str, str] | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Send one message as the tenant, appending the platform sign-off unless they have paid it away.

    The signature decision lives HERE, at the single choke point every send already passes through, rather
    than in each of the eight callers -- the next feature that mails something would forget, and the whole
    point of a sign-off is that it is on everything.

    `tenant_id` opts a message in and resolves the tier. `signature=False` opts out explicitly, which is
    what platform-to-tenant mail does: a verification code is not the place to invite someone to start the
    store they already run.

    `purpose` picks the sending address (`PURPOSES`). Left empty it follows `tenant_id`: a tenant's mail is
    transactional, mail with no tenant is Junior Bay's own and comes from support.
    """
    recipient = str(to or "").strip()
    if not recipient:
        raise EmailError("Recipient email is required.")
    # AN ADDRESS THAT CAN NEVER RECEIVE is refused HERE, at the one choke point every send passes through,
    # rather than in each caller — the next feature that mails something would forget, which is exactly how
    # this went unnoticed. Reserved domains (RFC 2606/6761) have no MX and never will, so SES retries for
    # 840 minutes and then returns a Delivery Status Notification to the platform's own support mailbox.
    # Thousands had piled up there before anyone looked (reported 2026-11-04).
    #
    # Refused rather than silently dropped: a caller that believes it sent something is how a tenant comes
    # to think a customer was emailed. Every caller already treats a failed send as a failed send.
    if is_undeliverable(recipient):
        raise EmailError(f"{recipient} cannot receive email (reserved or malformed address).")
    if not html and not text:
        raise EmailError("Email must include an html or text body.")

    # The tenant's own identity, for anything the caller did not state outright. Platform-authored mail
    # passes no tenant_id, so a verification code still comes from Junior Bay rather than from the shop
    # the recipient happens to own.
    if str(tenant_id or "").strip() and not (from_name and reply_to):
        identity = tenant_email_identity(tenant_id, user_profiles_repo)
        from_name = from_name or identity["business_name"]
        reply_to = reply_to or identity["reply_to"]

    if signature is None:
        signature = bool(str(tenant_id or "").strip()) and _tenant_shows_signature(tenant_id, profiles_repo)
    if signature:
        if html:
            html += signature_html()
        if text:
            text += signature_text()

    body: dict[str, Any] = {}
    if html:
        body["Html"] = {"Data": html, "Charset": "UTF-8"}
    if text:
        body["Text"] = {"Data": text, "Charset": "UTF-8"}

    purpose = purpose or ("transactional" if str(tenant_id or "").strip() else "support")
    request: dict[str, Any] = {
        "FromEmailAddress": from_email_address(from_name, purpose),
        "Destination": {"ToAddresses": [recipient]},
        "Content": {"Simple": {"Subject": {"Data": subject, "Charset": "UTF-8"}, "Body": body}},
    }
    # Resolved BEFORE the calendar branch, which reads it. It used to be assigned after, so every send
    # carrying an .ics raised UnboundLocalError -- and `leads.py` swallows a failed confirmation so the
    # registration still succeeds, which meant no webinar registrant had received a confirmation since
    # 2026-10-14 and nothing said so (fixed 2026-11-03).
    # Nobody named to reply to: replies go to a monitored inbox, never to the sending address, which for a
    # tenant's mail is notifications@ (the platform's, not the merchant's).
    reply = str(reply_to or "").strip() or email_config()["default_reply_to"]
    if calendar_invite:
        # RAW, because SESv2's Simple content cannot carry an attachment. Everything above still applies --
        # the signature has already been appended to `html`/`text` -- so this swaps only how the same
        # message is encoded, and the choke point stays one function.
        request["Content"] = {"Raw": {"Data": _raw_message(
            sender=request["FromEmailAddress"], recipient=recipient, subject=subject,
            html=html, text=text, reply_to=reply, calendar=calendar_invite, filename=calendar_filename,
        )}}
    if reply:
        request["ReplyToAddresses"] = [reply]
    # SES message tags: how a later delivery event (bounce, delivered) finds the record that sent it --
    # a receipt's delivery attempt, for one (plans/CUSTOMER_RECEIPTS.md §7). SES allows only
    # [A-Za-z0-9_.@-] in a tag, so anything else becomes '_'.
    if tags:
        request["EmailTags"] = [{"Name": _tag(name), "Value": _tag(value)} for name, value in tags.items()
                                if str(value or "")]

    client = client or _ses_client()
    return client.send_email(**request)
