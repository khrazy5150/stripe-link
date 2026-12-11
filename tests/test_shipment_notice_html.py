"""The shipping notice is HTML the buyer reads, not HTML the buyer sees.

Found on a real DEV notice (2026-12-11): "write to <a href="mailto:..." style="color:#4f46e5;">...</a>."
printed in the message. The layout helpers escape what they are given; this builder escaped first and
also handed one of them an anchor. Everything it sent was escaped twice.
"""
import re
import unittest
from html import unescape

from stripe_link.domain.email_layout import contact_line
from stripe_link.domain.receipts import shipment_tracking_content


def visible(html):
    """What a mail client shows: tags removed, entities decoded ONCE."""
    body = re.sub(r"(?s)<(style|head)\b.*?</\1>", "", html)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", body)))


def notice(**over):
    values = dict(business_name="Tom & Ann's Shop", order_id="order_cs_test_abc123XYZ",
                  items="Tom's \"Big\" Mug <large>", carrier_label="usps", service_label="priority",
                  support_email="help@example.com",
                  arrival_line="Your order has shipped! It's due Tuesday, December 15, 2026.",
                  tenant_note="Sorry it's late & thanks.")
    values.update(over)
    return shipment_tracking_content(**values)


class TheBuyerSeesNoMarkup(unittest.TestCase):
    def test_the_support_address_is_a_link_and_no_tag_is_printed(self):
        html = notice()["html"]
        self.assertIn('<a href="mailto:help@example.com"', html)
        seen = visible(html)
        self.assertIn("Questions? Reply to this email or write to help@example.com .", seen)
        for leaked in ("<a ", "href=", "style=", "</a>"):
            self.assertNotIn(leaked, seen)

    def test_nothing_is_escaped_twice(self):
        html = notice()["html"]
        self.assertNotIn("&amp;#", html)
        self.assertNotIn("&amp;amp;", html)
        self.assertNotIn("&amp;lt;", html)
        seen = visible(html)
        for text in ("Tom's \"Big\" Mug <large> is on its way.", "It's due Tuesday, December 15, 2026.",
                     "Sorry it's late & thanks."):
            self.assertIn(text, seen)

    def test_what_a_merchant_or_buyer_typed_is_still_escaped_once(self):
        html = notice(items="<script>alert(1)</script>", tenant_note="<img src=x onerror=1>",
                      carrier_label="<b>ups</b>")["html"]
        for raw in ("<script>", "<img src=x", "<b>ups</b>"):
            self.assertNotIn(raw, html)

    def test_the_untracked_service_sentence_reads_cleanly(self):
        seen = visible(notice(has_tracking=False, service_label="Tom's Post")["html"])
        self.assertIn("does not include tracking", seen)
        self.assertNotIn("&#x27;", seen)

    def test_no_support_address_no_line(self):
        self.assertNotIn("Questions?", notice(support_email="")["html"])
        self.assertEqual(contact_line("Questions?", ""), "")

    def test_an_address_cannot_break_out_of_its_link(self):
        line = contact_line("Write to", 'a"onmouseover="x@example.com')
        self.assertNotIn('"onmouseover="', line)

    def test_the_plain_text_part_is_unchanged(self):
        text = notice()["text"]
        self.assertIn("Questions? Reply to this email or write to help@example.com.", text)
        self.assertNotIn("<", text.replace("<large>", ""))


if __name__ == "__main__":
    unittest.main()
