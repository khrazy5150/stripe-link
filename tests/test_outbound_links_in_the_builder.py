"""The builder says, beside the address, what the published page will do with it.

plans/WEBINAR_SALES.md §26.122. The real Landing Pages screen, mounted alone in headless Chrome
(tests/picker_harness.py), with a page holding one address of each kind. Walked twice: on a Site served from
a shared platform address, and on a Site with its own verified domain. The words and the rule are
tests/test_outbound_links.py; this is that they are on the screen, under the right field, and not on top of it.
"""
import unittest

import picker_harness as harness

SAID = {"direct": "Opens directly.", "confirm": "Visitors will see an external-site confirmation."}
PROHIBITED = ("Destination is not permitted. Payment links such as PayPal.me, Venmo and Cash App cannot be linked "
              "from a free platform address. Connect your own domain to link them.")
INVALID = "Invalid URL. Enter a full web address that starts with https://"


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class TheBuilderSaysWhatThePageWillDoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.platform = harness.run("pages", "linkFeedback", "links")
        cls.own = harness.run("pages", "linkFeedback", "linksown")

    def said(self, walk, element):
        return {entry["address"]: entry for entry in walk[element]}

    def test_the_screen_raised_no_error(self):
        self.assertEqual(self.platform["errors"], [])
        self.assertEqual(self.own["errors"], [])

    def test_each_link_card_on_a_shared_address(self):
        cards = self.said(self.platform, "cards")
        self.assertEqual(cards["https://github.com/acme"]["text"], SAID["direct"])
        self.assertEqual(cards["https://shop.jbay.be/thing"]["text"], SAID["direct"])      # ours, in this deployment
        self.assertEqual(cards["https://google.com"]["text"], SAID["confirm"])
        self.assertEqual(cards["https://paypal.me/acme"]["text"], PROHIBITED)
        self.assertEqual(cards["javascript:alert(1)"]["text"], INVALID)

    def test_each_link_card_on_the_tenants_own_domain(self):
        cards = self.said(self.own, "cards")
        for address in ("https://github.com/acme", "https://shop.jbay.be/thing", "https://google.com", "https://paypal.me/acme"):
            self.assertEqual(cards[address]["text"], SAID["direct"], address)
        self.assertEqual(cards["javascript:alert(1)"]["text"], INVALID)

    def test_a_refusal_is_an_error_and_the_rest_a_note(self):
        for walk in (self.platform, self.own):
            for element in ("cards", "social", "ribbon"):
                for entry in walk[element]:
                    blocked = entry["state"] in ("prohibited", "invalid")
                    self.assertEqual((entry["error"], entry["note"]), (blocked, not blocked), entry["address"])

    def test_it_is_said_while_typing(self):
        """An Etsy shop, a payment handle, an address with no scheme, nothing, and a page on the same site."""
        self.assertEqual(self.platform["typed"], ["direct", "prohibited", "invalid", None, "direct"])
        self.assertEqual(self.own["typed"], ["direct", "direct", "invalid", None, "direct"])

    def test_the_social_links_of_a_page(self):
        platform, own = self.said(self.platform, "social"), self.said(self.own, "social")
        self.assertEqual(platform["https://instagram.com/acme"]["text"], SAID["direct"])
        self.assertEqual(platform["https://social.example/acme"]["text"], SAID["confirm"])
        self.assertEqual(own["https://social.example/acme"]["text"], SAID["direct"])

    def test_the_ribbons_link(self):
        self.assertEqual([entry["text"] for entry in self.platform["ribbon"]], [SAID["confirm"]])
        self.assertEqual([entry["text"] for entry in self.own["ribbon"]], [SAID["direct"]])
        self.assertEqual(self.platform["ribbon"][0]["address"], "https://google.com")

    def test_the_tip_jars_own_link(self):
        """Added the way a tenant adds one ("+ Tip jar", then "Another link"), and the address typed into it:
        a trusted tipping site, an unlisted one, a payment handle, what is not an address, and nothing."""
        self.assertTrue(self.platform["tipOffered"])
        self.assertTrue(self.own["tipOffered"])
        typed = ["https://ko-fi.com/acme", "https://tips.example/acme", "https://venmo.com/u/acme", "javascript:alert(1)", ""]
        self.assertEqual([entry["typed"] for entry in self.platform["tip"]], typed)
        self.assertEqual([entry["state"] for entry in self.platform["tip"]], ["direct", "confirm", "prohibited", "invalid", None])
        self.assertEqual([entry["state"] for entry in self.own["tip"]], ["direct", "direct", "direct", "invalid", None])
        self.assertEqual([entry.get("text") for entry in self.platform["tip"]],
                         [SAID["direct"], SAID["confirm"], PROHIBITED, INVALID, None])

    def test_the_tip_jars_words_sit_under_its_field(self):
        for walk in (self.platform, self.own):
            for entry in walk["tip"]:
                if entry["state"] is None:
                    continue
                with self.subTest(typed=entry["typed"]):
                    blocked = entry["state"] in ("prohibited", "invalid")
                    self.assertEqual((entry["error"], entry["note"]), (blocked, not blocked))
                    self.assertTrue(entry["clearOfField"])
                    self.assertTrue(entry["insideRow"])
                    self.assertGreater(entry["height"], 0)

    def test_the_words_sit_under_their_own_field_and_on_nothing(self):
        for walk in (self.platform, self.own):
            for element in ("cards", "social", "ribbon"):
                for entry in walk[element]:
                    with self.subTest(element=element, address=entry["address"]):
                        self.assertIsNotNone(entry["address"])
                        self.assertTrue(entry["clearOfField"])
                        self.assertTrue(entry["clearOfNext"])
                        self.assertTrue(entry["insideRow"])
                        self.assertGreater(entry["height"], 0)

    def test_the_old_notes_are_gone(self):
        """"Only well-known destinations become tappable" stopped being true."""
        self.assertEqual(self.platform["oldNotes"], [])

    def test_nothing_was_written(self):
        """Adding the tip jar asks the server to draw the preview again, which stores nothing. Nothing else
        was sent: no page, offer or Site was saved by reading what the builder says."""
        for fixture in ("links", "linksown"):
            sent = harness.writes(fixture)
            self.assertEqual({resource for resource, _wrote in sent} - {"pages/render"}, set(), fixture)
            self.assertLessEqual(len(sent), 1, fixture)


if __name__ == "__main__":
    unittest.main()
