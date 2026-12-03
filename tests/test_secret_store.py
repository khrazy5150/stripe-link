"""Platform secrets moved from Secrets Manager to SSM SecureString (2026-12-03): one transport, one name rule."""
import unittest

from stripe_link import secret_store


class ParameterNames(unittest.TestCase):
    def test_a_secret_name_becomes_its_parameter(self):
        self.assertEqual(secret_store.parameter_name("jb/platform-stripe/dev"), "/jb/platform-stripe/dev")
        self.assertEqual(secret_store.parameter_name("jb-cloudflare-api-token-prod"), "/jb-cloudflare-api-token-prod")

    def test_a_parameter_name_is_left_alone(self):
        self.assertEqual(secret_store.parameter_name("/jb/debounce/dev"), "/jb/debounce/dev")

    def test_an_old_secrets_manager_arn_still_finds_its_value(self):
        """A stack deployed before the move still carries ARNs in its environment until it is redeployed."""
        arn = "arn:aws:secretsmanager:us-west-2:150544707159:secret:jb/platform-stripe/prod-fdI0Xg"
        self.assertEqual(secret_store.parameter_name(arn), "/jb/platform-stripe/prod")


class Reading(unittest.TestCase):
    def test_it_asks_for_the_decrypted_parameter(self):
        calls = []

        class Ssm:
            def get_parameter(self, **kw):
                calls.append(kw)
                return {"Parameter": {"Value": '{"sk_test": "x"}'}}

        self.assertEqual(secret_store.read_secret("jb/platform-stripe/dev", client=Ssm()), '{"sk_test": "x"}')
        self.assertEqual(calls, [{"Name": "/jb/platform-stripe/dev", "WithDecryption": True}])

    def test_a_failure_is_raised_for_the_caller_to_judge(self):
        class Ssm:
            def get_parameter(self, **kw):
                raise RuntimeError("ParameterNotFound")

        with self.assertRaises(RuntimeError):
            secret_store.read_secret("jb/missing/dev", client=Ssm())
