"""Stripe implementation of `domain.payment_method_settings.PaymentMethodSettingsGateway`.

Every call uses the PLATFORM key for the mode and the pinned API version (`stripe_client.STRIPE_API_VERSION`).
"""
from __future__ import annotations

from typing import Any

from stripe_link.stripe_client import StripeApiError, stripe_request
from stripe_link.stripe_platform_secrets import get_platform_publishable_key, get_platform_secret_key


class StripePaymentMethodSettingsGateway:
    def __init__(self, *, request=None, secret_key=None, publishable_key=None):
        self._request = request or stripe_request
        self._secret_key = secret_key or get_platform_secret_key
        self._publishable_key = publishable_key or get_platform_publishable_key

    def _key(self, mode: str) -> str:
        key = str(self._secret_key(mode) or "").strip()
        if not key:
            raise StripeApiError(0, "platform key unavailable", "platform_key_unavailable")
        return key

    def list_configurations(self, account_id: str, mode: str, application: str) -> dict[str, Any]:
        return self._request("GET", "/payment_method_configurations", api_key=self._key(mode),
                             stripe_account=account_id, params={"application": application, "limit": 100})

    def create_settings_session(self, account_id: str, mode: str) -> dict[str, Any]:
        # Created BY the platform FOR the account (`account=` in the body, no Stripe-Account header), enabling
        # exactly one component and nothing else: no `features`, no other components (plan §5 step 5, §10).
        return self._request("POST", "/account_sessions", api_key=self._key(mode), data={
            "account": account_id,
            "components": {"payment_method_settings": {"enabled": True}},
        })

    def publishable_key(self, mode: str) -> str | None:
        return self._publishable_key(mode)
