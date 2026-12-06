"""Which address each kind of mail is sent from, and where that comes from (app_config.email).

Every address used to be one: support@juniorbay.net sent every receipt, received the support form and was the
legal contact, and moving it meant a deploy. Now the sender is picked by PURPOSE from the platform config, and
the code defaults are the current juniorbay.com addresses -- never the retired domain.
"""
import pathlib
import re
import unittest
from unittest.mock import patch

from stripe_link import platform_config
from stripe_link.domain.documents import DocumentValidationError, validate_app_config
from stripe_link.mailer import send_email

ROOT = pathlib.Path(__file__).resolve().parents[1]


class FakeSes:
    def __init__(self):
        self.calls = []

    def send_email(self, **kwargs):
        self.calls.append(kwargs)
        return {"MessageId": "m-1"}


def send(config=None, **kwargs):
    client = FakeSes()
    with patch.object(platform_config, "_app_config_doc", return_value=config or {}):
        send_email(to="ada@customer.io", subject="Hi", text="Hello", client=client,
                   signature=False, **kwargs)
    return client.calls[0]


class SenderByPurpose(unittest.TestCase):
    def test_a_tenants_mail_comes_from_notifications_under_its_own_name(self):
        request = send(tenant_id="t1", from_name="Poliaxis Nutrition", reply_to="help@poliaxis.com")
        self.assertEqual(request["FromEmailAddress"], "Poliaxis Nutrition <notifications@juniorbay.com>")
        self.assertEqual(request["ReplyToAddresses"], ["help@poliaxis.com"])

    def test_junior_bays_own_mail_comes_from_support_as_junior_bay(self):
        request = send()
        self.assertEqual(request["FromEmailAddress"], "Junior Bay <support@juniorbay.com>")

    def test_with_nobody_to_reply_to_replies_reach_a_monitored_inbox_not_notifications(self):
        request = send(tenant_id="t1", from_name="Acme", reply_to="",
                       user_profiles_repo=type("R", (), {"get": lambda *_a: {}})())
        self.assertEqual(request["ReplyToAddresses"], ["support@juniorbay.com"])

    def test_an_explicit_purpose_wins(self):
        request = send(from_name="Ada (via Junior Bay Support)", reply_to="ada@x.io", purpose="transactional")
        self.assertIn("<notifications@juniorbay.com>", request["FromEmailAddress"])

    def test_the_config_changes_the_address_without_a_deploy(self):
        request = send({"email": {"transactional_from": "orders@juniorbay.com"}},
                       tenant_id="t1", from_name="Acme", reply_to="a@acme.com")
        self.assertEqual(request["FromEmailAddress"], "Acme <orders@juniorbay.com>")

    def test_a_partial_section_keeps_every_other_default(self):
        with patch.object(platform_config, "_app_config_doc",
                          return_value={"email": {"support_inbox": "help@juniorbay.com"}}):
            config = platform_config.email_config()
        self.assertEqual(config["support_inbox"], "help@juniorbay.com")
        self.assertEqual(config["transactional_from"], "notifications@juniorbay.com")

    def test_a_value_that_is_not_an_address_is_ignored_not_sent(self):
        with patch.object(platform_config, "_app_config_doc",
                          return_value={"email": {"transactional_from": "notifications"}}):
            self.assertEqual(platform_config.email_config()["transactional_from"], "notifications@juniorbay.com")

    def test_the_calendar_send_carries_the_same_sender(self):
        request = send(tenant_id="t1", from_name="Acme", reply_to="a@acme.com",
                       calendar_invite="BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
        raw = request["Content"]["Raw"]["Data"].decode()
        self.assertIn("From: Acme <notifications@juniorbay.com>", raw)


class SupportForm(unittest.TestCase):
    def test_delivers_to_the_configured_inbox_and_not_from_itself(self):
        from handlers import support_contact

        sent = []
        event = {"httpMethod": "POST", "body": '{"name": "Ada", "email": "ada@x.io", "role": "buyer", '
                                                '"message": "My order never arrived, can you help?"}',
                 "headers": {}}
        with patch.object(platform_config, "_app_config_doc", return_value={}):
            support_contact.handler(event, None, send=lambda **kw: sent.append(kw) or {})
        self.assertEqual(sent[0]["to"], "support@juniorbay.com")
        self.assertEqual(sent[0]["purpose"], "transactional")


class StoredSection(unittest.TestCase):
    def base(self, email):
        doc = __import__("json").loads((ROOT / "schemas" / "examples" / "app-config.json").read_text())
        doc["email"] = email
        return doc

    def test_the_seed_example_validates(self):
        validate_app_config(self.base({"transactional_from": "notifications@juniorbay.com"}))

    def test_an_unknown_key_is_refused(self):
        with self.assertRaises(DocumentValidationError):
            validate_app_config(self.base({"marketing_from": "news@juniorbay.com"}))

    def test_a_non_address_is_refused(self):
        with self.assertRaises(DocumentValidationError):
            validate_app_config(self.base({"support_inbox": "support"}))

    def test_the_schema_and_the_code_name_the_same_keys(self):
        schema = __import__("json").loads((ROOT / "schemas" / "app-config.json").read_text())
        self.assertEqual(set(schema["properties"]["email"]["properties"]), set(platform_config.EMAIL_DEFAULTS))


class TheRetiredDomain(unittest.TestCase):
    def test_no_code_sends_from_juniorbay_net(self):
        """A fallback naming the old domain would bring it back the first time a config read failed.

        String VALUES only: docstrings may still tell the history of the address.
        """
        import ast

        hits = []
        for path in (ROOT / "src").rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                          if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                          and node.body and isinstance(node.body[0], ast.Expr)
                          and isinstance(node.body[0].value, ast.Constant)}
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
                        and re.search(r"[\w.+-]+@juniorbay\.net", node.value)):
                    hits.append(f"{path.relative_to(ROOT)}:{node.lineno}: {node.value[:80]!r}")
        self.assertEqual(hits, [], "\n".join(hits))

if __name__ == "__main__":
    unittest.main()
