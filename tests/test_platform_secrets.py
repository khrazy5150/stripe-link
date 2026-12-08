import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from stripe_link import stripe_platform_secrets as sps


class GetPlatformWebhookSecretTests(unittest.TestCase):
    def setUp(self):
        # Seed the in-module payload cache so no Secrets Manager call happens.
        sps._CACHE["payload"] = {
            "whsec_preview_test": "whsec_preview_t",
            "whsec_stable_test": "whsec_stable_t",
            "whsec_platform_billing_test": "whsec_pb_t",
            "whsec_platform_billing_live": "whsec_pb_l",
        }

    def tearDown(self):
        sps._CACHE.pop("payload", None)

    def test_platform_billing_kind_is_resolved(self):
        # Regression: "platform_billing" must NOT be coerced to the Connect kind (which would miss the key).
        self.assertEqual(sps.get_platform_webhook_secret("platform_billing", "test"), "whsec_pb_t")
        self.assertEqual(sps.get_platform_webhook_secret("platform_billing", "live"), "whsec_pb_l")

    def test_the_connect_kind_resolves(self):
        self.assertEqual(sps.get_platform_webhook_secret("preview", "test"), "whsec_preview_t")

    def test_stable_is_gone_and_an_unknown_kind_falls_back_to_preview(self):
        """The "stable" Connect route was removed 2026-12-08; even a stray `whsec_stable_*` key left in a
        secret must not be served, because no route can deliver an event signed with it."""
        self.assertEqual(sps.get_platform_webhook_secret("stable", "test"), "whsec_preview_t")
        self.assertEqual(sps.get_platform_webhook_secret("bogus", "test"), "whsec_preview_t")


if __name__ == "__main__":
    unittest.main()
