"""The plan's connected-social-account number, as billing denormalizes it onto the tenant.

The gate that READS it moved to `../attention` `domain/account_quota.py` (2026-12-03); this half stays here
because the billing webhook writes it.
"""
import unittest

from stripe_link.domain.platform_billing import (DEFAULT_PLAN_CONNECTED_ACCOUNTS, DEFAULT_PLAN_SOCIAL_POSTS,
                                                 plan_connected_accounts, plan_social_posts)


class ThePlanRowTests(unittest.TestCase):
    def test_it_is_priced_from_the_generic_limits_map(self):
        """A cost dial that needs a deploy is one nobody turns."""
        self.assertEqual(plan_connected_accounts({"limits": {"connected_accounts": 10}}), 10)

    def test_a_top_level_field_works_too(self):
        self.assertEqual(plan_connected_accounts({"connected_accounts": 1}), 1)

    def test_a_row_predating_the_field_gets_the_default(self):
        self.assertEqual(plan_connected_accounts({}), DEFAULT_PLAN_CONNECTED_ACCOUNTS)


class TheMonthlyPostAllowanceTests(unittest.TestCase):
    def test_it_is_priced_from_the_generic_limits_map(self):
        self.assertEqual(plan_social_posts({"limits": {"social_posts": 300}}), 300)

    def test_a_row_predating_the_field_gets_the_cheapest_paid_rung(self):
        self.assertEqual(plan_social_posts({}), DEFAULT_PLAN_SOCIAL_POSTS)
        self.assertEqual(DEFAULT_PLAN_SOCIAL_POSTS, 100)


