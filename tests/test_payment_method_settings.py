"""Payment Method Settings, Phase 2: discovery and the settings session (plans/PAYMENT_METHOD_SETTINGS.md §4, §5,
§10, §11). Discovery fails closed; the session is live-only, single-component, tenant-bound and never logged."""
import contextlib
import io
import json
import logging
import unittest
from unittest import mock

from handlers.payment_methods import handler
from stripe_link.domain.payment_method_settings import (
    SettingsUnavailable, connect_client_id, open_settings_session, resolve_platform_configuration,
)
from stripe_link.repositories.payment_method_settings import StripePaymentMethodSettingsGateway
from stripe_link.stripe_client import StripeApiError, encode_form
from tests.test_payment_methods import FakeStripeKeysRepo, make_caller

LIVE_CA = "ca_live_platform"
TEST_CA = "ca_test_platform"
SECRET = "acct_sess_SECRET_must_never_be_logged"


def child(id_="pmc_child", *, application=LIVE_CA, active=True, livemode=True, parent="pmc_parent"):
    return {"id": id_, "object": "payment_method_configuration", "application": application, "active": active,
            "livemode": livemode, "parent": parent, "is_default": False}


INDEPENDENT = {"id": "pmc_independent", "application": None, "active": True, "livemode": True, "parent": None,
               "is_default": True}


class FakeGateway:
    def __init__(self, configs=(), *, has_more=False, list_error=None, session_error=None,
                 publishable="pk_live_platform", page=None):
        self.page = page if page is not None else {"object": "list", "data": list(configs), "has_more": has_more}
        self.list_error, self.session_error, self.publishable = list_error, session_error, publishable
        self.calls = []

    def list_configurations(self, account_id, mode, application):
        self.calls.append(("list", account_id, mode, application))
        if self.list_error:
            raise self.list_error
        return self.page

    def create_settings_session(self, account_id, mode):
        self.calls.append(("session", account_id, mode))
        if self.session_error:
            raise self.session_error
        return {"object": "account_session", "account": account_id, "client_secret": SECRET,
                "expires_at": 1_800_000_000, "livemode": True}

    def publishable_key(self, mode):
        return self.publishable

    def sessions(self):
        return [c for c in self.calls if c[0] == "session"]


def resolve(configs=(), mode="live", **kw):
    client_id = kw.pop("client_id", LIVE_CA if mode == "live" else TEST_CA)
    return resolve_platform_configuration("acct_1", mode, client_id=client_id, gateway=FakeGateway(configs, **kw))


class DiscoveryFailsClosedTests(unittest.TestCase):
    def test_exactly_one_platform_child_is_returned(self):
        self.assertEqual(resolve([child(), INDEPENDENT]), "pmc_child")

    def test_zero_candidates_is_none(self):
        self.assertIsNone(resolve([]))

    def test_two_candidates_is_none(self):
        self.assertIsNone(resolve([child("pmc_a"), child("pmc_b")]))

    def test_the_independent_configuration_alone_is_never_a_fallback(self):
        self.assertIsNone(resolve([INDEPENDENT]))

    def test_an_application_mismatch_is_not_a_candidate(self):
        self.assertIsNone(resolve([child(application="ca_someone_else")]))

    def test_an_inactive_configuration_is_not_a_candidate(self):
        self.assertIsNone(resolve([child(active=False)]))

    def test_a_test_mode_configuration_never_satisfies_a_live_discovery(self):
        self.assertIsNone(resolve([child(livemode=False)]))

    def test_a_configuration_without_a_parent_is_not_a_candidate(self):
        self.assertIsNone(resolve([child(parent=None)]))

    def test_a_partial_page_is_none_even_with_one_candidate(self):
        self.assertIsNone(resolve([child()], has_more=True))

    def test_a_page_without_an_explicit_has_more_is_none(self):
        self.assertIsNone(resolve(page={"data": [child()]}))

    def test_a_malformed_page_is_none(self):
        self.assertIsNone(resolve(page={"data": None, "has_more": False}))

    def test_a_stripe_error_is_none(self):
        self.assertIsNone(resolve(list_error=StripeApiError(500, "boom")))

    def test_a_missing_client_id_is_none_and_asks_stripe_nothing(self):
        gateway = FakeGateway([child()])
        self.assertIsNone(resolve_platform_configuration("acct_1", "live", client_id="", gateway=gateway))
        self.assertEqual(gateway.calls, [])

    def test_an_unknown_mode_or_missing_account_is_none(self):
        gateway = FakeGateway([child()])
        self.assertIsNone(resolve_platform_configuration("acct_1", "sandbox", client_id=LIVE_CA, gateway=gateway))
        self.assertIsNone(resolve_platform_configuration("", "live", client_id=LIVE_CA, gateway=gateway))
        self.assertEqual(gateway.calls, [])

    def test_test_mode_discovery_uses_the_test_client_id_and_requires_test_livemode(self):
        self.assertEqual(resolve([child(application=TEST_CA, livemode=False)], mode="test"), "pmc_child")
        self.assertIsNone(resolve([child(application=TEST_CA, livemode=True)], mode="test"))

    def test_the_client_id_comes_from_the_mode_specific_variable_only(self):
        with mock.patch.dict("os.environ", {"STRIPE_CLIENT_ID": "ca_legacy", "STRIPE_CLIENT_ID_LIVE": "",
                                            "STRIPE_CLIENT_ID_TEST": TEST_CA}):
            self.assertEqual(connect_client_id("live"), "")
            self.assertEqual(connect_client_id("test"), TEST_CA)
            self.assertEqual(connect_client_id("other"), "")


class StripeGatewayTests(unittest.TestCase):
    """The real gateway: platform key per mode, the application filter, and a one-component session body."""

    def setUp(self):
        self.record = []

        def request(method, path, **kw):
            self.record.append({"method": method, "path": path, **kw})
            return {"ok": True}
        self.gateway = StripePaymentMethodSettingsGateway(request=request, secret_key=lambda m: f"sk_{m}_platform",
                                                          publishable_key=lambda m: f"pk_{m}")

    def test_discovery_lists_by_application_on_the_connected_account(self):
        self.gateway.list_configurations("acct_1", "live", LIVE_CA)
        call = self.record[0]
        self.assertEqual((call["method"], call["path"]), ("GET", "/payment_method_configurations"))
        self.assertEqual(call["api_key"], "sk_live_platform")
        self.assertEqual(call["stripe_account"], "acct_1")
        self.assertEqual(call["params"], {"application": LIVE_CA, "limit": 100})

    def test_the_session_body_enables_exactly_one_component_and_nothing_else(self):
        self.gateway.create_settings_session("acct_1", "live")
        call = self.record[0]
        self.assertEqual((call["method"], call["path"]), ("POST", "/account_sessions"))
        self.assertEqual(call["api_key"], "sk_live_platform")
        self.assertNotIn("stripe_account", call)
        self.assertEqual(sorted(encode_form(call["data"])),
                         [("account", "acct_1"), ("components[payment_method_settings][enabled]", "true")])

    def test_a_missing_platform_key_raises_rather_than_calling_stripe_keyless(self):
        gateway = StripePaymentMethodSettingsGateway(request=lambda *a, **k: self.fail("called"),
                                                     secret_key=lambda m: None)
        with self.assertRaises(StripeApiError):
            gateway.list_configurations("acct_1", "live", LIVE_CA)


LIVE_KEYS = {"schema_version": "2026-01-01", "document_type": "stripe_keys", "tenant_id": "tA", "mode": "live",
             "connect_account_id": "acct_A"}
TEST_KEYS = dict(LIVE_KEYS, mode="test", connect_account_id="acct_A_test")
B_KEYS = dict(LIVE_KEYS, tenant_id="tB", connect_account_id="acct_B")


def event(body, *, tenant="tA"):
    return {"httpMethod": "POST", "body": json.dumps(body),
            "requestContext": {"authorizer": {"claims": {"sub": tenant}}}}


class SettingsSessionHandlerTests(unittest.TestCase):
    def setUp(self):
        self.repo = FakeStripeKeysRepo([LIVE_KEYS, TEST_KEYS, B_KEYS])
        env = mock.patch.dict("os.environ", {"STRIPE_CLIENT_ID_LIVE": LIVE_CA, "STRIPE_CLIENT_ID_TEST": TEST_CA,
                                             "PAYMENT_METHOD_SETTINGS_ENABLED": "true"})
        env.start()
        self.addCleanup(env.stop)

    def post(self, body, gateway, **kw):
        out = io.StringIO()
        logs = io.StringIO()
        log_handler = logging.StreamHandler(logs)
        logging.getLogger().addHandler(log_handler)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                resp = handler(event(body, **kw), None, stripe_repo=self.repo, settings_gateway=gateway,
                               stripe_caller=lambda *a, **k: self.fail("the session path calls Stripe only via the gateway"))
        finally:
            logging.getLogger().removeHandler(log_handler)
        self.output = out.getvalue() + logs.getvalue()
        return resp, json.loads(resp["body"])

    def test_live_success_returns_the_pinned_session_with_no_store(self):
        gateway = FakeGateway([child(), INDEPENDENT])
        resp, body = self.post({"action": "settings_session", "mode": "live"}, gateway)
        self.assertEqual(resp["statusCode"], 200)
        self.assertEqual(body, {"client_secret": SECRET, "expires_at": 1_800_000_000,
                                "configuration_id": "pmc_child", "publishable_key": "pk_live_platform"})
        self.assertEqual(resp["headers"]["Cache-Control"], "no-store")
        self.assertEqual(gateway.calls, [("list", "acct_A", "live", LIVE_CA), ("session", "acct_A", "live")])
        self.assertNotIn(SECRET, self.output)

    def test_test_mode_is_refused_without_any_stripe_call(self):
        gateway = FakeGateway([child()])
        for mode in ("test", "", "TEST", None):
            resp, body = self.post({"action": "settings_session", "mode": mode}, gateway)
            self.assertEqual((resp["statusCode"], body["error"]), (409, "test_mode_unavailable"))
            self.assertEqual(resp["headers"]["Cache-Control"], "no-store")
        self.assertEqual(gateway.calls, [])

    def test_an_unconnected_tenant_is_refused(self):
        self.repo.docs.pop(("tA", "live"))
        gateway = FakeGateway([child()])
        resp, body = self.post({"action": "settings_session", "mode": "live"}, gateway)
        self.assertEqual((resp["statusCode"], body["error"]), (409, "stripe_not_connected"))
        self.assertEqual(gateway.calls, [])

    def test_the_test_mode_account_never_stands_in_for_a_missing_live_one(self):
        self.repo.docs.pop(("tA", "live"))      # tA still has a TEST connection
        gateway = FakeGateway([child()])
        resp, body = self.post({"action": "settings_session", "mode": "live"}, gateway)
        self.assertEqual(body["error"], "stripe_not_connected")
        self.assertEqual(gateway.calls, [])

    def test_configuration_unavailable_creates_no_account_session(self):
        for gateway in (FakeGateway([]), FakeGateway([INDEPENDENT]), FakeGateway([child("a"), child("b")]),
                        FakeGateway([child()], has_more=True), FakeGateway(list_error=StripeApiError(500, "x"))):
            resp, body = self.post({"action": "settings_session", "mode": "live"}, gateway)
            self.assertEqual((resp["statusCode"], body["error"]), (409, "configuration_unavailable"))
            self.assertEqual(body["message"], "Customization isn't available for this account right now.")
            self.assertEqual(gateway.sessions(), [])

    def test_a_missing_client_id_is_configuration_unavailable(self):
        with mock.patch.dict("os.environ", {"STRIPE_CLIENT_ID_LIVE": ""}):
            gateway = FakeGateway([child()])
            resp, body = self.post({"action": "settings_session", "mode": "live"}, gateway)
        self.assertEqual(body["error"], "configuration_unavailable")
        self.assertEqual(gateway.calls, [])

    def test_a_missing_platform_publishable_key_creates_nothing(self):
        gateway = FakeGateway([child()], publishable=None)
        resp, body = self.post({"action": "settings_session", "mode": "live"}, gateway)
        self.assertEqual((resp["statusCode"], body["error"]), (503, "settings_not_configured"))
        self.assertEqual(gateway.calls, [])

    def test_a_stripe_session_error_is_named_and_logs_only_the_code_and_request_id(self):
        error = StripeApiError(400, f"detail mentioning {SECRET} and acct_A", "invalid_request_error",
                               request_id="req_abc123")
        gateway = FakeGateway([child()], session_error=error)
        resp, body = self.post({"action": "settings_session", "mode": "live"}, gateway)
        self.assertEqual((resp["statusCode"], body["error"]), (502, "session_unavailable"))
        self.assertIn("code=session_unavailable", self.output)
        self.assertIn("request_id=req_abc123", self.output)
        self.assertNotIn(SECRET, self.output)
        self.assertNotIn("detail mentioning", self.output)
        self.assertNotIn(SECRET, resp["body"])

    def test_tenant_a_cannot_reach_tenant_b_by_naming_b_in_the_body(self):
        gateway = FakeGateway([child()])
        self.post({"action": "settings_session", "mode": "live", "tenant_id": "tB", "account": "acct_B",
                   "connect_account_id": "acct_B", "configuration_id": "pmc_evil"}, gateway, tenant="tA")
        self.assertEqual([c[1] for c in gateway.calls], ["acct_A", "acct_A"])
        _resp, body = self.post({"action": "settings_session", "mode": "live"}, FakeGateway([child()]), tenant="tB")
        self.assertEqual(body["configuration_id"], "pmc_child")

    def test_a_body_configuration_id_is_ignored(self):
        _resp, body = self.post({"action": "settings_session", "mode": "live", "configuration_id": "pmc_evil"},
                                FakeGateway([child()]))
        self.assertEqual(body["configuration_id"], "pmc_child")

    def test_the_session_repr_never_shows_the_secret(self):
        session = open_settings_session("tA", "live", stripe_repo=self.repo, gateway=FakeGateway([child()]),
                                        client_id=LIVE_CA)
        self.assertNotIn(SECRET, repr(session))
        self.assertNotIn(SECRET, str(session))

    def test_the_session_action_needs_no_plan_and_touches_no_tenant_profile(self):
        resp = handler(event({"action": "settings_session", "mode": "live"}), None, stripe_repo=self.repo,
                       settings_gateway=FakeGateway([child()]),
                       tenant_repo=mock.Mock(get=mock.Mock(side_effect=AssertionError("plan gate consulted"))))
        self.assertEqual(resp["statusCode"], 200)

    def test_the_old_toggle_put_is_untouched_in_phase_2(self):
        resp = handler({"httpMethod": "PUT", "body": json.dumps({"mode": "test", "method": "nope"}),
                        "requestContext": {"authorizer": {"claims": {"sub": "tA"}}}}, None,
                       stripe_repo=self.repo, settings_gateway=FakeGateway())
        self.assertEqual(json.loads(resp["body"])["error"], "invalid_method")

    def test_settings_unavailable_carries_no_stripe_text(self):
        try:
            open_settings_session("tA", "live", stripe_repo=self.repo, client_id=LIVE_CA,
                                  gateway=FakeGateway([child()], session_error=StripeApiError(400, SECRET)))
        except SettingsUnavailable as exc:
            self.assertEqual(str(exc), "session_unavailable")
            self.assertIsNone(exc.__cause__)
        else:
            self.fail("expected a refusal")


class SettingsAvailabilityOnTheGetTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict("os.environ", {"PAYMENT_METHOD_SETTINGS_ENABLED": "true"})
        env.start()
        self.addCleanup(env.stop)

    def get(self, repo, mode, gateway):
        resp = handler({"httpMethod": "GET", "queryStringParameters": {"mode": mode},
                        "requestContext": {"authorizer": {"claims": {"sub": "tA"}}}}, None,
                       stripe_repo=repo, stripe_caller=make_caller(), platform_key_loader=lambda m: "sk",
                       settings_gateway=gateway)
        return json.loads(resp["body"])

    def test_live_and_connected_is_available_without_discovery_or_a_session(self):
        gateway = FakeGateway([child()])
        body = self.get(FakeStripeKeysRepo([LIVE_KEYS]), "live", gateway)
        self.assertEqual(body["settings"], {"available": True, "reason": ""})
        self.assertEqual(gateway.calls, [])
        self.assertIn("tax", body)
        self.assertIn("methods", body)    # the BNPL fields stay until the coordinated cutover (§13b)

    def test_test_mode_is_never_available(self):
        body = self.get(FakeStripeKeysRepo([TEST_KEYS]), "test", FakeGateway())
        self.assertEqual(body["settings"], {"available": False, "reason": "test_mode_unavailable"})

    def test_live_but_unconnected_is_not_available(self):
        body = self.get(FakeStripeKeysRepo([]), "live", FakeGateway())
        self.assertEqual(body["settings"], {"available": False, "reason": "stripe_not_connected"})



class KillSwitchTests(unittest.TestCase):
    """PAYMENT_METHOD_SETTINGS_ENABLED (§5a): only "true" enables; missing or invalid fails closed, before
    discovery or any Stripe call; the GET says so; tax and the BNPL toggle path are untouched."""

    DISABLED = {"missing": None, "empty": "", "false": "false", "zero": "0", "yes": "yes", "one": "1",
                "on": "on", "garbage": "tru e", "quoted": '"true"'}
    ENABLED = {"true": "true", "upper": "TRUE", "padded": "  true \n"}

    def env(self, value):
        values = {"STRIPE_CLIENT_ID_LIVE": LIVE_CA, "STRIPE_CLIENT_ID_TEST": TEST_CA}
        patcher = mock.patch.dict("os.environ", values)
        patcher.start()
        self.addCleanup(patcher.stop)
        import os
        os.environ.pop("PAYMENT_METHOD_SETTINGS_ENABLED", None)
        if value is not None:
            os.environ["PAYMENT_METHOD_SETTINGS_ENABLED"] = value

    def session(self, gateway, stripe_caller=None):
        resp = handler(event({"action": "settings_session", "mode": "live"}), None,
                       stripe_repo=FakeStripeKeysRepo([LIVE_KEYS]), settings_gateway=gateway,
                       stripe_caller=stripe_caller or (lambda *a, **k: self.fail("Stripe called")))
        return resp, json.loads(resp["body"])

    def get(self, mode="live", record=None):
        resp = handler({"httpMethod": "GET", "queryStringParameters": {"mode": mode},
                        "requestContext": {"authorizer": {"claims": {"sub": "tA"}}}}, None,
                       stripe_repo=FakeStripeKeysRepo([LIVE_KEYS, TEST_KEYS]),
                       stripe_caller=make_caller(record=record), platform_key_loader=lambda m: "sk",
                       settings_gateway=FakeGateway(list_error=AssertionError("discovery on GET")))
        return json.loads(resp["body"])

    def test_disabled_missing_and_invalid_values_refuse_before_any_stripe_call(self):
        for label, value in self.DISABLED.items():
            with self.subTest(label):
                self.env(value)
                gateway = FakeGateway([child()])
                resp, body = self.session(gateway)
                self.assertEqual((resp["statusCode"], body["error"]), (503, "settings_disabled"))
                self.assertEqual(resp["headers"]["Cache-Control"], "no-store")
                self.assertEqual(gateway.calls, [])
                self.assertNotIn("client_secret", body)

    def test_the_switch_is_checked_before_the_mode_and_the_account(self):
        self.env("false")
        with self.assertRaises(SettingsUnavailable) as raised:
            open_settings_session("tA", "test", stripe_repo=mock.Mock(get=mock.Mock(side_effect=AssertionError)),
                                  gateway=FakeGateway(), client_id=LIVE_CA)
        self.assertEqual(raised.exception.code, "settings_disabled")

    def test_enabled_values_open_a_session(self):
        for label, value in self.ENABLED.items():
            with self.subTest(label):
                self.env(value)
                resp, body = self.session(FakeGateway([child()]))
                self.assertEqual(resp["statusCode"], 200)
                self.assertEqual(body["configuration_id"], "pmc_child")

    def test_the_get_reports_disabled_for_missing_or_invalid_values(self):
        for label, value in self.DISABLED.items():
            with self.subTest(label):
                self.env(value)
                for mode in ("live", "test"):
                    self.assertEqual(self.get(mode)["settings"], {"available": False, "reason": "settings_disabled"})

    def test_the_get_reports_available_when_enabled(self):
        self.env("true")
        self.assertEqual(self.get("live")["settings"], {"available": True, "reason": ""})

    def test_disabled_leaves_tax_and_bnpl_on_the_get_unchanged(self):
        record_on, record_off = [], []
        self.env("true")
        on = self.get("live", record_on)
        self.env("false")
        off = self.get("live", record_off)
        on.pop("settings"), off.pop("settings")
        self.assertEqual(on, off)
        self.assertEqual([c["path"] for c in record_on], [c["path"] for c in record_off])

    def test_disabled_leaves_the_tax_switch_and_the_bnpl_toggle_working(self):
        self.env("false")
        repo = FakeStripeKeysRepo([LIVE_KEYS])
        claims = {"requestContext": {"authorizer": {"claims": {"sub": "tA"}}}}
        tax = handler({"httpMethod": "PUT", "body": json.dumps({"mode": "live", "tax_enabled": False}), **claims},
                      None, stripe_repo=repo, stripe_caller=make_caller(), platform_key_loader=lambda m: "sk")
        self.assertEqual(tax["statusCode"], 200)
        toggle = handler({"httpMethod": "PUT", "body": json.dumps({"mode": "live", "method": "klarna",
                                                                   "enabled": False}), **claims},
                         None, stripe_repo=repo, stripe_caller=make_caller(capabilities={"klarna_payments": "active"}),
                         platform_key_loader=lambda m: "sk",
                         tenant_repo=mock.Mock(get=mock.Mock(return_value=None)))
        self.assertEqual(toggle["statusCode"], 200)
        self.assertEqual(json.loads(toggle["body"])["method"], "klarna")

    def test_checkout_never_reads_the_switch(self):
        import pathlib
        src = pathlib.Path(__file__).resolve().parents[1] / "src"
        readers = sorted(str(p.relative_to(src)) for p in src.rglob("*.py")
                         if "PAYMENT_METHOD_SETTINGS_ENABLED" in p.read_text())
        self.assertEqual(readers, ["stripe_link/domain/payment_method_settings.py"])


if __name__ == "__main__":
    unittest.main()
