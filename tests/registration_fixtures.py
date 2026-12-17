"""What a webinar registration needs to be believed, for tests that are about something else.

The leads handler records a registration in the mode the SERVER establishes for the page it was made on
(plans/WEBINAR_SALES.md §22.9). These stand in for the tenant's two addresses: a test page and a live one.
"""
from tests.test_lead_capture import _product

TEST_PAGE = "https://test.shop.example/webinar"
LIVE_PAGE = "https://shop.example/webinar"
ADDRESS = {"test": TEST_PAGE, "live": LIVE_PAGE}
_HOSTS = {"test.shop.example": "test", "shop.example": "live"}


def served_mode(event, tenant_id, url, page_id):
    """Each host serves one mode; any other address establishes none."""
    from urllib.parse import urlsplit

    return _HOSTS.get(urlsplit(str(url or "")).hostname or "", "") if tenant_id == "t1" else ""


def page_in(mode, tenant_id, page_id, *, offer_id="off_1"):
    return {"tenant_id": tenant_id, "page_id": page_id, "offer_id": offer_id, "stripe_mode": mode} if page_id == "pg_1" else None


def registering_product(event_id="ev_1"):
    """The lead-capture product, registering people for `event_id`."""
    product = _product()
    product["lead_capture"]["event_id"] = event_id
    return product


def from_page(mode):
    """What a browser on that mode's page sends: the claim in the body, the origin in the Referer."""
    address = ADDRESS[mode]
    return {"mode": mode, "page_url": address}, {"Referer": address.rsplit("/", 1)[0] + "/"}


VERIFIED = {"served_mode": served_mode, "page_in": page_in}


def store_over(leads_repo, events_repo=None):
    """A session store that shares its registrations (and events) with the handler's own repositories,
    as the one real table does: what a registration's transaction writes is what `leads_repo` reads."""
    from tests.sitting_fakes import InMemorySittingStore

    return InMemorySittingStore(leads_repo=leads_repo, events_repo=events_repo)
