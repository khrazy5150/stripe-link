# Creator link policy

Status: PLANNED 2026-09-11, not built. Answers the open item recorded at `TODO.md` ("`PLATFORM_LINKABLE_HOSTS`
is still just the 16 identity hosts … it needs an abuse story rather than a longer list"), and is the
prerequisite the `jbay.page` vanity domain has been waiting on.
Related: `SOCIAL_MEDIA_PAGES.md` §7 (trust model) and §4 (the vanity-URL decision), `LEAD_GEN_PAGES.md` §8a
(page-local links), `TODO.md`.

---

## 1. Why this exists

A link-in-bio page is a page whose entire content is **outbound links to places we do not control**. Every
other page type we render is about the tenant's own catalogue; this one is a launcher. That single difference
is what makes it the page type with a policy attached.

It is also the page type that will live on a **shared apex** — `jbay.page/username`, path-on-apex, decided
2026-08-30 (`SOCIAL_MEDIA_PAGES.md` §4). One registered domain, every creator, no origin isolation between
them. Blocklists, Safe Browsing and registrar abuse desks act per registered domain, so the blast radius of
one bad actor is every creator on the domain.

So the question this document answers is not "which links look professional". It is: **what may a page point
at, under what label, and what happens when someone abuses it** — because the answer is what keeps the domain
alive.

## 2. TWO rules, and they must not be conflated

They have different subjects, different reasons and different scopes. Every time they have been discussed
together someone has collapsed them, so they are separated here permanently.

| | **Linkability** | **Adult-content warning** |
|---|---|---|
| Question | May this become an anchor at all? | Should a visitor be warned before going? |
| Reason | The URL bar. A phishing tap on a shared domain is a browser-blocklist and registrar problem for OUR domain and every tenant on it. | Accidental exposure, and demonstrating we have a content policy. |
| Scope | **Platform hosts only.** On the tenant's own verified custom domain any destination links — the reputation at stake is theirs. | **Everywhere**, including custom domains. It is about the visitor, not our domain. |
| Failure mode | Domain blocklisted, every creator down. | Someone opens adult content unexpectedly; we look unmoderated. |
| Today | `PLATFORM_LINKABLE_HOSTS = SAME_AS_HOSTS`, 16 hosts. | Does not exist. |

**A glyph is a FOURTH thing, and not tied to any of the three above (2026-09-11).** It says only "you
recognise this place". Snapchat and OnlyFans are on a creator's hub constantly and could never be a `sameAs`,
so keying the icon table on `SAME_AS_HOSTS` meant spelling out exactly the links a link hub exists to show.
Icons are now keyed on their own table, with display names in `RECOGNISED_LABELS` -- deliberately separate
from `NETWORK_LABELS`, which is mirrored into the Business-identity picker and must keep offering only hosts a
tenant can actually claim.

**An unrecognised host gets a globe, never its spelled-out name** (author, 2026-09-11: a text pill "adversely
disrupts the organized look of the social icons"). The name moves to `aria-label` and `title`, so a screen
reader and a hover still name the destination; only the disruption is lost. A globe rather than a question
mark: the link works, we simply do not know where it goes, and the tenant typed it on purpose.

**Glyphs, noted here because it is the same confusion in miniature (2026-09-11).** LinkedIn was rendering as a
worded pill because simple-icons had removed it at LinkedIn's request — and that request is about one library
redistributing the asset, NOT a rule against showing a LinkedIn icon on a link to a LinkedIn profile, which is
ordinary nominative use and what every product in this category does. "We cannot source it from there" was
read as "we may not show it". It is now hand-drawn in `domain/network_icons_manual.py`, rendered and compared
against the real mark before shipping, and kept out of the generated file so a refresh cannot delete it.

A third rule already exists and is untouched here: **`sameAs`** — the machine-readable identity claim, gated on
the allowlist AND on server-owned verification. Page-local links never enter it (`LEAD_GEN_PAGES.md` §8a).
Three rules, three reasons, one shared temptation to merge them.

## 3. The allowlist is the abuse story

> **Amended 2026-12-23 (§4c).** The allowlist no longer decides whether an address is a link. It decides
> whether the visitor is asked before leaving. The reasoning below still decides what belongs on it.

> **This premise has a known expiry.** A FIRST-PARTY tip jar is wanted (author, 2026-09-13;
> `plans/PAY_WHAT_YOU_WANT.md` §4) and would make a link hub a page that takes money on a shared,
> anonymous-signup domain -- a card-testing and scam-donation surface, which the link allowlist does nothing
> about. The argument below holds only while these pages stay payment-free; re-make it before that changes.

Stated plainly because it decides the launch order: **these pages carry no payment.** `lead_social` is the one
composition with no `checkout_cta` at all. So a bad actor on `jbay.page` has exactly one lever — the outbound
link — and `PLATFORM_LINKABLE_HOSTS` is the thing standing in front of it.

That has a consequence the author and I converged on 2026-09-11: **widening the list and launching `jbay.page`
are the same decision.** Path-on-apex makes it tighter, not looser, because a subdomain at least gets origin
isolation and a shared apex gets none.

Also recorded so it is not re-derived: **custom domains do not isolate bad actors.** A bad actor will not buy
one — the free disposable shared host is the whole attraction. Custom domains are a lifeboat for *legitimate*
tenants, so a `jbay.page` blocklisting does not sink them too. The isolation runs the opposite way from how it
first reads.

And separately: **illicit goods sold through Stripe is a different risk with a different control** (Connect
underwriting, account termination). It threatens the platform account, not the domain. Neither control
substitutes for the other.

## 4. A creator-shaped allowlist, not the identity one  ✅ BUILT 2026-09-11

`PLATFORM_LINKABLE_HOSTS` is literally `SAME_AS_HOSTS` — a list built to answer *"which hosts can make a
credible identity claim"*. It contains Crunchbase, the Better Business Bureau and Wikidata, and it contains no
Substack, Patreon, Amazon, Etsy, Spotify, Twitch, Bandcamp or Ko-fi.

So on the free host today a creator cannot link their **Substack or their Patreon**. That is a much more common
case than the adult one, and it would make `jbay.page` feel broken on day one.

**Split the constant.** `SAME_AS_HOSTS` keeps its 16 and keeps its job (identity claims). A new, larger
`CREATOR_LINKABLE_HOSTS` governs what may be linked from a platform-hosted page. The identity list stays a
subset. Reusing one list for two questions is how it came to be wrong for both.

Sizing principle: large enough that a normal creator page has no dead tiles, curated enough that every entry
was looked at by a person. Not an open redirect, not a hundred-host free-for-all.

**Built 2026-09-11: `CREATOR_LINKABLE_HOSTS`, 55 hosts with the identity list as a subset**, each carrying a
category and the table a `reviewed` date. Commerce, publishing, memberships, audio/video, community, portfolio
and booking — the places a hub actually points at.

**Adult platforms are ON it**, because a visitor going to one now passes the age gate (§5). That is the whole
of §5e in practice: we label rather than host, which is a defensible position where a quiet ban decided by
omission is not.

**Payment handles are deliberately OFF it** — `paypal.me`, `venmo`, `cash.app`. A payment request is the
highest-value phishing target there is, and one on a domain shared with every other tenant is the single thing
most likely to cost us the domain. They want their own decision, not inclusion by association with "creator
stuff". Written down here because the omission otherwise looks like an oversight the next person quietly fixes.

## 4a. Adult links belong on the CREATOR domain only (decided 2026-09-11)

Author's call, and it follows straight from why `jbay.page` was bought at all: blocklists and registrar abuse
desks act **per registered domain**, so the creator domain exists to absorb exactly the risk that commerce
must not carry. Adult links concentrate that risk. They should be linkable on `jbay.page` and **not** on
`jbay.uk` / `jbay.be`, which serve commerce Sites — a blocklisting there would take marketing, dashboard,
signup and billing with it.

**This cannot be expressed today.** The §7 boundary is binary: the tenant's own verified domain, or "a platform
host". Nothing tells the renderer WHICH platform host an artifact will be served on, because an artifact is
rendered once and served on all of them. Implementing this means the boundary grows a third tier:

| tier | what may be linked |
|---|---|
| the tenant's own verified domain | anything — the reputation at stake is theirs |
| the creator domain (`jbay.page`) | `CREATOR_LINKABLE_HOSTS`, adult included, all age-gated |
| commerce platform hosts (`jbay.uk`, `jbay.be`) | `CREATOR_LINKABLE_HOSTS` minus adult |

Which in turn means an artifact must know its serving host, or be rendered per host. That is a real decision
for the `jbay.page` build, not a detail of it — note it there before routing is designed.

**Interim, on the author's instruction:** adult hosts follow `CREATOR_LINKABLE_HOSTS` like everything else
until `jbay.page` ships. They are age-gated everywhere meanwhile, which is the control that matters most.

## 4b. Tip jars and social pages both belong on `jbay.page` (author, 2026-09-15)

Recorded after the tip-jar provisioner shipped, which puts seeded Sites on `jbay.uk` / `jbay.be` today.
**That is interim.** Once `jbay.page` exists, both page families move there:

- **link-in-bio / social pages** (`lead_social`) — already the motivating case for the domain (§1).
- **tip jar pages** (`tip_jar`) — same audience, same traffic shape, same reason.

The argument is §4a's, read forwards rather than backwards. The creator domain exists so that blocklists and
registrar abuse desks, which act per registered domain, hit something that is not carrying marketing,
dashboard, signup and billing. A creator page is the page type most likely to attract that attention, and a
tip jar is a creator page that additionally asks for money — so if anything belongs behind the isolation, it
is these two.

It also resolves the smaller thing §7 already trips over: `social_links.own_platform_hosts()` had to be
widened so a tenant's own tip jar was linkable from their own link hub, because the allowlist was built to
answer "which OTHER platforms are safe" and nobody had asked about ours. When both page types sit on one
creator domain, that is one host to trust rather than a growing list.

**Not built, and deliberately not worked around.** The provisioner reads `PLATFORM_HOSTING_DOMAIN`, so the
seeded Site follows whatever that is set to; nothing hardcodes `jbay.uk`. What is genuinely unsolved is
MIGRATION — a Site's platform subdomain is a permanent global reservation that is never recycled precisely so
old shared URLs keep resolving, so moving existing pages to a new domain is a redirect problem, not a rename.
Decide that as part of the `jbay.page` build, alongside the per-host rendering §4a needs.

## 4c. One outbound-link policy, and a third answer between "a link" and "not a link" (author, 2026-12-23; BUILT, on DEV, accepted by the author there 2026-12-23; NOT in production)

**What was wrong with two answers.** Until this date a page on a shared address had exactly two things it
could do with a tenant-typed address: link it (ours, or on the list of §4) or draw it as an unlinked tile.
The tile looked exactly like a link. A tenant who typed an ordinary address that nobody had reviewed, a
newspaper article, a search engine, saw a finished card in the builder and in the preview, and found out
from a visitor that it went nowhere (`plans/WEBINAR_SALES.md` §26.121, acceptance Test 10E). And the rule
was held by three elements and not by the fourth: the Page Ribbon linked anything with a safe scheme.

**The approved policy.** Every tenant-typed address is read once, by one policy
(`src/stripe_link/domain/outbound_links.py`), and sorted into five kinds. What the page does depends on
whose domain it is served from.

| The address is | On a shared platform address | On the tenant's own verified domain |
|---|---|---|
| Ours: Junior Bay's own hosts, and this deployment's hosting domain | opens directly | opens directly |
| Trusted: the hand-kept list of §4 | opens directly | opens directly |
| Valid, and neither of those ("unlisted") | **the visitor is told they are leaving, and chooses** | opens directly |
| Prohibited on shared addresses: the payment handles of §4 | not a link | opens directly, as it always did |
| Not an address | not a link | not a link |

Four elements ask it and none holds a rule of its own: Link Cards, the Page Ribbon (its Link and
promoted-page actions), Social links, and the Tip jar's link form.

**The list of §4 changes its job, not its contents.** It was the line between a link and no link. It is now
the line between a link and a link that asks first. Everything §3 says about why it is short and kept by
hand still decides what belongs on it; what is gone is the consequence that most of the web could not be
linked at all.

**The confirmation says where, and that it is not ours. Nothing else.** "You're leaving this site", the
host as the policy read it, "This website is not operated or endorsed by Junior Bay", Go back, Continue to
website. It opens with **Go back** focused (author, 2026-12-23), so a key pressed without reading stays on
the page; Escape and a press outside the card also go back, and focus returns to the link that asked. The
adult warning of §5d keeps the focus it had. An unlisted destination is not described as dangerous, because nothing is known about it: the
list is short, and being off it is the ordinary condition of an address. It is the page's own dialog, the
one the adult warning of §5d uses, asked every time and remembering nothing, for the reasons §5d gives.

**Leaving and adult content are two questions.** One is about where the link goes, the other about what
is there. They are decided separately (`data-sl-leave`, `data-sl-adult`), a link can carry either, both or
neither, and when it carries both they are asked in turn. No trusted host is currently both. Nothing in §5
changes.

**A visitor who goes back did not click through.** A link that asks is not counted when it is pressed; it
is counted when the last question is answered yes, which is also the only moment it opens. This is the
rule §5d already had for the adult warning, now in one place for both.

**Payment handles: the same restriction, now written down.** §4 kept `paypal.me`, `venmo` and `cash.app`
off shared addresses by leaving them off the list. That worked only while "not on the list" meant "not a
link". They are now named as prohibited on a shared address (`PROHIBITED_ON_PLATFORM_HOSTS`, and
`paypal.com/paypalme/...`, which is `paypal.me` by its other address). The scope is unchanged: on the
tenant's own verified domain they were always linkable and still are. This is §4's decision carried over,
not a new one, and it is not a list to grow by association.

**The Page Ribbon comes under it.** A ribbon's link to an unlisted address on a shared platform address now
asks first, and a payment handle there is no longer a button. A link to one of the tenant's own pages, a
trusted host, or a path on the same site is unchanged, and so are its phone, email, download and page-CTA
actions. The ribbon is still not counted (author, 2026-12-23: no click tracking in this scope).

**What a tenant-typed external link says about itself.** In all four elements a link to a host that is not
ours carries `rel="nofollow ugc noopener"` and opens in a new tab, whether it opens directly or asks first.
Not ours to vouch for, written by a user, and no handle back to the page that opened it. A ribbon's link to
one of our own hosts stays followable, as it was; the other three elements mark even our own hosts
`nofollow`, as they always did, and that was not changed.

**Reading the address comes first, and is strict.** Whose address it is can only be asked once there is
exactly one host it can be. So the policy reads the address the way a browser will, refuses anything a
browser and a careful reader could take differently, and only then looks a host up. Two defects of the
earlier code were closed by this and are recorded here without their recipes:

- an address could be written so that our host check and a visitor's browser disagreed about which site it
  named, which let an unreviewed site pass as a trusted one on a shared address;
- on a tenant's own domain a Link Card wrote whatever had been typed into the link, without checking that
  it was a web address at all.

What is refused, everywhere, on either kind of domain: anything that is not `http://` or `https://` followed
by a host name (or a path on the same site), addresses that inherit the page's scheme, a user name or
password before the host, a backslash anywhere, spaces and invisible characters inside the address,
numeric and bracketed hosts, hosts with no dot, and a host written in another script rather than in the
`xn--` form a browser sends. What is written into the page is the address as the policy read it, never the
text as typed. The older host reader under the identity list of §2 (`same_as_host`) was given the same
floor: an address that is not certainly one host matches no list.

**The builder says which it will be.** Beside each address field: "Opens directly.", "Visitors will see an
external-site confirmation.", "Destination is not permitted." or "Invalid URL.", the last two as errors
with what to do about them. The builder's copy of the rule
(`dashboard/src/composables/outboundLinks.js`) and the server's are run against one hand-written list of
cases (`tests/fixtures/outbound_link_cases.json`), and their host lists are compared entry for entry.

**Where the question cannot be asked, the link does not open** (author, 2026-12-23). The confirmation is
the page's script. A link that must ask therefore holds no address a browser can follow by itself: no
`href`, the address kept in `data-sl-href` for the script alone, and `role="link"` with a tab stop so it is
still a link to a keyboard and a screen reader. With JavaScript off, or the script not arriving, pressing
it does nothing, and the section says why in a `<noscript>` line: "Some links here go to other websites
and need JavaScript to open. JavaScript is turned off or unavailable in this browser." No redirect
through our own address was added: that would make the shared domain an open redirector, which §3 exists
to prevent. Trusted links, our own, and every valid link on a tenant's own domain are ordinary links and
need no script.

**What this does not do.** The explanation is drawn only where the browser reports scripting off; a page
whose script is blocked or fails after loading keeps the links closed but says nothing. A middle-click or
"open in new tab" on a link that asks does nothing, because there is no address to open. The adult warning
of §5d is as it was: an ordinary link the script interrupts, so with scripts off it opens. That is §5d's
recorded trade and was not in this scope. A tenant's OTHER Site on its own domain is unlisted from a page
on a shared address, so a ribbon promoting it asks first (author, 2026-12-23: approved as is).

**Accepted on DEV, and what that covers.** The author accepted Link Cards and a Page Ribbon to one of our
own pages by hand on a shared platform address (`plans/WEBINAR_SALES.md` §26.126). Social links, the Tip
jar, a ribbon to an unlisted address, the tenant's own verified domain, and the behaviour without
JavaScript rest on automated tests alone; there is no verified custom domain on DEV to try. Before
production: the test gate was waived for DEV only, and the browser harness instability wants resolving or
review (`plans/TODO.md`).

**Staleness.** `PROHIBITED_REVIEWED` carries a date like the other tables of §7.

## 5. The adult-content warning

### 5a. Host-derived, never tenant-declared (author, 2026-09-11)

Do not ask the tenant to flag their own links. A checkbox nobody ticks is a decorative control, and it puts us
in the position of accepting a creator's word about their own content. **Derive it from the destination host,
assuming the worst the platform's own policy permits.**

### 5b. The test: is this class of URL PREDOMINANTLY adult?

"Does the platform permit adult content?" is the wrong question. It is true of most large UGC platforms, so it
over-fires — and a warning that appears on almost everything stops carrying information. People click through
it reflexively, which destroys the value of the one that matters.

The question that predicts the destination is whether the host is *informative*. For OnlyFans and Fansly the
URL is the signal: paid creator content is the entire business model. For X the URL tells you nothing — the
same domain hosts news organisations, governments and every B2B brand.

### 5c. Verdicts

| Warn | Reason |
|---|---|
| `onlyfans.com`, `fansly.com` | Adult content is the platform's principal business. The host is the signal. |

| No warning | Reason |
|---|---|
| instagram, tiktok, youtube, facebook, threads, linkedin, pinterest, github | Adult content banned outright by the platform. |
| bbb, crunchbase, trustpilot, yelp, wikipedia, wikidata | Not creator UGC in any relevant sense. |
| **x.com / twitter.com** | **Permits adult content, but is overwhelmingly not that.** See below. |
| patreon, reddit, discord, ko-fi, gumroad (when added) | Permit it in a gated corner while being predominantly something else. Reddit is parked for its own study. |

**X, decided 2026-09-11.** It permits adult content — and warning on every X link would put an adult warning on
a nutrition store's X profile. Residual risk stated plainly: someone can put an adult X profile on a hub and it
will not warn. That is the right trade, and it is the one every competitor makes.

### 5d. The interstitial  ✅ BUILT 2026-09-11

**Every click, no per-visitor memory.** Observed on linkcloud.ai and link.me: both warn on every tap. Two
patterns in the wild — a modal ("Age Warning (18+) … Cancel / I'm 18+") and an in-place card blur ("Mature
Content Disclaimer … Continue (18+)"). Either shape works.

Remembering the choice would also mean storage on `jbay.page`, a **single shared origin across every creator
page** — the exact hazard `SOCIAL_MEDIA_PAGES.md` §6 flags for the cart keys. Warning every time needs no
storage at all. Matching the category and avoiding new shared-origin state are the same decision here.

**Keep the wording hedged**: "This link *may* contain adult content." That is a claim about the PLATFORM, which
is what we actually know. "This link contains adult content" is a claim about the creator, which we do not know
and must not assert about a named person.

**It is not age verification.** A one-tap attestation stops nobody who means it. It earns its place by
preventing accidental exposure and by demonstrating a content policy — which is what a registrar abuse desk
looks for. The age-assurance statutes (several US states, the UK Online Safety Act) bind the site HOSTING adult
content, not a page linking to it. Have that reading confirmed by counsel before relying on it.

### 5e. What this buys

With the warning in place, **OnlyFans and Fansly go ON the allowlist rather than being excluded.** We label
rather than host. That is a better position than a ban, and it avoids deciding a content policy by omission —
"not yet vetted" and "named and excluded" are different choices, and drifting into the second by way of the
first is how a policy ends up unwritten and unevenly applied.

Author's framing, adopted: linking to OnlyFans is not a Stripe violation; selling adult content through Stripe
Checkout is. Confirm against Stripe's current restricted-business list, since that governs the platform account.

### 5f. Built 2026-09-11 — what shipped

`ADULT_HOSTS` in `domain/social_links.py` (host-derived, with a reason per entry and a `reviewed` date),
`data-sl-adult` on the rendered anchor, and the gate itself in `render_outbound_link_script`. It reuses the
page's OWN dialog — `.sl-notice-backdrop` / `.sl-notice-card`, added when the checkout script needed one
because a server-rendered page cannot use `ConfirmDialog.vue` — never `window.confirm`, which on a creator's
page reads as a malware warning. Cancel is a real button beside Continue, and Escape closes it.

**Counting and the gate are one script**, because the gate has to SUPPRESS the count: a visitor who backs out
did not click through to anything, and reporting that they did would put a number in the dashboard nobody
earned. Ordinary links count on `pointerdown`; an adult link counts from its Continue button instead.

**Still to do from this section:** §6 reporting/takedown, and §4's creator allowlist — which is now the
visible gap, since a flagged Snapchat/OnlyFans/Fansly link renders as an inert tile on a free platform host.

## 6. Reporting and takedown  ✅ CODE BUILT 2026-09-20 (the ops half is not)

**The substantive half of the abuse story, and the part with no UI today.** link.me carries a `Report` link in
its page footer beside Privacy Policy and Terms.

| Requirement | State |
|---|---|
| A `Report` link in the footer of every platform-hosted creator page | ✅ `report_link()`, on a **link hub not on the tenant's own verified domain** |
| A report endpoint, public, unauthenticated, rate-limited | ✅ `POST /report` — honeypot + payload caps, API-Gateway throttle 2/s burst 5 |
| A real abuse address, monitored, and a written takedown process with a target response time | ❌ **ops, not code — still outstanding** |
| The ability to unpublish a page and suspend a username fast, without a deploy | ✅ already true: `PATCH /sites/{id}/status` → `archived` |

Notes on the three that are done:

- **Scoped to link hubs**, not to every platform-hosted page. A hub is the tenant-authored, outbound-link
  page this policy exists for, and a shared apex is what makes one bad actor everyone's problem. On a
  tenant's own verified domain it is their page on their reputation, and a Report link of ours is
  interference.
- **The endpoint is itself an abuse surface**, being public by necessity, so it is guarded the way
  `POST /leads` is: a honeypot answered *normally* (telling a bot it was caught teaches the bot), hard
  payload caps, and the reported page resolved SERVER-SIDE — a reporter who could name the tenant could file
  against anyone. An unknown page id is answered identically to a known one, so the endpoint cannot be used
  to enumerate pages.
- **Throttled at the API, not in the handler.** Handler-side limiting still pays for the invocation it
  rejects.
- **Suspension already worked** via the 2026-09-18 sunset change: archiving a Site sets every one of its
  index rows — platform host AND `jbay.page/{username}` — to `archived`, and the username stays reserved so
  nobody can claim it. One PATCH, no deploy.

**The outstanding row is the one a registrar actually asks about.** An endpoint that records reports nobody
reads is worse than none: it implies a process that does not exist. Needed before this domain carries
third-party traffic: a monitored address, a named owner, and a written target response time.

Where the reading-and-acting half lives: **plans/ADMIN_SITE.md §1**, recorded there so it does not depend on
anyone remembering it.

A registrar does not ask whether you have an interstitial. It asks what you do when someone abuses the domain.

## 7. Staleness is the failure mode

X's policy **changed** — it did not always permit this. A host table that encodes platform policy silently goes
wrong, which is the drift shape that has caught this codebase repeatedly (`same_as[].verified` read but never
written; two index projections missing a field; `PLATFORM_LINKABLE_HOSTS` itself).

- Stamp the table with a `reviewed` date. ✅ `ADULT_HOSTS_REVIEWED`, `PLATFORM_LINKABLE_REVIEWED`
- A test that FAILS when that date is older than a year. Surfacing beats remembering.
  ✅ `tests/test_host_table_staleness.py` (2026-09-20) — and it says, in the failure message, to re-verify the
  claims rather than bump the date, because bumping it without reading the reasons turns the test into a
  reminder to lie.
- Every host entry carries its reason in the table, so a reviewer can re-check the claim rather than re-derive
  the decision. ✅ asserted by the same file.

## 8. Order

1. **`CREATOR_LINKABLE_HOSTS`** — split the constant, curate the list, keep `SAME_AS_HOSTS` as it is. Smallest,
   and it is the one already producing dead tiles on a free host.
2. **The adult warn-list + interstitial.** Ships with OnlyFans/Fansly added to the allowlist in the same change,
   because the warning is what makes their inclusion defensible.
3. **Report + takedown.** Before `jbay.page` serves anything, not after.
   — **This did not happen in that order.** `jbay.page` went live 2026-09-19; the reporting code shipped
   2026-09-20, and the ops half (§6, monitored address + written process) is still outstanding. The domain
   carries only our own hub today, so there is no third-party exposure yet — but the sequencing this plan
   specified was not followed, and that is worth remembering the next time a launch looks ready.
4. **`jbay.page` launch** — routing, username claiming, the reserved path wordlist, PSL registration, and the
   `tenant_id`-namespaced localStorage keys (`SOCIAL_MEDIA_PAGES.md` §6/§7). Its own plan; this one is its
   admission ticket. **It also has to carry §4a**: the link boundary grows a third tier there, which means an
   artifact must know which host will serve it — settle that with the routing design, not after it.

Nothing here gates the FEATURE: v1 link-in-bio pages work today on `{label}.jbay.uk` subdomains, and only the
hostname changes later (`SOCIAL_MEDIA_PAGES.md` §5, "do not let this gate the feature").

## 9. Open

- **Every platform-policy claim in §5c needs verifying against current policy before it ships.** They are
  written from knowledge with a cutoff, and that is precisely the staleness §7 is about.
- Where does the warning live — modal or card blur? Both are proven; pick one on design grounds.
- Does the warning apply to `link_cards` as well as `social_links`? It should: same destinations, same risk.
  The §7 linkability rule already governs both.
- A host on the allowlist that is NOT predominantly adult but whose specific URL is (an adult X profile) is
  accepted risk, not an oversight. Revisit only with evidence of actual abuse.
- Reddit: parked for its own study, per `TODO.md`. Do not decide it here.
