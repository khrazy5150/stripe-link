"""scripts/stripe_webhook_check.py's comparison: each kind of drift from the registry is reported."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "stripe_webhook_check", Path(__file__).resolve().parent.parent / "scripts" / "stripe_webhook_check.py")
swc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(swc)

SECRETS = {"dev": {"whsec_preview_test": "w1", "whsec_preview_live": "w1", "whsec_platform_billing_test": "b1"},
           "prod": {"whsec_preview_test": "w2", "whsec_preview_live": "w2", "whsec_platform_billing_live": "b2"}}


def _endpoint(livemode, url, connect, n=0):
    return {"id": f"we_{n}{url[-6:]}", "livemode": livemode, "url": url, "status": "enabled",
            "application": "ca_x" if connect else None, "description": ""}


def registered():
    return [_endpoint(live, url, connect, i) for i, ((live, url), (_e, _s, connect)) in enumerate(swc.REGISTRY.items())]


def test_exactly_the_registry_is_clean():
    assert swc.problems(registered(), SECRETS) == []


def test_a_second_signer_on_a_registered_url_is_reported():
    """2026-12-06: a TEST-mode Connect endpoint on dev's URL beside the registered live one."""
    extra = _endpoint(False, "https://dev.juniorbay.com/webhook/stripe-preview", True, 9)
    found = swc.problems(registered() + [extra], SECRETS)
    assert any(p.startswith("UNREGISTERED test") and "dev.juniorbay.com/webhook/stripe-preview" in p for p in found)


def test_two_endpoints_on_one_registered_url_and_mode_is_a_duplicate():
    dup = _endpoint(True, "https://prod.juniorbay.com/webhook/stripe-preview", True, 8)
    assert any(p.startswith("DUPLICATE live") for p in swc.problems(registered() + [dup], SECRETS))


def test_a_dead_host_is_reported():
    dead = _endpoint(False, "https://api-dev.juniorbay.com/webhooks/platform-billing", False, 7)
    assert any("api-dev.juniorbay.com" in p for p in swc.problems(registered() + [dead], SECRETS))


def test_a_missing_endpoint_is_reported():
    found = swc.problems(registered()[1:], SECRETS)
    assert any(p.startswith("MISSING live https://dev.juniorbay.com/webhook/stripe-preview") for p in found)


def test_an_empty_secret_slot_is_reported():
    secrets = {**SECRETS, "dev": {**SECRETS["dev"], "whsec_preview_live": ""}}
    assert any(p.startswith("NO SECRET live https://dev.juniorbay.com") and "whsec_preview_live" in p
               for p in swc.problems(registered(), secrets))


def test_a_disabled_or_wrongly_scoped_endpoint_is_reported():
    eps = registered()
    eps[0] = {**eps[0], "status": "disabled"}
    eps[1] = {**eps[1], "application": None}
    found = swc.problems(eps, SECRETS)
    assert any(p.startswith("DISABLED") for p in found) and any(p.startswith("WRONG SCOPE") for p in found)
