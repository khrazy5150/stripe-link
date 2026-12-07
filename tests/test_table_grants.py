"""Stripe-credential grants: a handler that resolves Stripe credentials needs the platform secret AND KMS.

The TABLE-grant check that used to live here -- "every handler that names a table is granted it" -- moved
to `test_capacity_guards.py` (plans/TRANSFORM_BUDGET.md Phase 1), which judges grants in BOTH directions
from a call graph of each template entry point (`callreach.py`). The old check was per-module with three
signals gated on a single entry point, plus a hand-kept exemption list; it missed the Sabbath gate's
PlatformConfig read in checkout because the reader lives outside `domain/`. Its regression cases (refunds
reaching ProductsTable through a factory, ai_generate reaching PlatformPlansTable through a domain module)
are asserted against the call graph there.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class StripeCredentialGrantTests(unittest.TestCase):
    """A handler that resolves Stripe credentials needs BOTH grants, not just the keys table.

    Found on dev 2026-09-22: CouponsFunction had DynamoDBReadPolicy on StripeKeysTable and still failed
    with AccessDeniedException on GetSecretValue — because a CONNECT tenant's key is the platform secret in
    Secrets Manager, and a non-Connect tenant's is KMS-wrapped. The table grant alone covers neither. The
    browser saw only "Failed to fetch", because an unhandled 502 carries no CORS headers.
    """

    import pathlib as _pathlib
    import re as _re
    TEMPLATE = (_pathlib.Path(__file__).resolve().parents[1] / "template.yaml").read_text(encoding="utf-8")

    def _block(self, function):
        return self._re.search(
            r"^  " + function + r":\n((?:    .*\n|\n)*)", self.TEMPLATE, self._re.M).group(1)

    def test_every_caller_of_checkout_credentials_has_both_grants(self):
        root = self._pathlib.Path(__file__).resolve().parents[1] / "src" / "handlers"
        callers = sorted(
            path.stem for path in root.glob("*.py")
            if "checkout_credentials" in path.read_text(encoding="utf-8"))
        self.assertTrue(callers, "the import walk found nothing — the check is broken, not the template")

        by_handler = {}
        for match in self._re.finditer(r"^  (\w+):\n((?:    .*\n|\n)*)", self.TEMPLATE, self._re.M):
            handler = self._re.search(r"Handler: handlers\.(\w+)\.", match.group(2))
            if handler:
                by_handler.setdefault(handler.group(1), []).append(match.group(1))

        for module in callers:
            for function in by_handler.get(module, []):
                with self.subTest(function=function, handler=module):
                    block = self._block(function)
                    # The PLATFORM secret specifically (SSM /jb/platform-stripe/<env>, or the env-wide jb/*
                    # grant). Checking only for the action let BookingFunction pass on its Google OAuth
                    # grant while it could never read the platform key (found 2026-12-03).
                    self.assertIn("ssm:GetParameter", block,
                                  f"{function} resolves Stripe credentials but cannot read the platform secret")
                    self.assertTrue("parameter/jb/platform-stripe/" in block or "parameter/jb/*/" in block,
                                    f"{function} resolves Stripe credentials but cannot read the platform secret")
                    self.assertIn("kms:Decrypt", block,
                                  f"{function} resolves Stripe credentials but cannot unwrap a tenant key")


if __name__ == "__main__":
    unittest.main()
