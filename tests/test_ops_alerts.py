"""The operator's notification that a cancelled session's checkouts are still open
(plans/WEBINAR_SALES.md §23.20): what it says, where it goes, and what it never carries."""
import pathlib
import re
import unittest
from unittest import mock

from stripe_link import ops_alerts

FACTS = {"tenant_id": "t1", "mode": "live", "event_id": "ev_1", "occurrence_id": "occ_s1799074800",
         "outstanding": 2, "attempts": 12}
TEMPLATE = (pathlib.Path(__file__).resolve().parents[1] / "template.yaml").read_text(encoding="utf-8")


class Sns:
    def __init__(self):
        self.published = []

    def publish(self, **kwargs):
        self.published.append(kwargs)


class TheNotification(unittest.TestCase):
    def publish(self, facts=FACTS, **env):
        sns = Sns()
        with mock.patch.dict("os.environ", {"PUBLISHING_ALERTS_TOPIC_ARN": "arn:aws:sns:us-west-2:1:jb-publishing-alerts-dev",
                                            "ENVIRONMENT": "dev", **env}):
            ops_alerts.checkout_expiry_exhausted(facts, client=sns)
        return sns.published

    def test_it_says_where_what_how_many_and_what_to_do(self):
        (sent,) = self.publish()
        for expected in ("Environment:        dev", "Stripe mode:        live", "Tenant:             t1",
                         "Event:              ev_1", "Session:            occ_s1799074800", "Open checkouts:     2",
                         "Failed attempts:    12", "Try closing checkouts again", "Nothing has been refunded"):
            self.assertIn(expected, sent["Message"])
        self.assertIn("[dev]", sent["Subject"])
        self.assertLessEqual(len(sent["Subject"]), 100)

    def test_it_goes_to_this_environments_topic_and_no_other(self):
        (sent,) = self.publish(PUBLISHING_ALERTS_TOPIC_ARN="arn:aws:sns:us-west-2:1:jb-publishing-alerts-prod", ENVIRONMENT="prod")
        self.assertEqual(sent["TopicArn"], "arn:aws:sns:us-west-2:1:jb-publishing-alerts-prod")
        self.assertIn("Environment:        prod", sent["Message"])

    def test_it_carries_nothing_about_a_person_or_a_credential(self):
        # Even when a caller hands it more than it should, only the named facts are written out.
        (sent,) = self.publish({**FACTS, "email": "casey@example.com", "attend_token": "tok_secret",
                                "checkout_session_ids": ["cs_live_abc"], "api_key": "sk_live_x", "lead_id": "lead_1"})
        text = sent["Subject"] + sent["Message"]
        for forbidden in ("casey", "@", "tok_secret", "cs_live_abc", "sk_live_x", "lead_1"):
            self.assertNotIn(forbidden, text)

    def test_with_no_topic_it_raises_so_the_notification_stays_pending(self):
        with mock.patch.dict("os.environ", {"PUBLISHING_ALERTS_TOPIC_ARN": ""}), self.assertRaises(RuntimeError):
            ops_alerts.checkout_expiry_exhausted(FACTS, client=Sns())

    def test_a_publish_that_fails_is_raised(self):
        class Down:
            def publish(self, **kwargs):
                raise ConnectionError("SNS unreachable")
        with mock.patch.dict("os.environ", {"PUBLISHING_ALERTS_TOPIC_ARN": "arn:x"}), self.assertRaises(ConnectionError):
            ops_alerts.checkout_expiry_exhausted(FACTS, client=Down())


class TheGrant(unittest.TestCase):
    def test_publish_is_granted_on_the_alerts_topic_alone_and_to_the_sweep_alone(self):
        grants = re.findall(r"- sns:Publish\n\s+Resource: (.+)", TEMPLATE)
        self.assertEqual(grants, ["!Ref PublishingAlerts"])
        sweep = TEMPLATE[TEMPLATE.index("  EventRemindersFunction:"):]
        sweep = sweep[:sweep.index("\n  EventsFunction:")] if "\n  EventsFunction:" in sweep else sweep
        self.assertIn("- sns:Publish", sweep[:sweep.index("EventReminderSweep:")])

    def test_the_topic_is_named_for_its_environment(self):
        self.assertIn('TopicName: !Sub "${ProjectPrefix}-publishing-alerts-${Environment}"', TEMPLATE)


if __name__ == "__main__":
    unittest.main()
