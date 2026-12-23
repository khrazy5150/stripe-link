// Where a link the tenant types may take a visitor: the builder's copy of the server's policy
// (src/stripe_link/domain/outbound_links.py, plans/CREATOR_LINK_POLICY.md §4c).
//
// The page is drawn by the server, so the server's answer is the one that counts. This copy exists so the
// builder can say, beside the address and while it is being typed, what the published page will do with it:
// until 2026-12-23 an address the page would not link looked exactly like one it would, and the tenant found
// out from a visitor.
//
// Two things keep the copies the same. Both are run against tests/fixtures/outbound_link_cases.json, and
// tests/test_outbound_links.py compares the host lists below with the server's, entry for entry. Change a
// rule or a list in one and those fail until the other follows.
//
// The words shown to the tenant are here, not in a template, so they can be tested.

export const INVALID = "invalid";
export const SAME_SITE = "same_site";
export const OWN = "own";
export const TRUSTED = "trusted";
export const UNLISTED = "unlisted";
export const PROHIBITED = "prohibited";

export const DIRECT = "direct";
export const CONFIRM = "confirm";
export const BLOCKED = "blocked";

// domain/social_links.py: PLATFORM_LINKABLE_HOSTS (CREATOR_LINKABLE_HOSTS and SAME_AS_HOSTS).
export const TRUSTED_HOSTS = Object.freeze([
  // identity hosts
  "facebook.com", "instagram.com", "twitter.com", "x.com", "linkedin.com", "youtube.com", "tiktok.com",
  "pinterest.com", "threads.net", "github.com", "crunchbase.com", "bbb.org", "wikidata.org", "wikipedia.org",
  "yelp.com", "trustpilot.com",
  // commerce and storefronts
  "amazon.com", "etsy.com", "ebay.com", "gumroad.com", "shopify.com", "bigcartel.com", "redbubble.com",
  "teespring.com", "teepublic.com",
  // writing and publishing
  "substack.com", "medium.com", "beehiiv.com", "ghost.io", "wordpress.com", "notion.so",
  // memberships and tipping
  "patreon.com", "ko-fi.com", "buymeacoffee.com",
  // audio and video
  "spotify.com", "music.apple.com", "soundcloud.com", "bandcamp.com", "twitch.tv", "vimeo.com",
  "podcasts.apple.com",
  // community and messaging
  "discord.gg", "discord.com", "t.me", "telegram.me", "reddit.com",
  // portfolio and professional
  "behance.net", "dribbble.com", "artstation.com", "calendly.com", "cal.com", "eventbrite.com",
  // adult platforms: trusted because they are separately age-gated
  "onlyfans.com", "fansly.com",
  "snapchat.com",
]);

// domain/social_links.py: _OWN_DOMAINS. The hosting domain (jbay.uk, jbay.be) is per deployment and is passed in.
export const OWN_DOMAINS = Object.freeze(["juniorbay.com"]);

// domain/outbound_links.py: payment handles, not linkable from a shared address. Not a list to add to.
export const PROHIBITED_ON_PLATFORM_HOSTS = Object.freeze(["paypal.me", "venmo.com", "cash.app"]);
export const PROHIBITED_ON_PLATFORM_PATHS = Object.freeze([["paypal.com", "/paypalme"]]);

export const MAX_LENGTH = 2048;
// Everything the server's strip() OR trim() here calls a space, named one by one (domain/outbound_links.py,
// _SPACES): taken off the ends, refused in the middle, so it cannot matter which side stripped first.
const SPACES = "\\t\\n\\x0b\\x0c\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff";
const ENDS = new RegExp(`^[${SPACES}]+|[${SPACES}]+$`, "g");
const FORBIDDEN = new RegExp(`[\\x00-\\x20\\x7f\\\\<>"\`${SPACES}]`);
const WEB = /^(https?):\/\/([^/?#]*)([\s\S]*)$/i;
const HOST = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const PORT = /^[0-9]{1,5}$/;
const DEFAULT_PORTS = { http: "80", https: "443" };

function hostMatches(host, group) {
  return group.some((entry) => host === entry || host.endsWith("." + entry));
}

function invalid(reason) {
  return { kind: INVALID, href: "", host: "", reason };
}

export function parseDestination(value) {
  const text = String(value ?? "").replace(ENDS, "");
  if (!text) return invalid("empty");
  // Counted in code points, as the server counts.
  if ([...text].length > MAX_LENGTH) return invalid("too_long");
  if (FORBIDDEN.test(text)) return invalid("forbidden_character");
  if (text.startsWith("/")) {
    if (text.startsWith("//")) return invalid("protocol_relative");
    return { kind: SAME_SITE, href: text, host: "", reason: "" };
  }
  const found = WEB.exec(text);
  if (!found) return invalid("not_a_web_address");
  const scheme = found[1].toLowerCase();
  const authority = found[2];
  const rest = found[3];
  if (authority.includes("@")) return invalid("userinfo");
  const colon = authority.indexOf(":");
  const port = colon === -1 ? "" : authority.slice(colon + 1);
  if (colon !== -1 && !(PORT.test(port) && Number(port) > 0 && Number(port) <= 65535)) return invalid("port");
  let host = (colon === -1 ? authority : authority.slice(0, colon)).toLowerCase();
  if (host.endsWith(".")) host = host.slice(0, -1);
  if (!HOST.test(host)) return invalid("host");
  const shownPort = colon !== -1 && String(Number(port)) !== DEFAULT_PORTS[scheme] ? ":" + Number(port) : "";
  return { kind: UNLISTED, href: `${scheme}://${host}${shownPort}${rest}`, host, reason: "" };
}

function prohibitedOnPlatform(destination) {
  if (hostMatches(destination.host, PROHIBITED_ON_PLATFORM_HOSTS)) return true;
  const afterScheme = destination.href.slice(destination.href.indexOf("://") + 3);
  const slash = afterScheme.indexOf("/");
  const path = "/" + (slash === -1 ? "" : afterScheme.slice(slash + 1)).split(/[?#]/)[0].toLowerCase();
  return PROHIBITED_ON_PLATFORM_PATHS.some(([host, prefix]) =>
    hostMatches(destination.host, [host]) && (path === prefix || path.startsWith(prefix + "/")));
}

function ownHosts(hostingDomain) {
  const hosting = String(hostingDomain || "").trim().toLowerCase();
  return hosting ? [...OWN_DOMAINS, hosting] : [...OWN_DOMAINS];
}

export function classifyDestination(value, { hostingDomain = "" } = {}) {
  const destination = parseDestination(value);
  if (destination.kind !== UNLISTED) return destination;
  if (hostMatches(destination.host, ownHosts(hostingDomain))) return { ...destination, kind: OWN };
  if (prohibitedOnPlatform(destination)) return { ...destination, kind: PROHIBITED, reason: "payment_handle" };
  if (hostMatches(destination.host, TRUSTED_HOSTS)) return { ...destination, kind: TRUSTED };
  return destination;
}

// What the published page does. `ownDomain` is the Site's own VERIFIED custom domain, exactly as the renderer
// reads it (hosting.custom_domain and hosting.verification.verified); anything else is a shared address.
export function decideOutboundLink(value, { ownDomain = false, hostingDomain = "" } = {}) {
  const destination = classifyDestination(value, { hostingDomain });
  if (destination.kind === INVALID) return { action: BLOCKED, kind: INVALID, href: "", host: "" };
  if ([SAME_SITE, OWN, TRUSTED].includes(destination.kind) || ownDomain) {
    return { action: DIRECT, kind: destination.kind, href: destination.href, host: destination.host };
  }
  if (destination.kind === PROHIBITED) return { action: BLOCKED, kind: PROHIBITED, href: "", host: destination.host };
  return { action: CONFIRM, kind: destination.kind, href: destination.href, host: destination.host };
}

// The Site's own verified domain, read the way the renderer reads it.
export function siteHasOwnDomain(site) {
  const hosting = site?.hosting || {};
  return Boolean(String(hosting.custom_domain || "").trim() && hosting.verification?.verified);
}

export const LINK_FEEDBACK = Object.freeze({
  direct: "Opens directly.",
  confirm: "Visitors will see an external-site confirmation.",
  prohibited: "Destination is not permitted.",
  invalid: "Invalid URL.",
});
// Why, and what to do about it: the one refusal a tenant can act on.
export const PROHIBITED_HINT =
  "Payment links such as PayPal.me, Venmo and Cash App cannot be linked from a free platform address. "
  + "Connect your own domain to link them.";
export const INVALID_HINT = "Enter a full web address that starts with https://";

// What to say beside an address field, or null while it is empty. `blocked` is true when the published page
// will NOT make this a link, which is the case the tenant must not be left to discover.
export function outboundLinkFeedback(value, options = {}) {
  if (!String(value ?? "").trim()) return null;
  const decision = decideOutboundLink(value, options);
  if (decision.action === DIRECT) return { state: DIRECT, text: LINK_FEEDBACK.direct, blocked: false };
  if (decision.action === CONFIRM) return { state: CONFIRM, text: LINK_FEEDBACK.confirm, blocked: false };
  if (decision.kind === PROHIBITED) {
    return { state: PROHIBITED, text: LINK_FEEDBACK.prohibited, hint: PROHIBITED_HINT, blocked: true };
  }
  return { state: INVALID, text: LINK_FEEDBACK.invalid, hint: INVALID_HINT, blocked: true };
}

// The Page Ribbon's Link box. Only its two link actions hold a web destination; a typed mailto: or tel: is
// written by the renderer as it always was and is not this policy's to judge.
export function ribbonTargetFeedback(action, target, options = {}) {
  if (!["redirect", "promote_page"].includes(action)) return null;
  if (/^(mailto:|tel:)/i.test(String(target ?? "").trim())) return null;
  return outboundLinkFeedback(target, options);
}
