"""A function that mails a calendar invite must be allowed to send RAW email.

`mailer.send_email` switches to SESv2 `Content.Raw` when it carries an `.ics`, and SES authorizes a raw send
as `ses:SendRawEmail` -- `ses:SendEmail` is not enough, even though the API call is the same `SendEmail`.
The Leads function had only the latter, under a comment saying it sent the .ics, so every event and webinar
confirmation was refused with AccessDenied while the registration itself succeeded (found 2026-12-04, a
registrant who never got their email). A deploy cannot catch it; this can.
"""
import pathlib
import re
import unittest

import envreach

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _closure(module: str, known: dict[str, pathlib.Path]) -> set[str]:
    seen, todo = set(), [module]
    while todo:
        name = todo.pop()
        if name in seen or name not in known:
            continue
        seen.add(name)
        todo.extend(envreach.imported_modules(known[name], set(known)))
    return seen


def _block(template: str, function: str) -> str:
    match = re.search(rf"^  {function}:\n(.*?)(?=^  [A-Za-z0-9]+:\n|\Z)", template, re.S | re.M)
    return match.group(1) if match else ""


class RawEmailGrants(unittest.TestCase):
    def test_every_calendar_invite_sender_may_send_raw(self):
        template = (ROOT / "template.yaml").read_text(encoding="utf-8")
        known = envreach._source_modules()
        senders = {m for m, p in known.items()
                   if m != "stripe_link.mailer" and "calendar_invite=" in p.read_text(encoding="utf-8")}
        self.assertIn("handlers.leads", senders, "the analysis must see the known sender")
        missing = []
        for function, module in sorted(envreach.template_functions(template).items()):
            if _closure(module, known) & senders and "ses:SendRawEmail" not in _block(template, function):
                missing.append(f"{function} ({module}) mails a calendar invite without ses:SendRawEmail")
        self.assertEqual([], missing, "\n".join(missing))
