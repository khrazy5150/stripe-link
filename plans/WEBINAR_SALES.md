# Webinars that sell: the room offer, its clock, recurring sessions and the Webinar Builder

Status: **PROPOSED, revision 2 (2026-12-15) — for review. Nothing in this document is built, and nothing
may be built until it is explicitly approved.** No production deployment is authorized by it.

Revision 2 replaces revision 1 whole. It integrates the author's architecture review of 2026-12-15
(lifecycle of booked sessions, checkout authorization, attribution, the guided Webinar Builder, the
management screen, analytics) and, more importantly, **the result of checking every recommendation against
the code**. That check found that several things both the review and revision 1 took for granted are not
true today. They are listed first, in §1, because they change the size and order of the work.

Builds on [AUTO_WEBINAR.md](AUTO_WEBINAR.md) (recording, room, replay: on DEV, not in production) and
[POST_REGISTRATION_OFFER.md](POST_REGISTRATION_OFFER.md).

Contents: §1 what the code says · §2 what is reused · §3 conflicts and resolutions · §4 how the
resources relate · §5 sessions · §6 the room offer and its clock · §7 the public page and its horizon ·
§8 the Webinar Builder · §9 management and analytics · §10 backend and infrastructure · §11 phases and
acceptance · §12 decisions needed · §13 deferred.

---

## 1. What the code says (verified 2026-12-15)

Each item was read in the code, not inferred from a plan. "Read, not run" means the conclusion comes from
the code path and has not yet been reproduced on DEV; reproducing those is the first job of P0.

**Sessions and registration**

1. **A seat can be sold twice, and counts can be lost.** Every seat count and reminder mark is written by
   putting the whole event document back with no condition (`domain/events.py` `record_registration`,
   whose own docstring accepts the overbooking; `repositories/documents.py` `put`). The Events editor
   saves the counts it loaded when it was opened, so a save erases registrations that arrived meanwhile.
2. **The same person can register twice** for one session from a fresh page load: second seat, second
   confirmation, duplicate reminders. The only de-duplication is a key that is random per page load.
3. **A failed reminder write re-sends the reminder** to everyone on the next sweep.
4. **The late-join cutoff is enforced only in the browser.** The server refuses every registration for a
   session that has started; "joining late" today means the public page simply plays the recording to
   anyone, registered or not.
5. **Host cancellation half-exists.** Marking a session cancelled emails its registrants. There is no
   calendar cancellation (`ics.py` only ever emits `METHOD:PUBLISH`), *removing* a session silently
   orphans its registrants, and moving a start time notifies no one.
6. **Deleting an event checks nothing on the server** and leaves its registrants and pages behind.
7. **The events function cannot write the mark it tries to write** on the leads table (read-only grant),
   so "told once, ever" for next-session announcements is never recorded. *Read, not run.*

**Pricing and checkout**

8. **The existing Flash Sale has no server-side expiry.** Checkout never reads a page's flash dates or its
   own clock when pricing; the countdown is enforced by the buyer's browser alone
   (`runtime/html.py` flash script). A request that still carries the flash price id is honoured after the
   deadline, provided the offer lists that price context. Revision 1 said the opposite and was wrong.
9. **No Checkout Session is given an expiry**, and `checkout.session.expired` is ignored.
10. **The post-registration offer cannot be configured or bought end to end.** The offer validator rejects
    the `post_registration` stage (`documents.py`, stage enum), the Offers screen cannot put a paid product
    in a registration offer (mixed intents are refused), and checkout charges only an offer's *landing*
    items. Its domain logic, page element and price context are real and tested; the path through a saved
    offer and a real checkout is not there. *Read, not run.* Its plan header has been corrected.
11. **Attribution identifiers authorize nothing and are not checked.** `lead_id`, `event_id` and
    `occurrence_id` are only sanitised and copied into Stripe metadata; they reach the order only inside
    the raw metadata copy. There is no purchase-source field, and nothing links a lead to an order.

**Publishing**

12. **Re-rendering a page re-puts the whole page document, unconditionally** (`domain/event_pages.py` and
    five other places). A scheduled job doing this could restore a page its tenant unpublished in the same
    moment.
13. **Every render writes to S3 and issues a CDN invalidation whether or not anything changed.** A render
    that fails permanently is logged and dropped: no dead-letter queue, and the template has no alarms at
    all.
14. **A webinar page bakes every session it has; nothing refreshes it on a schedule.**

**Dashboard**

15. **No wizard has drafts or resume**, and the product wizard is not a component: it is local state
    inside `Products.vue` with no props, no events and a hard-wired starting purpose.
16. **Page documents are built in the browser**, inside `LandingPages.vue`. The server has no "make a page
    for this offer" function. Only one page template exists (`universal_bundle`), with presets.

**What this means.** The review's requirements for atomic seats, de-duplication, idempotent reminders,
server-enforced pricing and safe republishing are not only rules for the new work. Items 1–5, 8 and 12 are
weaknesses in what already runs, and the new features sit directly on top of them. The plan fixes each in
the phase that depends on it, and says so.

## 2. What already exists and is reused

| Need | Reused as is |
|---|---|
| Recording, upload, import by link, replay window | Events editor fields; `uploadVideo`, `importVideoFromUrl` |
| The room, its states, calendar links, replay | `runtime/webinar_room.py` (AUTO_WEBINAR P5) |
| Proof that a visitor is a given registrant | The lead's `attend_token`, already checked with a constant-time compare in `registrant_action` |
| Finding a session's registrants | Leads table `GSI2` (`OCCURRENCE#<id>`) |
| Attendance and furthest position reached | The 30-second beacon; `lead.attendance.furthest_position` |
| Cancellation email, next-session offer | `registration_cancelled` |
| Re-render when an event changes | `republish_pages_for_event` (made safe in P3) |
| The 15-minute sweep | `EventRemindersFunction` |
| Conditional writes | `put_if_absent`, `put_if_status`, `update_item` patterns in `repositories/documents.py` |
| Price contexts, one Stripe price per context | `flash_sale`, `post_registration`; `product_sync` |
| The post-registration card, its copy, its derivation | `post_registration_offer()`, `render_post_registration_offer` |
| Page creation, Site attach, slug rules, publish | `POST /pages`, `POST /sites/{id}/pages` |
| A multi-resource job that survives failure | The pattern of `tip_jar_provision` (anchor document + request id) and of copy-to-mode (same ids, re-run to finish) |
| Wizard look and feel | `WizardSteps`, `WizardChoiceCard`, `.modal-card`, `ImageUploadField`, `ConfirmDialog`, toasts |
| A wizard that returns what it made | `ServiceWizard` (`seed` in, `created(saved)` out) is the model for the product wizard |
| Registrations list, session filter, export | Leads screen |

## 3. Conflicts with the review, and the resolution

| The review says | The code or Stripe says | Resolution |
|---|---|---|
| Lock the price for a short completion period (the mock-up shows 15 minutes) | Stripe allows a Checkout Session to expire no sooner than 30 minutes after creation (and no later than 24 hours). To be confirmed on our pinned API version in P0. | **30 minutes**, set as the session's own expiry. A shorter lock would need a timer that expires sessions by API; not worth it. (§12-1) |
| "Existing page-based Flash Sale authorization is not weakened" | There is none to weaken (§1-8) | The room's check is built new, and the same rule is offered for page flash sales. (§12-2) |
| Reuse the post-registration primitive, do not rebuild it | It cannot be saved or charged (§1-10) | Finish it, on the model it already declares. Same registrant-checkout path as the room offer, so it is done in P1, verified in P4. (§12-3) |
| Verify whether separate Offers are needed | Checkout charges an offer's landing items; a registration offer cannot contain a paid landing item | **Two Offers.** See §4. |
| Choose a compatible layout or template | One template exists | Step 5 offers the preset, the Site and the slug. |
| Preview the registration page inside the wizard | A page preview is a rendered artifact; nothing exists to render before the draft is created | The wizard creates everything as a **draft**, then previews the real thing. |
| Alert on repeated publishing failures | No alarm, topic or dead-letter queue exists | An actionable notice on the management screen, plus an optional alarm that costs resources. (§12-11) |
| Deduplicate or reject conflicting manual and recurring sessions | — | An event has **one** schedule mode, so the conflict cannot occur. (§12-4) |
| A `room_offer_snapshot` on each booked session | A tenant correcting a wrong reveal time would then not reach a month of already-booked sessions | Offer terms follow the event, except for a session **already under way**, which keeps the terms it started with. (§5.4) |

## 4. How the resources relate

```
Site ──route map: slug──▶ Page ──offer_id──▶ REGISTRATION OFFER (lead_gen)
                                               ├─ landing item ─▶ Registration Product (free)
                                               │                    └─ lead_capture.event_id ─▶ EVENT
                                               └─ post_registration item ─▶ Product A   (optional)
                                                                            price context: post_registration

EVENT ── room_offer.offer_id ──▶ ROOM OFFER (transaction)
                                   └─ landing item ─▶ Product B                          (optional)
                                                       prices: standard, and flash_sale if there is a clock

EVENT ◀── Sitting items (one per booked session; same table)
Lead  ──▶ event_id, occurrence_id, page_url           Order.attribution ──▶ lead, event, occurrence, source
```

- **Registration Offer** is what the page is built on. It holds the free registration product and, when
  the tenant wants one, the product offered right after registering. That second item is a
  `post_registration`-stage opportunity: the stage the offer model, the JSON schema and the domain code
  already name, and that only the Python validator and the Offers screen refuse.
- **Room Offer** is a separate, ordinary sales offer whose landing item is the product sold in the room.
  It is charged by the normal `resolve_offer` path. It lists only the `standard` price context, so the
  flash price cannot be requested through any ordinary checkout link (§6.2).
- **The Event points at the Room Offer.** This is the one new direction of reference. Events are not split
  by test/live mode and offers are; the id is resolved in the mode of the request, and copy-to-mode keeps
  ids, so one id serves both.
- **The Event does not point at the Page.** Pages showing an event are found as they are today
  (`pages_showing_event`). An event may be shown on several pages.
- **Products own prices.** The builder shows them and never edits an existing product's prices.

## 5. Sessions

### 5.1 One schedule mode per event

```
schedule: {
  kind: "manual" | "weekly_times" | "every_n_hours",
  timezone,
  days: [0..6], times: ["19:00", ...],        # weekly_times; "daily" = all seven days
  hours: N, first: "08:00", last: "22:00",     # every_n_hours
  starts_on?, ends_on?,
  revision                                     # bumped on every change to the rule
}
sessions_shown: 1..5  (default 3)
seat_limit: 0 = unlimited (default), applied to each session separately
```

`manual` is today's hand-entered list, unchanged, still capped at 24. Existing events are `manual`.

**Rules, each a decision in §12-5:**

- **Every N hours restarts each local day**, from `first` to `last`. N is one of 1, 2, 3, 4, 6, 8, 12. So
  "every 2 hours from 8:00" is 8, 10, 12 … every day, including across clock changes. A continuous count
  would drift by an hour twice a year.
- **Spring forward:** a local time that does not exist that day is skipped.
- **Fall back:** a local time that occurs twice yields one session, the first (earlier) one.
- **No overlap:** the gap between sessions must be at least the recording's length. Refused at save.
- **Highest frequency:** hourly.
- **The offer must fit:** reveal position < recording length, and the flash window ends no later than the
  session does. Refused at save, and re-checked when the recording changes.

### 5.2 Computed until booked, then kept

A pure function (`domain/event_schedule.py`) returns the sessions a rule produces in a time range. A
scheduled session's id encodes its start (`occ_s<epoch>`), so the server can check an id against the rule
without having stored anything.

**The first successful registration materializes the session** as a Sitting item in the events table:

```
PK  TENANT#<tenant>
SK  SITTING#<event_id>#<starts_at, zero-padded>
occurrence_id, event_id, starts_at, ends_at, timezone
schedule_revision          # the rule revision it was booked under
status                     # scheduled | cancelled
registered_count, seat_limit
reminders                  # which reminders have been claimed
funnel                     # counters for §9: attended, reached_pitch, clicks, purchases, revenue by source
offer_terms?               # only if the event was edited while this session was under way (§5.4)
```

The key keeps sittings out of the event listing and lets one query fetch an event's sittings in time
order. No new table, no new index.

**Hand-added sessions get a Sitting item too**, seeded from the count stored on the event the first time
it is touched. This is what fixes §1-1 for the events that exist today; the count on the event document
stops being written. (§12-7)

### 5.3 What survives a schedule change

| | Booked session | Unbooked session |
|---|---|---|
| Rule changed | Kept exactly: id, start, time zone, links, calendar entries, reminders | Recomputed from the new rule |
| Still on the new schedule? | If not: it runs for the people registered, and is **closed to new sign-ups** (§12-6) | — |
| Stopping it | An explicit cancel (§5.5) | Disappears with the rule |

### 5.4 What may change under a booked session

- **Fixed at booking:** id, start, time zone.
- **Follows the event:** title, description, the recording file, seat limit (never below the number
  already registered), replay window, and the offer's product, reveal position, label and clock.
- **A session already under way keeps the offer terms it started with.** When an event is saved, the
  handler copies the previous terms onto any sitting in progress. Checkout reads those.
- **Replacing the recording with one of a different length** changes the end of every future session,
  booked or not. The save is refused if that would break the no-overlap or the offer-fits rule, and the
  editor says which. (§12-12)

### 5.5 Registration, seats, cancellation

**One transaction takes a seat.** `TransactWriteItems` across the two tables:

1. put a registration marker, only if absent (`REGISTRATION#<occurrence>#<hash of the email>`, leads
   table);
2. add one to the sitting's `registered_count`, only if it is `scheduled` and below its limit (creating
   the item if this is the first).

Both or neither. Two people racing for the last seat: one transaction fails on the limit. The same person
registering again: the marker exists, no seat is taken, and the existing confirmation is sent again. The
reply does not reveal whether the address was already registered. Giving a seat back reverses both.

**The server validates the session**: the id is a materialized sitting, or is produced by the current rule
and is in the future, or is running and inside the late-join cutoff (which the server now enforces).
Anything else is refused, including ids made up by hand.

**Reminders are claimed before they are sent**: a conditional write on the sitting marks a reminder taken;
only the sweep that wins it sends. The sweep asks the rule which sessions fall in its window and reads
only those sittings, so unbooked sessions cost nothing.

**Cancelling a booked session** is an action on the management screen, not an edit: the sitting becomes
`cancelled`; registrants get the existing cancellation mail **and a calendar cancellation** (same UID,
`METHOD:CANCEL`, new in `ics.py`); the page is re-rendered; registration and checkout refuse it. Removing
a hand-added session that has registrants becomes this same action instead of a silent orphaning.

**Deleting an event** is refused by the server while it has future booked sessions.

## 6. The room offer and its clock

### 6.1 Configuration and the window

```
room_offer: { offer_id, appears_at_seconds, button_label?, flash_minutes }   # flash_minutes 0 = no clock
```

```
appears_at = starts_at + appears_at_seconds
flash_ends = appears_at + flash_minutes * 60
```

One pure function, read by the renderer (to bake the two moments per session) and by checkout (to decide).

| When | The card under the player |
|---|---|
| before `appears_at` | nothing |
| `appears_at` → `flash_ends` | flash price, regular price struck through, the clock, the button |
| after `flash_ends`, session on | regular price, the button |
| ended screen | regular price |
| replay | regular price from the start |

A refresh never restarts the clock, and a late arrival gets what is left of it, because both moments
belong to the session and not to the viewer. If the product has no flash price there is no clock, and the
editor says so beside the setting.

### 6.2 Who may buy at which price: the server decides

The room's button calls checkout with the room offer and the registrant's own credentials: `lead_id` and
`attend_token` (the credential the room already holds and the server already knows how to check), plus the
session id and whether the flash price is being claimed. No second credential is invented.

Checkout, for a request marked as coming from a room, establishes all of the following or refuses:

1. the lead exists under this tenant and the token matches (constant-time);
2. the lead is registered for this event and this session, and has not given the seat back;
3. the event's `room_offer.offer_id` is the offer being bought;
4. the session is real (§5.5) and not cancelled;
5. offer, products and prices are loaded under the same tenant, as today;
6. **the price is chosen by the server from its own clock**: inside `[appears_at, flash_ends)` of a
   session that is running, the product's flash price; otherwise the regular price. A price id from the
   browser is ignored on this path.

Because the room offer itself lists only the `standard` context, the flash price is reachable **only**
through this check. Attribution identifiers still authorize nothing.

**Claimed the flash price too late:** no session is created. The answer is "this offer has ended", and the
room shows the regular price with its button. The price is never raised silently.

**Price lock.** A session created inside the window is given `expires_at` = 30 minutes. A buyer who
started in time can finish; an abandoned checkout stops being payable at the flash price after that. There
is no grace period after `flash_ends`.

**Page flash sales** get the same server rule (flash price only while the page's own flash window is open
by the server's clock) if §12-2 is approved. It is a fix to behaviour tenants already rely on being true.

### 6.3 Attribution and not asking twice

Stripe metadata and, promoted by the webhook, `order.attribution` gain:

```
offer_source: post_registration | webinar_room | webinar_replay
price_basis:  flash | regular
lead_id, event_id, occurrence_id
```

`offer_source` is set by the server: `webinar_room` while the session runs, `webinar_replay` after it. A
purchase made right after registering is `post_registration` and is never counted as the presentation's.

On payment the webhook also records the purchase on the lead (through the leads domain). The room's
existing beacon reply then tells the room what this registrant has bought, and the card for a product
already bought is replaced by a thank-you. A declined post-registration offer is not shown again in the
room: the room only ever shows the room offer.

## 7. The public page and its horizon

**The public page is always a registration page.** It lists the next `sessions_shown` sessions. When one
is running and the late-join cutoff allows, it adds **Join now**, which registers for that session and
goes straight to the room. It never plays the recording to someone who has not registered. This changes
today's behaviour for automated webinars (§1-4, §12-8); live-delivery events are untouched.

**Horizon.** A render bakes session start times 30 days ahead, extended (to 90 days at most) until it
holds enough to fill `sessions_shown`. It also bakes booked sessions that are off the current rule,
marked closed, so their registrants' room links keep working. Full and cancelled sessions are left out of
the picker.

**Keeping it fresh.** The 15-minute sweep re-renders a page when fewer than 7 days of its horizon remain.

- It never re-puts the page. It makes a **narrow, conditional update** (`republish_requested_at`, only if
  the page is still `published`), which is enough to trigger the render and cannot restore or overwrite
  anything a tenant saved. The existing event-save republish moves to the same call, closing §1-12.
- One update per page per roughly three weeks, so no needless S3 writes or invalidations.
- The render stamps the horizon on the artifact; the next sweep confirms it. Unconfirmed after three
  sweeps is a failure: it is retried, logged as an error, and shown on the management screen with a
  "Republish" action.
- **Nothing left to offer** (rule ended, all full or cancelled): the existing "tell me about the next one"
  form.

## 8. The Webinar Builder

A guided layer over the existing screens. It owns no data of its own; every document it produces is the
same document the native editor produces, saved through the same endpoint. The manual route stays
exactly as it is.

### 8.1 Entry and steps

"+ Create Event" opens a chooser: **Live Event**, **Automated Webinar**, **Advanced Setup** (today's
editor). Automated Webinar opens the builder.

| Step | Collects | Produces |
|---|---|---|
| 1 Details | title, description, cover image, goal (sell / educate) | — |
| 2 Recording and schedule | upload or link, length, schedule mode and rule, time zone, late-join cutoff, bounds, replay; **shows the next five sessions** | the Event (draft) |
| 3 Registration | name and email (phone only if lead capture supports it: P0), seat limit, sessions shown, button label; confirmation and reminders described, not configured | the Registration Product, with no visit to the product wizard |
| 4 Sales | after registering: off / existing product / new product. In the webinar: off / existing / new, reveal position, label, clock on or off and its length, a preview of the card. Prices shown, never edited | the product(s), the Room Offer |
| 5 Landing page | preset, Site, slug | the Registration Offer, the Page (draft), its Site route |
| 6 Review | everything, in words; **New** and **Existing** marked on every resource | Create as draft → preview → publish |

Goal "educate" hides step 4's sales by default. A webinar with neither, either or both offers is valid.

A flash price that does not exist yet is added in the product's own pricing card, opened from step 4, with
the note that the price belongs to the product and applies wherever that product's flash price is used.

### 8.2 Orchestration and persistence (§12-9, §12-10)

**The draft lives on the event.** The Event gains `status: draft | active` (absent = active). A draft
event is ignored by registration, reminders and publishing. The builder saves it at the end of step 2 and
keeps its unfinished answers, and its ledger, in `event.builder`:

```
builder: {
  request_id,
  step,
  pending: { ...answers not yet turned into documents... },
  resources: {
    registration_product: { id, origin: "created" | "selected", done },
    post_registration_product, room_product, registration_offer, room_offer, page, site_route
  }
}
```

**Creation is sequenced by the dashboard over the existing endpoints**, bottom-up: products → offers →
event → page → Site route.

- **Ids are minted first and saved in the ledger before anything is created.** Every endpoint is an
  upsert by id, so repeating a step rewrites the same document: no duplicate events, products, offers,
  pages, and no duplicate Stripe products (Stripe sync is keyed by the product).
- **Each step is marked done only after its endpoint answers.** A failure stops the run, names the step,
  and leaves a Retry that resumes from it. Closing the browser loses nothing: reopening the draft reads
  the ledger.
- **Nothing is published by the run.** The page stays a draft until the tenant publishes it; publishing
  flips the event to `active`.

This is the copy-to-mode pattern with a ledger added. The alternative, a server-side job like the tip
jar's, survives a closed tab mid-run without being reopened, but page, offer and product documents are
built in the browser today; a server job would need a second implementation of all three builders and
write access for the events function across four domains. Recommended: the dashboard sequence.

**The ledger is not a copy of configuration.** After creation `pending` is deleted. `resources` only
records ids and who made them. Reopening the builder reads the real documents through the relationships
in §4, so a change made in a native editor is simply what the builder shows. If a relationship is gone (a
product deleted, an offer no longer containing it, the page pointed elsewhere) the builder names it and
offers to pick or recreate; it never repairs silently.

**Deleting a webinar** removes the event. For each ledger resource it deletes only those with origin
`created` **and** no other reference (no other offer holding the product, no other page on the offer);
everything else is listed as kept. Drafts abandoned for 30 days are flagged on the Events list for the
tenant to delete; nothing is removed automatically.

### 8.3 Reusable product creation

`ProductWizard.vue` is extracted from `Products.vue`, on the `ServiceWizard` model: props for a starting
purpose and whether to skip the purpose step, `created(saved)` and `cancel` events. `Products.vue` then
uses the same component, so there is one wizard, one validation, one Stripe sync, one set of fulfilment
settings. From the builder it opens over step 4 with "Sell something" preselected, and "Save and return"
hands the new id back; the builder's state is untouched underneath. Offers and Landing Pages could call
it later; that is not built here.

The registration product needs no wizard: the builder calls the products store with the webinar's title,
description, image and event.

### 8.4 Frontend pieces

| New | Purpose |
|---|---|
| `events/EventTypeChooser.vue` | the three choices |
| `events/WebinarBuilder.vue` + one file per step | the wizard |
| `events/ScheduleEditor.vue` | rule editor and next-sessions preview; also used by Advanced Setup |
| `events/RoomOfferEditor.vue` | product, reveal, label, clock, card preview; also used by Advanced Setup |
| `events/WebinarManage.vue`, `events/SittingList.vue` | §9 |
| `products/ProductWizard.vue` | extracted (§8.3) |
| `shared/VideoUploadField.vue` | extracted from the Events editor |
| `composables/webinarBuilder.js` | ledger, sequencing, retry: no logic in components |
| `composables/pageDocument.js` | `buildPageDocument` lifted out of `LandingPages.vue` so both callers share it |

The schedule's arithmetic is not reimplemented in the browser. The next-sessions preview comes from the
server.

## 9. Management screen and analytics

**Management screen** (opening an automated webinar from the Events list): title and status; rows for
recording and schedule, registration, post-registration offer, in-webinar offer and its clock, landing
page; each row opens the builder step or the native editor. Below: upcoming and booked sessions with
registered/limit and a Cancel action; Preview page; Edit webinar; Performance. Problems the tenant can act
on appear here and only here (a stale page, a missing product, a product with no flash price).

**The funnel, and what each number means:**

| Stage | Counted when | Once per |
|---|---|---|
| Registered | the seat transaction succeeds | person per session |
| Attended | the room sends its first accepted beacon while the session runs | registrant |
| Reached the pitch | `furthest_position` ≥ the reveal position | registrant |
| Saw the offer | the room reports the card on screen | registrant |
| Clicked | checkout accepts a room request (server-side, so it cannot be inflated by the page) | registrant |
| Purchased | payment succeeded and the order is not fully refunded | order |

Attendance does not imply the pitch: the two are separate stages precisely because the beacon reports
position. Position is reported by the browser at 30-second resolution; good enough for a funnel, never
used to authorize anything. Replays get the same beacon, tagged as replay.

Each first transition is a conditional write on the lead followed by an atomic add on the sitting's
`funnel` counters, so numbers are per session by construction and per event by summing one query.

**Revenue** = paid − refunded, split by `offer_source` and `price_basis`: post-registration, room at flash
price, room at regular price, replay. Refunds adjust the session they came from.

**Rates:** registration = registered ÷ unique visitors of the page (page-views table); attendance =
attended ÷ registered; attendee conversion = buyers in room or replay ÷ attended.

Counters are written from P1 and P3 onward; the screen that shows them is P6.

## 10. Backend changes and infrastructure

**Domain** (`src/stripe_link/domain/`): `event_schedule.py` (rules, DST, validation, new); `events.py`
(room offer window, draft status, session validity); a sitting repository behind a `SittingStore` protocol
(atomic seat, reminder claim, counters; tests use an in-memory fake); `leads.py` (registration marker,
purchases, funnel flags); a registrant-checkout authorizer used by `handlers/checkout.py`; `ics.py`
(cancel); `event_pages.py` (narrow republish, horizon); `documents.py` (`validate_event`; the
`post_registration` stage on offers). Handlers stay thin.

**Tables:** none added. Sitting items live in the events table; registration markers in the leads table.

**Functions:** none added.

**Routes** (metadata on `EventsFunction`; bytes only, no resources): list an event's sittings with their
counters; cancel a sitting; preview the sessions a rule produces.

**Permissions:** checkout reads events and leads; the webhook writes sitting counters and lead purchases
through their owners' repositories; the leads function gets the transaction; the sweep gets the narrow
page update; the events function gets the leads write it already attempts (§1-7).

**Capacity.** Last deployed measurement: app 615,935 bytes / 320 resources, data 47,566 / 47, both Normal.
Estimate for the whole plan: **app +5 to +9 KB, +0 resources; data +0**. The optional alarm (§12-11) is
+2 or +3 resources. Both stacks stay Normal. Estimates are not measurements: each phase runs
`scripts/capacity_report.py --local` before its deploy and records the figures in
`plans/CAPACITY_FORECAST.md`.

## 11. Phases and acceptance

Every phase ends with: the full suite green, measured capacity recorded, a DEV deploy, and a check in a
real browser. No phase deploys to production.

**P0 — Verify and design (no product code).**
Reproduce on DEV the items marked "read, not run" (§1-7, §1-10). Confirm Stripe's expiry limits on the
pinned API version with a test-mode session. Confirm which lead-capture fields exist (phone). Finalize the
builder's screens against the references and the existing components. Settle §12.
*Done when:* each §1 item is marked reproduced or withdrawn; §12 is answered; screen designs are approved.

**P1 — The room offer at the regular price, and a working post-registration offer.**
`room_offer` on the event and in the Events editor; the card and its synchronized reveal; the
registrant-checkout authorizer; the `post_registration` stage accepted by the validator, saved by the
Offers screen and charged through the same authorizer; attribution on the order; purchase recorded on the
lead and the card suppressed; offer-seen and click counters.
*Accept:* a registrant buys from the room and the order carries `webinar_room`/`regular`; a request with a
wrong token, another session, another tenant's offer or product, or an offer not attached to the event is
refused; a post-registration purchase completes and is attributed `post_registration`; a registrant who
bought no longer sees the card; an offer cannot reveal after the recording ends.

**P2 — The clock.**
The derived window; flash price and countdown on the card; server-side price choice; the 30-minute lock;
"this offer has ended"; replay at the regular price; the page flash-sale rule if approved.
*Accept:* checkout one second before the end gets the flash price and one second after gets the "ended"
answer, by the server's clock with the browser's set wrong; refresh and late arrival show the remaining
time; an abandoned flash checkout cannot be paid after its lock; replay and ended screens sell at the
regular price; the flash price id sent to ordinary checkout for the room offer is refused; existing page
flash sales still sell at the flash price inside their window.

**P3 — Recurring sessions.**
The rule and its pure function; sittings; the seat transaction and registration marker (for hand-added
sessions too); reminder claims; schedule revisions; cancellation with calendar update; server-side late
join; the always-a-registration public page; the horizon, the narrow republish and its recovery; schedule
controls in the Events editor.
*Accept:* 25 registrants keep their session, links, reminders and calendar entries after the rule changes,
and that session takes no new sign-ups; cancelling a booked session mails and un-calendars them and
refuses registration and checkout; two simultaneous requests for the last seat yield one seat; the same
email registering twice holds one seat and gets one set of reminders; spring and fall transitions produce
the sessions §5.1 says; overlapping rules are refused; a made-up or past session id is refused; an editor
save concurrent with registrations loses no count; a failed render is retried and reported; a tenant's
unpublish racing the sweep stays unpublished; a sparse schedule still shows the configured number of
sessions.

**P4 — The whole journey.**
Register → optional post-registration purchase → confirmation, calendar entry, reminders → room from the
email link (never returning to the public page) → synchronized playback → offer, clock, checkout, payment,
fulfilment → replay → attribution. Fix what it turns up.
*Accept:* one scripted DEV run in each of: no offers, post-registration only, room only, both; every
order carries the right source; nothing buyer-facing uses an internal sales term.

**P5 — The Webinar Builder.**
Chooser; six steps; `ProductWizard` extraction; automatic registration product, offers, page and Site
route; draft on the event; ledger, sequencing, retry; review; reopen and edit.
*Accept:* a webinar is created with neither, either and both offers, with new and with existing products;
a failure forced at each step leaves no duplicates and resumes from that step; a draft saved at each step
resumes after a reload; nothing is published by the run; a product edited in its native editor shows its
new values in the builder; a deleted product is reported, not silently replaced; deleting the webinar
keeps every shared resource; the Products screen's own create flow is unchanged.

**P6 — Management and analytics.**
The management screen; session list and cancellation; links to native editors; funnel and revenue by
event and by session.
*Accept:* the screen's numbers equal the counters and the orders for a scripted run; a refund moves
revenue and purchases; a post-registration sale is absent from the presentation's conversion.

**P7 — Production readiness.**
Existing hand-configured events, flash sales, registration funnels and checkout behave as before or as
approved in §12; cross-tenant isolation tests; measured capacity; what is monitored and how a failure is
seen; recovery and rollback written down; no data migration beyond the lazy seat-count seeding, which is
verified against production-shaped data on DEV. AUTO_WEBINAR must pass its own readiness before anything
here is proposed for production.

## 12. Decisions needed before building

| # | Decision | Recommendation |
|---|---|---|
| 1 | Price lock length | **30 minutes** (Stripe's minimum), not 15 |
| 2 | Give existing page Flash Sales the same server-side expiry | **Yes**, in P2. Today's deadline is enforced only by the browser. It changes behaviour for anyone still buying on a stale flash link |
| 3 | Finish the post-registration offer inside P1, as a `post_registration` item on the registration offer | **Yes**; the room offer is a separate offer |
| 4 | One schedule mode per event (manual, weekly times, every N hours) | **Yes**; removes manual/recurring conflicts entirely |
| 5 | The schedule rules in §5.1 (daily restart, N from a fixed list, DST policy, no overlap, hourly maximum, offer must fit) | **As written** |
| 6 | A booked session that a schedule change leaves behind | **Runs for those registered; closed to new sign-ups** |
| 7 | Move seat counts of existing hand-added sessions to sittings, and allow one registration per email per session | **Yes**; this is the fix for overselling |
| 8 | The public page never plays the recording to an unregistered visitor; "Join now" registers first. Applies to existing automated webinars too | **Yes** |
| 9 | Builder creation sequenced by the dashboard over existing endpoints, with the ledger on the event | **Yes**, over a server-side job |
| 10 | Events gain `status: draft / active` | **Yes** |
| 11 | Publishing-failure alerting | **Management-screen notice now**; a CloudWatch alarm (+2–3 resources) only if you want to be told outside the dashboard |
| 12 | Replacing a recording changes the end of booked sessions; refused when it breaks overlap or offer rules | **Yes** |
| 13 | Deleting an event is refused while it has future booked sessions | **Yes**; cancel them first |
| 14 | "Attended" = first accepted beacon while the session runs (about 30 seconds in the room) | **Yes** |

## 13. Deferred

Just-in-time sessions; several timed offers in one webinar; different offers per session; simulated chat;
follow-up campaigns; AI-generated content; commerce in live (Zoom/Meet) events; A/B testing; a separate
webinar service; guided builders for other workflows. Nothing above blocks them.
