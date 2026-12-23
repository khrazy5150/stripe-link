"""Where a link a tenant typed may take a visitor, decided in ONE place.

Link Cards, the Page Ribbon, Social links and the Tip jar's link form all write a tenant-typed address into
a page. They used to answer "may this be a link?" separately, and the answers differed: three asked the
platform-host allowlist and wrote an unlinked tile for anything else; the ribbon asked only whether the
scheme was safe. One policy now, and a renderer only draws what it says (plans/CREATOR_LINK_POLICY.md §4c).

Two questions, asked in this order and never the other way round:

1. **Is this an address at all?** `parse_destination` reads it the way a browser will, and refuses anything
   a browser and a careful reader could disagree about. Nothing below is asked of an address that fails
   here -- a host is not looked up until there is exactly one host it can be.
2. **Whose is it?** `classify` sorts a valid address into ours, trusted, unlisted or prohibited.

`decide` turns that into what the page does, which depends on whose domain the page is served on:

| | shared platform address | the tenant's own verified domain |
|---|---|---|
| a path on the same site | direct | direct |
| ours | direct | direct |
| trusted (the hand-kept list) | direct | direct |
| unlisted, valid | CONFIRM (the visitor is told they are leaving) | direct |
| prohibited on shared addresses | blocked | direct |
| not an address | blocked | blocked |

"Unlisted" is not an accusation. The list is short and kept by hand; most of the web is not on it. The
confirmation says where the visitor is going and that it is not ours, and nothing else.

The adult warning (social_links.is_adult_host) is a different question about the same link and is asked
separately. A link can need both, either or neither.

`dashboard/src/composables/outboundLinks.js` is this module again, for the builder. Both are run against
`tests/fixtures/outbound_link_cases.json`, so they cannot come to disagree.
"""
import re
from typing import Any, NamedTuple

from stripe_link.domain.social_links import PLATFORM_LINKABLE_HOSTS, host_matches, own_platform_hosts

# --- what an address is ---------------------------------------------------------------------------------

INVALID = "invalid"          # not an address we will write into an href, anywhere
SAME_SITE = "same_site"      # /another-page on the site the page is served from
OWN = "own"                  # Junior Bay's own hosts
TRUSTED = "trusted"          # on the hand-kept list
UNLISTED = "unlisted"        # a valid address that is none of the above
PROHIBITED = "prohibited"    # named as not linkable from a shared address
KINDS = (INVALID, SAME_SITE, OWN, TRUSTED, UNLISTED, PROHIBITED)

# --- what the page does about it ------------------------------------------------------------------------

DIRECT = "direct"            # an ordinary link
CONFIRM = "confirm"          # a link that first tells the visitor they are leaving
BLOCKED = "blocked"          # not a link
ACTIONS = (DIRECT, CONFIRM, BLOCKED)

# Payment HANDLES: an address whose whole purpose is "send money to this person". The highest-value phishing
# target there is, and the one thing on a domain shared by every tenant most likely to cost everyone the
# domain (plans/CREATOR_LINK_POLICY.md §4). Until 2026-12-23 they were kept off shared addresses by being
# ABSENT from the trusted list, which worked only while "not listed" meant "not a link". It no longer does,
# so the same three are now named. This is that restriction written down, not a new one: do not add to it
# without a decision of its own.
#
# The scope is the shared address, exactly as before. On a tenant's own verified domain the reputation at
# stake is theirs and these were always linkable there.
PROHIBITED_ON_PLATFORM_HOSTS = frozenset({"paypal.me", "venmo.com", "cash.app"})
# paypal.me/<name> is served as paypal.com/paypalme/<name>. The same handle by its other address.
PROHIBITED_ON_PLATFORM_PATHS = (("paypal.com", "/paypalme"),)
PROHIBITED_REVIEWED = "2026-12-23"

MAX_LENGTH = 2048
# Everything Python's strip() OR JavaScript's trim() calls a space, named one by one. The renderer strips with
# the first and the builder with the second before either asks, and the two disagree about a few rare
# characters; taking off the union here means it cannot matter who stripped what. The same characters are
# refused INSIDE an address (below): what is noise at the ends is not part of a destination in the middle.
_SPACES = ("\t\n\x0b\x0c\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"
           "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
           "\u2028\u2029\u202f\u205f\u3000\ufeff")
# Characters no address needs raw, each of which some parser somewhere reads differently from the next:
# controls and spaces (browsers silently DELETE tab and newline inside an address), the backslash (a browser
# reads it as "/" in a web address, so what follows the host is not what it looks like), and the characters
# that end an attribute or start a tag.
_FORBIDDEN = re.compile('[\\x00-\\x20\\x7f\\\\<>"`' + _SPACES + "]")
# Two slashes exactly, and an authority that ends at the first "/", "?" or "#" -- the browser's rule.
# ASCII: without it "s" also matches the long s of another alphabet, which is not a scheme any browser knows.
_WEB = re.compile(r"^(https?)://([^/?#]*)(.*)$", re.IGNORECASE | re.DOTALL | re.ASCII)
# Letters, digits and hyphens in dotted labels, ending in a label that starts with a letter. That last part
# is what refuses every spelling of an IP address (decimal, dotted, hex): a browser turns a numeric last
# label into an address, and "which host is this" then has no answer a list of names can give. A name in
# another script is written in its xn-- form, which is the form a browser sends.
_HOST = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_PORT = re.compile(r"^[0-9]{1,5}$")
_DEFAULT_PORTS = {"http": "80", "https": "443"}


class Destination(NamedTuple):
    """A tenant-typed address, read once. `href` is what goes in the page, never the text as typed."""
    kind: str
    href: str = ""
    host: str = ""       # lowercased, no port, no trailing dot; "" for a same-site path
    reason: str = ""     # why it is INVALID or PROHIBITED, for tests and logs, never shown to a visitor


def _invalid(reason: str) -> Destination:
    return Destination(INVALID, "", "", reason)


def parse_destination(value: Any) -> Destination:
    """Read an address as a browser will, or say it is not one. Trust is NOT decided here.

    Returns kind SAME_SITE or UNLISTED (meaning: valid, not yet looked up) or INVALID.
    """
    text = str(value or "").strip(_SPACES)
    if not text:
        return _invalid("empty")
    if len(text) > MAX_LENGTH:
        return _invalid("too_long")
    if _FORBIDDEN.search(text):
        return _invalid("forbidden_character")
    if text.startswith("/"):
        # "//host" inherits the page's scheme and hides its host; it is an external address in disguise.
        if text.startswith("//"):
            return _invalid("protocol_relative")
        return Destination(SAME_SITE, text)
    found = _WEB.match(text)
    if not found:
        return _invalid("not_a_web_address")
    scheme, authority, rest = found.group(1).lower(), found.group(2), found.group(3)
    # user:password@host. Everything before the "@" is ignored by the browser and read by the visitor.
    if "@" in authority:
        return _invalid("userinfo")
    host, colon, port = authority.partition(":")
    if colon and not (_PORT.match(port) and 0 < int(port) <= 65535):
        return _invalid("port")
    host = host.lower()
    if host.endswith("."):
        host = host[:-1]
    if not _HOST.match(host):
        return _invalid("host")
    shown_port = f":{int(port)}" if colon and str(int(port)) != _DEFAULT_PORTS[scheme] else ""
    return Destination(UNLISTED, f"{scheme}://{host}{shown_port}{rest}", host)


def _prohibited_on_platform(destination: Destination) -> bool:
    if host_matches(destination.host, PROHIBITED_ON_PLATFORM_HOSTS):
        return True
    path = destination.href.split("://", 1)[1].partition("/")[2]
    path = "/" + re.split(r"[?#]", path, maxsplit=1)[0].lower()
    return any(host_matches(destination.host, frozenset({host}))
               and (path == prefix or path.startswith(prefix + "/"))
               for host, prefix in PROHIBITED_ON_PLATFORM_PATHS)


def classify(value: Any) -> Destination:
    """Whose address this is. Validation first; a host is matched only once there is exactly one."""
    destination = parse_destination(value)
    if destination.kind != UNLISTED:
        return destination
    if host_matches(destination.host, own_platform_hosts()):
        return destination._replace(kind=OWN)
    if _prohibited_on_platform(destination):
        return destination._replace(kind=PROHIBITED, reason="payment_handle")
    if host_matches(destination.host, PLATFORM_LINKABLE_HOSTS):
        return destination._replace(kind=TRUSTED)
    return destination


class Decision(NamedTuple):
    """What a renderer draws. `href` is "" exactly when `action` is BLOCKED."""
    action: str
    kind: str
    href: str = ""
    host: str = ""

    @property
    def linked(self) -> bool:
        return self.action != BLOCKED

    @property
    def external(self) -> bool:
        return self.linked and self.kind != SAME_SITE


def decide(value: Any, *, own_domain: bool) -> Decision:
    """What the page does with this address, given whose domain the page is served on.

    `own_domain` is the tenant's own VERIFIED custom domain (the renderer's `_RENDER_STATE["own_domain"]`).
    Anything else is a shared platform address.
    """
    destination = classify(value)
    if destination.kind == INVALID:
        return Decision(BLOCKED, INVALID)
    if destination.kind in (SAME_SITE, OWN, TRUSTED) or own_domain:
        return Decision(DIRECT, destination.kind, destination.href, destination.host)
    if destination.kind == PROHIBITED:
        return Decision(BLOCKED, PROHIBITED, "", destination.host)
    return Decision(CONFIRM, destination.kind, destination.href, destination.host)


def opens_directly_on_platform_host(value: Any) -> bool:
    """Whether a shared platform address links here with no confirmation: ours, or on the trusted list."""
    return decide(value, own_domain=False).action == DIRECT
