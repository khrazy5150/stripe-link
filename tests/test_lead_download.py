"""A Page Ribbon's downloadable file, and the gate in front of it.

The property that matters: the PAGE decides what a visitor must provide, never the request. A browser
sends whatever it likes, so a gate that trusts the payload is not a gate — a visitor would skip the form by
omitting the field it asks for.
"""

import json
import os
import pathlib
import unittest
from unittest import mock

import template_tables

os.environ.setdefault("MEDIA_BUCKET", "test-media-bucket")

from stripe_link.domain.lead_magnets import download_offer, find_ribbon, missing_fields
from stripe_link.domain.leads import HONEYPOT_FIELD
from handlers.downloads import lead_download_handler

ASSET = {"bucket_key": "downloads/t1/page/p1/a1/guide.pdf", "filename": "guide.pdf"}


def page(cta):
    return {"page_id": "p1", "offer_id": "off1",
            "sections": [{"id": "rb", "type": "page_ribbon", "cta": cta}]}


class FakeRepo:
    def __init__(self, doc=None):
        self.doc, self.puts = doc, []

    def get(self, *_args):
        return self.doc

    def put(self, item):
        self.puts.append(item)


class FakeS3:
    def generate_presigned_url(self, *_a, **kw):
        return "https://signed/" + kw["Params"]["Key"]


class FakeMailer:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def __call__(self, **kw):
        if self.fail:
            raise RuntimeError("ses down")
        self.sent.append(kw)
        return {"MessageId": "m1"}


# The profile still carries a verified business email because a pre-§P4 tenant's stored document does.
# It is NOT what lets these sends through any more -- `VERIFIED_SITE` is (§P4 deleted the account-level
# field, so the only proof of a reply address is the Site's). Keeping it here is deliberate: it proves the
# gate ignores it.
VERIFIED_PROFILE = {"business": {"name": "Poliaxis Nutrition", "email": "owner@poliaxis.co",
                                 "email_verified": True}}
VERIFIED_SITE = {"name": "Poliaxis Nutrition", "email": "owner@poliaxis.co", "email_verified": True}


def call(body, *, doc, leads=None, s3=None, mailer=None, profile=VERIFIED_PROFILE, site=None,
         site_resolver=None):
    """`site` is the PAGE'S Site organization, which is where a proven reply address lives (§P3/§P4).
    Pass `site={}` for a page whose Site has nominated nothing.

    `site_resolver` replaces the resolver outright, for a caller that wants to observe what the handler
    ASKS for rather than only what it does with the answer. It is a parameter rather than a second
    `mock.patch` by the caller because this function patches the same name -- two patches of one target
    and the inner one silently wins, which is a test that passes while asserting nothing.
    """
    organization = VERIFIED_SITE if site is None else site
    resolver = site_resolver or (lambda *_a, **_kw: dict(organization))
    with mock.patch("handlers.downloads.site_organization", resolver):
        return lead_download_handler(
            {"httpMethod": "POST", "body": json.dumps(body)}, None,
            pages_repo=FakeRepo(doc), leads_repo=leads or FakeRepo(), s3_client=s3 or FakeS3(),
            mailer_send=mailer or FakeMailer(), profiles_repo=FakeRepo(profile),
            now_fn=lambda: 1700000000,
        )


class DomainTests(unittest.TestCase):
    def test_a_section_of_another_type_is_not_a_download(self):
        # section_id is client-supplied; pointing it at a content block must not reach the download path.
        doc = {"sections": [{"id": "rb", "type": "content_block"}]}
        self.assertIsNone(find_ribbon(doc, "rb"))

    def test_a_ribbon_with_another_action_offers_nothing(self):
        self.assertIsNone(download_offer({"cta": {"action": "redirect", "asset": ASSET}}))

    def test_a_download_ribbon_with_no_file_offers_nothing(self):
        self.assertIsNone(download_offer({"cta": {"action": "download"}}))

    def test_whitespace_is_not_an_answer(self):
        self.assertEqual(missing_fields(["email"], {"email": "   "}), ["email"])


class GateTests(unittest.TestCase):
    def test_ungated_download_needs_nothing(self):
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb"},
                   doc=page({"action": "download", "asset": ASSET}))
        self.assertEqual(res["statusCode"], 200)
        self.assertIn("signed/", res["body"])

    def test_a_required_field_cannot_be_skipped_by_omitting_it(self):
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb"},
                   doc=page({"action": "download", "collect_email": True, "asset": ASSET}))
        self.assertEqual(res["statusCode"], 400)
        self.assertIn("email", res["body"])

    def test_both_fields_are_enforced_when_both_are_asked_for(self):
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb",
                    "fields": {"email": "a@b.co"}},
                   doc=page({"action": "download", "collect_email": True, "collect_phone": True, "asset": ASSET}))
        self.assertEqual(res["statusCode"], 400)
        self.assertIn("phone", res["body"])

    def test_a_satisfied_gate_records_a_lead_and_returns_the_file(self):
        leads = FakeRepo()
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb",
                    "fields": {"email": "a@b.co"}},
                   doc=page({"action": "download", "collect_email": True, "asset": ASSET}), leads=leads)
        self.assertEqual(res["statusCode"], 200)
        self.assertEqual(len(leads.puts), 1)
        self.assertEqual(leads.puts[0]["fields"]["email"], "a@b.co")

    def test_an_ungated_download_records_no_lead(self):
        leads = FakeRepo()
        call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb"},
             doc=page({"action": "download", "asset": ASSET}), leads=leads)
        self.assertEqual(leads.puts, [], "nothing was asked for, so there is nothing to record")

    def test_a_missing_page_or_section_is_a_404_not_a_signed_url(self):
        for doc in (None, {"sections": []}):
            with self.subTest(doc=doc):
                res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb"}, doc=doc)
                self.assertEqual(res["statusCode"], 404)


class WiringTests(unittest.TestCase):
    """The tests above inject fake repositories, so they never call the real constructors — which is how
    `leads_repository(mode=...)` reached production and failed with a TypeError on every gated download.
    Injecting a dependency proves the logic and proves nothing about the wiring."""

    def test_the_repository_constructors_accept_what_the_handler_passes(self):
        import inspect
        from stripe_link.repositories.documents import leads_repository, pages_repository
        # pages IS mode-scoped; leads is NOT. The handler must not assume they are alike.
        self.assertIn("mode", inspect.signature(pages_repository).parameters)
        self.assertNotIn("mode", inspect.signature(leads_repository).parameters)

    def test_the_handler_calls_them_the_way_they_are_declared(self):
        import inspect
        from handlers import downloads
        src = inspect.getsource(downloads.lead_download_handler)
        self.assertIn("leads_repository()", src)
        self.assertIn("pages_repository(mode=mode)", src)

    def test_a_live_page_is_looked_up_in_live_mode(self):
        """The pages repo is mode-scoped: the SK is PAGE#{mode}#{page_id}, so resolving the wrong mode does
        not return a stale page — it returns a DIFFERENT page, or none. A published live page whose visitor
        was answered out of the test-mode copy 404'd on a ribbon that plainly existed.

        The published page sends `mode` in the POST body and nothing else — no query string, no header — so
        this asserts against that exact payload rather than a convenient one.
        """
        from unittest import mock
        from handlers import downloads

        captured = {}

        def fake_pages_repository(**kwargs):
            captured.update(kwargs)
            return FakeRepo(page({"action": "download", "asset": ASSET}))

        with mock.patch.object(downloads, "pages_repository", fake_pages_repository), \
             mock.patch.object(downloads, "leads_repository", lambda: FakeRepo()), \
             mock.patch.object(downloads, "user_profiles_repository", lambda: FakeRepo(VERIFIED_PROFILE)):
            res = downloads.lead_download_handler(
                {"httpMethod": "POST", "body": json.dumps({
                    "tenant_id": "t1", "page_id": "p1", "section_id": "rb", "mode": "live"})},
                None, s3_client=FakeS3(), mailer_send=FakeMailer(), now_fn=lambda: 1700000000,
            )
        self.assertEqual(captured.get("mode"), "live")
        self.assertEqual(res["statusCode"], 200)

    def test_every_table_the_handler_reads_is_granted_in_the_template(self):
        """Signatures agreeing is not the same as IAM agreeing.

        The sender-identity gate added a read of the user-profiles table. The code was right, the tests
        passed, and prod still threw AccessDeniedException on the first request that got far enough to
        reach it -- because the function's Policies were never widened. Every test above injects a fake
        profiles repo, so none of them could have noticed.

        Derived from the handler's own source, so adding a repository to it fails here until the template
        grants the table.
        """
        import inspect
        import re
        from handlers import downloads

        # A repository constructor and the template resource holding its table.
        TABLE_FOR = {
            "pages_repository": "PagesTable",
            "leads_repository": "LeadsTable",
            "user_profiles_repository": "UserProfilesTable",
        }
        used = {name for name in TABLE_FOR if name + "(" in inspect.getsource(downloads.lead_download_handler)}
        self.assertIn("user_profiles_repository", used, "the sender gate must read the owner's profile")

        template = (pathlib.Path(__file__).resolve().parents[1] / "template.yaml").read_text()
        block = re.search(r"^  LeadDownloadFunction:\n(.*?)(?=^  \w+:\n)", template, re.S | re.M)
        self.assertIsNotNone(block, "LeadDownloadFunction not found in template.yaml")
        granted = template_tables.referenced("\n".join(l for l in block.group(1).splitlines() if "TableName:" in l))

        for name in sorted(used):
            with self.subTest(repository=name):
                self.assertIn(TABLE_FOR[name], granted,
                              f"{name}() is called but {TABLE_FOR[name]} is not granted to the function")


class EmailDeliveryTests(unittest.TestCase):
    """Same asset, same signed URL, same lead — the section decides whether a browser follows the link now
    or an inbox does later. A LINK, never an attachment: SES caps a message at 40MB including base64, which
    inflates binary by about a third, so a 30MB file cannot be attached at all."""

    CTA = {"action": "email_file", "asset": ASSET}

    def test_an_email_address_is_always_required_whatever_the_checkboxes_say(self):
        # There is nowhere to send it otherwise. A property of the delivery, not a tenant preference.
        self.assertEqual(download_offer({"cta": self.CTA})["required"], ["email"])
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb"}, doc=page(self.CTA))
        self.assertEqual(res["statusCode"], 400)

    def test_it_emails_a_link_and_returns_no_url(self):
        mailer = FakeMailer()
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": "a@b.co"}},
                   doc=page(self.CTA), mailer=mailer)
        self.assertEqual(res["statusCode"], 200)
        self.assertIn("sent", res["body"])
        self.assertNotIn("signed/", res["body"], "the browser must not be handed the file directly")
        self.assertEqual(mailer.sent[0]["to"], "a@b.co")
        self.assertIn("signed/", mailer.sent[0]["html"], "the link goes in the email")

    def test_the_email_carries_no_attachment(self):
        mailer = FakeMailer()
        call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": "a@b.co"}},
             doc=page(self.CTA), mailer=mailer)
        self.assertNotIn("attachment", str(mailer.sent[0].keys()))
        self.assertIn("24 hours", mailer.sent[0]["text"])

    def test_the_lead_is_recorded_before_the_send(self):
        leads, mailer = FakeRepo(), FakeMailer()
        call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": "a@b.co"}},
             doc=page(self.CTA), leads=leads, mailer=mailer)
        self.assertEqual(leads.puts[0]["fields"]["email"], "a@b.co")

    def test_a_failed_send_tells_the_visitor(self):
        # Unlike a download, they have no way to notice nothing arrived — so this must not fail quietly.
        leads = FakeRepo()
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": "a@b.co"}},
                   doc=page(self.CTA), leads=leads, mailer=FakeMailer(fail=True))
        self.assertEqual(res["statusCode"], 502)
        self.assertEqual(len(leads.puts), 1, "the tenant keeps the contact either way")


class LeadQualityTests(unittest.TestCase):
    """The bargain is a real address in exchange for the file. A throwaway defeats the point of the gate,
    so the lead's own address is checked too — not just the tenant's."""

    def test_a_throwaway_cannot_claim_the_freebie(self):
        for addr in ("x@mailinator.com", "uuid@sandbox.zazamail.link"):
            with self.subTest(addr=addr):
                res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": addr}},
                           doc=page({"action": "download", "collect_email": True, "asset": ASSET}))
                self.assertEqual(res["statusCode"], 400)
                self.assertIn("disposable_email", res["body"])

    def test_alias_services_are_real_people_and_pass(self):
        # Apple Hide My Email is offered by default to every iPhone user at sign-up. Refusing it would turn
        # away a large slice of ordinary visitors whose address works perfectly well.
        leads = FakeRepo()
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb",
                    "fields": {"email": "abc123@privaterelay.appleid.com"}},
                   doc=page({"action": "download", "collect_email": True, "asset": ASSET}), leads=leads)
        self.assertEqual(res["statusCode"], 200)
        self.assertEqual(len(leads.puts), 1)


class SenderIdentityTests(unittest.TestCase):
    """Junior Bay's SES account has production access and will mail anyone on a tenant's behalf. That is
    exactly why the PLATFORM must refuse an unverified tenant — SES will not."""

    CTA = {"action": "email_file", "asset": ASSET}

    def test_an_unverified_SITE_email_cannot_send(self):
        """Four shapes of "not proven", including the one §P4 created: a Site that nominated nothing while
        the tenant's own retired `business.email` still sits there verified."""
        for site in ({}, {"email": "owner@poliaxis.co"}, {"email": "", "email_verified": True},
                     {"name": "Quill"}):
            with self.subTest(site=site):
                res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb",
                            "fields": {"email": "a@b.co"}},
                           doc=page(self.CTA), site=site, profile=VERIFIED_PROFILE)
                self.assertEqual(res["statusCode"], 409)
                self.assertIn("sender_unverified", res["body"])

    def test_the_tenants_OWN_verified_address_does_NOT_open_the_gate(self):
        """§P4 stated as a gate test. Every tenant who ran the retired flow still has this field; honouring
        it would let one business deliver a lead magnet replying to another business's mailbox."""
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": "a@b.co"}},
                   doc=page(self.CTA), site={}, profile=VERIFIED_PROFILE)
        self.assertEqual(res["statusCode"], 409)
        self.assertIn("Sites", res["body"], "the message must name where the address is actually proven")

    def test_pending_is_not_verified(self):
        # A tenant who types an address and never confirms it must not be able to send, or the whole
        # verification step is decorative.
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": "a@b.co"}},
                   doc=page(self.CTA),
                   site={"email": "owner@poliaxis.co", "email_verification": {"pending_email": "x"}})
        self.assertEqual(res["statusCode"], 409)

    def _send(self, *, doc, profile=VERIFIED_PROFILE, site=None):
        mailer = FakeMailer()
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb", "fields": {"email": "a@b.co"}},
                   doc=doc, mailer=mailer, profile=profile, site=site)
        self.assertEqual(res["statusCode"], 200, res.get("body"))
        return mailer.sent[0]

    def test_the_headers_carry_the_tenant_not_the_platform(self):
        doc = {**page(self.CTA), "name": "NAD Supplement Landing Page"}
        doc["sections"][0]["headline"] = "25 superfoods every athlete should eat"
        sent = self._send(doc=doc)
        self.assertEqual(sent["from_name"], "Poliaxis Nutrition")
        self.assertEqual(sent["reply_to"], "owner@poliaxis.co")
        self.assertEqual(sent["subject"], "25 superfoods every athlete should eat",
                         "the subject is the ribbon headline -- the promise the visitor actually clicked")

    # An UNNAMED Site that has proven an address: the sender identity has to come from somewhere, and the
    # two tests below are the fallbacks for a sole trader who named the mailbox and nothing else.
    NAMELESS_SITE = {"email": "k@x.co", "email_verified": True}

    def test_a_tenant_with_no_business_name_still_sends_under_their_own(self):
        # A bare support@juniorbay.net hands the recipient the PLATFORM's mail, which is the failure this
        # whole feature exists to prevent. A sole trader who skipped the business name still has a name.
        profile = {"business": {}, "display_name": "Keith De Costa"}
        sent = self._send(doc=page(self.CTA), profile=profile, site=self.NAMELESS_SITE)
        self.assertEqual(sent["from_name"], "Keith De Costa")

    def test_first_and_last_name_are_the_last_resort_before_giving_up(self):
        profile = {"business": {}, "first_name": "Keith", "last_name": "De Costa"}
        sent = self._send(doc=page(self.CTA), profile=profile, site=self.NAMELESS_SITE)
        self.assertEqual(sent["from_name"], "Keith De Costa")

    def test_a_ribbon_with_no_headline_falls_back_to_the_page_name(self):
        doc = {**page(self.CTA), "name": "NAD Supplement Landing Page"}
        self.assertEqual(self._send(doc=doc)["subject"], "NAD Supplement Landing Page")

    def test_a_subject_is_never_empty(self):
        self.assertEqual(self._send(doc=page(self.CTA))["subject"], "guide.pdf")

    def test_a_download_does_not_need_a_verified_sender(self):
        # Nothing is being sent, so there is no sending identity to verify. Gating it would block a
        # working feature for an unrelated reason.
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb"},
                   doc=page({"action": "download", "asset": ASSET}), profile={"business": {}})
        self.assertEqual(res["statusCode"], 200)


class SpamTests(unittest.TestCase):
    """Deliberately unlike POST /leads, which accepts-and-drops. Dropping here would deny a real visitor
    their file on a false positive — and the file is a lead MAGNET, meant to be given away. The leads list
    is what is worth protecting."""

    def test_a_flagged_request_still_gets_the_file_but_writes_no_lead(self):
        leads = FakeRepo()
        res = call({"tenant_id": "t1", "page_id": "p1", "section_id": "rb",
                    "fields": {"email": "a@b.co"}, HONEYPOT_FIELD: "http://spam.example"},
                   doc=page({"action": "download", "collect_email": True, "asset": ASSET}), leads=leads)
        self.assertEqual(res["statusCode"], 200)
        self.assertIn("signed/", res["body"])
        self.assertEqual(leads.puts, [])


if __name__ == "__main__":
    unittest.main()
