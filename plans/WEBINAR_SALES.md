# Webinars that sell: the room offer, its clock, recurring sessions and the Webinar Builder

Status: **APPROVED baseline (revision 3, commit `7aa8a951`). P0 ACCEPTED 2026-12-16 with qualifications
(§15). P1 CLOSED by the author 2026-12-15 (report §17, review §18, closure §18.13). **P2 (the clock and the
four pricing corrections) CLOSED by the author 2026-12-16 (report §19, corrections §20, closure §20.12).**
P3 is in two stages (author, 2026-12-16). **P3A, the mode isolation foundation, was CLOSED by the author
2026-12-16 (report §22, closure §22.14).** **P3B (recurring sessions and the rest of P3) was CLOSED by the author
2026-12-17 (report §23, final acceptance report §23.25, closure §23.26), which closes P3 as a whole.**
**P4 (the whole journey) was AUTHORIZED 2026-12-17 (§23.26), built and verified on DEV (report §24); the author's four test payments are made and read back, the three decisions are taken and the corrections that followed are on DEV (§24.8); the author's final deviation decisions and the outstanding acceptance checks are in §24.9; the enumeration decision (Option A, with mandatory abuse protection in P7) and the remaining acceptance items are in §24.10. P4 product code is FROZEN. The author's signed-in image walkthrough reported two defects; their root causes (a test fixture built without its product image, and a page loaded before its new render existed), the fixture's restoration and the six-direction regression coverage are in §24.11. The author accepted that work and, after three signed-in visual checks passed, formally ACCEPTED the after-registration offer image feature as complete (§24.12). The 24-hour reminder arrived and was checked 2026-12-18 (§24.10). **P4 was formally ACCEPTED and CLOSED by the author 2026-12-19 (§24.13); its P7 release requirements stand.** **P5 (the Webinar
Builder) was AUTHORIZED by the author 2026-12-17 to proceed in parallel with P4's final acceptance gate (the
24-hour reminder check, which is not a dependency of P5); it is built and verified on DEV and STOPPED at its
acceptance gate for the author's review (report §25); the author's signed-in walkthrough found a blocking defect at step 1, corrected on DEV 2026-12-17 (§25.12); its second defect, on step 2 (the uploaded recording would not play and its length was not read), was investigated, the findings accepted, and the shared recording component, the recording's own length in seconds and the recording readiness check were built and deployed to DEV 2026-12-17 (§25.13); the author approved them subject to the walkthrough, accepted R1/R2/R6/R7/R8/R10, and the existing recording was attached to the author's draft, the length-change confirmation brought into the builder (R4) and the reminder sweep's recording check restricted to the CDN allowlist (R9, a confirmed server-side request forgery) on DEV (§25.13.1); step 2 then PASSED the author's authenticated DEV acceptance; R3 (hours, minutes and seconds) and R5 (neutral wording) were decided, and with Sunday-first weekdays and a fixed wizard header and footer are built and committed but NOT yet deployed, pending coordination with the author's walkthrough (§25.14); the Builder's booked-session length confirmation was verified on DEV against a dedicated fixture for the server's rule and the Builder's logic (§25.15), and its dashboard dialog still awaits the author's signed-in check; the scheduled acceptance test (§25.19) and room digital fulfilment (§25.20) passed and are accepted; the author decided deviations D1–D11 on 2026-12-19 and the Unpublish correction (D7) is built (§25.21). P6 (management and analytics) is built and provisionally approved (§26). **The combined DEV deployment (the §25.14 refinements, the pulsing dot, the Unpublish correction and P6) was authorized by the author and DEPLOYED to DEV 2026-12-19: +0 B, +0 resources, verified (§26.13). P5 and P6 are NOT closed: they await the author's signed-in acceptance. Server-side Unpublish protection is a mandatory P7 release requirement. P7 is not started. No
production deployment is authorized.** **Production release is still BLOCKED by the test/live
published-page isolation defect (§20.6): the correction exists on DEV only, and the blocker stays open
until it is deployed to production and verified there under separate authorization (§22.7).** No production deployment, production reconciliation or
unrelated cleanup is authorized.

**Read §14 with the rest.** P0 corrected three things in the sections below (the render guard of §7.3, the
transport of registrant checkout in §6.2, the wording of the freeze in §5.4) and where they differ, §14
governs.

**Approved so far (author, 2026-12-15):** the architectural direction, the two-Offer model, the six-step
Webinar Builder, the reusable ProductWizard, dashboard-driven orchestration, reuse of existing primitives,
and all fourteen decisions of revision 2 (now recorded in §12.1). Revision 3 folds in the ten refinements
that came with that approval: atomic registration, recoverable reminders, orchestration safety, stability
of booked and running sessions, mandatory publishing alerts, analytics integrity, outstanding checkout
sessions, a readiness checklist, phase dependencies and a security review. It adds no scope. Its only new
infrastructure is the alerting that was made mandatory.

The plan rests on **a check of every recommendation against the code** (§1). Several things earlier
drafts and reviews took for granted are not true today; they change the size and order of the work.
Revision 3's own checks added §1-17 to §1-20 and corrected one claim of revision 2 (Stripe duplicates,
§1-17).

Builds on [AUTO_WEBINAR.md](AUTO_WEBINAR.md) (recording, room, replay: on DEV, not in production) and
[POST_REGISTRATION_OFFER.md](POST_REGISTRATION_OFFER.md).

Contents: §1 what the code says · §2 what is reused · §3 conflicts and resolutions · §4 how the
resources relate · §5 sessions · §6 the room offer and its clock · §7 the public page and its horizon ·
§8 the Webinar Builder · §9 management, readiness and analytics · §10 backend, infrastructure and
security · §11 phases and acceptance · §12 decisions · §13 deferred · §14 P0 findings and resolved contracts · §15 P0 acceptance and its
qualifications.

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

**Found while preparing revision 3**

17. **Creating a product in Stripe carries no idempotency key**, and every product save starts two syncs
    (the server's own, and a second the dashboard requests). Two syncs that both see "no Stripe id yet"
    can each create a Stripe product. Revision 2 claimed re-saving the same product id could not duplicate
    Stripe resources; that was wrong. Coupons already use stable keys (`stripe_coupons.py`); products and
    prices do not.
18. **The index that finds a session's registrants is keyed by the session id alone**
    (`OCCURRENCE#<id>`), with no tenant or event in the key. Random ids make collisions improbable today.
    Ids derived from a start time would collide across every event and tenant sharing that hour.
19. **A recording's address is public and is baked into the published page.** Hiding the player hides
    nothing from someone who reads the page source. The media service (`../sam/image-processing`) serves
    recordings from a public CDN path; nothing in it signs URLs.
20. **Render order is safe as built, by reading.** The render works from the stream's own image of the
    page, DynamoDB streams are ordered per item, and the function processes a shard serially, so an older
    image of a page cannot be rendered after a newer one. No guard in the code states this, and paths
    that write artifacts outside the stream do not benefit from it. *Read, not run.*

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
| Lock the price for a short completion period (the mock-up shows 15 minutes) | Stripe allows a Checkout Session to expire no sooner than 30 minutes after creation (and no later than 24 hours). To be confirmed on our pinned API version in P0. | **30 minutes**, set as the session's own expiry. A shorter lock would need a timer that expires sessions by API; not worth it. (§12.1-1) |
| "Existing page-based Flash Sale authorization is not weakened" | There is none to weaken (§1-8) | The room's check is built new, and the same rule is applied to page flash sales. (§12.1-2) |
| Reuse the post-registration primitive, do not rebuild it | It cannot be saved or charged (§1-10) | Finish it, on the model it already declares. Same registrant-checkout path as the room offer, so it is done in P1, verified in P4. (§12.1-3) |
| Verify whether separate Offers are needed | Checkout charges an offer's landing items; a registration offer cannot contain a paid landing item | **Two Offers.** See §4. |
| Choose a compatible layout or template | One template exists | Step 5 offers the preset, the Site and the slug. |
| Preview the registration page inside the wizard | A page preview is a rendered artifact; nothing exists to render before the draft is created | The wizard creates everything as a **draft**, then previews the real thing. |
| Alert on repeated publishing failures | No alarm, topic or dead-letter queue exists | **Alarms are added** (approved as mandatory), with the management-screen notice and Republish action kept. (§7.3) |
| Registration before playback must be enforced by the server | The recording is a public file whose address is in the page (§1-19) | The address leaves the page and is disclosed only to a validated registrant. The file itself stays public: true enforcement needs signed URLs in the media service, which is new infrastructure in another repository. (§10.5, §12.2-A) |
| Re-saving the same resource id cannot duplicate anything | True for our documents, false for Stripe (§1-17) | Stable idempotency keys and reconciliation by metadata. (§8.2) |
| Deduplicate or reject conflicting manual and recurring sessions | — | An event has **one** schedule mode, so the conflict cannot occur. (§12.1-4) |
| A `room_offer_snapshot` on each booked session | A tenant correcting a wrong reveal time would then not reach a month of already-booked sessions | Terms follow the event until a booked session is **30 minutes from starting**, then freeze on the session. (§5.4) |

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

**Rules (approved, §12.1-5):**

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

**An id is never used alone as a key** (§1-18). Every key that carries one also carries what makes it
unique:

| Key | Shape |
|---|---|
| Sitting item (events table) | `PK TENANT#<tenant>` · `SK SITTING#<mode>#<event_id>#<starts_at, zero-padded>` |
| Registration marker (leads table) | `PK TENANT#<tenant>` · `SK REGISTRATION#<mode>#<event_id>#<occurrence_id>#<hash of email>` |
| Registrants-of-a-session index (leads `GSI2`) | `OCCURRENCE#<tenant>#<mode>#<event_id>#<occurrence_id>` for every new lead; the old `OCCURRENCE#<id>` form is still read for leads written before the change |

Test and live get separate sittings, seats and counters (§10.5): a test registration no longer takes a
real seat.

**The first successful registration materializes the session** as a Sitting item:

```
occurrence_id, event_id, starts_at, timezone
schedule_revision          # the rule revision it was booked under
status                     # scheduled | cancelled
registered_count, seat_limit
terms                      # frozen 30 minutes before the start (§5.4)
reminders                  # per reminder: state, lease, attempts (§5.6)
funnel                     # counters for §9
```

No new table, no new index. The key keeps sittings out of the event listing and lets one query fetch an
event's sittings in time order.

**Hand-added sessions get a Sitting item too**, and the count on the event document stops being written.
Their starting count is **not** taken from the stored number, which §1-1 shows cannot be trusted. A
reconciliation, run once per environment, counts each session's actual registrations (distinct email
addresses among leads that have not given the seat back), writes the sitting and the markers from that,
and reports every session where the stored count differed. It has a dry-run mode, is verified on DEV
against production-shaped data, and its production run needs its own authorization.

### 5.3 What survives a schedule change

*Amended 2026-12-16 (§21.8 items 1 and 3, built in P3A, §22).* **One materialization rule:** a session's
record exists in a mode only once that mode uses it. It is created by the first registration in that mode;
the sweep freezes only sessions that are booked in a mode, and never creates a record for an unused mode.
A first registration inside the freeze window creates the record with its frozen terms in one conditional
write, so the registration transaction must not assume the session is new, or unfrozen, when it runs.
**Old registrations:** an old registration belongs to the mode it recorded. One that recorded none is
reported and takes part in no mode-dependent automated action until its mode is established from reliable
evidence; it is never assumed live.

| | Booked session | Unbooked session |
|---|---|---|
| Rule changed | Kept exactly: id, start, time zone, links, calendar entries, reminders | Recomputed from the new rule |
| Still on the new schedule? | If not: it runs for the people registered, and is closed to new sign-ups | — |
| Stopping it | An explicit cancel (§5.7) | Disappears with the rule |

### 5.4 Stability of booked and running sessions

Three states, from loosest to strictest:

**Booked, more than 30 minutes away.** Id, start and time zone are fixed. Everything else follows the
event: title, description, recording, replay window, seat limit (never below the number registered), and
the offer's product, reveal position, label and clock.

- **A change of recording length is not silent.** The editor shows how many booked sessions and
  registrants it affects and asks for confirmation. On confirmation each affected registrant is sent a
  calendar update (same UID, higher `SEQUENCE`, new end time). The save is refused outright if the new
  length breaks the no-overlap or offer-fits rule, or if any affected session is already frozen.

**Frozen: from 30 minutes before the start until the replay window closes** *(the exact guarantee and its
fallback are in §14.2)*. The sitting carries `terms`:
the recording's address and length, the offer id, product id, the regular and flash Stripe price ids with
their amounts and currency, the reveal position, the clock length and the button label.

- **Who freezes.** The 15-minute sweep freezes every booked session starting within 30 minutes; a
  registration that materializes a session inside that window (including "Join now") freezes it in the
  same transaction. Written once, conditionally, never overwritten.
- **Why this holds against native editors.** Everything the room shows and everything checkout charges
  for a frozen session is read from `terms`, not from the event, offer or product. Editing or archiving
  the product, changing its prices, editing the offer or replacing the recording during a session
  therefore changes nothing for the people in it. A Stripe price is immutable in amount, so a frozen
  price id is a frozen price; if that Stripe price has since been archived, checkout charges the frozen
  amount as an inline price instead. No hook is needed in the Products or Offers editors.
- **The room gets its terms from the server** (§7.1), so what a viewer sees and what checkout charges
  cannot disagree.

**Unbooked.** Not stored; follows the rule and the event entirely.

### 5.5 Registration: one transaction, three writes

`TransactWriteItems` across the two tables:

1. put the **registration marker**, only if absent;
2. put the **lead** (the registration itself, with its id and access token);
3. add one to the sitting's `registered_count`, only if it is `scheduled` and below its limit, creating
   the sitting if this is the first.

All three or none: a seat cannot exist without its registration, nor a registration without its seat.

- **Last seat, two people:** one transaction fails its condition and that person is told the session is
  full.
- **Same person again:** the marker exists; nothing is written; the existing registration's confirmation
  is sent again. ~~The reply does not reveal whether the address was already registered.~~ **Changed by the
  author 2026-12-17 (§24.8):** the reply carries no id and no credential and the page says "Check your inbox".
- **Giving a seat back** is the mirror transaction: marker deleted, lead archived, count reduced.
- **The confirmation email is outside the transaction**, as it must be. The lead records when it was
  accepted by SES; the sweep re-sends a confirmation that never was.

**The server validates the session** before the transaction: the id is a materialized sitting of this
event, or is produced by the event's current rule and is in the future, or is running and inside the
late-join cutoff (now enforced by the server). Anything else is refused, including invented ids and ids
belonging to another event or tenant.

**The event document gains a revision check.** Saves from the editor and the builder are conditional on
the revision they loaded; a stale save is refused with "this changed elsewhere, reload". Seat counts no
longer live on the document, so nothing a save does can touch them.

### 5.6 Reminders that can be recovered

*Amended 2026-12-16 (§21.8 item 2, built in P3A, §22).* The sweep runs **per mode**: the audience is the
registrants who recorded that mode, the delivery state lives on that mode's session record, and the access
link is signed for that mode. The single mark on the shared event is retired (an old mark still means
"sent"). The lease and attempt records this section goes on to describe are P3B, and are kept on the
mode's session record, never on the shared event.

*(The guarantee is restated in §14.5.)*

A reminder is not "claimed then hoped for". Per session and reminder:

```
reminders.<24h|1h>: { state: pending | sending | sent | failed, lease_until, attempts }
```

1. A sweep takes the reminder with a conditional write: `pending`, or `sending` with an expired lease.
   It sets `sending` and a 10-minute lease.
2. It sends recipient by recipient. After SES accepts each message it marks **that lead** as sent for
   that reminder.
3. When every recipient is marked it sets `sent`.
4. If the function dies, the lease expires and the next sweep resumes, **skipping recipients already
   marked**. After three attempts, or once the session has started, the state becomes `failed` and the
   management screen says which reminder did not go to how many people.

**What this guarantees, and what it does not.** No reminder is lost to a crash. A recipient may get a
duplicate only if the function died between SES accepting their message and the mark being written: at
most one message, to one person, per crash. That is at-least-once delivery. Exactly-once is not claimed,
because SES acceptance and our mark are two systems and cannot be made one write; nor is delivery to the
inbox claimed, only acceptance by SES.

### 5.7 Cancelling a session

An action, not an edit, available for a session that has **not started** (a running session cannot be
cancelled). In order, each step safe to repeat:

1. the sitting becomes `cancelled` (conditional); registration and checkout refuse it from this moment;
2. **open Checkout Sessions tied to it are expired** through Stripe's expire call. They are known because
   every registrant checkout records its session id on the lead (§6.2). Before a session starts these
   can only be post-registration checkouts. A session Stripe reports as already complete is left alone;
3. registrants get the existing cancellation mail **and a calendar cancellation** (same UID,
   `METHOD:CANCEL`, new in `ics.py`), delivered with the recoverable mechanism of §5.6;
4. the page is re-rendered.

**Completed orders are never altered.** No refund is issued automatically. The confirmation dialog tells
the tenant how many registrants had already bought something for this session, and the management screen
lists those orders so the tenant can decide.

Removing a hand-added session that has registrants becomes this action instead of a silent orphaning.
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
`attend_token`, the credential the room already holds and the server already checks. No second credential
is invented. On this path they travel in the request body, never in the query string (§10.5).

Checkout, for a registrant request, establishes all of the following or refuses:

1. the lead exists under this tenant and the token matches (constant-time);
2. the lead was created in the same mode (test or live) as this request;
3. the lead is registered for this event and this session, and has not given the seat back;
4. the session is real (§5.5), not cancelled, and has `terms`;
5. the offer being bought is the one in the session's `terms`;
6. offer and product are loaded under the same tenant and mode, as today;
7. **the price is chosen by the server from its own clock and the frozen terms**: inside
   `[appears_at, flash_ends)` of a running session, the frozen flash price; otherwise the frozen regular
   price. A price id from the browser is ignored on this path.

Because the room offer itself lists only the `standard` context, the flash price is reachable **only**
through this check. Attribution identifiers still authorize nothing. The post-registration purchase uses
the same path with checks 1–3 and 6, and charges the registration offer's `post_registration` item.

**Claimed the flash price too late:** no session is created. The answer is "this offer has ended", and
the room shows the regular price with its button. The price is never raised silently.

**Price lock.** A session created inside the window is given `expires_at` 30 minutes ahead: Stripe's
documented minimum. P0 creates a test-mode session on our pinned API version (`2024-06-20`) to confirm
that the value is accepted and that the session does stop being payable; if the version behaves
differently the lock length is brought back for decision before P2. There is no grace period after
`flash_ends`.

**Every registrant checkout records its Stripe session id on the lead**, with its source and price basis.
That is what lets a cancellation expire what is still open (§5.7), and it is the server-side record of a
click (§9.3).

**Page flash sales** get the same server rule: the flash price only while the page's own flash window is
open by the server's clock. Outside it the answer is "this offer has ended" (approved, §12.1-2).

### 6.3 Attribution and not asking twice

Stripe metadata and, promoted by the webhook, `order.attribution` gain:

```
offer_source: post_registration | webinar_room | webinar_replay
price_basis:  flash | regular
lead_id, event_id, occurrence_id
```

`offer_source` is set by the server: `webinar_room` while the session runs, `webinar_replay` after it. A
purchase made right after registering is `post_registration` and is never counted as the presentation's.

On payment the webhook records the purchase on the lead (through the leads domain). The room's state
reply (§7.1) then says what this registrant has bought, and the card for a product already bought is
replaced by a thank-you. A declined post-registration offer is not shown again in the room: the room only
ever shows the room offer.

## 7. The public page, the room and the horizon

### 7.1 What the page holds and what the server gives

**The public page is always a registration page.** It lists the next `sessions_shown` sessions. When one
is running and the late-join cutoff allows, it adds **Join now**, which registers for that session and
goes straight to the room. This applies to existing automated webinars too; live-delivery events are
untouched.

**The page no longer contains the recording's address** (§1-19). It holds session times and nothing that
needs protecting. On entering the room, and with each beacon, the room presents its `lead_id` and token
to the existing registrant endpoint, which validates them and answers with the **room state**: for a
frozen session, the recording address and the frozen offer terms; what this registrant has bought; and
nothing playable before the session starts or after the replay window closes. An unregistered visitor
has no token and gets nothing. The limit of this is stated in §10.5.

### 7.2 Horizon

A render bakes session start times 30 days ahead, extended (to 90 days at most) until it holds enough to
fill `sessions_shown`. It also bakes booked sessions that are off the current rule, marked closed, so
their registrants' room links keep working. Full and cancelled sessions are left out of the picker.

The 15-minute sweep re-renders a page when fewer than 7 days of its horizon remain. One request per page
per roughly three weeks, so no needless S3 writes or invalidations. **Nothing left to offer** (rule
ended, all full or cancelled): the existing "tell me about the next one" form.

### 7.3 Republishing safely, and knowing when it fails

Two different races, two different answers.

**The document race** (§1-12): a re-render must not write a page document over a tenant's change. The
sweep and the event-save republish stop re-putting the page. They make one narrow conditional update
(`republish_requested_at`, only if the page is still `published`).

**The artifact race** *(the guard described in this paragraph is replaced by §14.6)*: a render already running must not write old HTML after the tenant has edited or
unpublished. Ordering in the stream prevents this today (§1-20), but nothing in the code says so and
other writers do not pass through the stream. The render therefore gains an explicit guard: immediately
before writing or deleting an artifact it reads the page with a consistent read, and **does nothing if
the stored page is newer than the image it rendered from, or is no longer published**. The newer change
has its own stream record and produces the right artifact. A test holds each case: edit during render,
unpublish during render, archive during render.

**Verification and recovery.** The render stamps the baked horizon on the artifact; the next sweep
confirms it. A request unconfirmed after three sweeps is retried and counted as a failure.

**Alerting (mandatory).** Two metrics, emitted as structured log lines so they need no metric-filter
resources: *a render was dropped permanently* and *a page's horizon could not be renewed*. A CloudWatch
alarm on each notifies one SNS topic. The management-screen notice and its manual **Republish** action
remain, because the tenant can act on their own page sooner than an operator can.

## 8. The Webinar Builder

A guided layer over the existing screens. It owns no data of its own; every document it produces is the
same document the native editor produces, saved through the same endpoint. The manual route stays
exactly as it is.

### 8.1 Entry and steps

"+ Create Event" opens a chooser: **Live Event**, **Automated Webinar**, **Advanced Setup** (today's
editor). Automated Webinar opens the builder.

| Step | Collects | Produces |
|---|---|---|
| 1 Details | title, description, cover image, goal (sell / educate) | the Event (draft), saved on leaving the step |
| 2 Recording and schedule | upload or link, length, schedule mode and rule, time zone, late-join cutoff, bounds, replay; **shows the next five sessions** | the draft, updated |
| 3 Registration | name and email (phone only if lead capture supports it: P0), seat limit, sessions shown, button label; confirmation and reminders described, not configured | the Registration Product, with no visit to the product wizard |
| 4 Sales | after registering: off / existing product / new product, **its optional offer image and button text** (below). In the webinar: off / existing / new, reveal position, label, clock on or off and its length, a preview of the card. Prices shown, never edited | the product(s), the Room Offer |
| 5 Landing page | preset, Site, slug | the Registration Offer, the Page (draft), its Site route |
| 6 Review | everything, in words; **New** and **Existing** marked on every resource | Create as draft → preview → publish |

Goal "educate" hides step 4's sales by default. A webinar with neither, either or both offers is valid.

**The after-registration offer's image (added 2026-12-17, with the P4 enhancement of §24.7).** Step 4's
after-registration card has, under the product: **Offer image (Optional)**, one image slot ("Select or
upload an image"), a **Use existing product image** button, the note "Leave empty to display a text-only
offer.", and the button text.

- The slot, the button and Remove map onto the one stored setting the native Offers editor already writes,
  `offer.presentation.post_registration = { image: "none" | "product" | "custom", image_url }` on the
  **Registration Offer**. The builder adds no field of its own and saves through the offer endpoint.
- Empty slot = `none` (text-only). "Use existing product image" = `product`: it follows the product, it is
  not a copy. An uploaded or selected image = `custom`, uploaded through the shared image field
  (`ImageUploadField`, the same upload and crop every other editor uses).
- **A webinar the builder creates starts with the slot empty**, as the card says. An offer with no stored
  setting keeps meaning `product`, so offers saved before the setting are unchanged; the builder therefore
  always writes the setting explicitly.
- A product with no image offers no "Use existing product image" button.
- The button text is the page element's `claim_label`, as today.
- Step 4's preview and step 6's review show the offer as the public page will: name, description, image
  (when there is one), price.

A flash price that does not exist yet is added in the product's own pricing card, opened from step 4, with
the note that the price belongs to the product and applies wherever that product's flash price is used.

### 8.2 Orchestration and persistence

**The draft exists from step 1.** The Event has `status: draft | active` (absent = active). A draft event
needs only a title; everything else is validated when it is activated. Leaving step 1 saves the draft,
and every later step saves on leaving it, so a webinar can be resumed from any step. A draft event is
ignored by registration, reminders and publishing. Unfinished answers and the ledger live in
`event.builder`:

```
builder: {
  step,
  pending: { ...answers not yet turned into documents... },
  run: { run_id, lease_until },
  resources: {
    registration_product: { id, origin: "created" | "selected", done },
    post_registration_product, room_product, registration_offer, room_offer, page, site_route
  }
}
```

**Creation is sequenced by the dashboard over the existing endpoints**, bottom-up: products → offers →
event → page → Site route.

- **Ids are minted first and saved in the ledger before anything is created**, so repeating a step
  rewrites the same Junior Bay document.
- **Each step is marked done only after its endpoint answers.** A failure stops the run, names the step,
  and leaves a Retry that resumes from it.

**Two tabs, stale ledgers.** Every ledger write is a conditional save on the event's revision (§5.5); a
tab holding an old copy is refused and told to reload. A creation run first takes `run` with a short
lease, conditionally; a second tab sees a run in progress and waits or offers to take over once the lease
has expired. A step's "done" is written with the same condition.

**Stripe cannot duplicate** (§1-17), which re-saving the same id does not by itself guarantee:

- product creation in Stripe is sent with a stable idempotency key built from tenant, mode and product
  id; each price creation with a key built from the price id and its amount, currency and interval. A
  retry inside Stripe's idempotency window returns the original object;
- beyond that window, or after an ambiguous failure (a timeout where Stripe may have succeeded), sync
  **reconciles before creating**: it looks for an existing Stripe product or price carrying our id in
  its metadata and adopts it. Products gain that metadata; prices already carry it;
- a product has one sync in flight at a time (a conditional mark on the product). The builder does not
  request the dashboard's second sync;
- this is a fix to the product sync itself, so the Products screen gets it too.

**Publishing and activating are two writes, ordered so that neither half-state is harmful.**

1. The event is made `active` (refused unless the readiness checklist of §9.2 passes).
2. The page is published.

If step 2 fails, the event is active and no page is live: nothing public points at it, the management
screen shows "page not published" and Publish repeats step 2. The reverse order would leave a live page
whose registrations are refused, so it is never used. Unpublishing reverses the order: page first, then
event to draft, and only if it has no future booked sessions. "Published" on the management screen is
always derived from the two documents, never stored.

**The ledger is not a copy of configuration.** After creation `pending` is deleted. `resources` only
records ids and who made them. Reopening the builder reads the real documents through the relationships
in §4, so a change made in a native editor is simply what the builder shows. If a relationship is gone (a
product deleted, an offer no longer containing it, the page pointed elsewhere) the builder names it and
offers to pick or recreate; it never repairs silently.

**Deleting a webinar** removes the event. For each ledger resource it deletes only those with origin
`created` **and** no other reference (no other offer holding the product, no other page on the offer);
everything else is listed as kept. Drafts untouched for 30 days are flagged on the Events list for the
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

## 9. Management, readiness and analytics

### 9.1 Management screen

Opening an automated webinar from the Events list shows: title and status; rows for recording and
schedule, registration, post-registration offer, in-webinar offer and its clock, landing page; each row
opens the builder step or the native editor. Below: upcoming and booked sessions with registered/limit
and a Cancel action; Preview page; Edit webinar; Performance. Problems the tenant can act on appear here
and only here.

### 9.2 Readiness checklist

One pure function in the events domain, `webinar_readiness`, answers "can this be published, and if not,
why". The management screen shows its result as a checklist; **the server enforces the same function**
when an event is activated and when a page showing an automated webinar is published. A page cannot be
published around it from the Landing Pages screen.

| Check | Fails when |
|---|---|
| Recording | none; not a playable file; no length |
| Sessions | no future session open for registration |
| Schedule | breaks a rule of §5.1 |
| Registration product | missing, archived, or not pointing at this event |
| Registration offer | missing, inactive, or without that product |
| Page | no page built on the registration offer; no Site route |
| Post-registration item, if enabled | product missing or archived; no `post_registration` price |
| Room offer, if enabled | offer or product missing or archived; reveal position outside the recording |
| Clock, if enabled | no flash price; flash price not below the regular price; window ends after the session |
| Mode | a referenced offer or product does not exist in the mode being published |

### 9.3 The funnel and its integrity

| Stage | Counted when | Once per |
|---|---|---|
| Registered | the seat transaction succeeds | person per session |
| Attended scheduled session | a watch beacon while the session runs, from a room whose recording has really played for 5 seconds (§18.2) | registrant |
| Reached the pitch | `furthest_position` ≥ the reveal position | registrant |
| Saw the offer | the room reports the card on screen | registrant |
| Clicked | checkout accepts a registrant request (server-side) | registrant |
| Opened the replay page | the room's first accepted request in the replay window | registrant |
| Watched the replay | 5 seconds of the replay really played (§18.2). Opening the page is not watching it | registrant |
| Purchases | a paid order. History: a refund never takes it back out (§18.3) | order |
| Refunded purchases | an order refunded in full | order |
| Buyers | a registrant's first purchase, per source. History | registrant |
| Refunded buyers | a buyer with no purchase left that is not fully refunded; goes back down if they buy again | registrant |

Attendance does not imply the pitch; they are separate stages because the beacon reports position.
Position comes from the browser at 30-second resolution: good enough for a funnel, never used to
authorize anything.

**Each count is one transaction.** A registrant's first transition writes the flag on the lead and adds
to the sitting's counter in a single `TransactWriteItems`; the flag is the condition, so a repeat adds
nothing.

**Orders and refunds are safe against webhook retries.** Each order gets one small record under its
sitting holding what has been counted for it (amount paid, amount refunded). The webhook's transaction
is conditional on that record: a redelivered payment event finds the record and adds nothing; a refund
adds only the difference between Stripe's refunded total and the recorded one, so retries and partial
refunds converge on the right figure. Buyers are counted through a per-registrant, per-source record in
the same way.

**Counters can always be rebuilt.** Lead flags and order records are the facts; counters are a cache of
them. A recount per session recomputes from the facts and reports any difference. It runs on demand from
the management screen and in the P7 readiness check.

**Reported, each with its own denominator:**

| Figure | Definition |
|---|---|
| Registration rate | registered ÷ unique visitors of the page |
| Attendance rate | attended the scheduled session ÷ registered |
| Pitch reach | reached the pitch ÷ attended the scheduled session |
| **Session conversion** | buyers with source `webinar_room` ÷ attended the scheduled session |
| **Replay conversion** | buyers with source `webinar_replay` ÷ watched the replay |
| Post-registration take-up | buyers with source `post_registration` ÷ registered |
| Revenue | paid − refunded, by source and by flash or regular price |
| Net purchases, net buyers | purchases − refunded purchases; buyers − refunded buyers. Derived on read, never stored (§18.3) |

Purchases and buyers are shown side by side and never summed into each other. All figures exist per
session and, summed, per event; test and live are separate.

## 10. Backend, infrastructure and security

### 10.1 Domain code

`src/stripe_link/domain/`: `event_schedule.py` (rules, DST, validation, new); `events.py` (offer window,
draft status, session validity, readiness, revision); a sitting repository behind a `SittingStore`
protocol (seat transaction, terms, reminder leases, counters, order records; tests use an in-memory
fake); `leads.py` (marker, purchases, flags, checkout sessions, room state); a registrant-checkout
authorizer used by `handlers/checkout.py`; `ics.py` (cancel, update); `event_pages.py` (narrow republish,
horizon); the render guard in publishing; `documents.py` (`validate_event`, the `post_registration`
stage); product sync (idempotency keys, reconciliation). Handlers stay thin.

### 10.2 Tables, functions, routes

- **Tables:** none added. Sittings and their order records live in the events table; registration
  markers in the leads table. No new index: `GSI2` gains a second key shape, not a second index.
- **Functions:** none added.
- **Routes** (metadata on `EventsFunction`; bytes, not resources): list an event's sittings with their
  counters; cancel a sitting; preview the sessions a rule produces; readiness.

### 10.3 Permissions

Checkout reads events and leads and writes the lead's checkout record through the leads repository; the
webhook writes sitting counters and lead purchases through their owners' repositories; the leads function
gets the cross-table transaction; the sweep gets the narrow page update, the lead marks and SES as today;
the events function gets the leads write it already attempts (§1-7) and Stripe's expire call for
cancellations.

### 10.4 Capacity

Last deployed measurement: app 615,935 bytes / 320 resources; data 47,566 / 47; both Normal.

| | Bytes (estimate) | Resources |
|---|---|---|
| Routes, permissions, environment | +6 to +10 KB | 0 |
| Alerting: 2 alarms, 1 topic, 1 subscription | +1.5 to +2.5 KB | **+4** |
| Data stack | 0 | 0 |

About 324 resources and under 630 KB: Normal on both limits. These are estimates. Each phase runs
`scripts/capacity_report.py --local` before its deploy and records the measurement in
`plans/CAPACITY_FORECAST.md`; the alarms land in P3 with the horizon they watch.

### 10.5 Security review

| Area | Today | In this plan | What remains |
|---|---|---|---|
| **Playback before registration** | The player is hidden by script; the recording's address is in the page | The address is removed from the page and disclosed only to a validated registrant, only while their session or its replay is open | The file is public: a registrant can pass its address on, and it works without a token. Closing that needs signed URLs in the media service (§12.2-A) |
| **Registrant token** | In the email link's query string; long-lived; one per registration | The room removes it from the address bar on arrival and keeps it for the tab; the page sends no referrer; checkout and room calls carry it in the body; it stops working when the replay window closes or the seat is given back | Anyone holding the email holds the link. That is the nature of a magic link and is unchanged |
| **Checkout authorization** | Identifiers copied, never checked | §6.2: token, mode, registration, session, frozen terms, server-chosen price | — |
| **Tenant isolation** | Every load is by `(tenant, id)` | Unchanged, plus the cross-tenant and cross-event refusals of §5.5 and §6.2, each with a test | — |
| **Test / live** | Leads and events are not split by mode; a test registration takes a real seat | Sittings, markers, counters and the registrant index carry the mode; a lead can only buy in the mode it was created in | Events themselves stay shared across modes, as today |
| **Enumeration** | — | ~~Registration never reveals whether an address is already registered~~ (no longer true for a recorded webinar: the duplicate reply differs, §24.8-2; the author accepted this as a documented limitation, Option A, §24.10; abuse protection is a mandatory P7 item); refusals do not distinguish "wrong token" from "no such registration" | — |

## 11. Phases and acceptance

Every phase ends with: the full suite green, measured capacity recorded, a DEV deploy, and a check in a
real browser. No phase deploys to production.

**How the phases depend on each other.** Two dependencies in revision 2 were circular and are resolved
here:

- *P1 counts things per session, but sessions were only stored from P3.* The Sitting record and its store
  are introduced in **P1**, holding terms and counters for today's hand-added sessions. P3 extends the
  same record with seats, reminders and lifecycle. Nothing is built twice.
- *Cancellation arrives in P3, its screen in P6.* **P3 ships a sessions list with Cancel inside the
  existing Events editor.** P6's management screen reuses that component.

**P0 — Verify and design (no product code).**
Reproduce on DEV the items marked "read, not run" (§1-7, §1-10, §1-20). Confirm on the pinned Stripe
version: the 30-minute expiry, the expire call on an open session, and idempotent product and price
creation. Confirm which lead-capture fields exist (phone). Finalize the builder's screens.
*Done when:* each §1 item is marked reproduced or withdrawn; the Stripe behaviours are recorded with
their evidence; §12.2 is answered; screen designs are approved.

**P1 — The room offer at the regular price, and a working post-registration offer.**
The Sitting record and store (terms, counters, order records); terms frozen by the sweep; the room state
reply, with the recording's address out of the page; `room_offer` on the event and in the Events editor;
the card and its synchronized reveal; the registrant-checkout authorizer; the `post_registration` stage
validated, saved and charged; attribution on the order; purchases on the lead; counters with their
transactions.
*Accept:* a registrant buys from the room and the order carries `webinar_room`/`regular`; a request with
a wrong token, another session, another event, another tenant's offer or product, the other mode, or an
offer not in the session's terms is refused; the published page's source contains no recording address
and the room state gives none without a valid token; editing the product's price, archiving the product
and editing the offer during a running session change neither the card nor the charge; a
post-registration purchase completes and is attributed `post_registration`; a registrant who bought no
longer sees the card; a redelivered payment webhook and a redelivered refund webhook leave counters
unchanged; a recount matches.

**P2 — The clock.**
The derived window; flash price and countdown from frozen terms; server-side price choice; the lock;
"this offer has ended"; replay at the regular price; the server rule for page flash sales.
*Accept:* checkout one second before the end gets the flash price and one second after gets "ended", by
the server's clock with the browser's set wrong; refresh and late arrival show the remaining time; an
abandoned flash checkout cannot be paid after its lock; replay and ended screens sell at the regular
price; the flash price id sent to ordinary checkout for the room offer is refused; an existing page flash
sale sells at the flash price inside its window and answers "ended" outside it.

**P3 — in two stages (author, 2026-12-16).**
*Entry condition (§20.11):* met. The investigation is §21, accepted by the author 2026-12-16.

**P3A — Mode isolation foundation** (report §22). One short code belongs to one tenant, one page and one
mode; routes are registered and removed only after ownership is verified; the viewer never assumes live;
a session is booked only in a mode that uses it, frozen atomically with a first registration inside the
freeze window; reminders, seats and cancellation notices are per mode; a registration with no recorded
mode is reported and excluded from automated actions. Events stay shared across modes.
*Accept:* the tests of §21.7 and §22.2; DEV migration of the shared codes; ordinary commerce pages and
webinar pages verified; measured infrastructure impact. **Stop at P3A acceptance.**

**P3B — Recurring sessions and the remaining P3 functionality.** Authorized 2026-12-16 (§22.14). **CLOSED 2026-12-17 (§23.26); P3 is closed.** Everything
below is P3B, with the thirteen mandatory items and the additions of §22.14.
The rule and its pure function; the three-write registration transaction and scoped keys; reconciliation
of existing sessions; recoverable reminders; event revision check; schedule revisions; cancellation with
calendar update and expiry of open checkouts; server-side late join; the always-a-registration public
page; the horizon, the narrow republish, the render guard, the alarms; schedule controls and the sessions
list with Cancel in the Events editor.
*Accept:* 25 registrants keep their session, links, reminders and calendar entries after the rule
changes, and that session takes no new sign-ups; two simultaneous requests for the last seat yield one
seat and one registration; a transaction made to fail part-way leaves no seat, no marker and no lead; the
same email twice holds one seat; two events and two tenants with a session at the same instant never see
each other's registrants; reconciliation on a session whose stored count is wrong reports it and seeds
the true count; a sweep killed after claiming a reminder, and one killed half-way through its recipients,
are both completed by the next sweep with no recipient skipped; cancelling a booked session mails and
un-calendars its registrants, expires an open checkout, leaves a completed order untouched and refuses
registration and checkout; a recording-length change asks for confirmation and sends calendar updates;
spring and fall transitions produce the sessions §5.1 says; overlapping rules are refused; an invented or
past session id is refused; a stale editor save is refused and loses no count; edit, unpublish and
archive during a render each leave the right artifact; a tenant's unpublish racing the sweep stays
unpublished; a forced render failure raises the alarm on DEV; a sparse schedule still shows the
configured number of sessions.

**P4 — The whole journey.**
Register → optional post-registration purchase → confirmation, calendar entry, reminders → room from the
email link (never returning to the public page) → synchronized playback → offer, clock, checkout,
payment, fulfilment → replay → attribution. Fix what it turns up.
*Accept:* one scripted DEV run in each of: no offers, post-registration only, room only, both; every
order carries the right source; nothing buyer-facing uses an internal sales term.

**P5 — The Webinar Builder.**
Chooser; six steps; `ProductWizard` extraction; automatic registration product, offers, page and Site
route; draft from step 1; ledger, run lease, sequencing, retry; Stripe idempotency and reconciliation in
product sync; review; publish in the safe order; reopen and edit.
*Accept:* a webinar is created with neither, either and both offers, with new and with existing products;
a draft saved on leaving **each** of the six steps resumes there after a reload; a failure forced at each
creation step leaves no duplicate document and resumes from that step; a Stripe call made to time out
after succeeding, then retried, leaves one Stripe product and one price per price; two tabs cannot both
run creation, and a stale tab's save is refused; with page publish forced to fail after activation, and
with activation forced to fail, the public sees no broken state and Publish completes it; nothing is
published by creation; a product edited natively shows its new values in the builder; a deleted product
is reported, not silently replaced; the after-registration offer image set in step 4 (none, the product's,
custom) is what the public page shows and what the Offers editor reads back; deleting the webinar keeps every shared resource; the Products
screen's own create flow is unchanged.

**P6 — Management and analytics.**
The management screen; readiness checklist (shown; its enforcement ships in P5 with publishing); links
to native editors; funnel, buyers, purchases and revenue by event and by session.
*Accept:* each readiness failure in §9.2 blocks publishing and names its fix; the screen's numbers equal
a recount for a scripted run; purchases and buyers differ when one registrant buys twice; session and
replay conversion use their own denominators; a refund moves revenue and purchases once however often
the webhook is redelivered; a post-registration sale is absent from session conversion.

**P7 — Production readiness.**
Existing hand-configured events, flash sales, registration funnels and checkout behave as before or as
approved in §12.1; the security review of §10.5 re-run against the built system; cross-tenant and
cross-mode isolation tests; measured capacity; alarms proven to fire; recovery and rollback written down;
the reconciliation dry-run against production-shaped data. AUTO_WEBINAR must pass its own readiness
before anything here is proposed for production.
Carried in from P4 (§24.9): the room's exit from full screen when the offer appears, verified on a
physical phone; every published page with a registration form re-rendered at release, and its script
verified against the deployed replies. **Mandatory (§24.10): registration abuse protection, investigated,
proposed to the author for approval and implemented before release, covering enumeration, artificial seat
exhaustion, repeated confirmation emails and excessive request volume, reusing existing protection
primitives where practical.**
**A decision to take in P7 (§25.21, D1):** the readiness policy for automated webinars newly configured
by hand in the Events editor. Today the checklist is asked only of events that carry `status`, which is
every event the Builder makes; existing hand-made events are deliberately not asked, for backward
compatibility. Whether a hand-made webinar created from P7 onward must pass readiness before its page is
published is the author's to decide then.
**Mandatory (§25.21, author 2026-12-19): server-side Unpublish protection, before release.** The
dashboard's correction is an interim solution for DEV only. The P7 solution must protect against:
unpublishing through the Landing Pages editor; direct API calls; browser closure or network failure
during the operation; concurrent registrations between validation and the state changes; and
inconsistent page and event states. It is a production release requirement, not an optional enhancement.

## 12. Decisions

### 12.1 Approved (author, 2026-12-15)

| # | Decision | As approved |
|---|---|---|
| 1 | Price lock | 30 minutes, **to be verified on the pinned Stripe version in P0** |
| 2 | Existing page Flash Sales get the server-side deadline | Yes, in P2 |
| 3 | Post-registration offer finished in P1 as an item on the registration offer; the room offer is separate | Yes |
| 4 | One schedule mode per event | Yes |
| 5 | The schedule rules of §5.1 | As written |
| 6 | A booked session left behind by a schedule change runs for those registered and is closed to new sign-ups | Yes |
| 7 | Seat counts move to sittings; one registration per email per session | Yes, **seeded from actual registrations, not stored counts** (§5.2) |
| 8 | The public page never plays the recording to an unregistered visitor | Yes, **and the server withholds the address** (§7.1) |
| 9 | Builder creation sequenced by the dashboard, ledger on the event | Yes, **with Stripe idempotency, run lease and revision checks** (§8.2) |
| 10 | Events gain `status: draft / active` | Yes |
| 11 | Publishing-failure alerting | **Mandatory:** CloudWatch alarms, plus the notice and Republish (§7.3) |
| 12 | Recording replacement changes booked sessions' end | Yes, **with explicit confirmation and calendar updates; never a frozen session** (§5.4) |
| 13 | Deleting an event is refused while it has future booked sessions | Yes |
| 14 | "Attended" = first accepted beacon while the session runs | Yes |

### 12.2 New in revision 3 — all approved (author, 2026-12-15)

A is accepted as a documented limitation, with private media delivery recorded in `plans/TODO.md` as a
separate platform enhancement. B–F are approved as recommended. New decisions from P0 are in §14.13.

| # | Decision | Recommendation (approved) |
|---|---|---|
| A | **The recording file stays public.** The server withholds its address from everyone but validated registrants, but a registrant who shares the address shares the video. Signed, expiring URLs would close this and need new infrastructure in the media service | **Accept for this plan**, and record signed URLs as a separate proposal for the media service. Say if you want it brought in |
| B | **Terms freeze 30 minutes before a booked session starts** and stay frozen through its replay window (§5.4). A correction made inside that half hour does not reach that session | **Yes** |
| C | **A running session cannot be cancelled** (§5.7) | **Yes** |
| D | **Test and live get separate seats and counters** (§5.2). Existing test registrations stop counting against real seats | **Yes** |
| E | **Product sync gains idempotency keys and reconciliation for every product**, not only those the builder creates (§8.2) | **Yes**; it is an existing defect |
| F | **The reconciliation of existing sessions** runs on DEV in P3; its production run is authorized separately, with its dry-run report | **Yes** |

## 13. Deferred

Just-in-time sessions; several timed offers in one webinar; different offers per session; simulated chat;
follow-up campaigns; AI-generated content; commerce in live (Zoom/Meet) events; A/B testing; a separate
webinar service; guided builders for other workflows. Nothing above blocks them.

## 14. P0: findings, evidence and resolved contracts (2026-12-15)

P0 was authorized on 2026-12-15 with ten technical contracts to resolve. It produced no product code. What
it touched: read-only inspection of the code and of DEV; one test-mode Stripe probe on the DEV tenant's
connected account (two probe products, one price, four unpaid Checkout Sessions, all archived or expired
by the probe itself; script and output in the session scratchpad); and the design sheet in
`plans/mockups/`.

**Where this section and §5–§10 differ, this section governs.** Three things in revision 3 were wrong or
incomplete and are corrected here; each is marked **CHANGED** and listed again in §14.13 for acceptance.

### 14.1 Evidence

| Claim | How it was checked | Result |
|---|---|---|
| §1-7 events function cannot write the leads table | `iam simulate-principal-policy` on the deployed DEV role | `PutItem` **implicitDeny**; `GetItem`, `Query` allowed. **Reproduced** |
| §1-10 post-registration offer cannot be saved | Called the real validator | "purchase opportunity stage must be one of: checkout, landing, post_purchase". **Reproduced** |
| §1-10 … or bought | Called the real `resolve_offer` with the request the claim link sends | **Reproduced, and worse than stated:** with the add-on as a post-registration item, checkout charges only the free registration product. With it as a second landing item, the page advertises the $27 price and checkout charges the **$147** standard price, because a selected price is ignored unless the item lists selectable prices. A silent price increase exists in this path today |
| §1-17 two syncs, no key | Read `product_sync.py`, `products.py`, `stores/products.js` | **Confirmed by reading.** Server fires an async sync on every save; the dashboard requests a second; neither passes an idempotency key; no lock |
| §1-20 render order is safe | Deployed mapping: batch 10, parallelization 1, partial-failure reporting | **Withdrawn as stated.** Order holds only while nothing fails. The handler keeps processing later records after an earlier one fails, so an older record can be retried after a newer one succeeded (§14.6) |
| Stripe: 30-minute lock | Probe, API version `2024-06-20` | 25 minutes refused: "must be at least 30 minutes from Checkout Session creation". 30 minutes accepted |
| Stripe: expiring an open session | Probe | Returns `expired`. A second call is refused: only `open` sessions can be expired |
| Stripe: idempotent creation | Probe | Same key and parameters returns the same product, and the same price. Same key with **different** parameters is refused |
| Stripe: caller-chosen product id | Probe | Accepted. A second create with that id is refused: "Product already exists" |
| Stripe: price `lookup_key` | Probe | A second active price with the same key is refused, naming the existing price. Listing by key finds it immediately |
| Stripe: archived price at checkout | Probe | **Refused:** "The price specified is inactive" |
| Stripe: inline price on an archived product | Probe | **Accepted** |
| Phone on registration | Read validator, renderer, dashboard | Backend would accept it; the dashboard never writes it; confirmations and reminders are email only. **Not supported end to end.** Step 3 offers name and email only |
| Media retention | Read the dashboard, upload proxy, media service templates | Nothing in this repository can delete an uploaded file; replacing a recording leaves the old file in place; no lifecycle rule found in the media service's templates |
| Alerting precedent | Listed DEV topics and alarms | The Ads stack already runs 7 alarms into one topic with a confirmed email subscription. The app stack has none |

### 14.2 Session freeze (contract 1)

**The mismatch.** A sweep every 15 minutes that freezes sessions starting within 30 minutes freezes each
one somewhere between 30 and 15 minutes before its start, not at 30. And a sweep can be missed.

**The contract.** *A session's terms never change after the first moment the server discloses them to
anyone, and never after the session starts.* The 30-minute mark is when freezing is attempted, not the
guarantee.

- **Normal path:** the sweep freezes booked sessions starting within 30 minutes.
- **Edits cannot slip under it:** saving an event first freezes, from the *previous* version, every booked
  session of that event starting within 30 minutes, and only then applies the edit.
- **Fallback, on every read that matters:** the room-state reply, checkout, and registration into a
  session inside the window each call "freeze if not frozen" before doing anything else. It is one
  conditional write; the first caller wins and every caller reads the winner. Nothing is disclosed or
  charged from an unfrozen session.
- **Residual, stated:** if the sweep is missed *and* a product's price is edited inside the last 30
  minutes, the session freezes with the edited price. No one has been shown the earlier price, because
  the offer is not disclosed before the session.
- **The tenant sees "Locked" when the session is actually frozen**, not on a clock.
- **Recording.** `terms` holds the recording's address. Nothing can delete an uploaded recording through
  this product, and no expiry was found in the media service, so a frozen address stays valid. P1 adds a
  check that the address answers before freezing, and the readiness checklist does the same at publish.

### 14.3 Checkout authorization matrix (contract 2)

Every row also requires: valid token, same tenant, same mode, registered for this session, seat not given
back. "Refused" always names the reason to the buyer; **no row ever substitutes a higher price for the one
claimed.**

| Situation | Claims the limited-time price | Claims the regular price |
|---|---|---|
| Session not started, or before the reveal | Refused: not available yet | Refused: not available yet |
| Reveal → clock end, session running | **Limited-time price**, session locked 30 minutes | Regular price |
| Clock ended, session running | Refused: "this offer has ended"; room shows the regular price | **Regular price** |
| No clock configured | Refused: no such price | **Regular price** from the reveal |
| Ended screen, replay not open | Refused: ended | **Regular price** |
| Replay open | Refused: ended | **Regular price**, source `webinar_replay` |
| Replay window closed | Refused | Refused: this webinar is no longer available |
| Session cancelled | Refused | Refused |

**Post-registration purchase.** Authorized against the offer the registration itself was made on: the lead
records its offer, and the request must name that offer and its `post_registration` item. The server picks
that item's `post_registration` price; a price from the browser is ignored. Open from registration until
the session starts; refused once it has started or been cancelled. This also removes the silent $27→$147
substitution found in §14.1.

**Transport. CHANGED:** checkout reads only the query string today. The registrant path reads a POST body,
so the token is never in a URL or an access log.

### 14.4 Concurrency (contract 3)

| Race | Resolution |
|---|---|
| Schedule changed while someone registers for a not-yet-booked session | The registration transaction gains a fourth element: a condition that the event's revision is the one the session was validated against. If it fails, validate once more against the new rule; refuse if the session no longer exists |
| Cancellation while a checkout is being created | After creating the Stripe session, checkout records it on the lead in a transaction conditional on the sitting still being `scheduled`. If that fails it expires the session it just made and answers "cancelled". Cancellation marks the sitting first and collects open sessions second, so a session is either seen by the cancellation or refused by its own condition |
| Seat returned twice, including two requests at once | One transaction conditional on the registration marker existing. The second finds no marker, changes nothing, and is answered as success |
| Reconciliation while registrations arrive | There is no "cutover moment". A session is migrated the first time the new code touches it: in one transaction conditional on the sitting not existing, markers and the true count are written from the actual leads. Two racing migrations: one wins, the other re-reads. A registration written by old code during the deploy is picked up because the reconciliation is idempotent and is re-run once after the deploy; it only ever adds what is missing |
| A wizard run that lost its lease keeps going | Before each step the worker renews its lease with a condition on its own run id; losing it stops the run. A run works from the answers frozen into the ledger when it started, with ids minted beforehand, so the single request that may already be in flight writes exactly what the new owner would write. Its "done" mark is refused by the revision condition |

### 14.5 Reminders (contract 4)

**Wording, replacing "at-least-once delivery" in §5.6:** *recoverable delivery attempts with bounded
retries and visible failures.* Delivery itself is not guaranteed and is not claimed.

- A lease carries its owner (the sweep's invocation id). Per-recipient marks and the final `sent` are
  conditional on still owning it.
- The lease is 10 minutes; the function's timeout is 2. A live sweep cannot outlast its own lease.
- Expired lease: the next sweep takes over and skips recipients already marked.
- Bounded: three attempts, or the session starting, ends retries with state `failed`, shown on the
  management screen with the number not reached.
- Tests: a sweep killed after claiming; a sweep killed between two recipients; a second sweep arriving
  while the first holds the lease; a sweep whose lease was taken trying to finish.

### 14.6 Publishing (contract 5) — the guard is CHANGED

**The guard in §7.3 was wrong.** "Do nothing if the stored page is newer or no longer published" would have
blocked every legitimate deletion (after a removal the stored page does not exist; after an unpublish it
is, correctly, not published), would have stopped drafts from getting their preview, and could not decide
"newer" at all: `updated_at` is whole seconds, stamped by the browser, and several server paths re-put a
page with a fresh stamp over older content.

**The corrected contract.** At the start of each stream record, and again immediately before artifacts are
written, the render reads the stored page with a consistent read and compares it with the image it holds
(normalized, keys ignored):

| Stored page is… | Published artifacts | Preview artifacts | Deletions |
|---|---|---|---|
| identical to the image | written | written | performed |
| different from the image | **skipped** (a later record exists and will render) | skipped | performed only if the stored page is absent or not published |
| absent or archived | never written | never written | **always performed** |
| present, not published | never written | written if identical | **always performed** for published artifacts |

Two further changes make order hold under failure, which is where it broke (§14.1):

- **Once a record for a page fails, every later record for that page in the batch is reported failed too**,
  so the retry replays them in order.
- **Suspension is re-checked immediately before writing**, because a takedown does not change the page
  document and the comparison above cannot see it.

**Writers outside the stream.** Three exist: the tenant-suspension action (deletes directly), a manual
whole-bucket cutover script, and the render's own cascade that publishes draft collection members. Every
other feature only re-puts page documents and so passes through the guarded stream. The narrow republish
update of §7.3 stands and is what removes the stale re-put for the paths this plan touches.

**Out of this plan's scope, recorded in `plans/TODO.md`:** unpublishing leaves a page's sale, flash-sale and
funnel artifacts in the bucket and reachable; those paths are never invalidated at the CDN; the cascade can
re-publish a page its tenant deliberately unpublished; restoring a suspended tenant can overwrite a
concurrent edit.

### 14.7 Frozen dependencies (contract 6)

What can be taken away under a running session, and what protects the sale:

| The tenant… | Today | Protection (narrow, no document snapshot) |
|---|---|---|
| deletes the product | Not possible: there is no delete | — |
| archives the product | Checkout refuses it | Registrant checkout for a frozen session prices from `terms`, not from the product's status |
| changes the price | Sync creates a new Stripe price and **archives the old one**; Stripe refuses archived prices | Try the frozen Stripe price; if Stripe answers "inactive", charge the frozen amount as an inline price, which Stripe accepts even on an archived product (probe) |
| archives or deletes the offer | Checkout refuses it | The frozen session needs the offer's id for attribution only; it is not read |
| replaces the recording | The old file stays | `terms` holds the old address |
| — after payment — | The order is built from the Stripe session, not from the product | Nothing needed |
| — digital delivery — | Re-reads the product; an archived product still delivers | Nothing needed |

`terms` is therefore the whole protection, and it is small: recording address and length; offer id;
product id and name; two Stripe price ids with amount and currency; reveal position; clock length; button
label. No product, offer or page document is copied.

**Consequence to accept:** archiving a product does not stop a frozen session from selling it until that
session's replay window closes. The management screen says so on the locked session.

### 14.8 Analytics (contract 7)

- **Counters are per source.** Live: attended, reached pitch, saw offer, clicked. Replay: watched, reached
  pitch, saw offer, clicked. Never mixed.
- **A purchase before the first beacon.** An accepted room checkout proves presence: in the same
  transaction it sets "attended" and "reached pitch" for that source if they are not set. Buyers are
  therefore always a subset of attendees. Post-registration purchases need no attendance; their
  denominator is registrations.
- **Fully refunded.** An order counts as a purchase while it is not fully refunded. A registrant counts as
  a buyer for a source while their net paid for that source is above zero; the record that tracks it
  decrements the buyer count exactly once when it reaches zero, and restores it if a later purchase
  arrives.
- **Visitors.** The page-views store counts a visitor once per page per day, keeps only a lifetime total,
  and is not split by test and live. So the registration rate's denominator is **"page visits (unique per
  day), all time"**, labelled as that, at event level only. It cannot be given per session or per date
  range without changing that store, which this plan does not do.
- **Out of order.** Payment redelivered: the order record's condition makes it a no-op. Refunds use
  Stripe's absolute refunded total, so any order of refund events converges. **A refund that arrives
  before its order is dropped today and never retried** (existing defect, in `TODO.md`); the webinar
  counters read the order's own totals, so they are right whenever the order is.
- **Recount under load.** A recount never overwrites. It computes from the facts, then writes each counter
  conditionally on the value it read; a counter that moved meanwhile is recomputed. It can run while
  registrations and payments arrive.

### 14.9 Stripe synchronization (contract 8)

Contract, from the probe:

- **Products:** created with a caller-chosen Stripe id derived from our product id. A repeat create is
  refused by Stripe with "already exists"; sync then reads and adopts it. This holds forever, not only for
  the 24 hours an idempotency key lives. Existing products keep the Stripe ids they have.
- **Prices:** created with an idempotency key built from the price id **and a hash of the parameters**
  (Stripe refuses a reused key with different parameters), and with a `lookup_key` built the same way. If
  the key has expired, a duplicate is still refused by the `lookup_key`, and listing by that key returns
  the price to adopt at once.
- **One sync at a time:** a conditional lock on the product with a 60-second lease. A second sync that
  finds it held returns the current status and does not call Stripe. The lease expires on its own, so a
  crashed sync cannot block the product.
- **Not yet verified, to settle in P1 before relying on it:** whether an *archived* price still holds its
  `lookup_key` (matters when a price returns to an earlier amount), and what Stripe answers when a
  caller-chosen product id was deleted in Stripe (the test-data reset does this). Fallbacks are a
  generation suffix on both.

**Regression guard for the Products screen:** the dashboard keeps its own sync request, so its status
display behaves as now; the lock turns the duplicate into a no-op. Existing tests for create, price
change, drift check and archive must pass unchanged, plus new ones for: two concurrent first syncs produce
one Stripe product; a timeout after Stripe succeeded, retried, produces one; a lock left by a crash clears.

### 14.10 UI (contract 9)

Design sheet for review: `plans/mockups/webinar_builder.html` (it links the dashboard's own stylesheet, so
what it shows is the product's real type, cards, step rail and buttons) and its rendering
`plans/mockups/webinar_builder.png`. It covers the chooser, the six steps, the review, and the management
screen with its readiness checklist, sessions and performance.

- **Readiness** is a checklist of plain sentences; each failing line says what to do and has a Fix button
  that opens the right step. Publish is disabled until every line is ticked.
- **A frozen session is "Locked"**, with one sentence: its recording, offer and prices can no longer
  change, and edits apply from the next session.
- **A session left behind by a schedule change** is marked "Earlier schedule", with why it still runs.
- **Differences from the reference images:** primary buttons use the dashboard's existing colour; step 5
  offers a look, not a template gallery; phone is absent from step 3 (§14.1).

### 14.11 Operational monitoring (contract 10)

**Not fully satisfiable in P0, and said plainly:** confirming that a subscription receives a notification
needs the topic and alarms to exist, and creating them is infrastructure, which P0 does not build.

What P0 established: the Ads stack on DEV is a working precedent (7 alarms, one topic, a confirmed email
subscription). Production has no such topic, so the webinar alarms need their own.

**The test procedure, to run on DEV when the alarms land in P3:**

1. Confirm the subscription from the confirmation email (a person must click it).
2. `cloudwatch set-alarm-state` on each alarm: proves alarm → topic → inbox without waiting for a failure.
3. Force a real permanent render failure (a page whose document fails validation) and a real horizon
   failure (a page made unrenderable past three sweeps): proves metric → alarm.
4. Record both notifications received, with times, in this section.

### 14.12 Acceptance criteria of P0

| Criterion | State |
|---|---|
| Each "read, not run" item reproduced or withdrawn | Done (§14.1): §1-7 and §1-10 reproduced, §1-17 confirmed by reading, §1-20 withdrawn and replaced by §14.6 |
| Stripe behaviours recorded with evidence | Done (§14.1) |
| Lead-capture fields confirmed | Done: name and email only |
| Builder and management designs ready for review | Done (§14.10) — **awaiting your review** |
| The ten contracts | 1–9 resolved above. 10 resolved as a procedure; its proof waits for P3 |

### 14.13 What needs your acceptance before P1

**Changed from the approved revision 3:**

1. **The render guard (§14.6).** The approved wording was wrong; the corrected table replaces it.
2. **Registrant checkout uses a POST body (§14.3).** Checkout reads only the query string today.
3. **The freeze guarantee is restated (§14.2):** fixed from first disclosure and from the start, attempted
   at 30 minutes, not guaranteed at 30 minutes.

**New decisions:**

| # | Decision | Recommendation |
|---|---|---|
| G | Post-registration price is available from registration until the session starts, then refused | **Yes** |
| H | Archiving a product does not stop a locked session from selling it until its replay closes | **Yes**; it is what locking means |
| I | Registration rate is shown against "page visits (unique per day), all time", at event level only | **Yes**; a better denominator needs a change to the page-views store, outside this plan |
| J | Alerts go to a new topic in the app stack; you confirm the subscription. Which address receives them? | **A new topic.** The address is yours to name |
| K | Fix the dropped refund (a refund arriving before its order) by making the webhook ask Stripe to retry | **Separately**, from `TODO.md`; it is an orders defect, not a webinar one. Say if you want it inside P1 |

## 15. P0 acceptance and its qualifications (author, 2026-12-16)

P0 is approved. The architecture, the six-step builder, the event type chooser, the reusable ProductWizard
and the management screen are approved; no redesign or further planning phase is required. The three
changes of §14.13 are approved. The sanitized probe evidence is kept in
`plans/evidence/webinar_p0_stripe_probe.md`.

**Authorization:** P1 only, on DEV. At its end: implementation report, test results, measured capacity,
real browser screenshots, deviations from this plan, remaining risks. Then stop.

### 15.1 Qualifications, and the phase that must satisfy each

| Qualification | Phase |
|---|---|
| **Locked reflects persisted state.** The indicator is shown from the sitting's stored `terms`, never from a countdown. Tenant-facing wording does not promise a 30-minute freeze | P1 (state), P6 (screen) |
| **Tokens never reach a log.** Request bodies carrying a registrant token are not logged, by us or by the gateway; a test holds it | P1 |
| **Reconciliation and the 100-action limit.** A session with many registrations cannot be migrated in one transaction. A recoverable, chunked migration is to be defined such that a partly migrated session accepts no registration and counts no seat twice | **Before P3** |
| **The last read before the write.** The interval between the render's final consistent read and its artifact write is tested against tenant suspension and the other writers outside the stream; any residual race and its recovery are documented | P3 |
| **Frozen product dependencies.** Before the P1 checkout: which product types the room offer supports, and how frozen terms meet digital delivery, physical fulfilment, shipping, subscriptions, service bookings and tax. A frozen price alone may not deliver what was advertised. No whole-document snapshots; no regression in existing commerce | **P1, before checkout** (§16) |
| **Sync commits need the lease.** A sync result is written only by the worker that still owns the lease. The archived `lookup_key` and deleted-product-id questions are settled before the mechanism is relied on | P5 |
| **The dropped refund** stays a separate Orders enhancement (`plans/TODO.md`), and its resolution is a **production-readiness dependency** of this project | P7 gate |

### 15.2 Decisions G–K

| # | Outcome |
|---|---|
| G | Approved: the post-registration price is available until the session starts |
| H | Approved, subject to the frozen-dependency clarification (§16) |
| I | **Modified.** Show lifetime page visits under an accurate label. **No registration conversion percentage** until a compatible denominator exists. The page-views store is not extended in this project. This replaces "Registration rate" in §9.3 and §14.8 |
| J | Approved: a new SNS topic in the app stack in P3, destination `support@juniorbay.com`. Subscription confirmation and both notification tests are mandatory |
| K | Approved as a separate enhancement, with the production-readiness dependency above |

### 15.3 UI refinements (approved mock-ups stand; these are folded into the frontend phases)

| # | Refinement | Phase |
|---|---|---|
| 1 | Recording shows uploading, processing, ready, failed. A draft can be saved while processing; publishing waits for ready | P5 |
| 2 | Sales step: a compact timeline of the recording, the reveal, the limited-time window and the regular price after it; invalid timings marked on it | P5 (and the Events editor's room-offer fields in P1/P2 use the same validation) |
| 3 | Review keeps per-resource progress, New/Existing, recoverable failures and Retry. Nothing publishes automatically | P5 |
| 4 | Management: a compact conversion funnel beside the performance summary, on the approved definitions | P6 |
| 5 | Management: upcoming and completed sessions distinguished, in time order, with "View registrants" opening the Leads screen | P6 (P3 for the list in the Events editor) |
| 6 | Cancellation buttons less dominant; explicit confirmation kept | P3, P6 |
| 7 | Wording never implies a live presenter: "attended the session", "watched as scheduled", not "attended live" | all; replaces "Attended live" in §9.3 and the mock-up |
| 8 | Readiness, pricing, draft/published and performance come from server state; test and live data are visibly distinct | P5, P6 |


## 16. What a webinar may sell, and what frozen terms do and do not protect (P1, before checkout)

Resolves the frozen-dependency qualification of §15.1 and the condition on decision H. Established from
the checkout pipeline as it is (`handlers/checkout.py`, `domain/pricing.py`, `domain/shipping_scope.py`),
not assumed.

### 16.1 Supported in this deliverable

**The room offer and the post-registration item each sell exactly one product: digital, charged once.**

| Requirement | Why |
|---|---|
| `product_type` is `digital` | see the table below |
| The price is `one_time`, has an amount, and is not a tip jar | the card shows one fixed price and the server chooses it |
| Room offer: an ordinary active offer with **one** product on the page and no price choice (`selectable_prices`) | the room has one button and no chooser; a tier or a second product would be charged without having been shown |
| Room offer price context: `standard`. Post-registration: the product's `post_registration` price | approved model, §6.2 |

Anything else is **refused where it is configured**, with the reason named, and again at freeze: the event
editor will not save a room offer that fails these, and a session whose offer stops meeting them is frozen
with no offer (the room shows no card) rather than with one that cannot be delivered. Nothing is charged
from a configuration the server has not accepted.

### 16.2 Why the others are out, type by type

| Existing primitive | What a frozen price would not carry | Decision |
|---|---|---|
| **Digital delivery** | Nothing. The download is released after payment by re-reading the product, and an archived product still delivers; a product cannot be deleted. What the buyer receives is the product's files **as they are when delivered**, not as they were at freeze: a tenant who replaces a file mid-session changes the delivery. That is today's behaviour for every digital sale and is not altered | **Supported** |
| **Physical goods, shipping** | The price of an order includes postage, quoted from the tenant's live shipping configuration, the destination and the parcel, through a quote step the room does not have. Freezing the item price would freeze neither the postage nor stock nor the address rules | **Not supported.** Refused at configuration |
| **Subscriptions** | A session in subscription mode, trial and renewal terms, and the renewal pipeline that mirrors metadata onto the subscription. "Regular price after the clock" has no agreed meaning for a recurring charge | **Not supported.** Refused |
| **Service bookings** | An appointment: availability, a fulfiller, slot locks, booking credits. None of it is in `terms`, and a frozen price for a slot that has gone is not a sale | **Not supported.** Services cannot be the room offer's item |
| **Tip jar / customer-chosen amount** | There is no price to freeze | **Not supported.** Refused |
| **Order bumps, post-purchase offers on the room offer** | They are read from the live offer at checkout and after payment, so they are not frozen | **Not applied** on the registrant path: the room sells the one product. The same offer keeps them when bought from its own page |
| **Coupons** | — | Not accepted on the registrant path; the price is the server's |
| **Tax** | Nothing to freeze. Stripe automatic tax is a tenant-level switch read at checkout and applies to this path exactly as to every other; the product's tax code travels with its Stripe product | **Unchanged** |
| **Platform fee, payment methods, receipts, the order** | Computed at checkout and after payment by the existing code, from the charge | **Unchanged**: the registrant path calls the same functions |

### 16.3 What `terms` holds, restated against the above

Recording address and length; offer id; product id and name; the price's id, Stripe price id, amount and
currency; reveal position; button label. (P2 adds the limited-time price and the clock.) No document is
copied. The order of trust at checkout is: the frozen Stripe price; if Stripe reports it inactive, the
frozen amount as an inline price on the same product name.

### 16.4 Consequences to accept

- A tenant whose webinar should sell a physical product, a subscription or a booked service cannot do it
  from the room in this deliverable. Each is a separate, later decision with its own design (postage in
  the room; a recurring "regular price"; booking from the room).
- "Frozen" protects the **price, the product's identity and the recording**. It does not version the
  product's downloadable files.

## 17. P1 report: the room sells (built and deployed to DEV, 2026-12-15)

Commits `42f0ed39` and the one after it. Nothing in production was touched.

### 17.1 What was built

| Piece | Where |
|---|---|
| Sittings, frozen terms (first writer wins), phases, registrant verification, the purchase decisions, counters, refunds, recount | `domain/webinar_sales.py` (pure; no SDK) |
| `SittingStore` over the events table, transactional, refusing any key without a Stripe mode | `repositories/sittings.py`, fake in `tests/sitting_fakes.py` |
| `POST /checkout/registrant` (public; proven by the attend token; price from the frozen terms) | `handlers/registrant_checkout.py`, dispatched from `handlers/checkout.py` |
| Paid and refunded webinar orders counted against their session | `handlers/stripe_webhook.py` |
| Sweep freezes sessions before they start; saving an event freezes due sessions from the event as it was, and refuses an offer a room cannot sell | `handlers/event_reminders.py`, `handlers/events.py` |
| Room state from the server on every beat; offer card, reveal, bought state, return note | `handlers/leads.py`, `runtime/webinar_room.py`, `runtime/html.py` |
| Room offer, reveal position and button text on an event | `dashboard/.../Events.vue` |
| A registration offer can hold one paid "After registering" product, and saves it | `dashboard/.../Offers.vue`, `documents.py` (stage enum) |

### 17.2 Tests

Full suite: **11,112 passed, 3 skipped (known), 1 deselected (the known video-gallery route test)**.
New: `test_webinar_sales.py` 44, `test_registrant_checkout.py` 29, `test_webinar_room_state.py` 22,
`test_webinar_sales_webhook.py` 9; additions in `test_events_domain.py` and `test_post_registration_offer.py`.
Two repository guards failed on the first full run and were satisfied rather than relaxed: the new public
route is listed in `PUBLIC_ROUTES` with its reason, and tenant keys are built only in
`repositories/documents.py` (`tenant_shared_pk`).

### 17.3 Capacity (measured)

| | Before | After | Change | Status |
|---|---|---|---|---|
| App stack bytes (deploy's own count) | 627,120 | 631,969 (63.2%) | +4,849 | NORMAL |
| App stack resources | 321 | 321 | 0 | NORMAL |

One route on an existing function, four IAM statements, env vars from the reach analysis. No table, no
function. The webhook role's inline policy was 4,813 of 10,240 bytes before the change.
`plans/CAPACITY_FORECAST.md` carries the row.

### 17.4 Verified on DEV

- **The DynamoDB store against the real tables**, under a synthetic tenant, 23 of 23: a freeze lands on a
  row a counter created first; a second freeze loses and the first terms stand; a redelivered order adds
  nothing; partial, repeated and full refunds converge; a sale whose registration has gone still counts;
  a checkout note leaves `purchases` alone. Rows removed afterwards.
- **The deployed endpoint**: a stranger gets 403 `not_registered`; an incomplete body 400.
- **The deployed event save**: a free offer is refused ("The price must be more than zero."), an offer
  placed at the end is refused, a valid one is saved.
- **A browser on the deployed page, in test mode** (screenshots in `plans/evidence/webinar_p1/`):
  registered, waited in the room, the recording started by itself, the card was absent at 10 seconds and
  present at 70 with the frozen name and $1.45, the button opened a `cs_test_` Checkout for that product
  at that price, and coming back unpaid showed "No payment was taken." After the session the same link
  showed the replay with the offer. Stored afterwards: the sitting frozen with the offer, four funnel
  counters at 1, the checkout noted on the registration, no purchase.
- **The frozen-terms contract, observed**: the 8:00 PM session was already inside its lead time when the
  offer was added, so it stays frozen without one; the session created in the same save carries it.
- **The deployed sweep** froze the running session in the other mode.
- **A paid test order** (the author paid the `cs_test_` session, 2026-12-15). The webhook counted it once:
  one purchase and one buyer for `webinar_room`, $1.45 at the regular price, an order record and a buyer
  record under the sitting, the purchase on the registration with its other attributes intact, and the
  order's attribution carrying the source, price basis, event, session and registration. A recount from
  the records matches the stored counters. The room now answers "bought": the card is gone and the
  registrant reads "You have this. Check your email for your purchase details." (`13_room_bought.jpg`).
  The author received the confirmation email.

### 17.5 Not yet verified

> Superseded by §18 (review of 2026-12-15): the post-registration purchase was walked through on DEV, a
> test-mode page exists, and the refund was attempted and refused by Stripe (§18.3).

- **Refund counting on DEV.** The paid order below has not been refunded.
- **The post-registration purchase in a browser.** DEV has no product with an "After registering" price,
  and the Offers screen change has not been exercised with a real save on DEV.
- The dashboard screenshots were taken on the deployed DEV build with a stubbed session and the real DEV
  documents, because there is no signed-in session to drive it with.

### 17.6 Deviations and assumptions, for confirmation

> Each is reviewed in §18.7. Deviations 7, 11, 14 and 15 are closed.

1. **The sitting key uses `occurrence_id`**, not a zero-padded start time: `SITTING#<mode>#<event>#<occurrence>`.
   Moving a session's time keeps its sitting. Listing a tenant's sittings in time order therefore needs a
   read of the event; nothing in P1 needs that order.
2. **A visitor who has not registered no longer gets the player.** The recording's address left the
   published page; it is given only to a verified registrant while their session runs or its replay is
   open. A stranger sees the upcoming sessions, or that it has ended.
3. **Product types** as §16.
4. **With no replay, the "ended" screen (and its offer) stays for 24 hours**, then closes. Not in the plan.
5. **The registration response now returns the attend token**, so the page that just registered someone
   can let them buy the post-registration product without waiting for the email.
6. **The sweep freezes every due prerecorded session in both modes**, not only "booked" ones, and skips
   sessions that have closed.
7. **The token is still in the email link and so in the address bar.** Removing it after load, and a
   no-referrer policy, are not done.
8. **Other whole-document writers of a registration remain** (`update_lead_status`, downloads). The
   beacon, checkout, the webhook, cancellation and the next-sitting mark are attribute-level now.
9. **`mode` in the checkout request is optional**; it is taken from the registration.
10. **Revenue is counted from `amount_total`**, which includes tax.
11. **The offer's name, price and position reach the registrant's browser when their session starts**, and
    the page reveals the card at the position. Buying before the position is refused by the server, so
    this is a matter of what a curious registrant can read early, not of what they can do.
12. **A request-path freeze does not check that the recording answers**; only the sweep does.
13. **Checkout does not prefill the registrant's email.**
14. **After paying, the buyer lands on the page's public address with the thank-you note, not in the
    room.** The registrant link is deliberately not sent to Stripe as a return address. The purchase
    opens in a new tab, so the room stays open in the first one; the returning tab shows the
    registration page under the note.
15. **`replay_watched` was counted when the replay screen opened**, before "Watch the replay" was
    pressed (seen once in the walkthrough). To check before the counters are shown to a tenant (P6).

### 17.7 Found on the way, and fixed

The Events function marked a registration "told about the next sitting" with a write its role did not
allow. The email went out and the mark was refused, so adding another sitting emailed the same people
again. It now has `UpdateItem` on the leads table and writes the one attribute.

### 17.8 DEV data changed

Event `ev_5XH1Ufyiron`: room offer set; one session added for the walkthrough; the oldest past session
(63 days old, one registration) dropped from the event to stay within the 24-session limit. One test
registration (SES simulator address). Four sitting rows. One open, unpaid `cs_test_` Checkout session.

### 17.9 Remaining risks

- Refund counting is proven by tests and by the store probe, not by a real Stripe refund on DEV.
- The DEV page is published in live mode; the walkthrough ran in test mode by rewriting one attribute in
  the browser. A test-mode published webinar page on DEV would remove that step.
- Qualifications owed by later phases are unchanged: chunked reconciliation before P3, the final-read
  test and the SNS topic in P3, lease ownership in P5, the refund defect before production.


## 18. P1 review of 2026-12-15: confirmation, analytics, refund, and the remaining criteria

The author accepted the paid DEV order as proof of the core workflow (order creation, attribution, buyer
counting, persistent purchased state) and asked for four things before P1 closes. This section records
what was built, what was verified on DEV, what could not be, and the decisions that are the author's.
Nothing in production was touched. P2 has not been started.

Commits `1010a2c3`, `62020a00` and the one after them; three DEV deploys, each **+0 bytes, +0 resources**
(631,969 bytes, 321 resources, NORMAL), because nothing in this review needed infrastructure: no route,
no table, no function, no permission.

### 18.1 Purchase confirmation

**What was wrong.** Checkout returned the buyer to the page's public address with one word on it, and the
page showed the registration form under a sentence of thanks.

**What it is now.** Checkout returns to the same address in a state of its own
(`?purchase=done&via=room|page&session_id={CHECKOUT_SESSION_ID}`). The page hides everything but the
brand and the legal footer before first paint and shows:

- "Thank you for your purchase!", and the payment sentence **only once the order shows the payment**;
- an order summary: each product with its quantity and amount, shipping, discount and tax when they were
  charged, **Total paid**, and the short order reference the receipt carries;
- **View your order**;
- a download link, when the product delivers a file;
- for a purchase from the room: "Your webinar is still open. Return to your original browser tab to
  continue watching the presentation. You may safely close this tab."
- for the purchase made right after registering (same tab): "Your seat is held" and a link to their
  session.

A cancelled checkout gets the same frame saying "No payment was taken."

**Reused, not built.**

| Need | Existing mechanism used |
|---|---|
| The summary | `GET /upsell/session`, the endpoint every post-purchase page already asks by session id, with `view=purchase`: answered from the order before Stripe is called, and carrying no customer details |
| Lines, charges, total | `receipting.model.checkout_payment`, the model the receipt email is built from, through `domain.receipts.confirmation_summary`. The page and the email cannot disagree |
| The file | `_download_delivery`, the purchase-verified `/download` link the thank-you page and the receipt use |
| View your order | `/purchase/manage`, with its existing single-order, expiring token, opening the order **as its receipt** (§18.12; first built to open the refund form, which the author rejected) |

The platform's static thank-you page was **not** used: it is reached through a page's post-checkout
funnel, which a registration page does not have, and it shows no lines and no total.

**View your order, and what proves the buyer.** The link carries the Checkout Session id. For 24 hours
after payment it mints the same one-order token the emailed link carries and redirects to it (the token,
not the session id, ends up in the address). After a day, or for an order that is unpaid, missing or
another tenant's, it shows the ordinary lookup form, which is also what a stranger sees. The session id is
unguessable and exists only in the buyer's browser, but it stays in that browser's history, hence the day.
**Decision for the author:** accept 24 hours, or name another window.

**The registrant's credential is not sent to Stripe.** The return address is the page's address cut at
its `?`, plus the three parameters above. A test holds that nothing identifying the registrant is in
either URL.

**The new tab stays, and the original tab keeps playing.** Checkout still opens in a tab of its own. The
returning tab inherits the room's session storage (it was opened from the room), so it is decided to be
a purchase tab before anything reads who the visitor is, and it never becomes a second room: no player,
no watch beacons.

**Can the original tab update by itself? Yes, with the existing room-state mechanism, and it now does.**
The room already asks the server what to show on every beat, and the answer already says whether this
registrant has bought. Three changes, no new endpoint:

- for 15 minutes after the buy button opens checkout, the room asks every 10 seconds instead of 30;
- coming back to the tab (`visibilitychange`) asks at once;
- the answer replaces the card with "You have this", without a reload and without touching the player.

So the worst case is 10 seconds after the webhook records the order, and in practice it is the moment
the buyer looks at the tab again.

### 18.2 Attendance and replay analytics

**The defect.** `replay_watched` was counted by the first accepted request in the replay window. The
replay screen sends that request when it opens, so opening the page counted as watching (the DEV
walkthrough produced `n_replay_watched: 1` before "Watch the replay" was pressed).

**Corrected at the instrument.**

| Stage | Counted when |
|---|---|
| Opened the replay page (`replay_opened`, new) | the first accepted request in the replay window |
| Watched the replay | **5 seconds of the replay really played** |
| Attended scheduled session | a watch beacon while the session runs **and** 5 seconds really played |
| Reached the pitch | watched (as above) and the position is at or past the reveal |
| Saw the offer | the card was on screen, and not before the offer is on sale |

"Really played" is counted by the player in the room, once a second, only while the recording is running,
not seeking, and its position has moved. Opening, pausing and scrubbing add nothing. The count is sent
on every beat, and a beat is forced the moment it reaches 5.

**The 5-second threshold against the existing attendance beacon.** Verified, and adopted for both:

- The older attendance record (`domain.leads.record_attendance`) already refuses to credit its first
  beacon with any watched time, "or every drive-by visitor would be handed a free chunk of attendance".
  Five seconds of playback is the same rule made measurable.
- The watch beacon is sent only while the scheduled session's recording is running, and the replay's
  requests are marked as questions, so a replay can never write the attendance record. A test holds it.
- The first beat of a session is always a question (the recording's address arrives in its answer), so
  before this change attendance was in practice counted on the next beat, up to 30 seconds later. It is
  now counted at 5 seconds of playback, by the forced beat.
- A page published before this change sends no played count, so it would count nobody as attending.
  Every event page is republished by the event save, and production has no webinar sales yet.

**Wording.** "Attended scheduled session", never "Attended live": `webinar_sales.FLAG_LABELS` holds the
tenant-facing names, and a test refuses any that contains "live". §9.3 is amended.

**No tenant-facing analytics exist yet** (P6), so nothing a tenant has seen is wrong. The counters on the
DEV walkthrough session (`n_replay_watched`, `n_replay_offer_seen` from the first visit) are artefacts of
the old rule and are left as they are; DEV figures are not migrated.

### 18.3 Refund accounting, and the refund that Stripe refused

**Accounting rebuilt so that history is preserved.** Before: a full refund decremented the purchase
count. Now nothing is ever taken out.

| Counter | Meaning | After a full refund |
|---|---|---|
| `n_purchases_<source>` | orders ever paid | unchanged |
| `n_buyers_<source>` | registrants who ever bought | unchanged |
| `paid_<source>_<basis>` | money ever paid | unchanged |
| `refunded_<source>_<basis>` | money refunded | + the difference from what was recorded |
| `n_refunded_purchases_<source>` (new) | orders refunded in full | +1, once |
| `n_refunded_buyers_<source>` (new) | buyers with no purchase left standing | +1, once; −1 if they buy again |

Net purchases, net buyers and net sales are derived on read (`webinar_sales.net_figures`), never stored.
The order record under the sitting carries what has been refunded; the buyer record carries how many
orders the buyer has and how many are fully refunded; the registration keeps every purchase and gains
`refunded_orders`. So "historical buyers" and "buyers with a non-refunded purchase" are two numbers.

**Redelivery.** Two independent guards. The webhook drops an event id it has processed. Below it, the
refund is one transaction conditional on the refunded amount last recorded for that order, and adds only
the difference: the same event, the same refund under a new event id, and partial refunds arriving out of
order all converge, and no counter moves twice.

**Entitlement after a full refund.** The existing policy is `domain.downloads.DOWNLOADABLE_STATUSES`: a
partially refunded order keeps its download, a fully refunded one loses it. The room follows it: a
registrant whose only purchase of the product is fully refunded is shown the offer again and may buy
again; a partial refund leaves "You have this". The confirmation page says "This order has been
refunded" and offers no file.

**Verified.**

- Tests: history preserved; refunded buyers counted once; a buyer with one order left is not a refunded
  buyer; buying again after a refund makes a standing buyer, not a second buyer; a redelivered purchase
  does not count the buyer twice; a buyer record written before the tallies existed (the one real DEV
  buyer) refunds correctly; entitlement after partial and full refund; the webhook's refund path and its
  redelivery (`test_webinar_sales_webhook.py`); recount agrees throughout.
- **Against the real DEV tables**, synthetic tenant, 35 of 35, rows removed afterwards: the same
  sequence with DynamoDB's own conditional transactions, including a redelivered full refund, the
  refunded buyer buying again, and a recount that matches.

**NOT verified: the real Stripe refund.** The authorized full refund of the $1.45 order was requested
once, through the tenant's own route (`POST /orders/{id}/refund`, test mode). **Stripe refused it:**
"This account is not currently able to refund charges." The DEV tenant's connected Stripe account is
restricted by Stripe (`requirements.disabled_reason: rejected.fraud`, with an appeal form past due;
charges and payouts disabled). Test-mode charges on it still succeed, which is why the purchase worked;
refunds do not.

Consequently none of these could be observed on DEV: the `charge.refunded` webhook, the order's status
after it, the session's refund counters from a real event, a real redelivery, and the room and the
download after a real full refund. The order is unchanged (paid, $1.45, nothing refunded). The attempt
left one refund request on the tenant's Refunds screen, approved, with no money moved.

No refund event was fabricated. Posting a hand-signed `charge.refunded` to the DEV webhook would exercise
everything after Stripe, but it is not the refund that was authorized, it would not be Stripe's event,
and it would leave DEV's order saying refunded while Stripe says paid.

**Decision for the author**, any of:

1. Resolve the connected account with Stripe, or connect a healthy Stripe test account to the DEV
   tenant; the refund and every check above then run as specified.
2. Authorize a hand-signed `charge.refunded` for this order on DEV, accepting the caveats above.
3. Accept the store-level and webhook-level tests for P1 and carry the real refund as a condition of
   production, where it already stands ("the refund defect before production").

### 18.4 Security, pricing disclosure, and the earlier refinements

| Refinement | Done | Verified |
|---|---|---|
| **The credential leaves the address bar.** Read once, kept in `sessionStorage` for that tab, removed from the URL with `history.replaceState` | yes | DEV browser: the address after load is the page plus the session id only; a reload of the tab is still the room |
| **Referrer.** Event pages carry `<meta name="referrer" content="strict-origin">`, first in the head | yes | present in the DEV page as served |
| **The offer is not disclosed before it is on sale.** While the session runs and the reveal has not come, the server sends `offer_due_at` and nothing else: no name, no price, no offer id. The room asks again when that moment arrives | yes | tests; DEV browser in §18.6 |
| **"Saw the offer" cannot be reported early** | yes | test |
| **Never log the body or the token** | unchanged | the checkout path logs exception types only |

Deviation 7 (token in the address bar) and deviation 11 (offer readable early) of §17.6 are closed by
this.

### 18.5 Supported product types and the frozen-dependency qualification, on DEV

Asked of the deployed event save, in test mode, with every test-mode offer of the DEV tenant as the room
offer in turn. **All eleven were refused, nothing was saved, and the configured offer stayed in place:**

| Offer (DEV, test mode) | Refused because |
|---|---|
| Nail Laser Cleaning Device (physical, one price) | "… is a physical product, which needs postage worked out at checkout. A webinar can sell a digital product." |
| Amazing Gifts Ideas; the registration offer itself (free) | "The price must be more than zero." |
| Trail Kit (listicle) | "The room offer must sell exactly one product." |
| Coffee Club (subscription), Microwave Cooking Pan, Security Mini Cam, four Trail Flask and supplier offers | "The room offer cannot ask the buyer to choose between prices." |

The subscription, service and tip refusals **by name** are proven by tests only: DEV has no such offer
without a price choice, and the price choice is examined first. Every unsupported offer DEV does have is
refused.

**Found: a digital product with no file.** "Digital Marketing 101", the product the room sold, has no
downloadable file attached. The receipt therefore carries no download link, and the paid order delivers
nothing but the receipt. That is the platform's existing behaviour for a digital product without a file
and is not specific to webinars, but a room that says "Check your email for your purchase details"
deserves a product that delivers. **Recommendation (not built):** the event editor's fit check names it
when the room offer's product has no file, since it is something the tenant can act on.

### 18.6 Remaining acceptance criteria

**Receipt and fulfillment of the paid order.** From the DEV records: the receipt group holds one payment
(Digital Marketing 101, quantity 1, $1.45, Visa ending 4242, no tax, no shipping, no adjustment); the
receipt snapshot's total is $1.45; one delivery, state `submitted`, with an SES message id. No download
link, for the reason in §18.5. The author reported receiving the email.

**A proper test-mode webinar page on DEV.** The DEV page exists in both modes under one page id and one
short link, and the short link serves the mode that registered the route first, which was live.
Publishing the test-mode copy (through the Pages API, as the builder does) wrote its artifact and left the
link serving live. The DEV route's mode was then set to `test` by hand, with the previous value recorded
(§18.8). The link now serves the test-mode page; the browser no longer rewrites anything; and a visitor to
the DEV link can no longer start a live-mode checkout.

**Platform finding, not fixed (outside this plan):** a page copied across modes shares its short link, and
the link can serve only one of them, decided by which was saved first. A tenant cannot change it.

**The post-registration purchase, walked through on DEV.** Set up the way a tenant would: a digital test
product ("Webinar Workbook (DEV TEST)", $5.00, $2.00 after registering) created through the Products API
and synced to Stripe test mode; saved on the registration offer as its "After registering" product in the
shape the Offers screen writes; the "Offer after registering" element added to the page and the page
republished. The walkthrough found two defects that had made the feature unreachable, both fixed:

1. **The publisher never loaded the product.** It loaded the landing, checkout and post-purchase
   products and not this stage, so the element rendered nothing on every page.
2. **The offer was revealed behind the registration dialog.** A modal dialog makes the page behind it
   inert. The dialog now closes and the offer says "Your seat is held."

A third thing is a design gap rather than a defect: **saving the product on the offer does not put the
element on the page.** The tenant must add "Offer after registering" in the page builder, and nothing
tells them. **Recommendation:** the readiness check (P6) names it; not built.

### 18.7 Review of the deviations in §17.6

The list had 13 entries at the review and 15 now. Each has a status; **bold** entries need the author.

| # | Deviation | Status after this review |
|---|---|---|
| 1 | Sitting key uses the occurrence id, not the start time | Keep. Moving a session keeps its counters, which is the behaviour wanted. Time order needs the event, which every reader already holds |
| 2 | A stranger no longer gets the player | Keep. It is §7.1: the recording's address is not public |
| 3 | Product types as §16 | Verified on DEV, §18.5 |
| 4 | With no replay, the "ended" screen and its offer stay for 24 hours | **Author's decision.** Recommended: keep. Someone who watched to the end can still buy that day, and the server enforces the same window |
| 5 | The registration response returns the attend token | Keep. The purchase right after registering cannot be proven without it. It goes only to the browser that just registered, and is now kept for that tab alone |
| 6 | The sweep freezes every due prerecorded session, in both modes | Keep. One small row per session; it is what makes the frozen-terms contract independent of traffic |
| 7 | The token stays in the address bar | **Closed**, §18.4 |
| 8 | Other whole-document writers of a registration remain (`update_lead_status`, downloads) | **Open, owed before production.** A whole-document write can erase a purchase or a funnel flag written between its read and its write. Recommended: make both attribute-level, as the beacon already is. Small; not done here because it is outside the four items |
| 9 | `mode` is optional in the checkout request | Keep. The registration's own mode is used, and a request naming the other mode is refused |
| 10 | Revenue is counted from `amount_total`, which includes tax | **Author's decision.** Today no DEV order carries tax, so the figures are equal. Recommended: keep "paid" as what the buyer was charged, and show tax as its own figure in P6 when Stripe Tax is on |
| 11 | The offer's name and price reached the browser at the start of the session | **Closed**, §18.4 |
| 12 | A freeze made on a request does not check that the recording answers | Keep. The sweep checks ahead of time; a request-path freeze happens when someone is already in the room, where refusing to freeze would be worse than a recording that fails to load |
| 13 | Checkout does not prefill the registrant's email | **Author's decision.** Recommended: prefill it, so the receipt goes to the address that registered and the buyer cannot mistype it. It changes what the buyer sees at Stripe, so it was not done unasked |
| 14 | After paying, the buyer landed on the public page | **Closed**, §18.1 |
| 15 | `replay_watched` counted on opening the replay | **Closed**, §18.2 |

With those fixed, **in a browser on the deployed DEV page, in test mode, with nothing rewritten**
(`18_after_registering_offer.jpg`):

- registered for the next session; the dialog closed; the page showed "Your seat is held. One Thing
  Before You're Confirmed", the product and **$2.00**, "Add it to my registration";
- the button asked the server (the request carries the tenant, the registration, its credential, the
  offer and the return address, and **no price**), and the browser went to Stripe Checkout;
- the Checkout Session, read back from Stripe: test mode, open, unpaid, one line "Webinar Workbook (DEV
  TEST)" × 1 = $2.00; metadata `offer_source: post_registration`, `price_basis: regular`, the event, the
  session and this registration; the return addresses are the page's address with
  `purchase=done&via=page&session_id={CHECKOUT_SESSION_ID}` and `purchase=cancelled&via=page`; neither
  contains the registration id or its credential;
- the registration recorded the checkout and the one-time "started checkout after registering" count;
- coming back unpaid showed "No payment was taken … Your seat is held", and "Go to your session" opened
  the room on the page's own address, with no credential in it (`19_go_to_your_session.jpg`).

**Not done by the assistant: the payment.** The `cs_test_` link is handed to the author, as before.

**The confirmation, on DEV, for the real paid order** (`14`–`17`): the summary read "Digital Marketing
101, Quantity: 1, $1.45, Total paid $1.45, Order a0whCEzA"; the registration page, its form and its hero
were not visible; no player was created; the only request was the summary; "View your order" opened the
purchase page for that one order with a token, not the session id, in the address. An unknown session id
stayed on "We are confirming your payment…" and claimed nothing.

**Finding: "View your order" is the existing self-service page, and that page is about refunds.** It
shows the product, the amount, the date and the seller, and offers "Ask for a refund". It has no lines,
no receipt and no download. That is the platform's only buyer-facing order page today. **Decision for
the author:** keep the link as it is, relabel it (for example "Manage this purchase"), or give that page
an order view in a later phase. **Decided 2026-12-15: it must be a receipt. Built, §18.12.**

### 18.8 DEV data changed in this review

| What | Change | To undo |
|---|---|---|
| Route `0Yro1ySaviK` | `stripe_mode` set from `live` to `test` by hand, so the DEV link serves the test-mode page | set it back to `live` |
| Page `page_cYSn7b6QvLA`, test-mode copy | published; the "Offer after registering" element added after the registration button | the before-state is kept outside the repo; unpublish or remove the element in the builder |
| Offer `offer_zMjnI27sSjg`, test mode | one "After registering" product added | remove it in the Offers screen |
| Product `local_P1wbkDevTest` "Webinar Workbook (DEV TEST)", test mode | created, synced to Stripe test mode (one product, two prices) | archive it |
| Registrations | four more test registrations for the 10:00 PM session (`occ_hr5cf28d84`), SES simulator addresses (three are the same address: a repeated registration is a new registration, which is existing behaviour) | — |
| Refund request `rr_0cEgnfJIJnM` | created by the refused refund; approved, no money moved | decline it on the Refunds screen, or release it once Stripe allows refunds |
| Stripe test mode | two open, unpaid Checkout Sessions (they expire by themselves) | — |
| Store probe | synthetic tenant rows written and removed | — |

The live-mode copy of the DEV page was not republished and still carries the previous script; nothing
serves it now.

### 18.9 Tests and capacity

Full suite, run before each of the three deploys and green each time; last run **11,158 passed, 3 skipped
(known), 1 deselected (the known video-gallery route test)**.

| File | Tests | What this review added |
|---|---|---|
| `test_purchase_confirmation.py` (new) | 25 | the summary; the endpoint's purchase view; "View your order"; the confirmation state run in Node against a small DOM (paid, waiting, never arriving, refunded, cancelled, after registering); the returning tab is not a room |
| `test_webinar_sales.py` | 50 | history preserved, refunded buyers, buying again, redelivery, the legacy buyer record, entitlement |
| `test_webinar_room_state.py` | 28 | opening is not watching; five seconds; no early disclosure; no "live" in a stage name |
| `test_event_pages.py` | +8 | playback counting, polling after a purchase, new-tab checkout, the credential off the address, the referrer policy |
| `test_post_registration_offer.py` | 22 | the publisher loads the product; the dialog gets out of the way |
| `test_registrant_checkout.py` | 29 | the return addresses, with nothing identifying the registrant |

Capacity, measured by each deploy: **+0 bytes, +0 resources**; 631,969 bytes (63.2%), 321 resources,
NORMAL. `plans/CAPACITY_FORECAST.md` carries the note.

### 18.10 The room, again, on the test-mode page (22:00 session, `occ_hr5cf28d84`)

One registrant's room was opened from the link's parameters and never reloaded
(`20_room_test_mode_offer.jpg`):

- after load the address was the page plus the session id; the credential was in the tab's storage only;
- the room moved from "registered" to "starting soon" to the recording by itself;
- **before the reveal the server sent the phase, the recording and `offer_due_at` (55 seconds away), and
  no offer**: no name, no price, no offer id reached the browser;
- at the reveal the next answer carried the offer; the card showed "Digital Marketing 101", $1.45;
- the button opened Stripe Checkout in a new tab while the recording kept playing (position 66 seconds,
  not paused);
- the Checkout Session, read back from Stripe: test mode, open, unpaid, "Digital Marketing 101" × 1 =
  $1.45; `offer_source: webinar_room`, `price_basis: regular`, this session and this registration; return
  addresses `purchase=done&via=room&session_id={CHECKOUT_SESSION_ID}` and `purchase=cancelled&via=room`,
  neither containing the registration or its credential;
- the session's counters afterwards: attended scheduled session 1, reached the pitch 1, saw the offer 1,
  started checkout 1, started checkout after registering 1; no purchase. The older attendance record
  agrees (123 seconds watched, furthest position 133).

**The original tab updated by itself, observed** (`21_room_updated_by_itself.jpg`). The author paid the
room's `cs_test_` link from another browser at about 22:14. The room tab left open, with no reload (zero
navigations since load) and the recording still playing (position 835 seconds, not paused), received
`bought: true` on its next answer and replaced the card with the purchased state. Behind it: Stripe
session complete and paid; order paid, $1.45, attributed to `webinar_room` at the regular price for this
session; one purchase and one buyer counted, $1.45; an order record and a buyer record (1 order, 0
refunded) under the sitting; the purchase on the registration; receipt delivery submitted to SES.

### 18.11 Open at the end of this review

| | What | Whose |
|---|---|---|
| 1 | **The real refund** and everything that hangs on it (§18.3): Stripe refuses refunds on the DEV tenant's account | author: choose one of the three options |
| 2 | ~~One test payment on DEV, the purchase after registering ($2.00)~~ **Paid by the author and verified (§18.12)** | closed |
| 3 | "View your order": the 24-hour window (§18.1). Its destination is decided and built: a receipt (§18.12). Downloads on that receipt are not built | author |
| 4 | Deviations 4, 10 and 13 (§18.7) | author |
| 5 | Deviation 8, whole-document writers of a registration | owed before production |
| 6 | Recommendations not built: name a room product that has no file; name a registration offer whose page lacks the "Offer after registering" element | P6 readiness, if approved |
| 7 | Platform finding: one short link per page across both modes | outside this plan |
| 8 | ~~Opening a replay without playing it, observed on DEV~~ **Observed; it found a counting defect, fixed and observed again (§18.12)** | closed |

### 18.12 After the author's two payments: the receipt, the second purchase, the replay

**"View your order" opened the refund form. The author rejected that** (2026-12-15, with a screenshot):
the page that asks "What went wrong?" is for a buyer who is asking for a refund, and someone who has just
paid should see a receipt like the one emailed to them. Changed the same evening:

- `/purchase/manage?tenant=&session=` still mints the one-order token, and now redirects to
  `?t=<token>&view=receipt`.
- That view is **the receipt email's own card**: `receipting.model.order_snapshot` rebuilds receipt #1's
  snapshot from the order with `checkout_payment` and `build_snapshot`, and
  `domain.receipts.snapshot_receipt_content(..., on_page=True)` renders it. Business name, order
  reference, each product by name, "Total paid", how it was paid, when (store timezone) and the reference.
- What differs from the email, on purpose: nobody is greeted by name and no buyer email is shown (a link
  opens this page, not an inbox); "reply to this email" becomes the seller's contact address.
- The refund form is reached only by asking: one "Need help with this order?" link under the receipt,
  and the footer lookup that emails a link, both unchanged. `?t=<token>` without `view=receipt` is the
  page it always was. A refunded order says so above its receipt.
- **Not built: download links on the receipt page.** They are in the emailed receipt. The function
  behind this page cannot read the receipts or products tables; showing files here means granting that
  (template bytes, no new resource). **Decision for the author.**
- No infrastructure: no route, table, variable or permission added.

Verified on DEV for both paid orders (evidence `22_`, `23_`): the address carries the token and
`view=receipt`, not the session id; no form, no textarea, the word "refund" nowhere; the help link opens
the existing page.

**The purchase after registering, paid by the author ($2.00, test mode).** Order paid, 200, one line
"Webinar Workbook (DEV TEST)", attributed `post_registration` at the regular price for `occ_hr5cf28d84`.
Sitting: `n_purchases_post_registration 1`, `n_buyers_post_registration 1`,
`paid_post_registration_regular 200`; the room figures (1 / 1 / 145) unchanged. The registration holds
both purchases, each with its own source.

**Opening a replay is not watching it, observed on DEV, and a defect found by looking.** A registrant who
never attended opened the replay page for 45 seconds without pressing play: `replay_opened` only. After
pressing play, `replay_watched` was recorded with the recording at about three seconds. The page counted
**runs of its loop** while the recording was moving, and the loop runs on more than the clock. It now
counts **seconds the recording advanced** (a jump counts for at most 1.5 s) and sends whole seconds. Page
republished and observed again with another registrant: 20 s open, nothing but `replay_opened`; recording
at 3 s, still not watched; past 9 s, `replay_watched`. The server's rule (five seconds) was right
throughout; the scheduled-session count uses the same counter and is corrected with it.

Tests: `test_purchase_confirmation.py` +6 (31), `test_event_pages.py` counter assertion replaced. Full
suite **11,164 passed, 3 skipped, 1 deselected** (one earlier run had 8 failures in
`test_managed_dns_api.py`, which makes a real DNS lookup that failed once; nothing was deployed from that
run). Deploy 4 to DEV: **+0 bytes, +0 resources**, NORMAL.

DEV data changed here: page `page_cYSn7b6QvLA` (test) set to draft and published again to carry the new
script (unchanged content; briefly 404 in between); two one-order tokens minted by opening the links.

### 18.13 P1 closed (author, 2026-12-15)

After seeing both receipts on DEV the author closed P1 and authorized P2 ("Close P1 and proceed with P2").
The items of §18.11 that were still open were **not decided by that message** and are carried, not
dropped:

| Carried item | Where it now sits |
|---|---|
| The real refund on a real Stripe account (webhook, redelivery, room state after a refund). Covered by unit tests and the store probe only | **P7 gate**, with the dropped-refund dependency of §15.1; sooner if the DEV account is restored |
| "View your order" works for 24 hours from the confirmation screen | stands as built until the author names another window |
| Download links on the receipt page | not built; author's decision (a permissions change, no new resource) |
| Deviations 4, 10 and 13 (§18.7) | stand as built, as recommended, until the author says otherwise |
| Deviation 8, whole-document writers of a registration | owed before production |
| Readiness notices for a room product with no file and a registration offer whose page lacks its element | P6 |

Nothing has been deployed to production.

## 19. P2 report: the clock (built and verified on DEV, 2026-12-16)

Scope, as directed by the author on 2026-12-15: the limited-time price in the room; the fix to ordinary
`sale` pricing (authorized inside P2 as a payment-correctness defect); the checkout price lock; the save
refusal for a clock with no price behind it; dedicated DEV test data; browser and Stripe test-mode
verification. **Nothing was deployed to production. P3 was not started. Every production-readiness
condition of P1 (§18.13) stands unchanged.**

### 19.1 What was built

**The clock.** `room_offer` gains `flash_minutes` (whole minutes, 0 = none). The limited-time price is the
product's `flash_sale`-context price, paired by quantity with the standard price the room sells. The window
is `[appears_at, min(appears_at + flash_minutes, the session's end))`, on the server's clock. The price and
the minutes are frozen into the sitting's terms with everything else, so an edit to the product or the event
during a session changes nothing for the people in it.

**Who decides the price.** The room tells the server which price was showing (`price_basis: flash | regular`),
never an amount. The server grants the flash price only inside the window; a flash claim outside it is
refused with "This offer has ended." and is never quietly turned into a regular-price checkout, so nobody is
charged a price they were not looking at. The card then shows the regular price and the buyer can click again.

**The lock.** A flash checkout expires at `now + 30 minutes + 60 seconds` (Stripe's minimum is 30 minutes;
the margin keeps our request above it). A regular checkout keeps Stripe's default 24 hours.

**The room's clock.** Every answer carries the server's time; the room measures the device's difference and
runs on the corrected time. This now covers the whole room (starting soon, live, ended, the seat in the
recording), not only the countdown: see finding 3 in §19.4.

**Ordinary sale and page flash sale pricing** (`domain/pricing.offer_charging_paired_price`,
`domain/funnels.page_view_price_refusal`, called from the ordinary checkout handler). Before P2, `/sale` and
`/flash-sale` views displayed the paired context price but checkout charged the standard price for a
fixed-price offer and refused a tier chooser's context price as "not selectable". Now the price id the view
sends is honoured when, and only when, all of these hold:

1. it is the `sale` or `flash_sale` pair, by product and quantity, of a price the offer really sells;
2. the page named in the request belongs to that offer and has that view switched on;
3. the server's clock is inside the view's window (`sale`: optional end; `flash_sale`: optional start,
   required end).

Otherwise the answer is 409 "This offer has ended." (or "has not started yet."), with a page for a browser
and JSON for a script. One resolution path serves fixed-price and tiered offers, sale and flash sale; the
webinar room uses the same pairing function with its own eligibility rule (the sitting's window).

**Tenant validation.** Saving an event whose clock has no usable price is refused (`room_offer_no_flash_price`,
carrying the product id): the product needs an active flash sale price, in the same currency, lower than its
standard price. The editor shows the reason and two buttons: "Edit the product's prices" (opens that product
in the Products screen) and "Turn off the limited-time price" (sets the minutes to 0), with a note that the
form is not saved yet. A window that would outlast the recording is refused in the form before saving.
**The Webinar Builder (P5) must call the same check (`webinar_sales.room_offer_check`) and offer the same two
ways out.**

### 19.2 Deviations from the approved design

| # | Deviation | Why | Status |
|---|---|---|---|
| 1 | A clock with no valid flash price **refuses the save**, where §6 said the offer would simply show at the regular price | A tenant who typed minutes expects a discount; silently selling at full price hides the mistake | approved by the author 2026-12-15 |
| 2 | A tenant who **hand-lists a `sale` price as one of the offer's own tiers** is not gated by the page's sale window | That is the tenant's explicit choice of what the offer sells, and it worked before P2; gating it would break existing offers. Any `flash_sale` line **is** gated, always | for the author to confirm |
| 3 | The lock applies to **room** flash checkouts only. A page flash-sale checkout opened just before the page's end stays payable for Stripe's default 24 hours | Shortening it changes existing commerce (abandoned checkouts on every flash-sale page) and was not asked for | recommendation: apply the same 31-minute lock in a later change, on the author's word |
| 4 | The room's whole state machine now follows the server's clock | Found on DEV: correcting only the countdown left a fast device showing "ended" before the start | built; within "the clock" |

### 19.3 Verification on DEV (browser + Stripe test mode)

All amounts below were read back from Stripe (test mode, `livemode: false`). Raw results:
`plans/evidence/webinar_p2/results.json`; screenshots `01`-`20` in the same folder.

**Pages, windows open** (a real browser loaded each view and pressed its button; the request it made was
followed to the Stripe session):

| Page | View | Shown | Stripe total |
|---|---|---|---|
| Fixed price | standard / `/sale` / `/flash-sale` | $5.00 / $3.00 / $2.00 | 500 / 300 / 200 |
| Two tiers, 1-pack | standard / `/sale` / `/flash-sale` | $4.00 / $3.00 / $2.00 | 400 / 300 / 200 |
| Two tiers, 3-pack | standard / `/sale` / `/flash-sale` | $9.00 / $7.00 / $5.00 | 900 / 700 / 500 |

**Pages, windows ended:** every view shows and charges the standard price (500; 400; 900); the flash view
says "Flash Sale ended". This is the regular-price fallback for pages.

**Refusals (requests made directly, as an attacker would):**

| Request | Answer |
|---|---|
| Flash price 3.0 s before the page's end | 200 at checkout (Stripe total 200) |
| Flash price 1.5 s after the end | 409 "This offer has ended." |
| Flash price before `starts_on`; flash sale switched off | 409 |
| Sale price after the sale's end; sale switched off | 409 |
| Standard price at the same moments | sold at the standard price |
| Another product's flash price, or an invented id, on the fixed-price offer | sold at the **standard** price (500), as before P2: no discount |
| Another product's flash price on the tier offer | 400 "not selectable" |
| The room offer's flash or sale price id sent to ordinary checkout with no page, with the webinar's page, or with another offer's flash-sale page | 409 each time |

**The room** (session `occ_p2clock0002`, offer at 60 s, 3 minutes; three tabs: an honest device, one an hour
fast, one an hour slow that arrived late):

| Moment | Observed |
|---|---|
| Before the reveal | no card |
| Reveal | $2.00, regular $5.00 struck through, "Limited-time price ends in 2:48" on the honest and the fast device alike |
| Refresh 30 s in | the countdown continues (2:32 before, 2:28 after 4 s); it does not restart |
| Late arrival with 41 s left, device an hour slow | 0:42, identical on all three devices |
| End, nobody touching anything | all three cards change to $5.00 with no countdown, by themselves |
| Flash checkout inside the window | Stripe total 200, `price_basis: flash`, expires 1,859-1,860 s after creation |
| Same request repeated inside the window | a new session, same bound. No session outlives the window's end by more than 1,860 s |
| Flash claim 2 s before the end | granted (200) |
| Flash claim 1 s after the end, and 26 s after | 409 `offer_ended`, "This offer has ended." |
| Regular claim, missing claim, nonsense claim after the end | Stripe total 500, 24-hour session |
| Replay of an ended session (`occ_p2clock0001`) | $5.00, no countdown; a flash claim is refused |

**The lock, expired:** read from Stripe 49 to 175 seconds after their expiry time, all three unpaid flash
sessions of that run were `expired` and can no longer be paid; the two regular-price sessions were still
`open`. A late flash claim by then is refused (above), so the limited-time price cannot be obtained again.

**The editor** (deployed DEV dashboard; there is no signed-in browser session available to the agent, so the
API was answered locally with real DEV documents, and the refused save with the exact body the real DEV
events API returned when called directly): the field and its help text; "must end before the recording
does" at 25 minutes; the refused save with both buttons; "Turn off" sets 0, clears the notice and the next
save carries no `flash_minutes`; "Edit the product's prices" opens Digital Marketing 101 in the product
editor. The same three refusals (no flash price, past the recording, half minutes) were confirmed against the
real DEV API, which left the event unchanged.

### 19.4 Defects found by the DEV run and fixed before this report

1. **The room read the wrong field for "ended".** The refusal's code travels as `error`; the room looked at
   `code`, so after a refused click the card kept the ended price until the next beat. A unit test had pinned
   the wrong string. Fixed, and the test now ties the script to the server's real response shape.
2. **"Offer ended" as the title of "This offer has not started yet."** Now "Offer not started".
3. **The room followed the device's clock.** A device an hour fast showed "ended" four minutes before the
   start. This predates P2 (P1's room and the older event page), and the author asked for wrong-clock
   verification, so it was fixed here: after the fix the fast device showed "starting soon", "live" and the
   offer in step with the honest one. A stranger's public page still uses the device's clock, because no
   server answer has reached it; nothing is sold from that state.

### 19.5 Tests, deploys and capacity

- Full suite, three gated runs, each followed by a DEV deploy only because it was green: 11,205, then
  11,223, then **11,224 passed, 3 skipped, 1 deselected** (the known video-gallery route test).
- New: `tests/test_webinar_clock.py` (32), `tests/test_page_flash_sale_deadline.py` (27); extended:
  `test_webinar_room_state.py`, `test_event_pages.py`. Standard checkout is covered by the existing suite,
  unchanged and green, and by the DEV purchases-to-checkout above.
- Infrastructure: **+0 bytes, +0 resources** on each deploy; app stack 631,969 of 1,000,000 bytes, status
  NORMAL. No table, route, function or environment variable was added, so `CAPACITY_FORECAST.md` is unchanged.

### 19.6 Open, and what the author is asked to do

**Completed test payments are the author's to make** (the agent does not pay Stripe checkouts). Links are
handed over in the conversation, not written here. A room flash checkout lasts 31 minutes, so that one needs
a session started at a time the author chooses.

**Remaining risks**

- The countdown can read up to about 2 seconds generous (network time is not subtracted from the measured
  clock difference). The server decides; a click in that sliver is told the offer has ended.
- With JavaScript off, the button on a `/sale` or `/flash-sale` view still carries the standard price id, so
  that visitor pays the standard price while seeing the discount. Pre-existing; the safe direction for the
  tenant, the wrong one for the buyer. **Closed by §20.3.**
- The cart path on a sale view was not changed and still resolves standard prices. **Closed by §20.4.**
- Deviation 3 above: page flash-sale checkouts keep Stripe's 24-hour life. **Closed by §20.2.**
- The real refund remains unverified on a real Stripe account (carried from P1, P7 gate).
- The editor was exercised against a locally answered API, for the reason given in §19.3.

**DEV resources created for P2 (test mode; kept until P2 is accepted)**

| Kind | Id | Notes |
|---|---|---|
| Product | `local_P2clockDevTest` "Clock Course (DEV TEST)" | $5.00 standard, $3.00 sale, $2.00 flash sale |
| Product | `local_P2tierDevTest` "Tier Pack (DEV TEST)" | 1-pack $4/$3/$2, 3-pack $9/$7/$5 |
| Offer | `offer_P2clockDev01`, `offer_P2tierDev001` | fixed price; two selectable tiers |
| Page | `page_P2fixedDev01` (`/published/0cF0GUv7ulc`), `page_P2tierDev001` (`/published/0cF0GYkzllg`) | sale on, flash sale on until 2026-12-19; their windows were closed and reopened during the tests |
| Sessions | `occ_p2clock0001`, `occ_p2clock0002` on `ev_5XH1Ufyiron` | one test registrant each (SES simulator addresses) |
| Stripe (test) | the two products' prices; about 45 unpaid checkout sessions | sessions expire by themselves |

**Existing DEV records changed for P2**

- Event `ev_5XH1Ufyiron`: `room_offer` now points at `offer_P2clockDev01` with `flash_minutes: 3` (before:
  `offer_5cKRIcce6gC`, no clock; the before-state is kept). Sessions not yet frozen take the new offer.
  Two empty hourly sessions (`occ_hrb4b45718`, `occ_hr34157e8e`, 0 registered) were removed to stay inside
  the 24-session limit.
- The webinar page `page_cYSn7b6QvLA` was republished by those saves, to carry the new room script.
- No price of Digital Marketing 101 or any other existing product was changed.

**One mistake to record.** A read-only probe of the existing page `page_xuePD8RMInv` went out as two
**live-mode** checkout requests, because that link serves live mode. Stripe refused both ("Your account
cannot currently make live charges"); no live session, charge or record was created. The probe was not
repeated, and the question it asked was answered on the dedicated test pages instead.


### 19.7 The author's test payments (2026-12-16)

Paid by the author in a browser, Stripe test mode; each read back from the order and from Stripe:

| Paid | What | Price id charged |
|---|---|---|
| $5.00 | Clock Course, standard view | `price_P2clkStd001` |
| $9.00 | Tier Pack 3-pack, standard view | `price_P2trStd3x01` |
| $2.00 | Webinar Workbook after registering (`post_registration`, regular) | `price_P1wbkReg001` |
| **$2.00** | **Clock Course on `/flash-sale`** | **`price_P2clkFlash1`** |

Still unpaid: a `/sale` purchase, a tiered discounted purchase, and the room's limited-time price (half-hourly
DEV sessions were added for it on 2026-12-16; 18 past, empty hourly sessions were removed to make room).
**See §19.8: this was re-read on the author's instruction and still stands.**

Author's notes: the inline after-registering offer stays as built (no dedicated page) and may be reused
elsewhere; the flash-sale banner looks slightly different from the builder's countdown banner, to be looked
at later by the author.


### 19.8 The author's payments, located and read back (2026-12-16, second pass)

The author reported three completed payments: an ordinary fixed-price sale at $3.00, a discounted 3-pack
flash sale at $5.00, and a webinar limited-time purchase at $2.00. No new payment was made to check this.
Stripe (test mode, the DEV tenant's connected account: every succeeded payment intent of the last 14 days,
and every completed checkout session of the last 24 hours) and the DEV orders, receipts and session
counters were read.

**What exists.** Four completed payments on 2026-12-16, all `livemode: false`:

| UTC | Paid | Stripe session (tail) | What was bought | Price id charged | Checkout life |
|---|---|---|---|---|---|
| 20:32 | $5.00 | `…G4f4wLKzyT` | Clock Course, standard view of `page_P2fixedDev01` | `price_P2clkStd001` (standard) | 24 h |
| 20:33 | $9.00 | `…enph5lRwV7` | Tier Pack 3-pack, standard view of `page_P2tierDev001` | `price_P2trStd3x01` (standard) | 24 h |
| 20:35 | $2.00 | `…cwJj45b5i6` | Webinar Workbook, the offer after registering, session `occ_sample_future` | `price_P1wbkReg001`, `price_basis: regular` | 24 h |
| 20:48 | $2.00 | `…qW9h6eCHZn` | Clock Course on `/flash-sale` of `page_P2fixedDev01` | `price_P2clkFlash1` (flash sale) | 24 h (paid before §20.2) |

For each of the four:

- **Order**: one order, `paid`, `amount_paid` equal to the Stripe total, nothing refunded, the same payment
  intent as Stripe's.
- **Attribution**: the order names the offer, the page and the price id in the table; the webinar order also
  names the event, the session and `price_basis: regular`.
- **Receipt**: one checkout receipt whose total equals the amount paid (500, 900, 200, 200), and one delivery
  record in state `submitted` with an SES message id. Whether each email reached an inbox was not checked.
- **Webinar counters** (`occ_sample_future`): `n_purchases_post_registration` 1, `n_buyers_post_registration`
  1, `paid_post_registration_regular` 200, `n_post_registration_clicked` 1. No room purchase and no
  limited-time purchase is counted on any session, which matches Stripe.

**What does not exist.** There is no completed $3.00 payment and no completed $5.00 payment in the 14 days
read, and no completed session carrying a limited-time (`flash`) price basis from a webinar room. Read
against the author's list:

| Reported | Found |
|---|---|
| Ordinary fixed-price sale, $3.00 | Not found. The Clock Course was paid at its **standard** $5.00 (the page's standard view, not `/sale`). |
| Discounted 3-pack flash sale, $5.00 | Not found. The 3-pack was paid at its **standard** $9.00. |
| Webinar limited-time purchase, $2.00 | A $2.00 webinar payment exists, but it is the Webinar Workbook after registering at its **regular** price, which is $2.00. It is not a limited-time price. |

**The lock question.** "Was the webinar payment completed after the countdown expired but inside the checkout
lock?" cannot be confirmed, because that payment was not a limited-time purchase: it was made at the regular
price, with a 24-hour checkout, on a session that had not started (`scheduled`), so no countdown had run.
What is established about the lock is §19.3: flash checkouts were created with a 31-minute life and Stripe
later showed them `expired`. A payment landing after the countdown and inside the lock remains **unobserved**.

The one discounted payment that does exist is the $2.00 flash-sale page purchase, charged the flash price
id, which is the corrected behaviour of §19.1.


## 20. P2 corrections: four pricing inconsistencies (built and verified on DEV, 2026-12-16)

Directed by the author after §19: promotional tier eligibility; the 31-minute lock on ordinary page flash
sales; no-JavaScript pricing; cart pricing. All four reuse the pairing rule of §19.1
(`pricing.offer_charging_paired_price`) and the page window rule (`funnels.page_view_price_refusal`). The
new primitives live in `domain/pricing.py` and are shared by the renderer, single checkout, the cart and the
room. **Nothing was deployed to production. P3 was not started.**

### 20.1 Promotional tier eligibility

Before, a sale-context price that the tenant listed by hand as a tier was sold at any time, even when the
page ran no sale.

- A **flash sale** price is always promotional: it is sold only while the page's flash sale is open.
- A **sale** price is promotional when the offer also lists its standard twin (the same product and
  quantity at the standard price). Then it is sold only while the page's sale is open.
- A sale-context price with **no standard twin on the offer** is an independent tier the tenant chose to
  sell. It is sold as before, with no window.

One function decides (`pricing.promotional_context`), judged against the offer as stored, before pairing.

**The distinction, by example** (the Tier Pack test product: 1-pack $4 standard / $3 sale; 3-pack $9
standard / $7 sale; a 6-pack "club" price of $12 that exists only in the sale context):

| The offer lists | What the price is | When it sells |
|---|---|---|
| 1-pack $4 standard **and** 1-pack $3 sale | $3 is a **promotional price paired with a standard tier**: the same thing, cheaper | only while the page's sale is open; otherwise refused, with the $4 tier offered |
| 6-pack $12 (sale context), and no standard 6-pack | an **independently selectable tier**: there is no dearer version of it on this offer to protect | always, like any other tier |
| any flash sale price | promotional by definition | only while the page's flash sale is open |

The test is the twin, not the label. "Sale" on a price says which list the tenant made it in; it becomes a
promotion on an offer only when that offer also sells the same product and quantity at the standard price.
A tenant who wants a sale-context price to stay on sale permanently lists it without its standard twin.

### 20.2 Page flash sales lock for 31 minutes

Deviation 3 of §19.2 is closed. A checkout that carries a flash sale price from a page now expires 30
minutes + 60 seconds after it is created, the same rule as the room (`pricing.flash_checkout_expires_at`;
the room's constants are now these). Sale and standard checkouts keep Stripe's 24 hours.

### 20.3 A page with JavaScript off charges what it shows

- The page body is now rendered from the offer as the view sells it, so on `/sale` and `/flash-sale` the
  button's link, its text and the markup amount all carry the view's price before any script runs.
- The view also carries the standard price id and amount, so a button-only page (no price cards) puts
  itself back to the standard price when the window closes, without a reload.
- A buyer who clicks a link whose window has closed is told "This offer has ended." and is given one link,
  "Continue at the regular price", which opens checkout at the standard twin.

### 20.4 The cart charges what the view shows

- A line added from a sale or flash sale view is priced at that view's paired price. A flash price id sent
  for a product the offer does not pair it with resolves to the standard price.
- Cart checkout reads the page. A promotional line whose window has closed is refused with `offer_ended`;
  the cart is moved to today's prices and saved; the buyer is told "This offer has ended. Your cart now
  shows the current prices." and the drawer shows them. The next press pays that cart.
- If the save fails, the refusal stands with the plain reason only, and the failure is logged as an error.
- A cart holding a flash line gets the 31-minute checkout.

**A decision made to avoid infrastructure.** Adding to a cart does not check the window, because the cart
function cannot read pages. The window is enforced where the money is taken. A buyer can therefore put an
expired sale price in a cart, and is corrected at checkout. Raised here for review, not hidden.

**One permission was widened.** The cart checkout function had read-only access to the carts table, so the
corrected cart could not be saved. On DEV the buyer was told the cart showed current prices while it did
not, and every further press was refused. Found by the DEV run, not by the unit tests (which used fakes).
The function now has write access to the carts table, a test pins the permission, and a test covers the
failed save.

### 20.5 Verification on DEV

Every page was positively confirmed to be in test mode before any checkout request; every Stripe session
read back `livemode: false`. No payment was made. Evidence: `plans/evidence/webinar_p2/corrections.json`
and screenshots 21–24.

| Check | Result |
|---|---|
| No JavaScript, three pages × three views: button text, markup amount, link price id and Stripe total | agree in all nine (standard 500/400/500, sale 300/300/300, flash sale 200/200/200) |
| Page flash sale checkout life | 1,860 s; sale and standard 86,400 s |
| Button-only page, window closed, no JavaScript | 409 "This offer has ended." with the regular-price link; following it reaches Stripe at 500 |
| Button-only page in a browser, flash sale ending while open | button went from "Buy Now - $2.00" to "Buy Now - $5.00", banner "Flash Sale ended", the click asked for the standard price id |
| Sale tier listed beside its twin: no sale / sale on / sale ended | 409 / sold at 300 / 409 |
| Sale-context 6-pack with no twin, no sale on the page | sold at 1,200 |
| Cart from the sale view (two sale lines, one standard) | lines 300, 700, 400; Stripe total 1,400 |
| Flash cart | 200, checkout life 1,860 s |
| Another product's flash price id added to a cart | became the standard 500 |
| Sale cart after the sale ended | first press 409 with the corrected cart (500, 900, 400; total 1,800); second press reached Stripe at 1,800 |
| The same in a browser | drawer went from $3.00 to $5.00 under the message; second press opened a test Stripe session |
| Browser regression, all views of three pages, after the last deploy | shown price, card price id, requested price id and session agree in all twelve rows |

### 20.6 Mandatory production release blocker: test/live published-page isolation

A page published on DEV can serve **live** mode: the DEV link `/published/0YWeOhbcX32` (Digital Marketing
101, `page_xuePD8RMInv`) sends its checkout requests as live. This is the mistake recorded in §19.6. It is
not fixed and was not investigated further here.

- **Production release of P2 is blocked until this is resolved or explicitly accepted by the author.**
- Until then every DEV checkout request is preceded by a positive test-mode check of the page, and that
  page's checkout is never probed.

### 20.7 Tests, deploys and capacity

- Full suite: **11,249 passed, 3 skipped, 1 deselected** (the known video-gallery route test).
- New or rewritten tests: `tests/test_sale_view_consistency.py` (18), `tests/test_page_flash_sale_deadline.py`
  (34), and additions to `test_webinar_clock.py` and `test_event_pages.py`.
- Two DEV deploys. The first: +0 bytes, +0 resources. The second (the carts permission): **+124 bytes,
  +0 resources**. App stack now **632,093 / 1,000,000 bytes, 321 / 500 resources, NORMAL**. Data stack
  unchanged (48,810 bytes, 48 resources). No new table, function, route or environment variable.

### 20.8 Outstanding deviations and risks at P2 acceptance

1. **The three payments the author listed were not found** (§19.8). A `/sale` payment, a tiered discounted
   payment and a room limited-time payment remain unmade, so a payment completed after the countdown and
   inside the lock is unobserved.
2. **The isolation blocker** of §20.6.
3. Adding to a cart does not check the sale window (§20.4); checkout does.
4. The countdown can read about 2 seconds generous; the server decides (§19.6).
5. A stranger's public page counts down on the device clock; the server still refuses a late click.
6. A sale or flash sale ended by the tenant after a visitor loaded the page is not reflected on that open
   page until reload; the click is refused and offered the regular price.
7. The real refund is unverified on a real Stripe account (carried from P1).
8. The editor was exercised against a locally answered API (§19.3).
9. Receipt emails were confirmed as submitted to SES, not as delivered.
10. Every production-readiness condition of P1 (§18.13) stands unchanged.

**DEV resources added for the corrections (test mode; kept until P2 is accepted):** price
`price_P2trClub6x1` on `local_P2tierDevTest` (a sale-context 6-pack at $12 with no twin); offers
`offer_P2handDev001`, `offer_P2cartDev001`; pages `page_P2handDev001` (`/published/0cH3sclqQ08`),
`page_P2cartDev001` (`/published/0cH3sg5vCQy`), `page_P2nocardDev1` (`/published/0cH3sk4sDb6`); several
carts and unpaid test checkout sessions. The five test pages' sale windows were closed and reopened during
the tests and are open again (sale on, flash sale until about 2026-12-19).


### 20.9 Author's decisions at P2 acceptance (2026-12-16)

The four corrections and the acceptance report are **approved, subject to final payment verification**
(§20.10). The transaction records of §19.8 are accepted as authoritative over the earlier recollection.

| # | Deviation (§20.8) | Decision |
|---|---|---|
| 1 | Three payments unmade | **To be completed before P2 closes** (§20.10) |
| 2 | Test/live published-page isolation | **Remains a mandatory production release blocker** |
| 3 | Cart checks the sale window at checkout, not on add | **Accepted.** No page-table permission for the cart function |
| 4 | An open page is stale after the tenant ends a promotion by hand | **Accepted.** The server must keep refusing the discounted purchase |
| 5 | Countdown about 2 seconds generous | **Accepted** |
| 6 | Public page counts down on the device clock | **Accepted temporarily.** Server-synchronized public countdown added to `plans/TODO.md`, preferably reusing the webinar clock |
| 7 | Real Stripe refund unverified | **Remains a mandatory production-readiness condition** |
| 8 | Editor verified against a locally answered API | **Outstanding:** an authenticated Events editor walkthrough, to be performed by the author |
| 9 | P1 production-readiness conditions (§18.13) | **Preserved** |

- **Carts permission:** approved provided it is least-privilege. The grant was narrowed from full
  read/write to the existing read plus `dynamodb:PutItem` on the carts table only (the one call the
  repricing makes). A test refuses CRUD, update or delete on that function.
- **No further functionality is added to P2.** P3 and production remain unauthorized.
- **Deployed to DEV after the narrowing:** suite 11,249 passed, 3 skipped, 1 deselected; **+227 bytes,
  +0 resources** against the previous deploy (the statement is longer than the policy template it
  replaced); app stack **632,320 / 1,000,000 bytes, 321 / 500 resources, NORMAL**. The deployed role holds
  no CRUD policy, and the ended-sale cart was repriced, saved and paid for again on DEV with `PutItem` alone.

### 20.10 Final payment verification (PENDING, the author's to make)

P2 closes when these three test payments exist and have been read back from Stripe, the orders, the
receipts, the price attribution and the webinar counters. Links were handed over in the conversation.

| Payment | Page | Expected charge |
|---|---|---|
| Ordinary fixed-price sale | `page_P2fixedDev01`, `/sale` view | $3.00, `price_P2clkSale01` |
| Discounted 3-pack flash sale | `page_P2tierDev001`, `/flash-sale` view, the "Three" tier | $5.00, `price_P2trFlsh3x1`, 31-minute checkout |
| Webinar limited-time price | the room of `ev_5XH1Ufyiron`, button "Get the course" | $2.00, `price_P2clkFlash1`, `price_basis` flash; checkout opened before the countdown ends and **paid after it, inside the 31-minute lock** |

DEV sessions for the webinar payment: half-hourly until 19:30 Denver on 2026-12-16 and hourly 08:00–18:00
Denver on 2026-12-17 (five past, empty test sessions were removed to stay inside the 24-session limit).

Also outstanding, the author's: the authenticated Events editor walkthrough (decision 8).

**Results (2026-12-17 UTC; the evening of 2026-12-16 Denver).** The author made all three payments. Each
was read back from Stripe (test mode, `livemode: false`), the DEV order, the receipt and, for the webinar,
the session's counters.

| Payment | Stripe session (tail) | Charged | Price id | Checkout created → paid (UTC) | Checkout life |
|---|---|---|---|---|---|
| Fixed-price sale | `…xPxGtR2whJ` | **$3.00** | `price_P2clkSale01` | 00:15:15 → 00:15:48 | 24 h |
| 3-pack flash sale | `…uS1CZTcHGA` | **$5.00** | `price_P2trFlsh3x1` | 00:16:55 → 00:17:24 | 1,859 s (31 min) |
| Webinar limited-time price | `…butkJID6sD` | **$2.00** | `price_P2clkFlash1`, `price_basis: flash` | 00:31:27 → 00:31:59 | 1,860 s (31 min) |

For each of the three:

- **Order:** one order, `paid`, `amount_paid` equal to the Stripe total, nothing refunded, test mode, the
  same payment intent as Stripe's.
- **Attribution:** the order names the offer, the page and the price id charged. The webinar order also
  names the event, the session `occ_p2pay1797467400` and `price_basis: flash`.
- **Receipt:** one checkout receipt whose total equals the amount paid (300, 500, 200) and one delivery
  record `submitted` to SES. Inbox delivery was not checked.
- **Webinar counters** (`occ_p2pay1797467400`, test mode): attended 1, pitch reached 1, offer seen 1,
  clicked 1, `n_purchases_webinar_room` 1, `n_buyers_webinar_room` 1, `paid_webinar_room_flash` 200.

**The lock, as paid.** That session started at 00:30:00 UTC; the offer appeared at 00:31:00 and its
countdown ended at 00:34:00. Checkout was opened at 00:31:27 and paid at 00:31:59, which is **2 minutes
1 second before the countdown ended**, not after it. The payment proves the limited-time price end to end
(room, Stripe, order, receipt, counters). It does not show a payment completed after the countdown and
inside the lock; that case remains **unobserved**. What supports it is unchanged: the checkout carried a
31-minute life from Stripe, and a new claim after the countdown is refused (§19.3).

**One observation, not investigated.** A `live`-mode session record also exists for that session, with no
counters; the session was created and used in test mode only. Noted beside the isolation blocker of §20.6.

**A fourth payment: after the countdown, at the regular price.** On the next session
(`occ_p2pay1797469200`, started 01:00:00 UTC; countdown ended 01:04:00) the author clicked after the
countdown had ended. Stripe session `…ZYvl9FHb5M`, created 01:04:08 (**8 seconds after the end**), paid
01:04:36: **$5.00**, `price_P2clkStd001`, `price_basis: regular`, 24-hour checkout, test mode. One paid order
with the same attribution; one receipt totalling 500, submitted to SES; the session counts attended 1,
offer seen 1, clicked 1, one room purchase by one buyer, `paid_webinar_room_regular` 500 and nothing under
flash. This is the rule working from the other side: once the countdown ends the room sells the regular
price and the limited-time price cannot be had.

Between the two payments both sides of the boundary are proven with real payments: before the end, $2.00
at the flash price; after it, $5.00 at the regular price. The one case still **unobserved with a payment**
is a checkout opened before the end and paid after it; no such checkout was opened on that session (it has
one checkout, the regular one).

**The authenticated Events editor walkthrough (decision 8): done by the author**, signed in on the DEV
dashboard in test mode, six screenshots reviewed (kept out of the repository: they show the account
holder's name).

| Step | Seen |
|---|---|
| Limited-time price set to 25 | "The limited-time price must end before the recording does. Shorten it, or show the offer earlier." under the field |
| Save with 25 | refused; the same message beside Save Event |
| Offer changed to Digital Marketing 101, Save | refused: "'Digital Marketing 101' has no flash sale price, so there is no limited-time price to show. Add a flash sale price to the product, or turn the limited-time price off.", with both buttons and "Editing the product leaves this form; what you changed here is not saved yet." |
| Turn off the limited-time price | the field reads 0, the notice is gone, the help text is shown |
| Edit the product's prices | Edit Product opened on Digital Marketing 101 |
| Back on the event | Clock Course (DEV TEST), Show it after 1 min 0 sec, Limited-time price 3 |

Read from the DEV API afterwards: the event's room offer is unchanged (`offer_P2clockDev01`,
`flash_minutes: 3`). This closes the editor item of §19.6 and §20.8.

**Author, 2026-12-16:** the payment verification and the editor walkthrough are approved; the walkthrough
is accepted as complete. P2 closes after one last payment, the author's: a $2.00 checkout opened during
the countdown and paid after the room shows the $5.00 regular price. To be verified then: creation before
the deadline; payment after it and before the checkout expires; exactly $2.00 in test mode; limited-time
attribution on the order; the receipt amount; counters and purchase records; no duplicate order or purchase.

**Result of the price-lock payment (2026-12-17 UTC): PASS on all seven points.** Session
`occ_p2pay1797471000`: started 01:30:00, offer appeared 01:31:00, countdown ended **01:34:00**. Stripe
session `…8zG6tWfHgA`.

| Check | Result |
|---|---|
| Checkout created before the deadline | created **01:32:50**, 70 seconds before it |
| Paid after the deadline, before the checkout expires | paid **01:35:22**, 82 seconds after it; the checkout expired at 02:03:49 (life 1,859 s) |
| Exactly $2.00, test mode | charge 200 `succeeded`, `livemode: false`, nothing refunded |
| Limited-time attribution kept | order `price_id` `price_P2clkFlash1`, `price_basis: flash`, with the event and the session |
| Receipt | one checkout receipt, total 200; delivery `submitted` to SES |
| Counters and purchase records | attended 1, offer seen 1, clicked 1, `n_purchases_webinar_room` 1, `n_buyers_webinar_room` 1, `paid_webinar_room_flash` 200; one session-order record (200, flash) and one buyer record (1 order) |
| No duplicate | one order for the payment intent; one succeeded payment since the session started; one purchase counted |

The case §19.8 and §20.8 carried as unobserved is now observed: a price claimed inside the countdown is
honoured for the life of its checkout, and no longer.

### 20.12 P2 ready for closure (2026-12-16)

Everything the author asked of P2 is built, verified on DEV and recorded:

- the clock (§19), and the four pricing corrections (§20.1–20.5);
- seven real test payments read back from Stripe, orders, receipts and counters (§19.8, §20.10), covering
  the sale price, the tiered flash price, the room's limited-time price, the regular price after the
  countdown, and the price lock across the deadline;
- the authenticated editor walkthrough (§20.10), accepted as complete;
- the author's decisions on every deviation (§20.9).

**P2 CLOSED. Formal author acceptance, 2026-12-16:** "P2 is formally ACCEPTED and authorized for closure.
The final price-lock test passed all seven acceptance criteria. The existing DEV evidence, Stripe
transactions, order records, attribution, receipts, counters and authenticated Events editor walkthrough are
sufficient."

**Final infrastructure measurements at closure (DEV, 2026-12-16).**

| Stack | Bytes | Resources | Status |
|---|---|---|---|
| App (`jb-stripe-link-dev`) | 632,320 of 1,000,000 as measured by the last deploy (632,405 by the local estimate) | 321 of 500 | NORMAL |
| Data (`jb-stripe-link-data-dev`) | 48,810 | 48 | NORMAL |

P2 in total, clock and corrections: **+351 bytes, +0 resources** on the app stack (the carts `PutItem`
statement and its comments; every other P2 deploy measured +0), nothing on the data stack. No table,
function, route or environment variable was added. Full suite at closure: 11,249 passed, 3 skipped,
1 deselected.

**Evidence preserved:** `plans/evidence/webinar_p2/` (screenshots 01–24, `results.json`,
`corrections.json`), and §19.8 and §20.10 for the seven payments. The author's editor screenshots are not
in the repository (they show the account holder's name). **No DEV test resource was removed** and no
cleanup was performed; removal needs the author's authorization.

What closure does not change:

| Carried forward | Where |
|---|---|
| Test/live published-page isolation: **mandatory production release blocker** | §20.6 |
| Investigation of test/live isolation of the session lifecycle: **entry condition for P3** | §20.11 |
| A real Stripe refund verified: **mandatory production-readiness condition** | §20.9, from P1 |
| Every P1 production-readiness condition | §18.13 |
| Server-synchronized public flash sale countdown | `plans/TODO.md` |
| Accepted as built: cart window checked at checkout; stale open page after a manual end; ~2 s countdown tolerance | §20.9 |

DEV test resources (§19.6, §20.8) are kept until the author says otherwise. Nothing was deployed to
production. P3 has not been started and needs the author's explicit authorization.


### 20.11 P3 entry condition: investigate test/live isolation of the session lifecycle (author, 2026-12-16)

**Decision.** An investigation of test/live isolation is an entry condition for P3. Recurring sessions,
atomic registration, reminders and cancellation must not be built on an incorrectly scoped session
lifecycle.

**What was observed (read only; nothing changed, cause not established).**

- The DEV event `ev_5XH1Ufyiron` was used in test mode only, yet it holds **30 live-mode session records**
  beside the test-mode ones: every session that has reached its start, including sessions created for P1
  and P2. Those read were empty (no counters), with status `scheduled`. It is systematic, not a one-off.
- Related and already recorded: a DEV-published page can serve live mode (§20.6), and the DEV webinar page
  exists in both modes under one short link, which serves whichever mode registered the route first (§17).

**What the investigation must answer.**

1. Which code writes a session record in a mode the session was not created in (the freeze, the reminder
   run, the room, or a save), and whether it is one writer or several.
2. Whether any read crosses modes: can a live-mode record be served, counted, reminded or charged for a
   test-mode registrant, or the reverse.
3. Whether the same happens on production, read only.
4. Whether the published-page defect of §20.6 has the same root.
5. What the fix is, and whether existing stray records need cleaning (no cleanup is authorized).

The findings come back to the author for review before any P3 work. The production release blocker of
§20.6 is unchanged, and every production-readiness condition of P1 (§18.13) and P2 (§20.9) is preserved.


## 21. P3 entry investigation: test/live isolation (read-only, 2026-12-16; ACCEPTED by the author 2026-12-16, see §22)

Authorized as the P3 entry investigation only. Code was read; DEV and production tables were read (counts
and keys, no personal data); nothing was written, deployed or cleaned. **No P3 product code exists.**

### 21.1 How a published short link resolves its mode

1. A page gets a `short_code` the first time it is saved (`handlers/pages.assign_short_code`). When no page
   with that id exists yet **in the mode being saved**, a code sent by the client is kept.
2. Pages are stored per mode (`PAGE#<mode>#<page_id>`). The cross-mode copy keeps `page_id` **and**
   `short_code`, so a page's test copy and live copy carry the same short code.
3. The publish stream writes one route per short code (`runtime/publishing.register_page_route`). The routes
   table is **not** mode-scoped: its key is the short code alone, and the mode is an attribute.
4. If a route for that code already points at the same page id, registration returns early and **the mode
   is never updated**. Whichever copy was saved first owns the link for good.
5. The viewer (`handlers/test_page_serve`) looks the code up, reads `stripe_mode` from the route and serves
   that mode's artifact. A route with no mode is read as **live**.

### 21.2 Root cause of the published-page ambiguity

**One short link names two pages.** The link is keyed by code; the page is keyed by code and mode; and the
copy duplicates the code. The first writer wins and nothing repairs it. Three consequences, all from that:

- a link on the test viewer host serves the **live** page (the P2 mistake: `0YWeOhbcX32`);
- a published test page is **unreachable** by its link when the live copy registered first and is a draft
  (the viewer looks for a live artifact that does not exist);
- archiving or deleting either copy **deletes the route both share** (`deregister_page_route` deletes by
  code, without checking the mode).

Measured, read-only:

| | Routes | Codes shared by both modes | State |
|---|---|---|---|
| DEV | 20 (16 test, 4 live) | 3 | all three published in both modes behind one route: two serve test, one serves live |
| Production | 9 (8 live, 1 test) | 1 | test copy published, live copy draft, route says live: **the published test page cannot be reached by its link** |

So the defect is present on production today, in the unreachable-page form.

### 21.3 Why a live session record exists for a test-only session

It is written **on purpose**, not by a stray writer. `handlers/event_reminders.freeze_due_sessions` freezes
every session about to start **in both modes** ("an event belongs to both, a sitting to one"). Events are
deliberately not mode-scoped (`repositories/documents.events_repository`). The live record of
`occ_p2pay1797471000` holds frozen terms with `offer: None` and "That offer no longer exists.", because the
test offer has no live copy. Every session that reached its start has one (30 on the DEV event).
Production's events table is empty, so nothing of the kind exists there.

### 21.4 Same root or separate?

**Separate defects, one family.** Neither causes the other:

- the route defect is a missing mode in a **key**, plus a first-writer-wins registration;
- the live session record is a **design choice** (events shared across modes) doing what it says.

What they share is the premise that ids are identical across modes and that some records (routes, events,
leads) are shared by both. Every place such a shared record meets a mode-scoped one needs an explicit
rule, and three places have none or the wrong one (§21.5).

### 21.5 Can anything cross the mode boundary today?

| Path | How it gets its mode | Crosses? |
|---|---|---|
| Published short link | the route's single mode | **Yes** (§21.2) |
| Registration | `mode` in the request, written by the page; absent means test | Follows the page. A page served in the wrong mode registers in the wrong mode. The claim itself is not checked against the page |
| Seats | one `registered_count` per session on the shared event | **Yes.** A test registration takes a real seat. Known; P3 already moves seats to the per-mode session (§5.3) |
| Reminders | the sweep lists a session's registrants by an index with no mode in it, emails all of them, and records one "sent" mark on the shared event | **Yes.** Both modes are mailed as one audience. A registration with no recorded mode is signed as **live** (`or "live"` in `event_reminders.py` and three places in `events.py`) |
| Room and playback counters | the registration's own mode; refused if it has none | No |
| Registrant checkout | the registration's mode; a request naming the other is refused (`wrong_mode`) | No |
| Purchase and refund counters | keyed by mode on the session record | No (seven payments in §19.8 and §20.10 all landed in test) |
| Session materialization | both modes, always (§21.3) | Not a leak, but it writes a record for a mode nobody uses, and under P3 it would race the "first registration creates the session" write |

### 21.6 Minimum correction before P3

Recommended, in order. *(Approved by the author 2026-12-16 and built as P3A, §22.)*

1. **A short link names one page in one mode.** When a page is first saved in a mode, it always gets a new
   short code; a code carried over by a copy is not kept. (Alternative considered: keep one code and key
   routes by code and mode. Rejected as the minimum, because the URL carries no mode, so the viewer would
   still have to guess.)
2. **Route registration tells the truth.** It writes the page's mode, corrects a route whose mode differs,
   and refuses to repoint a code that belongs to another page. Deregistration deletes only a route that
   points at this page in this mode.
3. **The viewer does not guess.** A route with no mode is not read as live; it is not served.
4. **Sessions are materialized only in a mode that uses them:** at the first registration in that mode
   (P3's own design), and by the sweep only for a mode that already has the session. The both-modes freeze
   is removed.
5. **No absent mode is read as live** on the reminder and event paths. A registration with no mode is not
   mailed as live; P3's reconciliation assigns each old registration a mode or reports it.
6. **Existing shared codes** (three on DEV, one on production) need one copy re-coded. That is a data
   change and needs the author's authorization; it is not proposed here as part of the code change.

Items 1–3 also resolve the production release blocker of §20.6. Items 4–5 are the session lifecycle.

### 21.7 Regression tests and infrastructure impact

Tests, each failing on today's code:

- copying a page to the other mode yields a different short code; two saves of the same page id in two
  modes yield two routes;
- publishing the second copy never changes what the first link serves; each link serves its own mode's
  artifact, for `/`, `/sale` and `/flash-sale`;
- archiving one copy leaves the other copy's link working;
- a route without a mode is not served; a route is never registered without one;
- the sweep freezes nothing in a mode that has no session; a session used in test has no live record;
- a registration with no mode is never mailed or signed as live;
- reminders for a session in one mode reach only that mode's registrants, and are marked on that mode's
  session;
- a test registration does not change the live seat count (already a P3 acceptance criterion).

**Infrastructure: none expected.** No table, index, function, route or environment variable. The routes
table and its index keep their shape. Estimated under 1 KB of template change, 0 resources; to be measured
when built.

### 21.8 Amendments needed to the P3 specification

The specification already puts the mode in the session, the registration marker, the counters and the
registrant index (§5.3, §10), which is right. Against these findings it needs four amendments:

| # | Where | Amendment |
|---|---|---|
| 1 | §5.3, materialization | "The first successful registration materializes the session" conflicts with the sweep that already creates it in both modes. State one rule: created by the first registration in a mode; the sweep freezes only what exists. The registration transaction must not assume the session is new at freeze time |
| 2 | §5.6, reminders | State that the sweep runs per mode: audience from the mode-carrying index, state on that mode's session. Today's single mark on the shared event is retired |
| 3 | §5.3, old registrations | "The old index form is still read" does not say which mode an old registration belongs to. Define it (its recorded mode; if none, reported and not guessed) |
| 4 | New, before P3's first item | The published-link correction of §21.6 items 1–3. P3's public page ("always a registration") is served through these links, so recurring sessions would inherit the ambiguity |

Not needed: any change to the decision that events stay shared across modes. The findings do not require
it, provided every mode-scoped record is created and read with an explicit mode.

### 21.9 Not established

- Whether any production visitor ever reached a wrong-mode page; logs were not read.
- The cross-mode copy code itself was not traced line by line; that it keeps the short code is established
  from the stored pages (three DEV codes and one production code exist in both modes).
- The webhook's choice of mode for counters was not read in full; the seven payments all landed correctly.

## 22. P3A report: mode isolation foundation (built and verified on DEV; CLOSED by the author 2026-12-16, §22.14)

### 22.1 The author's decision (2026-12-16)

The investigation of §21 is accepted. All five corrections of §21.6 and all four amendments of §21.8 are
approved, with these qualifications:

- Events stay shared across modes. Sittings, registrations, seats, frozen terms, reminders and counters are
  isolated by mode.
- One public short code belongs to exactly one tenant, one page and one mode. A page first created in
  another mode gets its own code; later copies keep the destination's code. Registration may correct a
  mode mismatch only after verifying ownership, and never overwrites another page's route. Deregistration
  verifies ownership. The viewer never assumes live.
- No both-mode session creation. The sweep freezes booked sessions in their own modes; a first
  registration inside the freeze window creates its session with frozen terms atomically.
- A registration with no recorded mode is not assumed live. It is reported and excluded.
- The three DEV collisions may be corrected after a dry run; where both copies are published and usage is
  ambiguous, the decision comes back for review.
- Production: no data change, no deployment. A read-only proposal only (§22.7).
- P3 is split into P3A and P3B. **Stop at P3A acceptance.**

### 22.2 What was built

| Area | Change |
|---|---|
| Short codes (`handlers/pages.py`) | A page saved in a mode for the first time always gets a new code; a code carried in by a copy is dropped. A page that already exists in that mode keeps its own code whatever the request carries |
| Route registration (`runtime/publishing.py`) | No route: created with the page's mode. Same tenant, page and mode: untouched. Another page or tenant: never overwritten, logged as an error. Same page, other or no mode: corrected only when the other mode's copy is read and found not to hold the code; if that cannot be read, nothing changes |
| Route removal | Only a route that names this tenant, this page and this mode |
| Viewer and redirect (`test_page_serve.py`, `routes_resolve.py`) | A route with no mode is not served (404, logged). No path reads an absent mode as live |
| Hand-made routes (`routes.py`) | A page route made by hand records the request's mode |
| Sessions (`domain/webinar_sales.py`, `handlers/leads.py`) | A registration books the session in its own mode: inside the 30-minute window, one conditional write creates the record with frozen terms and the first seat; outside it, the record and the seat. Nothing is written for the other mode |
| Sweep (`event_reminders.py`) | Freezes and reminds only modes in use: those with a session record, else those recorded by the session's registrants. Reminder marks are stored on that mode's session. A registrant who registered after a reminder's moment is not sent it |
| Seats | Counted per mode on the mode's session record. The shared count is kept as a total and used only for registrations older than P3A |
| Cancellation and announcements (`events.py`) | Notices are sent per recorded mode with that mode's links; the seat is released in the registration's own mode |
| Registrations with no mode | Counted (`unplaced` in the sweep's result), logged at error level without the address, and excluded from reminders, cancellation notices and new-session announcements |

New: `src/stripe_link/domain/short_links.py` (the decision about a shared code, pure),
`scripts/short_code_isolation.py` (audit, dry run, DEV-only apply, rollback).

**Tests.** `tests/test_published_route_and_session_isolation.py` (40) holds the eight tests of §21.7 plus
ownership-safe route updates, repeated copy-to-mode, mode-less routes and the preservation of an existing
published link; `tests/test_short_code_isolation_plan.py` (10; the last test and the report-only same-mode check were added after the DEV deploy and are used by the script alone). Seven older test files were updated where
they asserted the old behaviour (absent mode read as live, both-mode freeze, marks on the shared event).
Full suite: **11,301 passed, 3 skipped, 1 deselected** (the known video-gallery test).

### 22.3 Infrastructure and permissions (measured)

| | Bytes | Resources | Status |
|---|---|---|---|
| App stack, deployed to DEV | 632,320 of 1,000,000 | 321 of 500 | NORMAL |
| Change against the deployed stack | **+0** | **+0** | |
| Data stack | 48,810 | 48 | NORMAL, unchanged |

No template file changed. **No permission changed:** the leads function already had read and write on the
events table (where session records live) and read on offers and products; the reminder and events
functions already read registrations; the publish function already read pages. No table, index, function,
route or environment variable was added.

### 22.4 DEV migration

Dry run first (`plans/evidence/webinar_p3a/dev_dry_run_before.json`). DEV had 20 routes (16 test, 4 live),
**no route without a mode**, and three codes shared by a page's two copies, all three with both copies
published:

| Code | Page | Link served | Stored registrations by recorded mode | Decision |
|---|---|---|---|---|
| `0ZbpbfQlnMW` | Security Mini Cam landing page | test | none | **Migrated.** Test copy keeps the code; live copy re-coded to `0cHifuPQTEe` |
| `0Yro1ySaviK` | Newsletter webinar page | test | 13 test, 2 live | **For review** (§22.8): two registrations were recorded as live through a link that serves test |
| `0YWeOhbcX32` | Digital Marketing 101 landing page | **live** | none | **For review** (§22.8): the link is on the test host and serves the live copy |

Result (`dev_apply.json`, `dev_dry_run_after.json`, `p3a_routes_after.txt`): 21 routes (16 test, 5 live).
The old link still serves the test copy; the new link serves the live copy; all 21 page routes answer 200
and each page states the mode its route names; every route's page holds that route's code. Sites refer to
pages by page id, not by short code, so no Site changed.

**Before-state and rollback.** `plans/evidence/webinar_p3a/dev_before_state.json` holds the route as it
was and the codes changed. To undo:
`python scripts/short_code_isolation.py --env dev --rollback plans/evidence/webinar_p3a/dev_before_state.json`
(restores the live copy's code, removes the new route, restores the old route). Not run.

**Also found, not part of the authorization and not changed:** on DEV one code (`0bxbuEBdsOW`) is held by
five different test-mode pages (shipping test fixtures `page_S1shipFlask`, `page_S3…`), so four of them
cannot be reached by their own link. They are different pages, not copies, and were written around the
application's code allocation. Production has none. The audit now reports this case.

### 22.5 Verification on DEV

Test mode was positively confirmed on each page before any checkout request; no request was made to a
page that states live mode beyond loading it.

| Check | Result |
|---|---|
| Every page route (21): link answers, page states the route's mode, `/sale` and `/flash-sale` answer as before | Pass |
| Browser: migrated test link, new live link, webinar page, a commerce test page, an unknown code (404) (`p3a_links.txt`) | Pass |
| Browser regression of the three P2 commerce pages, 12 price rows across `/`, `/sale`, `/flash-sale`: shown price equals the price asked, each reaches a test Stripe session | Pass (12 unpaid test sessions created) |
| First copy to the other mode, on a test page of mine as a draft: carried `0cH3sk4sDb6`, stored a different code; second copy kept that code; source link served test throughout; deleting the copy left the source route untouched (`p3a_copy_to_mode.txt`). The copy was removed again | Pass |
| Session at 19:00, swept by the code before P3A: a frozen record in **both** modes, nobody registered | The defect, for contrast |
| Session at 19:30, inside the freeze window after the deploy, nobody registered | No record in either mode |
| Registration in test for that session through the page in a browser | One test record: frozen with the room offer's terms, 1 seat. **No live record** |
| Registration in test for a session the next morning | One test record: not frozen, 1 seat. No live record |
| Sweep run by hand | `events 1, notices 0, sent 0, failed 0, unplaced 0, frozen 0`; no live record created |

DEV registrations by recorded mode: 25 test, 2 live, **1 with no recorded mode** (excluded from automated
actions, as decided).

### 22.6 Deviations and what is not done

- **A reminder actually delivered per mode was not observed on DEV.** No reminder fell due during the
  verification (both registrations were made after their reminders' moments). The behaviour rests on the
  tests.
- **Leases and attempts do not exist yet** (§5.6); they are P3B and will live on the mode's session.
- **Cancellation in P3A** is the notices per recorded mode and the per-mode seat release. Calendar updates
  and expiry of open checkouts are P3B.
- The public page's "seats left" and the dashboard's "N registered" still show the shared total.
- Registrations made before P3A have no per-mode count, so they are counted against both modes. DEV only;
  production has no events.
- An old registrant in a mode with no session record, while the other mode has one, is not swept; the
  freeze on first use still protects their purchase.
- ~~The mode of a registration is still what the request states; it is not checked against the page.~~ Corrected, §22.10.
- `handlers/experiments_resolve.py` still defaults an absent mode to live. Not touched: outside this scope.
- The two DEV collisions of §22.8 and the five-page shared code of §22.4 remain.
- The claim that the test-host link was only ever handed out for the test copy is my reading of the
  dashboard, used to send the live-serving case to review rather than decide it.

### 22.7 Production: read-only proposal (nothing changed, nothing deployed)

Read on 2026-12-16 (`plans/evidence/webinar_p3a/prod_proposal_read_only.json`): 9 routes (8 live, 1 test),
**no route without a mode**, no code shared by pages of one mode, no events, and **one** shared code:

| Code | Test copy | Live copy | Route today | Proposal |
|---|---|---|---|---|
| `0Z5hzaa6DIW` (Freeze-Dried Beef Liver landing page) | published | draft | live | The published test copy keeps the code; the live draft gets a new one |

Order, so that no public link breaks:

1. **Deploy the P3A code.** No stored route changes on deploy. The eight other links keep serving exactly
   what they serve; there are no mode-less routes for the viewer to stop serving. The shared link is not
   corrected yet, because the live draft still holds the code and registration will not take a code that
   another copy holds.
2. **Run the audit read-only** on production and compare it with the file above.
3. **Run the migration** for the one code, keeping the before-state: the live draft is re-coded, then the
   published test copy is re-saved, which corrects the route to test. The link then serves the published
   test page, which it cannot do today.
4. **Verify**: every route answers and states its mode; the audit shows no shared code.
5. Rollback is the script's `--rollback` with the before-state file.

The script refuses `--apply` and `--rollback` outside DEV; a production run needs that guard lifted under
the author's separate authorization. Not established: what the shared production link returns to a visitor
today (it was not requested). **The production isolation blocker stays open** until steps 1–4 are done
and verified.

### 22.8 Decisions for the author (all three decided 2026-12-16, see §22.9 and §22.11)

1. **`0YWeOhbcX32` (Digital Marketing 101, DEV).** Both copies are published and the link serves the live
   copy. Keep the code on the live copy (the link keeps doing what it does; the test copy gets a new
   link), or give it to the test copy (the live copy gets a new link)? No stored registration refers to it.
2. **`0Yro1ySaviK` (webinar page, DEV).** The link serves test and 13 registrations are test, but 2 were
   recorded as live. Recommended: the test copy keeps the code and the live copy gets a new one. The two
   live-recorded registrants' links carry the old code, so they would keep opening the test copy, exactly
   as they do today; nothing gets worse for them, but their recorded mode and the page they open disagree.
   It is brought back because the usage is mixed.
3. **The five-page shared code on DEV** (§22.4): leave, or re-code four of the fixtures?

P3B is not started.

### 22.9 Conditional acceptance and the author's decisions (2026-12-16)

P3A is conditionally accepted: the direction, the implementation, the measurements and the reported
regression results are approved. Formal closure needed the corrections below.

| Subject | Decision |
|---|---|
| `0YWeOhbcX32` Digital Marketing 101 | The live copy keeps the code; the test copy gets a new one |
| `0Yro1ySaviK` newsletter webinar | The test copy keeps the code; the live copy gets a new one. First investigate the two live-recorded registrants; reclassify nothing, invalidate no link, bring ambiguity back |
| `0bxbuEBdsOW` shipping fixtures | Authorized P3A work. The current route owner keeps the code; the other four pages get their own |
| Registration mode | The server establishes it from a validated registration context (tenant, page, registration product, event). A mismatch is refused with no registration, session, seat or mail. Both directions; existing primitives; no webinar-specific routing |
| Per-mode reminder delivery observed | Mandatory P3B acceptance |
| Leases and attempts; cancellation's calendar and checkout expiry | P3B as planned |
| Shared seat counts on the public page and the dashboard | **Mandatory P3B correction:** both show mode-specific counts |
| Audit test added after the deploy | Accepted |
| Empty sessions written by the old sweep | Left untouched |
| The registration with no recorded mode | Still excluded from mode-dependent automated actions |

### 22.10 Registration authorization (built)

**The mode of a registration is the server's.** It is the mode our records give the page at the address
the registration was made on. The request's own mode is only compared with it.

- **Where the mode comes from** (`return_url_policy.served_mode`, on the primitives that already decide
  where a checkout may return a buyer): a host that is the tenant's own belongs to one Site, and a Site is
  stored in one mode; on a shared host the path must name something of this tenant's that carries a mode:
  the CDN paths state it, the test viewer's short code names a route that records it, a creator username
  names a Site. Anything else, an unreadable record, or an address both modes answer to establishes
  nothing. Nothing is ever defaulted.
- **What must belong together** (`domain/leads.registration_refusal`): the claimed mode equals the
  established one; the page exists for this tenant in that mode and presents this offer; the event is the
  one a product of this offer registers people for.
- **Where it runs** (`handlers/leads.py`): before the event is read and before any write. A refusal is a
  403 with a reason code, logged by reason, host and ids, never with the address or the body.
- **Not a new routing mechanism.** No route, table or function was added.

Scope: webinar registrations, including "tell me about the next session". An ordinary lead names no event,
starts nothing mode-dependent and is unchanged.

**Tests.** `tests/test_registration_authorization.py` (25): a test page claiming live and a live page
claiming test are both refused and nothing is written (no registration, no session record in either mode,
no seat, no notification, no mail); a valid registration is recorded in its page's mode in both modes; an
address that establishes no mode, a page absent in that mode, a page of another offer and an event the
offer does not register for are refused; every kind of address resolves as stated above. Fifteen older
tests that registered without a verifiable page now state one (`tests/registration_fixtures.py`).

**Infrastructure and permissions (measured).** App stack **+1,088 bytes, +0 resources**, to 633,408 bytes
and 321 resources, NORMAL. Data stack unchanged (48,810 bytes, 48 resources). **One permission added:**
the leads function may read the routes table (read only), because a registration on the test viewer
names a short code. Six environment variables reach the function through the catalog (the routes table
and the four shared host names, plus the creator-serving flag its imports read).

### 22.11 The two live-recorded registrants, and the DEV migrations

**Investigation (read-only; no address or name was printed or stored in evidence).**

| | Registration 1 | Registration 2 |
|---|---|---|
| Made | 2026-12-15 00:09 Denver | 2026-12-15 15:52 Denver |
| Recorded mode | live | live |
| Address recorded | the **preview** link of the shared code | the same preview link |
| Browser | desktop, not automated | desktop, not automated |
| Email | a real-looking address (not the SES simulator) | a real-looking address |
| Purchases, funnel marks, orders | none | none |
| Stripe transactions | none: there is no purchase or order to carry one | none |
| Attendance | none | recorded |
| Live session record for its session | none exists | none exists |

On 2026-12-15 the shared code served the **live** copy (my own P1 browser scripts of that day say so and
worked around it). So the page these two people saw stated live, and the server recorded what it was
told. They are a consequence of the isolation defect in this sense: on DEV a preview link meant for
testing served the live copy. **Whether either was meant as a live registration cannot be established
from the records.** Nothing was reclassified. Their link carries the old code, which stays with the test
copy, so it answers exactly as before the migration (200, a page stating test). Their recorded mode
(live) and the page their link opens (test) still disagree. **Brought back for the author: leave them as
they are, or rule on their mode?**

**Migrations** (dry run `dev_dry_run_2_before.json`, changes `dev_apply_2.json`, before-state
`dev_before_state_2.json`, all in `plans/evidence/webinar_p3a/`):

| Code | Keeps it | New codes |
|---|---|---|
| `0YWeOhbcX32` | live copy of Digital Marketing 101 | test copy: `0cHn6c3H7jM` |
| `0Yro1ySaviK` | test copy of the webinar page | live copy: `0cHn6cRgcuu` |
| `0bxbuEBdsOW` | `page_S3perItem001`, the route's owner | `page_S1shipFlask` `0cHn6coOXK4`, `page_S3destFlat01` `0cHn6coOXK5`, `page_S3liveFlat01` `0cHn6coOXK6`, `page_S3livePerIt1` `0cHn6coOXK7` |

Affected references: 15 test and 2 live registrations carry `0Yro1ySaviK` in their address and keep
working (above); none carries the other two codes. No Site stores a short code; Sites name pages by id.

Rollback, not run:
`python scripts/short_code_isolation.py --env dev --rollback plans/evidence/webinar_p3a/dev_before_state_2.json`
(and `dev_before_state.json` for the first migration).

### 22.12 Final verification on DEV

| Check | Result |
|---|---|
| Full suite | **11,330 passed, 3 skipped, 1 deselected** |
| Duplicate short codes, all pages, tenants and modes | **None.** 27 pages in 2 tenants hold 27 distinct codes; no page lacks one; no code shared across modes or within a mode (`dev_dry_run_2_after.json`) |
| Route ownership and mode | 27 routes (21 test, 6 live), none without a mode; every route's page holds that route's code; every link answers 200 and its page states the route's mode (`p3a_routes_after_2.txt`) |
| Real browser, 12 migrated and kept links (`p3a_links_2.txt`) | Each states the expected mode |
| Site routes | No Site record changed. The test Site serves the webinar page at its own address, stating test. Two Site home addresses answer 404; no before-state was taken for them, and nothing in this work writes Sites |
| Existing registration links (`p3a_reg_links_before.json`, `_after.json`) | Every recorded address answers as before, stating the same mode. Four registrations made on the test Site's address answer 403 to a plain request before and after, and 200 in a browser |
| Valid test registration through the page in a browser | 201; one test session record, one seat, no live record |
| Test page claiming live; live page claiming test (`p3a_registration_auth.txt`) | Both 403 `registration_mode_mismatch` |
| No page address (either claim); another page's link | 403 `registration_context_unverified` |
| An event the offer does not register for | 403 `registration_event_not_on_offer` |
| After the six refusals | Registrations, session records in both modes, the seat count and notifications all unchanged |
| Commerce regression, 12 price rows in a browser | Pass (12 more unpaid test sessions) |

A valid **live** registration was not made on DEV: it would create live records there. Both modes are
covered by the automated tests.

### 22.13 Still open at formal acceptance

- The author's ruling on the two live-recorded registrants (§22.11).
- Found while testing, not changed: a "tell me about the next session" request that names its event is
  rejected by the lead validator ("event_id and occurrence_id must be given together"). Read from the
  code and a unit test, not reproduced on DEV. Outside this scope.
- Carried to P3B as decided: per-mode reminder delivery observed; leases and attempts; calendar updates
  and checkout expiry on cancellation; mode-specific seat counts on the public page and the dashboard.
- Production: unchanged and undeployed. §22.7 stands, with one addition to its step 1: the deploy now
  also adds the leads function's read grant on the routes table. The isolation blocker stays open.

### 22.14 P3A CLOSED (author, 2026-12-16)

> P3A is formally ACCEPTED and authorized for closure. The implementation, DEV migrations, registration
> authorization, regression results and infrastructure measurements are approved.

**The two live-recorded DEV registrations stay classified as live.** The recorded mode accurately reflects
the page served at the time. Their intent cannot be established, so their records are not reclassified,
deleted or altered and their access tokens are not invalidated. **Historical exception:** their recorded
address is the preview link of `0Yro1ySaviK`, which now opens the test copy, while their recorded mode is
live (`lead_57f9c9cf…`, `lead_7edaca07…`; §22.11).

Carried into P3B by this decision:

- Verify that these two links and credentials cannot authorize cross-mode room access, checkout, seat
  changes, reminders or counters.
- Include both registrations in the reconciliation report.

Other decisions at closure:

- The routes-table read permission is approved, subject to least privilege (it is `DynamoDBReadPolicy` on
  that one table).
- All evidence, both rollback procedures and the DEV test resources are preserved.
- **A valid live-mode registration verified end to end is a production-readiness condition.**
- The two Site home-page 404s are recorded in `plans/TODO.md` as an investigation, not a confirmed
  regression. No repair in this phase.
- "Tell me about the next session" joins P3B acceptance: reproduce the validator issue, correct it if
  confirmed, verify the no-upcoming-sessions fallback end to end.

**Final measurements at closure:** app stack 633,408 bytes and 321 resources, NORMAL; data stack 48,810
bytes and 48 resources, NORMAL. P3A total: +1,088 bytes, +0 resources, one read-only grant. Suite 11,330
passed, 3 skipped, 1 deselected.

**P3B is authorized** with thirteen mandatory items: (1) recurring schedule calculation with time zones,
DST and overlap validation; (2) computed future sessions, materialized only when required; (3) atomic
registration, seat reservation and email deduplication; (4) mode-specific counts and seat availability on
the public page and the dashboard; (5) reconciliation of existing registrations and sittings, reporting
ambiguous legacy records without guessing; (6) recoverable, mode-specific reminders with leases, attempts
and actual DEV delivery verification; (7) booked sessions preserved when rules change; (8) cancellation,
calendar updates and expiry of outstanding checkouts; (9) server-enforced late join; (10) automatic
horizon renewal and safe republishing; (11) mandatory publishing failure alarms; (12) Events editor
schedule controls and session management; (13) a working next-session notification fallback. Existing
primitives and the P3A foundation are reused; no unnecessary table, function or service. The original P3
acceptance criteria (§11) apply as well. **Stop at P3B acceptance; P4 needs explicit authorization.**

Unchanged: no production deployment, reconciliation, data migration or unrelated cleanup. The production
published-page isolation blocker, real Stripe refund verification and every P1 and P2 production-readiness
condition remain in effect.

## 23. P3B report: recurring sessions (built and verified on DEV; CLOSED by the author 2026-12-17, §23.26)

Built to §5, §7.2, §7.3, §11 and the thirteen items of §22.14. DEV only. Nothing was deployed to, read
for reconciliation from, or changed in production. **P4 is not started.**

### 23.1 What was built, by mandatory item

| # | Item | What exists |
|---|---|---|
| 1 | Schedule calculation | `domain/event_schedule.py`: `weekly_times` and `every_n_hours` in the schedule's own time zone; a local time that does not exist is skipped, one that occurs twice yields the earlier; overlap and "more often than hourly" are refused with the numbers; `starts_on`/`ends_on` |
| 2 | Computed sessions | A session's id encodes its start (`occ_s<epoch>`); nothing is stored until somebody registers. The session's record is created by the first registration, in that registration's mode only |
| 3 | Atomic registration | One transaction: marker (one person, one seat), registration, seat, and a check that the event is still the revision the request read. Outcomes: registered, duplicate, full, cancelled, event changed, busy |
| 4 | Per-mode counts | The dashboard's session list and the public page each show the count of their own mode, never the sum. The page's count is refreshed by the sweep (§23.5, deviation 1) |
| 5 | Reconciliation | `domain/registration_reconciliation.py`, `scripts/reconcile_webinar_registrations.py`. Dry run by default; the script refuses to apply on production. §23.3 |
| 6 | Recoverable reminders | Per mode, on the mode's session record: lease (600 s), up to 3 attempts, a per-recipient mark so a killed sweep repeats nobody, failures counted and shown. Unsent confirmations are re-sent by the sweep |
| 7 | Booked sessions kept | A rule change never moves or removes a booked session: its record keeps its start and time zone, its registrants keep links, reminders and calendar entry, and it takes no new sign-ups |
| 8 | Cancellation | `POST /events/{id}/sessions/{occurrence_id}/cancel`: registrants mailed in their own mode with a calendar cancellation, open Checkout Sessions expired, completed orders untouched, registration and checkout refused from then on. A recording-length change asks first, then sends calendar updates (same entry, higher sequence) |
| 9 | Late join | Decided by the server from the event's `late_join_minutes`; the page only offers what the server will accept |
| 10 | Horizon and republish | A recurring event's page is written out 30 days ahead (up to 90 until `sessions_shown` sessions are found; at most 300). The sweep asks for a new render when under 7 days are left. A re-render is a one-attribute request made only while the page is still published: it cannot undo an edit or re-publish a page its tenant unpublished |
| 11 | Alarms | Two metrics (`RenderDroppedPermanently`, `HorizonNotRenewed`), two alarms, one SNS topic with an email subscription (decision J) |
| 12 | Editor | Schedule kind, time zone, days, times or every-N-hours, dates, sessions shown, seats; a preview computed by the server; a list of booked and upcoming sessions in the dashboard's mode with Cancel; the stale-save message with Reload; the length-change confirmation |
| 13 | Next-session fallback | §23.2 |

Also built because P3B needed it: the render guard of §14.6 (`domain/publish_guard.py`: a render writes
only while the stored page is still the page it was rendered from, checked again at the first write);
saves decided against what they replace (`domain/event_changes.py`, optimistic revision, 409 on a stale
editor); notices as recoverable deliveries shared by reminders, cancellations and updates
(`domain/session_notices.py`).

No new table, function or service. Sessions, markers and notice state live in the events and leads tables.

### 23.2 "Tell me about the next session": reproduced, corrected, verified

**Confirmed.** The page sent an event and no session, which is what the request means, and the stored
registration check refused it: `400 invalid_lead, "event_id and occurrence_id must be given together"`.
Everybody who asked got an error. Corrected in `validate_lead_submission` (an event with no session is
accepted exactly when the request asks for the next one). Two further corrections: somebody who asks twice
is told once, and a recurring schedule that starts producing sessions again counts as a new session.

Verified on DEV in a browser: a page whose only session had run (`/published/0cI1x1qnl5s`) showed
"Registration has closed" with the form under "Tell me about the next one"; the request was accepted and
stored as an interest holding no seat; adding a session to the event marked it announced
(`next_announced_at`) and mailed the SES simulator address.

### 23.3 Reconciliation on DEV, and the registrations it could not place

Applied on DEV after the deploy (run `rec_9ca8dc539bb8`). Reports before, applied and after are in
`plans/evidence/webinar_p3b/`; they hold ids only.

| | Count |
|---|---|
| Sessions examined (both modes) | 69 |
| Seeded with the true count and markers | 14 (12 test, 2 live) |
| Empty records left untouched (the old sweep's) | 55 |
| In agreement after the run | 14 of 14 |
| Registrations not placed | 1 |

- Two sessions held one person several times: 13 registrations are 2 people (`occ_sample_future`), and 4
  are 2 people (`occ_hr5cf28d84`). Each person now holds one seat.
- The count on the event document was wrong for both (14 against 3 people; 4 against 2). It is reported
  and not written: that number is no longer used where a session has its own count.
- **Not placed, not guessed:** `lead_ea055707…`, which recorded no mode. It is listed and left exactly as
  it is, and stays out of every mode-dependent action.
- **The two historical live registrations** (`lead_57f9c9cf…`, `lead_7edaca07…`) are in the report, placed
  in live-mode sessions of the event as their records say. Their documents were not written.

**Chunked migration (the qualification owed before P3).** A session is marked `reconciling`; registration
for it then answers "try again" until the mark is lifted; markers are written 25 at a time, each only
where absent; the count is set, never added to, in the write that lifts the mark. A run that dies leaves
the mark and the next run finishes the session. A seat given back during those seconds is found by a
second read and counted out.

### 23.4 A registration acts only on a page of its own mode

**Found while proving the carried condition.** Every registrant action already read and wrote only the
registration's recorded mode. But the page never said which mode it was published in, so a live-recorded
registration opened on a test page was given its live room and could have started a live-mode checkout
from it. Corrected: the event section carries the page's mode, every registrant request states it, and
the server refuses a mismatch (the same bare answer as a wrong token; checkout answers `wrong_mode`).

Verified on DEV for both historical registrations, presented as the test page presents them
(`evidence/webinar_p3b/historical_live_registrations_on_test_page.json`): room, watching and seat return
refused with no room state; both checkout sources refused with `wrong_mode`; the registration, its
live session record and the test session record byte-identical before and after. Reminders and counters
are written per mode from the mode's own session record (tests: `test_registration_on_the_other_modes_page`,
`test_published_route_and_session_isolation`).

### 23.5 Verification on DEV

Test data, test mode only: event `ev_P3BrecurDev1` (hourly, 3 seats, late join 15 min), page
`/published/0cHzM6FewPQ`; event `ev_P3BendedDev1`, page `/published/0cI1x1qnl5s`; draft page
`page_P3BalarmDev1` (its offer does not exist, on purpose). All registrations used SES simulator addresses.

| Check | Result |
|---|---|
| Public page, real browser | Test mode asserted first. 300 sessions written out; the picker offered "Join now" for the running session and the next 3 |
| Join now | Registered and went straight to the room; room phase live; every request carried `mode: test` |
| Same email twice | Both answered 201 with the same shape; one seat |
| Two simultaneous requests for the last seat | One 201, one `409 registration_full`; 3 of 3 |
| Full, invented id, past id | `registration_full`, `registration_unknown`, `registration_passed` |
| Other mode | The live view of the same session: 0 registered, open, no record |
| Cancel a booked session | Notice sent to 1; the open test Checkout Session ($27, unpaid) became `expired` at Stripe; registration then refused; a second Cancel sent nothing and left the checkout |
| Rule change under a booked session | The 10 PM session (3 registrants) kept and closed to sign-ups (`registration_closed`); a session of the new rule accepted a registration |
| Stale save | `409 event_changed`; nothing saved |
| Recording length | Refused outright while a booked session was running (`session_frozen`); afterwards asked first ("2 booked sessions with 4 registrants"), and on confirmation sent 4 calendar updates |
| Seat limit below registered | `409 seat_limit_below_registered` |
| Seats on the page | After the next sweep the page showed 2 left for a session with 1 of 3 taken; the kept session closed |
| Forced render failure | Saving `page_P3BalarmDev1` dropped its record permanently, emitted the metric, and moved `jb-render-dropped-dev` from OK to ALARM at 04:09 UTC |
| Editor, real browser on the deployed dashboard | Schedule kinds, preview, a refused rule, booked sessions with per-mode counts, the stale-save message. The API was answered with bodies captured from the real DEV API: no signed-in session is available to me |

**Defects found by the DEV run and fixed before this report** (each has a test that fails without the fix):

1. Every written-out session carried its own calendar file: a 448 KB page. One file is now shared.
2. **The render guard abandoned every render of a page whose renderer adds to its own copy** (it compared
   the copy, not what the record carried). The DEV webinar page never re-rendered. The fakes passed.
3. The page-mode gap of §23.4.

### 23.6 Tests, and the §11 acceptance criteria

Suite: **11,510 passed, 3 skipped, 1 deselected** (the known video-gallery route test). Every §11
criterion has a test: 25 registrants kept across a rule change; last seat; part-way failure; same email;
two events and two tenants at one instant; a wrong count reported and seeded; a sweep killed after
claiming and half-way through its recipients; cancellation; length change; both clock changes; overlap;
invented and past ids; a stale save; edit, unpublish and archive during a render; unpublish against the
sweep; the dropped-render metric; a sparse schedule. New files: `test_event_schedule`,
`test_atomic_registration`, `test_recoverable_reminders`, `test_event_changes`, `test_publish_guard`,
`test_event_horizon`, `test_registration_reconciliation`, `test_registration_on_the_other_modes_page`.

### 23.7 Infrastructure (measured by the deploy)

| Stack | Before | After | Status |
|---|---|---|---|
| App | 633,408 B, 321 resources | **640,728 B, 325 resources** (+7,320 B, +4) | NORMAL |
| Data | 48,810 B, 48 resources | unchanged | NORMAL |

The four resources: the SNS topic, its email subscription, two alarms. Three routes on the existing
events function (schedule preview, session list, cancel). Grants added: events function: send raw email,
read the tenant's Stripe keys and the platform secret (to expire a checkout); sweep: update on leads and
pages (per-recipient marks, the re-render request), read the pages bucket (the horizon stamp), send raw
email. The public leads function gained nothing.

### 23.8 Deviations and what is not done

1. **Seats on the public page can be up to one sweep (15 minutes) behind.** The page is static; the sweep
   re-renders a mode's pages when a limited session's count has moved. It cannot oversell: the server
   counts the seat at registration and refuses a full session. Refreshing at once would mean giving the
   public leads function write access to the pages table, which I did not do without a decision.
2. **Live-mode reminder delivery was not observed on DEV.** There is no live registration page for a test
   event on DEV, and making one would create products in the live Stripe account. Test-mode delivery was
   observed (§23.9); per-mode separation is covered by tests.
3. **The alarm's email subscription is unconfirmed.** `support@juniorbay.com` has a confirmation message
   from AWS; until somebody clicks it the alarm changes state and notifies nobody.
4. **Checkout expiry is not retried by the sweep.** If Stripe is unreachable during a cancellation, the
   notices are finished by the sweep but the checkout is expired only by pressing Cancel again.
5. **A page rendered before this deploy states no mode** until it is rendered again, and is served as
   before. On DEV the webinar page was re-rendered. In production every event page must be re-rendered
   as part of the release.
6. **The two historical live registrations will be sent live-mode reminders** for `occ_sample_future` (about
   16 days out) now that their session has a live record, with a link that opens the test page, where
   their room is refused. This follows from leaving them live; it is listed so it is not a surprise.
7. A duplicate registration's reply carries an id and token that open nothing (by design, §10.5); the
   working link is in the re-sent confirmation.
8. A dense schedule makes a large page: hourly sessions add about 70 KB (327 KB against 259 KB for the
   existing webinar page).
9. Stale markers (a marker whose registration was later archived by an older code path) are not searched
   for by the reconciliation; none can arise from registrations made before markers existed.
10. A manual event's overlap is not re-checked when the recording length changes.
11. The editor's Cancel was exercised through the API and its button seen in the browser; it was not
    clicked from a signed-in dashboard session.

### 23.9 Reminder delivery observed on DEV

The 10 PM PST session of `ev_P3BrecurDev1` (06:00 UTC), three test-mode registrants, **after** its rule
had been changed so that the schedule no longer produces it:

| Notice | When (UTC) | State on the test session record | Per-recipient marks |
|---|---|---|---|
| Day-before reminder | 04:09 | sent, 0 recipients (nobody had registered a day ahead) | none |
| Calendar update (length change, revision 4) | 04:21:05 | sent, 3 recipients, 1 attempt, 0 missed | all three |
| One-hour reminder | 05:09:42 | sent, 3 recipients, 1 attempt, 0 missed | all three |

The live mode has no record of that session and was sent nothing. The sweep's log holds no error or
warning for the run. Mail went through SES to simulator addresses, so "sent" means SES accepted it; no
inbox was read. The cancellation notice of the 11 PM session: sent, 1 recipient, 1 attempt.

### 23.10 Decisions for the author

1. **Acceptance of P3B.**
2. Whether seats on the public page may lag one sweep (§23.8-1), or the leads function should be allowed
   to request the re-render at once.
3. Whether the two historical live registrations should still receive live-mode reminders (§23.8-6).
4. Somebody to confirm the alarm subscription (§23.8-3).

Preserved: all P3B DEV test resources, the reconciliation reports, and the event document before the rule
change. DEV rollback of the reconciliation is the `before` report: it lists every count as it was; the
markers it wrote carry `reconciled: true`.

### 23.11 Conditional acceptance (author, 2026-12-16) and what it required

The author accepted the architecture, the DEV verification, the reconciliation, the regression suite and
the infrastructure measurements, and required the following before formal closure.

| # | Required | State |
|---|---|---|
| 1 | Accept the 15-minute seat-count lag; no pages write access for the public leads function; verify a visitor refused a full session is told why and can pick another | **Decided. Defect found and corrected, verified in a browser on DEV (§23.12)** |
| 2 | Keep both historical live registrations and their classification; suppress their automated reminders, recorded explicitly, with no false "sent", no reclassification, no token change, no general subsystem | **Done on DEV (§23.13)** |
| 3 | Checkout expiry that survives a Stripe failure during cancellation, retried by the existing sweep | **Built; verified on DEV with a controlled failure and a real open test-mode checkout (§23.14)** |
| 4 | After the author confirms the SNS subscription: verify it, trigger a controlled alarm, restore | **WAITING on the author: the subscription is still `PendingConfirmation` (§23.15)** |
| 5 | Dedicated DEV resources and instructions for a signed-in editor walkthrough | **Prepared (§23.16); the walkthrough itself is the author's** |
| 6 | Live-mode reminder delivery, re-rendering every event page, and every earlier condition carried into production readiness | **Recorded (§23.17)** |
| 7 | Full suite, capacity, DEV deploy, results here, remaining deviations | **Done (§23.18)** |

### 23.12 A full session, as the visitor meets it

**The decision.** Seats shown on a public page may be up to one sweep (15 minutes) old. The public leads
function is not given write access to the pages table. The registration transaction is what prevents
overselling, and it is unchanged.

**What was wrong.** The server refused correctly (`409 registration_full`), and the page then said
"Something went wrong. Please try again." The form treated every refusal as a failure, left the full
session selected, and gave no reason. Trying again produced the same sentence for ever.

**What it does now.** `runtime/html.py`: a `409` whose code begins `registration_` is carried to the
visitor in the server's own words, and when other sessions are still offered the page adds "Please
choose another available session." The refused session is removed from the picker at once and the next
one is selected; the button works again. When no session is left the page moves to its ended state,
which asks to be told about the next one. The same path serves a session that was cancelled, has started
or is closed. The server's sentence for a full session is now "This session is full."

**Verified on DEV in a real browser** (`plans/evidence/webinar_p3b/full_session_refusal_dev.json`), on the
test page `/published/0cID5r2MI8u` (3 seats per session):

| Step | Observed |
|---|---|
| Page loaded; picker shows 8:00 AM, 10:00 AM, 12:00 PM, each "3 left" | as expected |
| Three other people register for 8:00 AM, straight to the server | 201, 201, 201 |
| The page, not reloaded, still says "3 left" for 8:00 AM | stale, as the decision accepts |
| The visitor submits for 8:00 AM | `409 registration_full`; no registration made |
| What the visitor reads | **"This session is full. Please choose another available session."** |
| The picker | 8:00 AM gone; 10:00 AM, 12:00 PM, 2:00 PM offered; 10:00 AM selected; button usable |
| The visitor submits again | 201, registered for 10:00 AM |

### 23.13 Reminders withheld from the two historical live registrations

**Where it is recorded.** On the **live** record of each one's session (`SITTING#live#ev_5XH1Ufyiron#…`),
the attribute `reminders_withheld[<lead id>] = {reason, at}`. The reason is written out in full: registered
on DEV while its page served live; the page is test-mode now; the reminder's link would open a page that
refuses this live registration; withheld by decision of 2026-12-16.

**What reads it.** The sweep, when a reminder comes due: registrations named on that session's record in
that mode are set aside, counted (`withheld` in the sweep's totals) and logged. If others are due the
same reminder they are sent it and the count of recipients is theirs alone. If nobody else is, the
reminder is settled as `withheld`, a state of its own. It is never `sent`.

**What was not done, on purpose.** The registrations are byte-identical before and after (SHA-256 of
each record compared); both are still recorded live; no `reminded_…` mark was written; no token changed.
There is no setting, route or screen for withholding: the only writer is
`scripts/withhold_reminders_dev_historical_live.py`, which names these two ids and DEV in its source and
takes no option that changes either. The session list reports the count (`reminders_withheld`) and the
editor does not raise it as a problem, because it is not one.

| Registration | Session | Starts | Written |
|---|---|---|---|
| `lead_57f9c9cf…` | `occ_sample_future` | 2027-01-01 17:00 PST | withheld, 2026-12-17 05:40 UTC |
| `lead_7edaca07…` | `occ_hrbebee2f7` | 2026-12-15 (over) | withheld, same run; recorded for completeness, no reminder was ever due again |

A second run of the script changes nothing ("already withheld since …").

**Scope, stated so it is not assumed.** It withholds the two reminders (day before, one hour before). A
cancellation or changed-length notice would still be sent, since those carry no link into the room and
tell a registrant something they need; and it applies to these sessions only. The `withheld` state on
`occ_sample_future` will first be written when its day-before reminder comes due (2026-12-31); until then
the behaviour rests on four tests (`RemindersWithheldFromNamedRegistrations`).

### 23.14 Checkout expiry that survives Stripe being unreachable

**What cancelling does now.** In order: the event records the cancellation; each mode's record of the
session is marked cancelled, which is what refuses registration and any new checkout from that instant;
then the registrants' open checkouts are closed at Stripe. That last step is now owed work, kept in two
places that already existed:

- on the event, an `expire:<session>` entry beside the notices it owes (`pending_notices`), which is how
  the sweep already knows an event has something unfinished;
- on the mode's record of the session: `cx_done` (checkouts dealt with, never asked about again),
  `cx_outstanding`, `cx_attempts`, `cx_state` (`open`, `closed`, `failed`) and `cx_paid`.

No table, queue, function or schedule was added.

| Requirement | How it is met |
|---|---|
| Registration and new checkout closed immediately | The session record is marked before anything is asked of Stripe; the expiry cannot delay or undo it |
| Outstanding expiry survives a temporary Stripe failure | A checkout Stripe could not be asked about stays outstanding on the record and the entry stays owed |
| Retry is idempotent and recoverable | Each pass asks only about checkouts not in `cx_done`; asking Stripe twice about one answers "not open". A pass that dies part-way has written nothing false |
| Repeated failures are visible | After 12 failed passes (three hours of sweeps) the state is `failed`, the sweep stops, an error is logged, and the editor says how many checkouts are still open and offers "Try closing checkouts again" |
| Completed orders untouched | A checkout that is no longer open is only read. Nothing is written to an order and nothing is refunded |
| A payment completing during the race is identifiable | When Stripe says a checkout is not open, it is read: paid at or after the cancellation is recorded in `cx_paid` (registration, amount, currency, time, payment intent), logged as an error and shown in the editor with "Nothing is refunded automatically: review it in your Stripe dashboard" |
| No automatic refund | There is no refund call anywhere in this path |

One pass is always made at least two minutes after the cancellation, even when the first closed
everything: a checkout authorized in the instant before the cancellation is written onto its registration
a moment after it, and that later pass is what finds it.

A failed read of the registrants does not count as "nobody to ask about": the sweep reads them afresh for
this step and, if that fails, the work stays owed.

**Verified on DEV** (`plans/evidence/webinar_p3b/checkout_expiry_recovery_dev.json`), on a dedicated event
`ev_P3BexpiryDev1`, page positively test-mode, one simulator registrant with a real open Checkout Session
($27.00, unpaid, `livemode: false`):

| Time (UTC) | Step | Session record | Stripe |
|---|---|---|---|
| 05:40:07 | Before | scheduled | open, unpaid |
| 05:40:18 | Cancel, with the Stripe expiry call made to raise | cancelled; outstanding 1, attempts 1, state `open`; notice sent to 1; `expire:` owed | **still open** |
| 05:40:25 | A new registration; a new checkout for the existing registrant | `409 registration_cancelled`; `409 session_cancelled` | |
| 05:54:42 | The deployed sweep, scheduled run, nothing injected | outstanding 0, state `closed`, 1 dealt with; nothing owed | **expired, unpaid** |

The sweep's log for that run holds no warning or error. The editor's session list reported
`outstanding: 1` before and `outstanding: 0` after.

**How the failure was controlled.** The deployed function cannot be made to fail against Stripe on
demand. The cancellation was run from the development machine with the repository's code at the deployed
revision, against the DEV tables, with one substitution: the function that calls Stripe raised
`ConnectionError`. Everything else in that request was real. The retry was the deployed sweep on its
schedule with real Stripe credentials.

### 23.15 The alarm subscription

Checked 2026-12-17 05:27 UTC: the email subscription on `jb-publishing-alerts-dev` is still
`PendingConfirmation`. Both alarms are `OK`. Nothing further was done, as instructed: the controlled alarm
and the delivery check follow the author's confirmation. AWS removes an unconfirmed subscription after a
few days; if the message is gone, it has to be sent again.

When it is confirmed: read the subscription's status; save the draft page `page_P3BalarmDev1` (its offer
does not exist, so its render is dropped and the metric is emitted); watch `jb-render-dropped-dev` go to
`ALARM`; read the topic's `NumberOfNotificationsDelivered` and ask the author whether the message
arrived; let the alarm return to `OK` and confirm it did.

### 23.16 The signed-in editor walkthrough

Instructions: `plans/evidence/webinar_p3b/EVENTS_EDITOR_WALKTHROUGH.md`. Nine steps, each with what to do
and what should appear: weekly scheduling, every-few-hours scheduling, the preview, sessions shown,
overlap refusal, counts per mode, booked sessions kept across a schedule change, cancelling from the
dashboard, and a stale save.

Dedicated resources, made for this and used for nothing else: event `ev_P3BwalkDev1` "Walkthrough class
(DEV TEST P3B)", product `local_P3BwalkDev1`, offer `offer_P3BwalkDev1`, page `page_P3BwalkDev1` at
`/published/0cIBTIGXQbg` (positively test-mode). Three simulator registrations in test mode: two on
Sat 19 Dec 10:00 AM PST, one on Sun 20 Dec 2:00 PM PST. Live mode has none. Every sentence the
instructions tell the author to expect from the preview was checked against the deployed API first.

The walkthrough should be done before Sat 19 Dec 10:00 AM PST, when the first booked session starts.
Result: **not yet performed.**

### 23.17 Carried into production readiness

Added to the conditions already standing, none of which is weakened:

1. **Live-mode reminder delivery** observed for a real live registration (§23.8-2).
2. **Re-rendering every existing event page is an explicit release step**, with verification afterwards
   that each page states its mode (`data-stripe-mode` on the event block) and that an existing
   registration's link still opens its room on the page of its own mode.
3. The published-page isolation blocker (§20.6, §22.7): open until deployed to production and verified
   there under separate authorization.
4. An actual Stripe refund verified on a real account.
5. A valid live-mode registration verified end to end (P3A).
6. Every P1 condition (§18.13), every P2 condition (§20.12) and every P3A condition (§22.14).
7. The production reconciliation: its own authorization, and its dry-run report first.
8. New with these corrections: the sweep's Stripe grants (§23.18) deploy to production with everything
   else, and a payment completing during a cancellation is observed once on a real account, since no
   payment was made to test it here.

### 23.18 Final results, and the deviations that remain

**Tests.** 11,529 passed, 3 skipped, 1 deselected (the known video-gallery route test). Nineteen new:
nine for what Stripe says about one checkout (`tests/test_checkout_expiry.py`), five for expiry kept and
retried, given up on, paid during the cancellation, found by the later pass, and a failed registrant read
(`tests/test_event_changes.py`), four for withheld reminders, one for the page's handling of a refusal.
Dashboard: lint clean, build succeeded.

**Capacity, measured by the deploy.**

| Stack | Before | After | Status |
|---|---|---|---|
| App | 640,728 B, 325 resources | **642,121 B, 325 resources** (+1,393 B, +0) | NORMAL |
| Data | 48,810 B, 48 resources | unchanged | NORMAL |

**No resource was added.** The existing sweep function gained three permissions and three environment
variables, the same ones the events function already has for the same call: read the tenant's Stripe
keys record, decrypt with the Stripe keys key, read the platform Stripe secret parameter. Retrying
through the sweep is not possible without them. It is a widening of what the sweep may do, so it is
stated here for the author rather than left inside a byte count.

**Deployed to DEV** 2026-12-17, about 05:35 UTC, app and dashboard. No production resource was read or written.

**§23.8, item by item.**

| # | Was | Now |
|---|---|---|
| 1 | Seats on the page lag one sweep | Accepted by the author. The visitor's side of it was broken and is corrected (§23.12) |
| 2 | Live-mode reminder delivery not observed | Carried to production readiness (§23.17-1) |
| 3 | Alarm subscription unconfirmed | Still unconfirmed; waiting on the author (§23.15) |
| 4 | Checkout expiry not retried | Corrected (§23.14) |
| 5 | Old pages state no mode | Explicit release step (§23.17-2) |
| 6 | The two historical registrations would be sent live reminders | Withheld (§23.13) |
| 7 | A duplicate registration's reply opens nothing | Unchanged, by design |
| 8 | A dense schedule makes a large page | Unchanged |
| 9 | Stale markers are not searched for | Unchanged |
| 10 | A manual event's overlap is not re-checked when the length changes | Unchanged |
| 11 | Cancel was not clicked from a signed-in session | Walkthrough prepared; the author's to perform (§23.16) |

**Deviations of these corrections.**

1. **A payment completing during a cancellation was not produced on DEV.** No payment may be made
   headlessly, and none was. The path is covered by tests against a fake Stripe.
2. **The controlled failure was injected from the development machine**, not inside the deployed function
   (§23.14). The recovery was the deployed sweep.
3. **Giving up is shown, not announced.** After 12 failed passes the editor says so and an error is
   logged. No alarm or email is raised for it.
4. **A checkout Stripe created but the platform never recorded** on the registration (the function dying
   between the two) is unknown to this step and is not closed by it. Stripe expires an unused Checkout
   Session itself after a day.
5. **A paid checkout whose payment time Stripe does not give** (one with no payment intent) is reported
   as paid during the cancellation even if it was paid before. It errs toward showing the tenant a
   payment twice, not toward hiding one.
6. **The `withheld` state has not yet been written on DEV**: the first reminder it applies to is due
   2026-12-31 (§23.13).
7. **Withholding covers reminders only**, not a cancellation or changed-length notice (§23.13).
8. On a cancellation that closes everything first time, the `expire:` entry stays owed until the next
   sweep (up to 15 minutes), by design.

**DEV resources added and kept:** the walkthrough set (§23.16); the expiry-recovery set
(`ev_P3BexpiryDev1`, `local_P3BexpiryDev1`, `offer_P3BexpiryDev1`, `page_P3BexpiryDev1` at
`/published/0cID5r2MI8u`) with six simulator registrations and one expired, unpaid checkout. Existing
evidence was not touched. The only writes to anything older than today are the two `reminders_withheld`
attributes of §23.13.

**Waiting on the author:** confirm the SNS subscription (§23.15); perform the walkthrough (§23.16).
P4 is not started. Nothing was deployed to, reconciled in or read for writing from production.

### 23.19 The corrections accepted (author, 2026-12-17): decisions, and what they required

The author accepted the corrections. **P3B stays pending formal closure** until SNS notification delivery
(§23.15) and the signed-in editor walkthrough (§23.16) are verified. No general-purpose notification,
reconciliation or cancellation subsystem is authorized.

**The three sweep permissions: approved, then checked for scope.** Read from the deployed role of
`jb-event-reminders-dev` and simulated against it:

| Grant | Scope as deployed | Finding |
|---|---|---|
| Read of the Stripe keys table | That one table and its indexes; `GetItem`, `Query`, `Scan`, `BatchGetItem`, `DescribeTable` | The stack's standard table-read grant, which the capacity guards recognise. The code uses `GetItem` only. Left as the standard grant; narrowing it to `GetItem` means a hand-written statement the guards do not read, and is raised here, not done |
| KMS | **Narrowed.** Was `Decrypt` and `DescribeKey` on the one key. Now `Decrypt` only, on the one key, only with the encryption context `service = stripe-link` that every secret this service wraps carries | Simulated: decrypt with the context allowed; without it, with another value, `DescribeKey` and `Encrypt` all denied. Nothing calls `DescribeKey` |
| Platform Stripe secret | `GetParameter` on the one parameter `jb/platform-stripe/dev` | Simulated: the production parameter is denied to the DEV role |

**Credentials are read only for outstanding Stripe work.** They are read inside the one function that asks
Stripe about one checkout (`checkout_expiry.expire_checkout`), which is called only for a checkout of a
cancelled session that is not yet in `cx_done`. The module is imported only on that path. A sweep with no
such work does not touch the keys table, the key or the secret. The DEV tenant is a connected account,
so on DEV the path exercised was the platform secret; the KMS path rests on the simulation above.

**Deviation decisions.**

| Deviation (§23.18) | Decision |
|---|---|
| Race payment not reproduced on DEV | Automated coverage accepted for P3B. Real verification is carried into P7 |
| Failure injected locally, recovery by the deployed sweep | Accepted |
| Exhausted expiry retries raise no alert | Approach to be reported before any infrastructure is added: below |
| A checkout Stripe created that the platform never recorded | Production-readiness requirement. Recovery to be investigated in P7 using what exists: Stripe idempotency keys, session metadata, the reconciliation primitives |
| Payment time unknown | **Corrected.** A payment Stripe does not time is worded as needing review, with no claim about when: "… was paid on a checkout for this cancelled session and needs your review". Only a payment timed after the cancellation is said to have been paid "while this session was being cancelled". The log line makes the same distinction |
| `withheld` state not yet observed | Automated coverage accepted |
| Cancellation and length-change notices still go to the two historical registrations | Accepted as documented |
| The `expire:` entry stays owed until the next sweep | Accepted |
| The four earlier minor deviations (§23.8-7 to -10) | Kept in the backlog (`plans/TODO.md`) |

**Notifying the operator when expiry retries are exhausted: the approach, not built.** What exists is one
SNS topic with one email subscription, and two alarms that watch two counters. Three ways to use it:

| | How | Adds | Against it |
|---|---|---|---|
| A | The sweep publishes one message to the existing topic at the moment a session's retries are exhausted, naming the event, session and number of open checkouts | No resource. One permission (`sns:Publish` on that one topic) and one environment variable on the sweep | The first thing to publish to the topic directly; the other two alerts arrive through alarms |
| B | The sweep emits a third counter the same way as the other two, and a third alarm watches it | **One resource** (an alarm), 325 to 326 | Adds infrastructure, which needs approval first |
| C | The sweep emits the counter, and an existing alarm is changed to watch the sum of two counters | No resource, no permission | An alarm named for dropped renders would fire for unclosed checkouts. Not recommended |

**Recommendation: A.** It is the only one that adds no resource and says exactly what happened. It is sent
once per exhaustion, since the state changes to `failed` once. None of the three notifies anybody until
the subscription of §23.15 is confirmed. Nothing was built; it waits for the author's choice.

**Results of this round.** 11,530 passed, 3 skipped, 1 deselected (one new test: the unknown-time
wording). App stack measured by the deploy: +62 B, +0 resources, to 642,183 B and 325 resources, NORMAL.
Data stack unchanged. Deployed to DEV 2026-12-17, app and dashboard. No production resource was touched.

**Still open before closure.** The SNS subscription was `PendingConfirmation` when last read (2026-12-17
06:12 UTC). The walkthrough has not been performed. Its results and the alarm delivery check will be
recorded in §23.15 and §23.16.

### 23.20 Telling the operator when expiry retries are exhausted (Option A, approved 2026-12-17)

**Built as approved.** When a cancelled session's twelfth pass fails, the sweep publishes one message to
this environment's existing alerts topic. Nothing was added to the stack but one permission and one
environment variable.

| Requirement | How it is met |
|---|---|
| Reuse the recovery mechanism and the topic | The notification is one more field on the session record the expiry already uses (`cx_alert`), worked by the same owed `expire:` entry and the same sweep. The topic is `jb-publishing-alerts-<env>` |
| No infrastructure resources | +0 resources, measured |
| `sns:Publish` restricted to the environment's topic | The grant names `!Ref PublishingAlerts` and nothing else. It is the only `sns:Publish` in the template, and only the sweep has it (pinned by a test) |
| What the message carries | Environment, Stripe mode, tenant id, event id, session id, number of open checkouts, number of failed attempts, what is already true (cancelled, closed to registration and checkout, nothing refunded), and what to do: open the event, press "Try closing checkouts again", and failing that check the Stripe connection or expire the sessions in Stripe |
| What it never carries | No registrant, address, token, checkout id or credential. The sweep hands the publisher six fields (identifiers and two counts); a test hands it more and checks none of it is written out |
| One per exhausted cycle; none on later sweeps | `cx_alert` goes `pending` in the same write that records the exhaustion, and `sent` once published. A sweep that finds `sent` does nothing |
| A failed publish is kept for recovery | While `cx_alert` is `pending` the `expire:` entry stays owed, so the next sweep publishes it. That sweep asks nothing more of Stripe |
| A deliberate retry may begin a new cycle | Pressing "Try closing checkouts again" on an exhausted session counts attempts from nothing and clears `cx_alert`. If it fails, the work is owed to the sweep again, and twelve more failures publish again |

The request that cancels cannot publish (the events function has no such grant, checked). If a cycle is
exhausted by an operator pressing Cancel repeatedly, the record says `pending` and the next sweep publishes.

**Permissions, as decided.** The standard read grant on the Stripe keys table stays as deployed; no
hand-written grant was introduced. The narrowed KMS grant and the environment's platform Stripe parameter
grant are unchanged from §23.19. Credential retrieval is still lazy: publishing a pending notification
reads no credential at all.

**Verified on DEV** (`plans/evidence/webinar_p3b/expiry_exhausted_notification_dev.json`), on a new
session of `ev_P3BexpiryDev1` with one real open test-mode Checkout Session ($27.00, unpaid):

| Time (UTC) | Step | Observed |
|---|---|---|
| 06:34 | Cancel, then eleven more passes, the Stripe call made to raise each time; on the twelfth, the publish made to raise too | State `failed`, 12 attempts, 1 outstanding, **`cx_alert: pending`**, `expire:` still owed. Stripe: open |
| 06:39:42 | Deployed sweep, scheduled, nothing injected | **Published.** `cx_alert: sent`. Stripe was not asked again (attempts and time of last attempt unchanged). Nothing owed |
| 06:54:42 | Next deployed sweep | **No second message.** The topic's `NumberOfMessagesPublished` for 06:30 to 07:00 is 1. No warning or error in the sweep's log |
| 06:55:38 | Operator retry through the deployed events function, real Stripe | `expired: 1`. State `closed`, attempts 0, `cx_alert` cleared. Stripe: **expired, unpaid** |

Environment isolation, simulated against the deployed roles: the sweep may publish to
`jb-publishing-alerts-dev`; to `jb-publishing-alerts-prod` and to any other topic it is denied; the events
function is denied on all of them. The sweep's topic variable resolves to the DEV topic.

| Asked to verify | By |
|---|---|
| Notification creation | DEV (06:39) and tests |
| Duplicate prevention | DEV (06:54, publish count 1) and tests |
| Notification failure recovery | DEV (pending at 06:34, published at 06:39) and tests |
| Environment isolation | IAM simulation on the deployed roles; tests on the template and on the publisher |

**Tests.** 11,541 passed, 3 skipped, 1 deselected. Eleven new: one-per-cycle and no repeat, a failed
publish kept and published later, a cycle exhausted by the request and announced by the sweep, a new
cycle after the operator's retry (announced again when it too is exhausted), a retry that works and
announces nothing (`tests/test_event_changes.py`); the message, its topic, what it leaves out, and the
grant (`tests/test_ops_alerts.py`).

**Capacity, measured by the deploy.** App: +296 B, +0 resources, to 642,479 B and 325 resources, NORMAL.
Data stack unchanged. Deployed to DEV 2026-12-17, app and dashboard.

**Deviations.**

1. **No inbox received it.** The subscription is still `PendingConfirmation`, so SNS accepted the message
   and delivered it to nobody (deliveries: none recorded). Arrival in the inbox is established by the
   delivery check of §23.15 once the author confirms.
2. **Exhaustion was forced from the development machine**, as in §23.14: twelve failing passes run with the
   repository's code against the DEV tables. Publishing, duplicate prevention and the retry were the
   deployed functions.
3. **At least once, not exactly once.** The record is marked after the publish succeeds. A function dying
   between the two would publish once more on the next sweep.
4. The topic variable is also set on the events function, because the script that scopes variables follows
   code reach. That function cannot publish (denied, simulated) and never tries.
5. The `withheld`, race-payment and other decisions of §23.19 are unchanged.

**Still open before closure:** SNS subscription confirmation and the delivery check (§23.15); the
signed-in walkthrough (§23.16). P3B is not closed. P4 is not started. Nothing in production was touched.

### 23.21 Option A accepted; P3B product code frozen (author, 2026-12-17)

**Accepted:** Option A (§23.20) and its four deviations, with actual SNS email delivery remaining a
mandatory acceptance check; at-least-once delivery, with no further deduplication; the unused topic
variable on the events function; the final permission configuration, the infrastructure measurements and
the regression results.

**Frozen:** P3B product code. No enhancement, refactoring or cleanup is authorized.

**All that remains, in order:**

| # | Activity | State (2026-12-17 07:00 UTC) |
|---|---|---|
| 1 | Verify the SNS subscription is confirmed | **Not yet: `PendingConfirmation`.** The author's to confirm |
| 2 | Trigger a controlled CloudWatch alarm and verify the email arrived | Waits on 1 |
| 3 | Verify the checkout-expiry exhaustion notification arrives by email | Waits on 1 |
| 4 | Restore the alarm and test resources to their expected states | After 2 and 3. Both alarms are `OK` now |
| 5 | Complete and document the signed-in Events editor walkthrough (§23.16) | The author's; before Sat 19 Dec 10:00 AM PST |
| 6 | Final P3B acceptance report | After 1 to 5 |

All evidence, backlog items and production-readiness conditions are kept as recorded. P3B is not
closed, P4 is not started, and nothing is deployed to production until the author says so.

### 23.22 SNS delivery: subscription confirmed, alarm and exhaustion notification delivered (2026-12-17)

The author confirmed the subscription. Evidence: `plans/evidence/webinar_p3b/sns_delivery_dev.json`.

| # (§23.21) | Activity | Result |
|---|---|---|
| 1 | Subscription | **Confirmed.** Read at 07:05 UTC: `PendingConfirmation: false`, email, on `jb-publishing-alerts-dev` |
| 2 | Controlled alarm | Draft page `page_P3BalarmDev1` re-saved at 07:05:50. `jb-render-dropped-dev` went OK to ALARM at 07:06:38 and its action on the topic executed in the same second |
| 3 | Exhaustion notification | A new session of `ev_P3BexpiryDev1` with one real open test checkout; twelve forced failures with the publish forced to fail left it `pending`; the deployed sweep at 07:09:42 published it (`cx_alert: sent`) |
| | SNS, for the topic, 07:00 to 07:30 | **Published 2, delivered 2, failed 0** |
| 4 | Restored | The open checkout was closed by an operator retry through the deployed function (Stripe: expired, unpaid; record `closed`, nothing owed). `jb-render-dropped-dev` returned to OK at 07:21:38. `jb-horizon-not-renewed-dev` stayed OK. The alarm page is still a draft with its missing offer, as it is meant to be. No open test checkout is left |

**What this does and does not establish.** SNS reports both messages delivered to the mail endpoint.
Whether they are in the inbox at `support@juniorbay.com` is something only the author can see; the
mandatory check is complete when the author confirms both arrived: one from the alarm
(`ALARM: "jb-render-dropped-dev"`), one titled `[dev] Webinar checkouts not closed after cancellation (test)`.

No product code changed. Remaining: the author's confirmation that both emails arrived; the signed-in
walkthrough (§23.16); the final acceptance report.

### 23.23 Both emails arrived (author, 2026-12-17)

The author confirmed receipt at `support@juniorbay.com` and showed both messages. The screenshots are not
kept in the repository: they show the inbox.

| Message | Received | Read from the message as shown |
|---|---|---|
| `ALARM: "jb-render-dropped-dev" in US West (Oregon)` | 07:06 UTC | State change OK to ALARM at 07:06:38 UTC; metric `RenderDroppedPermanently`, namespace `JuniorBay/Publishing`, dimension `Environment = dev`; the alarm's description telling the operator where to look |
| `[dev] Webinar checkouts not closed after cancellation (test)` | 07:09 UTC | Environment dev; Stripe mode test; tenant, event `ev_P3BexpiryDev1` and session `occ_s1797638400`; open checkouts 1; failed attempts 12; what is already true; what to do; "This is sent once" |

Both match what was published (§23.22). The exhaustion message carries no registrant, address, token,
checkout id or credential; the only address in it is the subscriber's own, in the unsubscribe link AWS
appends.

**The mandatory SNS delivery check is complete.** Activities 1 to 4 of §23.21 are done. Remaining: the
signed-in walkthrough (§23.16), then the final acceptance report.

### 23.24 The signed-in Events editor walkthrough (author, 2026-12-17)

Performed by the author in a signed-in session on `sandbox.juniorbay.com`, on the dedicated event
`ev_P3BwalkDev1`, following `plans/evidence/webinar_p3b/EVENTS_EDITOR_WALKTHROUGH.md`. The author supplied
screenshots of each step; they are not kept in the repository (they show the author's account). After the
walkthrough the stored state was read back and agrees with what the screens showed.

| Step | Covers | Seen by the author | Result |
|---|---|---|---|
| 1 | Starting state | Every 2 hours, five previewed starts 8:00 AM to 4:00 PM, "The next 3", 5 seats; Sat 19 Dec 10:00 AM "2 registered of 5", Sun 20 Dec 2:00 PM "1 registered of 5", the rest 0 | Matched |
| 2 | Counts per mode | Live: heading "(live mode)", every row "0 registered of 5", the two booked sessions absent. Back in Test: 2 and 1 again | Matched |
| 3 | Every few hours; preview | 3 hours with Mon and Wed ticked: Mon 21 Dec 8:00, 11:00, 2:00, 5:00, 8:00, without saving | Matched |
| 4 | Overlap refused | "Sessions would overlap: they start 120 minutes apart and the recording runs 150 minutes. Space them out or shorten the recording." in red | Matched |
| 5 | Weekly scheduling | Tue and Thu at 9:00 AM and 1:00 PM, "The next 2", saved; preview Thu 17, Tue 22, Thu 24 | Matched. The "at most once an hour" refusal (09:00 with 09:30) was not among the screenshots |
| 6 | Booked sessions kept | Sat 19 Dec "2 registered of 5 · kept from an earlier schedule, closed to new sign-ups", Sun 20 Dec the same with 1; every other row a Tuesday or Thursday. Public page: two sessions offered, Thu 17 Dec 9:00 AM and 1:00 PM, each "5 left"; Saturday not offered | Matched |
| 7 | Sessions shown, 2 to 4 | Performed afterwards the same day (it was missed in the first pass): "The next 4" saved; the public page offers four sessions, Thu 17 Dec 9:00 AM and 1:00 PM, Tue 22 Dec 9:00 AM and 1:00 PM, each "5 left" | Matched |
| 8 | Cancel from the dashboard | Sun 20 Dec reads "1 registered of 5 · cancelled", no button, no red line. Sat 19 Dec keeps its Cancel button | Matched |
| 9 | Stale save | "This event was changed after you opened it. Reload it and make your change again; nothing was saved." with "Reload this event" and "Reloading discards what you changed here." | Matched |

Read back from DEV after step 9: schedule weekly, Tue and Thu, 09:00 and 13:00; sessions shown 2; seats 6
(the first tab's save in step 9; the second tab's was refused); event revision 4. Read back again after
step 7: sessions shown 4; seats 5 (the author's step 7 save carried 5); event revision 5; the public page
declares four sessions and test mode; the Saturday session still closed with 2 registered, the Sunday
session still cancelled, nothing owed. The cancelled session:
cancellation notice `sent`, 1 recipient, 1 attempt, 0 missed; no checkout outstanding; nothing owed. The
Saturday session: 2 registered, closed to new sign-ups, not cancelled. Live mode: nothing booked. The public
page states test mode and offers two sessions.

One thing the screenshots do not show, stated so it is not assumed: the once-an-hour refusal inside step 5.
It was verified against the deployed API before the walkthrough (§23.16) and in the automated browser run
of §23.5; it was not seen by the author in this session.

### 23.25 Final P3B acceptance report (2026-12-17)

**Status: every activity the author required is complete. P3B is ready for the author's formal closure and
is not closed.** P4 is not started. Nothing was deployed to, reconciled in or changed in production.

**What P3B delivered** (report §23.1 to §23.10, accepted conditionally 2026-12-16): recurring schedules
(weekly on set days and times; every few hours through the day), sessions offered and seat limits, atomic
registration that cannot oversell, per-mode session records and counts, reminders and change notices that
recover from a crash, cancellation, the schedule controls in the Events editor, the "tell me about the next
session" fallback, the DEV reconciliation of earlier registrations, publishing alarms, and the rule that a
registration acts only on a page of its own mode.

**Corrections required at conditional acceptance, and their state.**

| Required | Where | State |
|---|---|---|
| A visitor refused a full session is told why and can choose another | §23.12 | Corrected; verified in a browser on DEV; accepted |
| 15-minute seat-count lag; no pages access for the leads function | §23.12 | Decided and kept |
| Reminders withheld from the two historical live registrations, recorded explicitly | §23.13 | Done on DEV; registrations byte-identical; accepted |
| Checkout expiry that survives a Stripe failure, retried by the sweep | §23.14 | Built; verified against a real open test checkout; accepted |
| Sweep permissions, least privilege, lazy credentials | §23.19 | KMS narrowed; verified on the deployed role; approved |
| Unknown payment time worded as needing review | §23.19 | Corrected; accepted |
| Operator told when expiry retries are exhausted (Option A) | §23.20 | Built with no new resource; verified on DEV; formally accepted |
| SNS subscription confirmed; alarm email and exhaustion email actually delivered | §23.22, §23.23 | Confirmed; both emails received by the author |
| Alarm and test resources restored | §23.22 | Both alarms OK; no open test checkout |
| Signed-in Events editor walkthrough | §23.24 | Performed by the author; all nine steps matched |

**Final measurements.** Tests: 11,541 passed, 3 skipped, 1 deselected (the known video-gallery route test).
App stack: 642,479 B and 325 resources, NORMAL (P3B in total: +9,071 B and +4 resources from 633,408 B
and 321). Data stack: 48,810 B and 48 resources, unchanged. All of it is on DEV; the last product-code
deploy was §23.20, and the code has been frozen since §23.21.

**Deviations that remain, all decided by the author.**

1. Seats on the public page may be up to one sweep (15 minutes) behind. Accepted.
2. A payment completing during a cancellation was not produced on DEV. Automated coverage accepted; real
   verification is in P7.
3. Controlled failures were injected from the development machine; recovery was by the deployed functions.
   Accepted.
4. The exhaustion notification is delivered at least once, not exactly once. Accepted.
5. A checkout Stripe created that the platform never recorded is not closed by the cancellation.
   Production-readiness requirement; investigation in P7.
6. The `withheld` reminder state is first written on DEV on 2026-12-31. Automated coverage accepted.
7. Cancellation and changed-length notices still go to the two historical registrations. Accepted.
8. The `expire:` entry stays owed until the next sweep. Accepted.
9. The alerts-topic variable is set on the events function, which cannot publish. Accepted.
10. Backlog, kept (`plans/TODO.md`): a duplicate registration's reply opens nothing (by design); a dense
    schedule makes a large page; stale markers are not searched for; a manual event's overlap is not
    re-checked when the recording length changes.
11. The once-an-hour refusal inside walkthrough step 5 was not among the screenshots (§23.24); it rests
    on the deployed-API check and the automated browser run.

**Production-readiness conditions, all preserved** (§23.17, §23.19): the published-page isolation blocker
(§20.6, §22.7); re-rendering every event page as an explicit release step, verified by mode declarations
and existing registration links; live-mode reminder delivery observed; a valid live registration end to
end; an actual Stripe refund on a real account; the sweep's grants deployed with the release; a
race payment observed on a real account and recovery of unrecorded checkouts investigated (P7); the
production reconciliation under its own authorization with its dry-run report first; every P1, P2 and P3A
condition.

**Evidence** (`plans/evidence/webinar_p3b/`): the three reconciliation reports; the historical live
registrations on a test page; the full-session refusal; the checkout-expiry recovery; the exhausted-expiry
notification; SNS delivery; the walkthrough instructions. DEV test resources are all kept: the recurring,
ended, alarm, walkthrough and expiry-recovery sets, and the original webinar event.

**For the author:** formal closure of P3B. P4 and any
production work wait for explicit authorization.

### 23.26 P3B CLOSED; P3 CLOSED; P4 authorized (author, 2026-12-17)

**P3B is formally accepted and closed, and with it the P3 phase (P3A §22.14, P3B here).** All six final
acceptance activities are complete; all nine steps of the signed-in Events editor walkthrough passed
(§23.24).

The author's decisions at closure:

- Deviation 11 of §23.25 is accepted: the deployed-API and automated-browser evidence for the
  once-an-hour restriction is sufficient. No further screenshot or repeated walkthrough.
- The walkthrough event's seat limit of five is accepted as it stands.
- Every previously accepted deviation (§23.25, items 1 to 11) and every outstanding production-readiness
  condition (§23.17, §23.19, §22.7, §20.6) is preserved unchanged.
- No further P3B development, refactoring or cleanup is authorized.

Preserved as the record of the phase: the final measurements (11,541 passed, 3 skipped, 1 deselected; app
stack 642,479 B and 325 resources, NORMAL; data stack 48,810 B and 48 resources), the evidence in
`plans/evidence/webinar_p3b/`, the DEV migration and reconciliation records, and every DEV test resource.

**P4 is authorized** to the existing specification (§11): first a review of that specification against
what P1, P2, P3A and P3B already built, sorting each requirement into already satisfied, needs integration
verification, or needs implementation; nothing accepted is rebuilt. The focus is the whole attendee
journey: registration, the optional purchase after registering, waiting, reminders, room access, the timed
offer, checkout, confirmation and replay, with attention to the transitions between screens, consistent
branding, mode isolation, mobile use and keeping the attendee's session context. Existing primitives are
reused; no unnecessary infrastructure; no second checkout, registration, receipt or publishing path. Then
the full suite, measured infrastructure impact, a DEV deploy and real browser verification against the P4
acceptance criteria, with results and deviations reported before acceptance is requested.

**Not authorized:** P5; any production deployment, reconciliation or data migration; unrelated cleanup.
Every production release blocker and P7 verification requirement remains in effect.

---

## 24. P4 report: the whole journey (built and verified on DEV 2026-12-17; payments read back and final corrections in §24.8; final decisions and acceptance checks in §24.9 and §24.10; the image walkthrough's two defects in §24.11; the image feature formally accepted in §24.12; conditionally accepted, product code frozen, awaiting the author's closure)

Built to §11 ("Register → optional post-registration purchase → confirmation, calendar entry, reminders →
room from the email link → synchronized playback → offer, clock, checkout, payment, fulfilment → replay →
attribution. Fix what it turns up.") and the author's direction of §23.26. DEV only. Nothing was deployed
to, reconciled in or changed in production. **P5 is not started.**

### 24.1 The specification against what P1 to P3B built

Each step of the journey was run in a browser on DEV before anything was changed (the baseline of §24.3).

| Step | Built in | Found |
|---|---|---|
| Registration form, session picker, refusals | P3B | Satisfied |
| What the registrant sees once registered | P1 (offer island), AUTO_WEBINAR (room) | **Needed implementation** (§24.2-1, -2, -4) |
| Purchase after registering: offer, checkout, return | P1 | Satisfied; two hand-overs corrected (§24.2-3, -5) |
| Confirmation mail with calendar file; reminders; cancellation and update notices | P3B | Delivery satisfied (§23.9); **presentation corrected** (§24.2-7) |
| Room from the mailed link; credential off the address bar | P1 | Satisfied |
| Countdown, "starting soon", automatic start, synchronized playback, no transport controls | AUTO_WEBINAR, P1 | Satisfied on desktop and phone |
| The offer at its moment, limited-time price, server clock, regular price after | P1, P2 | Charging satisfied; **its visibility needed implementation** (§24.2-6) |
| Checkout in a new tab; the return for a cancelled and a completed payment | P1 | Satisfied |
| Fulfilment, receipt, "View your order" | P1 (existing commerce) | Satisfied (§18.12); re-verified by the author's payments (§24.6) |
| Ended screen, replay, offer at the regular price | P1, P2 | Satisfied |
| Attribution on the checkout and the order | P1 | Satisfied at Stripe (§24.4); on the order, pending §24.6 |
| Mode isolation | P3A | Satisfied: every page and request stated test mode |
| Nothing buyer-facing uses an internal sales term | P1 | Satisfied on every screen captured, and in the mails |

Nothing accepted was rebuilt. No table, function, route, permission or environment variable was added.

### 24.2 What the run turned up, and the corrections

1. **A registrant was left on the form.** The dialog stayed open with "Thanks! We'll be in touch shortly."
   under a picker still listing sessions. *Now:* a registration for a recorded session goes on to the
   registrant's room, in the same tab. Its first panel is the confirmation: the seat, the date in the
   host's and the viewer's time, the countdown, the calendar entry, what happens next. It is the page the
   mailed link opens, so the two never differ.
2. **Declining the offer answered nobody.** "You're all set" was written into the form, inside a dialog
   that had already closed; the page looked as it had before registering. *Now:* declining goes on to the
   room.
3. **The tab forgot which session.** The registrant was kept for the tab without their session, so a
   return from paying on a page with several sessions opened whichever came first. *Now:* the session is
   kept with them, from the moment of registering.
4. **The button that opened the form stayed** above the offer, still saying "Save your free seat", and
   opened an empty form. *Now:* it goes once they are registered.
5. **The offer contradicted itself:** "Your seat is held." above "One thing before you're confirmed".
   *Now:* the default heading is "One more thing before you go". A tenant's own heading is unaffected.
6. **The room's offer appeared where nobody was looking.** At 1280×900 and at 390×844 the card was a full
   screen below the player. *Now:* with the offer up the picture is capped at 52% of the screen's height,
   and the card is brought into view once, by the least scrolling that shows it; never out of full screen.
   Measured after: the whole card on screen with 468 px (desktop) and 439 px (phone) of picture above it.
7. **The mails did not look like the receipt.** Confirmation, reminder, cancellation, update and "running
   again" each built their own HTML; the receipt uses the platform's one email shell
   (`domain/email_layout.py`). *Now:* all five use it, name the business in the message and say a reply
   reaches it. Subjects, wording, links, the calendar file and the plain-text part are unchanged.
8. **The sales page flashed** before the room when a tab that already knew the registrant was reloaded or
   came back by "Go to your session". *Now:* the gate in the page head covers that case too.

Files: `runtime/html.py`, `runtime/webinar_room.py`, `domain/registration_email.py`, and the three senders
(`handlers/leads.py`, `event_reminders.py`, `events.py`) which now pass the business name they already
resolved. New tests: `tests/test_webinar_journey.py` (18, eleven sub-cases).

### 24.3 Verification on DEV: one scripted run in each configuration

Four webinars made for this (test mode, six-minute sessions, hand-scheduled so a session could start within
minutes): no offers `/published/0cIYSe9yCfo`, after-registration only `/published/0cIYSsVZ4K0`, room only
`/published/0cIYT8DBCTI`, both `/published/0cIYTMVw4oq`. Each run: a desktop browser registers and follows
the journey; the mailed link is then opened on the desktop and on a phone-sized browser, and both are
followed through the session, the offer, checkout (not paid), the end and the replay. Evidence:
`plans/evidence/webinar_p4/attendee_journeys_dev.json`.

| | No offers | After-registration only | Room only | Both |
|---|---|---|---|---|
| Page states test mode; registered | 201 | 201 | 201 | 201 |
| After registering | room, "Your spot is reserved!" | the offer, "Your seat is held." | room | the offer |
| Offer after registering → checkout → back | n/a | Stripe, then "No payment was taken", "Go to your session" → room | n/a | the same |
| Mailed link: room, credential off the address bar | yes | yes | yes | yes |
| Starting soon → in progress, by itself | yes | yes | yes | yes |
| Playing, sound on, no controls, both devices | yes | yes | yes | yes |
| At 75 s | no card | no card | $5.00 struck, $2.00, clock 2:45 | the same |
| Card fully on screen, both devices | n/a | n/a | yes | yes |
| After the limited time | n/a | n/a | $5.00, no clock | the same |
| Checkout from the room: new tab, session keeps playing | n/a | n/a | flash then regular | flash then regular |
| Ended → replay with controls | yes | yes | yes, card at $5.00 | the same |
| Script errors; horizontal overflow; merchant terms | none | none | none | none |

The room-only and no-offer runs were made twice: the first pass stopped after registration because the test
script lost the credential when the page went on to the room. The script was corrected, not the product.

Declining the offer was run in the baseline (where it showed the defect) and is covered after the fix by
the test of §24.2; it was not re-run in a browser. Listed in §24.5.

### 24.4 Attribution, as recorded

Read from Stripe (test mode) and the registrations after the runs. No token is in any metadata.

| Checkout | `offer_source` | `price_basis` | Amount | Session and event in metadata |
|---|---|---|---|---|
| After registering (both configurations that have it) | `post_registration` | `regular` | $2.00 | yes |
| Room, inside the limited time | `webinar_room` | `flash` | $2.00, 30-minute lock | yes |
| Room, after it | `webinar_room` | `regular` | $5.00 | yes |

The registrations carry the matching funnel marks (attended, pitch reached, offer seen, clicked, replay
opened and watched; and "started checkout after registering" where that applies). Confirmation mails were
handed to the mailer for every registration (`confirmation_pending` false).

**The order's own attribution exists only once a checkout is paid, and paying is the author's** (§24.6).

### 24.5 Tests, infrastructure, deviations

Tests: **11,559 passed, 3 skipped, 1 deselected** (the known video-gallery route test). Deployed to DEV by
the gated script: **+0 B / +0 resources; app stack 642,479 B and 325 resources, NORMAL**; data stack
unchanged at 48,810 B and 48. No dashboard change, so the dashboard was not redeployed.

Deviations and things not done:

1. **The orders are not yet paid**, so "every order carries the right source" is shown at Stripe and on
   the registration, not yet on an order (§24.6).
2. **Declining the offer was not re-run in a browser** after the fix; an automated test holds it.
3. **Reminders were not observed in these runs:** the sessions were minutes away, and the first reminder
   is an hour before. Reminder delivery was observed in P3B (§23.9); the new shell was rendered and
   inspected locally, not received in an inbox.
4. **A live (meeting-link) event keeps the old message after registering.** §7.1 says live-delivery events
   are untouched; the same two defects (items 1 and 2 of §24.2) exist there and were left.
5. **A duplicate registration** now also goes on to the room's confirmation, with the id and token that
   open nothing (§23.8-7, by design). It reads "Your spot is reserved!", which is true; if they stay in
   that tab until the start, the room has no recording to play and the link in their mail is the way in.
6. **The cancellation and update notices of P3B** were re-shelled with the others. Their wording, subject
   and calendar file are unchanged.
7. **The test pages' date band** shows Eastern time while the picker and room show Pacific: the band's
   time zone is a setting of that page element, copied from the source page. Test data, not a defect.
8. Phone results are from a phone-sized desktop browser, not a physical phone.

### 24.6 For the author

**Four test payments** (Stripe test mode, card 4242…), from the links given in the hand-over message; each
is valid for about 24 hours from 08:40 UTC on 2026-12-17:

| Configuration | What | Amount | Expected on the order |
|---|---|---|---|
| After-registration only | Webinar Workbook | $2.00 | `post_registration`, `regular` |
| Both | Webinar Workbook | $2.00 | `post_registration`, `regular` |
| Both | Clock Course | $5.00 | `webinar_room`, `regular` |
| Room only | Clock Course | $5.00 | `webinar_room`, `regular` |

After them the orders, receipts and the room's "You have this" state are read back and recorded here.
A limited-time payment is not asked for: it was verified in P2 and its checkout lasts thirty minutes.

**Decisions:**

| # | Question | Recommendation |
|---|---|---|
| 1 | Prefill the registrant's email at checkout (open since §17.6-13) | Yes: the receipt then goes to the address that registered, and the buyer cannot mistype it |
| 2 | A viewer in full screen does not see the offer until they leave it | Leave full screen when the offer first appears; or accept as is |
| 3 | Give live (meeting-link) events the same hand-over after registering | Outside this plan's scope; record as backlog |

P5, and any production work, wait for explicit authorization.

### 24.7 Enhancement requested during P4: an optional image on the after-registration offer (2026-12-17)

Requested by the author after the §24 report, as an addition to the authorized P4 corrections. Built and
verified on DEV the same day. All other P4 acceptance requirements are unchanged.

**What changed.**

| Part | Change |
|---|---|
| Order on the card | name, description, **image**, price, button. The image used to sit above the name |
| The setting | `offer.presentation.post_registration = { image: "none" \| "product" \| "custom", image_url }` on the **Offer** document (`domain/funnels.post_registration_image`). The offer already owns its presentation, and the same product can sit behind several offers |
| Backward compatibility | no stored setting means `product`, which is what those offers showed. An offer whose product has no image stays text-only. Nothing is migrated |
| No image | no `<img>` and no container at all; the card closes up |
| Shape | the image is shown whole: bounded to the card's width and to 36rem of height, ratio kept, `object-fit: contain`, never `cover`. `width`/`height` are emitted from the offer's or product's `image_dims` |
| Validation | unknown source refused; `custom` needs an `https` `image_url` |
| Editor | Offers editor, a new "After-registration offer" section shown when the offer has that product: the shared `ImageUploadField` (upload and crop, as everywhere else), **Use existing product image**, **Remove image** |
| Builder | specified for P5 step 4 (§8.1) and its acceptance (§11) |

Registration, checkout, pricing and attribution are untouched: the button, its endpoint and the price
come from the same derivation as before, and a test holds that the setting changes none of them.

**Verification.** 11,573 passed, 3 skipped, 1 deselected. DEV deploy **+0 bytes, +0 resources** (app
642,479 B, 325 resources, NORMAL); the dashboard was redeployed. On a new DEV test webinar
(`/published/0cJobcK1YBM`, test mode) with a new pictured test product, one real registration per
configuration and device (`plans/evidence/webinar_p4/after_registration_offer_image_dev.json`):

| Configuration | Desktop 1280×900 | Phone-sized 390×844 |
|---|---|---|
| Product image (portrait, 665×1080; no stored setting) | 222×360 shown, ratio 0.616 against 0.615 | 222×360, same ratio |
| Text-only (`none`) | no image, no empty element, card 224 px tall | the same |
| Custom image (square) | 360×360, ratio 1 | 316×316, ratio 1 |

In every run the order was name, description, image, price, button; no script error, no sideways
overflow, no merchant term. One checkout was opened and not paid (custom, desktop): Stripe test mode,
`offer_source post_registration`, `regular`, $2.00, no token in metadata.

**Deviations and notes.**

1. **There is no media library to browse.** The dashboard's existing image primitive is upload-and-crop
   (`ImageUploadField`); no screen lists previously uploaded images. The control reuses that primitive. A
   browsable library would be new work, so it was not built; it is reported here instead.
2. **The Offers editor control was built, linted and deployed to DEV but not exercised in a signed-in
   browser** (no dashboard session is available to the verification scripts). The three stored states
   were written through the offers endpoint, as the editor writes them.
3. **A published page shows the new image at its next publish**, like every other change to an offer:
   saving an offer does not re-render a page that is already published.
4. **The default differs from the mock-up's wording.** The mock-up says an empty slot is text-only. An
   existing offer with no setting keeps showing its product's image (backward compatibility), and the
   Offers editor opens on that state. The builder (P5) is specified to start empty and write the setting
   explicitly.
5. The custom image's crop can be re-edited only in the session that uploaded it, as on the Services
   screen; afterwards a new upload is needed to re-crop.
6. DEV data added: product `local_P4imgWbkDev1`, set `…P4imgDev1`, six simulator registrations, one
   unpaid test checkout. The existing Webinar Workbook product and the four P4 sets were not changed.

### 24.8 Payments read back, the three decisions, and the final corrections (2026-12-17)

**The four test payments (author, Stripe test mode) — "every order carries the right source" is met.**
Read from Stripe, the order, the registration and the session's figures
(`plans/evidence/webinar_p4/final_checks_dev.json`):

| Configuration | Paid | On the order (`attribution`) | On the registration | Session net |
|---|---|---|---|---|
| After-registration only | $2.00 | `post_registration`, `regular` | one purchase, same source | 1 purchase, 1 buyer, $2.00 |
| Both | $2.00 | `post_registration`, `regular` | same | 1, 1, $2.00 |
| Both | $5.00 | `webinar_room`, `regular` | same; the room reads "bought" | 1, 1, $5.00 |
| Room only | $5.00 | `webinar_room`, `regular` | same; the room reads "bought" | 1, 1, $5.00 |

All four: `livemode` false, order found by its checkout session, `payment_status` paid, event and
session ids matching the registration, platform fee taken, no token in metadata, and a receipt record
with its delivery submitted. Whether each receipt reached an inbox was not read (the address typed at
Stripe is the author's).

**The decisions.**

| # | Decision | Done |
|---|---|---|
| 1 | Prefill the registrant's email at checkout: **approved** | `registrant_checkout` sends `customer_email` from the registration, for both sources. Left out when the payload already names a Stripe customer or the stored address is not well formed, so a sale is never refused over it |
| 2 | Leave full screen when the timed offer first appears: **approved** | once, inside the block that runs when the card is first shown; the recording keeps playing; a viewer who goes back to full screen is not pulled out again; a phone's own video full screen is asked to end as well |
| 3 | Live (meeting-link) events: **existing behaviour accepted** | nothing built. "Consistent registration experiences across event types" is recorded in `TODO.md` |

**The two further corrections.**

*A. A second registration with the same address.* The server still writes nothing, holds no second
seat and sends the existing registration's confirmation again. Its reply is now `200 {"status":
"check_inbox"}`: **no id and no credential**, neither the existing registration's nor the unstored
pair it used to carry. The form gives way to "Check your inbox / If you're registered for this session,
your personal webinar access link is available in your confirmation email. / Please check your spam or
junk folder if you cannot find the email." No button, no link, no room, no after-registration offer,
nothing kept in the tab. This replaces the rule of §5.5 and §23.8-7.

*B. The confirmation after paying follows the session, not the button.* The page already carries every
session's start, end and replay window; the room's rule for which session is theirs
(`slPickSession`) is now one function used by the room and the confirmation, and `slSessionStatus` reads
it four ways. No endpoint, no new primitive.

| Their session | Heading | Way on |
|---|---|---|
| Upcoming | Your webinar seat is reserved. | their tab, or "Go to your session" |
| In progress | Your webinar is still open. | the same |
| Ended, replay open | Your webinar has ended. You can watch the replay. | the same, worded for the replay |
| Ended, no replay | Thank you for attending our webinar. | none |

**Verification.** 11,594 passed, 3 skipped, 1 deselected. DEV deploy **+0 bytes, +0 resources** (app
642,479 B, 325 resources, NORMAL). In a browser on DEV, test mode, desktop 1280×900 and phone-sized
390×844:

- *Duplicate:* first attempt 201 and the usual offer; second and third (other browsers, same address)
  200, reply keys `status` only, the panel as worded, no link or button in it, nothing stored in the tab,
  no offer, no room, no overflow. Seats on the session went 6 → 7 across the three attempts.
- *Wording:* replay (with a real paid order's summary above it), upcoming and in progress, each from the
  room's tab and from the same tab, and a session the page does not carry (no webinar line). All as in
  the table; no script error, no overflow.
- *Full screen:* in full screen from 17 s; at 55 s still full screen and no offer; at 64 s out of full
  screen, the button fully on screen, the recording still playing; back into full screen by the viewer
  and still there 15 s later.
- *Prefill:* the checkout opened from that room carries the registering address at Stripe
  (`customer_email`), test mode, `webinar_room`, `flash`, $2.00, unpaid, no token.

**Deviations and remaining items.**

1. **A defect of mine reached DEV for about twenty minutes.** The first deploy of these corrections
   carried a JavaScript syntax error (an apostrophe escaped once in "If you're registered"). The three
   P4 test pages re-rendered in that window had no working buttons; no other page was re-rendered and
   production was not involved. Every line of that script was asserted as text and none was parsed.
   Fixed, redeployed, and `tests/test_element_js_is_valid.py` now parses the whole emitted page script;
   it fails on the defect as shipped.
2. **The duplicate reply now differs from a new registration's**, so somebody who types an address
   learns whether it is registered for that session. That is the accepted cost of removing the dead
   link: §5.5's "does not reveal" no longer holds. No credential, seat or registration is exposed.
3. **A prefilled address cannot be edited on Stripe's page.** A registrant who wants the receipt
   elsewhere cannot change it there.
4. **"Ended, no replay" was not seen in a browser.** No P4 test session has a closed replay window and
   older test pages were not re-rendered to avoid disturbing their evidence. The emitted script is run in
   Node for all four states from both tabs (`tests/test_purchase_confirmation.py`).
5. **"Thank you for attending our webinar."** is also shown to a buyer who did not attend. Wording as
   given.
6. **A published page gets these changes when it is next rendered.** Pages rendered before this deploy
   keep the old script until then; the server half (the duplicate reply, the prefill) applies at once. An
   old page receiving the new duplicate reply leaves the visitor on the form with the old "Thanks!"
   line and no room link. Production pages will need a re-render at release; this
   is an addition to the production-readiness conditions.
7. **Observed, not changed:** with two sessions of one event overlapping (a test artefact), the player
   seats itself by the session that started first while the room counts by the registrant's own.
   Sessions of one event do not overlap in the editor's schedules.
8. **Full screen on a real phone was not tested;** the phone path is the vendor-prefixed call, covered by
   a text assertion only.
9. DEV data added: three registrations and one unpaid checkout on the P4 test pages, three extra test
   sessions on the room-only set, and the events of the both, room and image sets re-saved to re-render
   their pages. Nothing accepted earlier was changed.

Unchanged: every production release blocker, the P7 verification requirements and all accepted
deviations of §17 to §24.7. **P4 is not closed. P5 is not started. Nothing was deployed to production.**


### 24.9 The author's final deviation decisions and the outstanding acceptance checks (2026-12-17)

The author approved the four payments and their attribution, the email prefill, the full-screen
behaviour, the live meeting-link backlog decision, the infrastructure measurements and the regression
results, and ruled on the nine deviations of §24.8. P4 stays **conditionally accepted and not closed**.
The payments were not repeated.

**The eight decisions.**

| # | Decision | Outcome |
|---|---|---|
| 1 | Accept the syntax defect's correction and its test; extend the whole-script parse to shared generated-page functionality where applicable; no new testing framework | Done, with the existing `node --check` harness. `tests/test_element_js_is_valid.py` now parses every script the page renderer emits (13 emitters: price context, order add-ons, shipping selector, pay-later messaging, shipping estimate, digital download, order extras, price description, view beacon, outbound link, analytics adapters, page interactions, the watch gate; each must render at least one script, so an emitter that silently renders nothing fails) and the two standalone pages (booking, manage booking). No defect found by it. |
| 2 | Assess the duplicate-registration enumeration issue; report the trade-off before any authentication redesign | Assessed below. The preferred neutral sentence is on the duplicate panel. **No redesign was undertaken; the reply is still distinguishable at the API. The author's choice is needed.** |
| 3 | Accept Stripe's non-editable prefilled email | Recorded. No change. |
| 4 | Accept automated verification of ended-without-replay | Recorded. No change. |
| 5 | Replace "Thank you for attending our webinar" | Now "Thank you for your purchase. This webinar session has ended." Shown only after a completed payment: a checkout that was left, on a session that has ended, says "This webinar session has ended." and thanks nobody for a purchase. |
| 6 | Re-rendering affected published pages is a mandatory production release step, with a compatibility check | Recorded below as a release condition. |
| 7 | Carry physical mobile full-screen verification into P7 | Recorded in §11's P7 paragraph and in `plans/TODO.md`. |
| 8 | Confirm the overlapping sessions were only a test artefact; verify playback follows the registrant's session; correct only a genuine defect | **Not only a test artefact, and a genuine defect. Corrected.** See below. |

**Decision 8: playback and overlapping sessions.** Recurring schedules are refused when their sessions
would overlap (`event_schedule.py`); **sessions added by hand are not checked**, so a tenant can create
two sessions of one event whose running times overlap. In that case the public page's own state loop,
which knows only "the session that started first and is still running", overwrote the player's window
after the room had set it: a registrant of the later session was seated in the recording by the earlier
session's clock, while the room's offer timing counted by their own. The correction is one expression in
`applyEventState` (`runtime/html.py`): while the room is on and the registrant's session is running, the
player's window is that session's. Checked in a browser on DEV with two sessions two minutes apart: a
registrant of the later one, 20, 40 and 70 seconds after their start, was at 18, 38 and 68 seconds of
the recording, and their offer appeared at its own minute. Covered by
`test_the_recording_runs_on_the_registrants_own_session`. No overlap validation was added for
hand-added sessions: that is a behaviour change nobody asked for.

**Decision 2: can a duplicate registration be answered so that nobody learns the address is registered?**

What is fixed by the journey P4 accepted: a new registrant is let into the room, and shown the
after-registration offer, in the tab they registered in. Both need a credential in the reply, because the
room and the offer's checkout are authorized by it. A duplicate must not be handed the existing
registration's credential. So today the two replies differ in substance, not only in wording: new is
`201` with an id and a credential, duplicate is `200` with neither. The sentence on screen is now neutral;
the reply is not, and anyone who calls the endpoint directly can tell.

The earlier same-shape reply (before §24.8) did not hide it either: its credential opened nothing, so one
further request told the two apart. That reply only looked neutral.

What a probe costs the person probing, today: each address that is **not** registered becomes a real
registration, takes a seat and sends that person a confirmation. Probing is therefore noisy and
self-announcing, and it answers one question, "is this address registered for this session of this
webinar". The registration endpoint has a honeypot and payload limits and **no rate limit**; only the
abuse-report route is throttled at the API.

| Option | What a caller can learn | What a legitimate new registrant loses | Size |
|---|---|---|---|
| **A. As built** (neutral wording, distinguishable reply) | Whether an address is registered for a session, at the cost above | Nothing | None. An API throttle on the registration route would slow bulk probing: one `MethodSettings` entry, a few hundred bytes, 0 resources. Not built; not authorized. |
| **B. Everyone gets "Check your inbox"** (no credential in any reply; access only from the emailed link) | Nothing, provided the email is sent off the request path so timing does not differ | Entry to the room in the same tab, and the after-registration offer straight after registering. Both move behind the email. This reverses the journey P4 built, and the offer is seen only by people who open the mail. | Moderate: page script, the offer's placement, the P4 tests and evidence. No new infrastructure. |
| **C. A duplicate is given a working credential of its own**, so both replies have the same shape and both work | Nothing from the reply. But whoever types a registered address is then *inside*: either in that person's registration (their purchases, their attendance, buying in their name), which weakens authorization and is ruled out, or in a separate, limited "viewer" session that is not the registration | Nothing | **Substantial authentication redesign**: a second kind of credential, its scope in the room and at checkout, how its purchases and attendance are attributed, and seats (a viewer who takes none lets one address watch many times; one who takes a seat is a second registration, which is ruled out). |
| **D. Recognise the same browser** (the tab already keeps its registration) | Unchanged from A | Nothing; a genuine repeat in the same browser goes back to their room without registering again | Small, and it does nothing for enumeration: it is a convenience, listed only because it removes most legitimate duplicates. |

Recommendation: **A, plus the throttle as a production-readiness item if the author wants it.** The
disclosure is one bit about one session, each miss notifies the person probed, and no credential, seat or
record is exposed. B is the only option that is truly neutral without a redesign, and its price is the
journey's main hand-over. C is the only one that keeps both, and it is the redesign the author asked to
hear about first. §5.5 and the Enumeration row of §10.5 are annotated: the "never reveals" claim does not
hold for a recorded webinar's registration under A.

**Mandatory production release step (decision 6).** A published page is static: it keeps the script it
was rendered with. At the release that carries P4:

1. Re-render every published page that has a registration form (re-save its event, or republish the
   page). An offer save does not re-render.
2. For each, confirm the page script and the deployed replies agree: a new registration (`201`, id and
   credential) goes on to the room or the offer; a duplicate (`200`, `check_inbox`) shows "Check your
   inbox" and no link; the purchase return shows the state-dependent confirmation.
3. Until a page is re-rendered, an old script receiving the new duplicate reply leaves the visitor on the
   form with the old "Thanks!" line. Nothing is exposed, and the page is wrong.

This is added to the production-readiness conditions; none of the existing ones is changed.

**The outstanding acceptance checks.**

| Check | Result |
|---|---|
| Independent purchase states, combined offer | **Pass.** Read from the author's paid DEV registrations: the registrant who bought both holds two purchases on two orders (after-registration $2.00, room $5.00) and holds both products; the one who bought only after registering holds the workbook and **not** the room product; the one who bought only in the room holds the room product and **not** the workbook. The deployed room endpoint answers "bought" for the combined registrant. The session's figures count one purchase, one buyer and their own sales under each source. New test `test_the_two_offers_of_one_webinar_are_bought_independently`: with only the after-registration purchase, the room still offers its product at its price. Not observed: a registrant of that session who bought nothing being offered the room product in a browser after another's purchase (there is no such registration, and payments were not to be repeated); the rule is per registration and is what the test covers. |
| The four purchase receipts | **Pass.** All four are in the author's inbox ("Your receipt from Poliaxis Nutrition", 17:36 to 17:38 UTC), one per order, $2, $2, $5, $5. Read with the mail connector. |
| Declining the after-registration offer, deployed browser | **Pass**, desktop and phone size. Registered (`201`), declined: the room panel shows "registered", the offer is gone, no dialog, the address bar keeps the chosen session, no checkout request was made, no console error. |
| The five webinar emails, in an inbox | See the table below. |
| Signed-in walkthrough of the offer image setting | Prepared: `plans/evidence/webinar_p4/OFFER_IMAGE_WALKTHROUGH.md` (existing product image, custom image, no image, persistence after reload). It is for the author to run; I have no dashboard session. |
| The image setting in the P5 specification | **Confirmed.** §8.1 step 4 specifies the control and its three states; §11's P5 acceptance requires it. |

**The webinar emails, delivered to the author's own plus-tagged address** (DEV, test mode, two test
webinars made for this). Each has the business's name as sender and header and the shared email layout.

| Email | Arrived | Calendar file | Notes |
|---|---|---|---|
| Registration confirmation | Yes, 3 (one per session registered) | `session.ics` | "Join the session" button, reply line. |
| Session cancelled | Yes | `session.ics` (cancellation) | |
| Session updated (recording length changed) | Yes, 2 (the two sessions still registered) | `session.ics` | "now runs for about 7 minutes". |
| Next session announced | Yes | None, by design: the person is not registered | |
| Reminder (one hour) | Yes: "… starts in about an hour", sent by the scheduled sweep to 1 recipient, 0 missed | None | Seen in the inbox by sender, subject and time. Its body was not opened by me, to keep the access link out of the record; it is rendered by the same shared layout as the others. The 24-hour reminder was not observed (it is the same mail with a different lead time, due tomorrow for the sessions still registered). |

Observed in these mails and not changed (existing P3B behaviour, outside these corrections):

- The cancellation mail suggests the event's next session even when that is one the person is already
  registered for.
- The next-session announcement says "take a seat on the page you signed up from" and carries no link to
  that page.
- A person who registers less than an hour before the start is not sent the one-hour reminder, by design
  (`event_reminders.py`: a notice is not sent late). The first registration made for this check was 57
  minutes before its session and correctly received none; a further test session was added to see one.

**Tests and infrastructure.** Full suite after the last correction: **11,599 passed**, 3 skipped (known),
1 deselected (known), 0 failed. DEV deploy from the gated run: **+0 bytes, +0 resources**; application
stack 642,479 B and 325 resources, NORMAL. No template, table, route or environment variable changed.

**Remaining deviations and open items.**

1. **Enumeration:** decided after this section was written: Option A, §24.10.
2. Hand-added sessions of one event may overlap. Playback now follows the registrant's session; the
   editor still allows the overlap.
3. The ended-without-replay wording is verified by the Node harness only (accepted, decision 4).
4. The prefilled email cannot be edited on Stripe's page (accepted, decision 3).
5. Full screen on a physical phone: P7.
6. The offer-image walkthrough is prepared and not yet run.
7. The three mail observations above.
8. Pages rendered before these corrections, including the P3B and original test pages, keep their old
   script; they were left alone to preserve their evidence.
9. DEV data added for these checks, all test mode: two test webinars for the mail check with four
   registrations of the author's plus-tagged address and one request to hear about the next session; one
   session cancelled and one recording length changed on them; two overlapping sessions on the room-only
   set; simulator-address registrations for the decline and overlap runs. Nothing accepted earlier was
   changed, and the two live-recorded registrations were not touched.

Unchanged: every production release blocker, the P7 verification requirements and all accepted
deviations of §17 to §24.8. **P4 is not closed. P5 is not started. Nothing was deployed to production.**

### 24.10 The enumeration decision, the additional decisions and what remains (author, 2026-12-17)

**Enumeration: Option A approved, with mandatory registration abuse protection before production
release.** Immediate entry to the room in the same tab and the after-registration offer are kept. The
distinguishable replies (a new registration answers `201` with an id and a credential, a duplicate `200`
with neither) are an **accepted, documented privacy limitation**: anyone who calls the registration
endpoint can learn whether an address is registered for a session. Neutral wording does not remove this
and neither will rate limiting; a limit only makes it slower and costlier. Nothing in this plan claims
otherwise.

**New mandatory P7 production-readiness requirement** (added to §11's P7 paragraph): investigate and
implement appropriate registration abuse protection, covering enumeration, artificial seat exhaustion,
repeated confirmation emails and excessive request volume; reuse existing protection primitives where
practical (today: the honeypot and payload limits on the registration route, and the API throttle on the
abuse-report route); **bring the proposed solution to the author for approval during P7.** Not
implemented in P4.

**Additional decisions.**

| Decision | Recorded |
|---|---|
| Session-specific playback correction and its browser evidence | Accepted. |
| Missing overlap validation for hand-added sessions | `plans/TODO.md`. Nothing authorized. |
| Cancellation mail suggesting a session the person already holds | `plans/TODO.md`. Nothing authorized. |
| Next-session announcement without a link to the page | `plans/TODO.md`. Nothing authorized. |
| No one-hour reminder for someone who registers inside the last hour | Accepted as designed. |
| Mandatory production re-render (§24.9) | Preserved. |
| Independent purchase states, four paid orders, four receipts, declined-offer browser check | Accepted. |
| Regression results and infrastructure measurements | Accepted. |

**P4 product code is frozen.** No feature, refactoring or unrelated correction is authorized. Nothing in
`src/`, `dashboard/`, `schemas/` or the templates was changed for this section.

**Remaining acceptance.**

| Item | State |
|---|---|
| One-hour reminder, visual | **Done.** The delivered message was opened in the author's inbox. Sender name and header "Poliaxis Nutrition"; heading "Starting in about an hour"; greeting by name; the webinar's title; the session's date and time in bold; one "Join the session" button; "Questions? Just reply to this email and it reaches Poliaxis Nutrition."; the platform's signature line beneath. No calendar file, as expected. Its delivered markup, with the access link removed, was rendered at 720 and 390 pixels wide: one centred card, nothing cut off, no sideways scroll. Not seen: Gmail's own rendering on the author's screen or phone, which is not available to me. |
| 24-hour reminder, arrival and appearance | **Done (checked 2026-12-18).** It arrived at the author's test address at **11:09 AM PST on Friday 18 December**, the first sweep after it fell due at 11:00 AM, for the session of Saturday 19 December 2026 at 11:00 AM PST; one message, none repeated. Subject "Journey class: email check (DEV TEST P4) starts tomorrow". Sender name and header "Poliaxis Nutrition"; heading "Starting tomorrow"; greeting by name; the lead sentence "… starts tomorrow."; the session's date and time in bold, "Saturday, December 19, 2026 at 11:00 AM PST"; one "Join the session" button, whose address is the registrant's own link for that session (not recorded here); "Questions? Just reply to this email and it reaches Poliaxis Nutrition."; the platform's signature line beneath. No calendar file, as expected. The plain-text part carries the same greeting, sentence, date and link. Its delivered markup, with the access link removed, was rendered at 720 and 390 pixels wide: one centred card (560 wide at 720; 12-pixel margins at 390), the button centred, nothing cut off, no sideways scroll. Not seen: Gmail's own rendering on the author's screen or phone, and the Reply-To header, which the mail connector does not show. **This was the last check P4 was waiting for from me; P4 stays open until the author closes it.** |
| Signed-in walkthrough of the offer image setting | **Done.** The author ran it on 2026-12-17: it found two defects, whose causes and corrections are in §24.11, and after three signed-in visual checks passed the author formally accepted the image feature (§24.12). (This row read "Open, the author's" until 2026-12-19; it had been overtaken by §24.11 and §24.12 and is corrected here on the author's instruction.) |

Unchanged: every production release blocker, the P7 verification requirements, all accepted deviations
and all evidence. Nothing was deployed to production. (As written on 2026-12-17 this paragraph ended
"P4 is not closed". P4 was closed by the author on 2026-12-19: §24.13.)

### 24.11 The offer-image walkthrough's two defects: root causes, corrections and regression coverage (2026-12-17)

The author ran the signed-in walkthrough of §24.7's image setting on DEV: nine of ten steps passed and
two defects were reported. **Image-feature acceptance is withheld by the author.** Both were traced to
their cause before anything was changed. **Neither is in the image setting's own logic, and no product
code was changed**: the corrections are to the DEV fixture and to the tests. Evidence:
`plans/evidence/webinar_p4/offer_image_defects_dev.json`.

**Defect 1: the Offers and Landing Pages card thumbnails disappeared after a save.**

- *How the cards get their picture.* Both cards show the offer's `presentation.hero_image_url`
  (`offerImage` in `Offers.vue`; the Landing Pages card uses the page's social image and otherwise the
  same function). Neither reads the after-registration setting.
- *How the hero is written.* On every save the Offers editor sets `hero_image_url` from the offer's first
  landing item's first image (`primaryOfferItemDisplay`). This rule is older than P4.
- *What was wrong.* The fixture was wrong, and I made it. The script that created the P4 test webinars
  copied the source offer with its hero image and copied the landing product **without its images**. The
  offer therefore showed a thumbnail that nothing behind it supported. The first save from the editor,
  whichever image button had been pressed, re-derived the hero from a product with no image and removed
  it. Nothing was removed from the after-registration setting, the product images or the price images.
- *Restored, from verified originals.* The source offer's hero, the source product's first image and the
  source page's social image are one and the same address
  (`…/products/0YrnnRU4U9w/small.webp`), and the sibling P4 fixtures still carry it. The fixture's
  landing product now has that image and the fixture's offer has that hero again. Nothing else on either
  document changed. With the product pictured, a save from the editor now writes the same address back.
- *Not seen by me:* the two cards on a signed-in dashboard. The stored references are what those cards
  read; the author's eyes are the check.
- *Still true, and not changed:* an offer whose first landing item has no image loses a stored hero on
  its next editor save. For an offer made in the editor the two always agree. The other P4 test fixtures
  (none, after-registration, room, both, and the two mail-check webinars) were built by the same script
  and have the same latent mismatch; they were left as they are to preserve their evidence.

**Defect 2: after custom → product, the public offer still showed the custom image.**

Each stage, with what was found:

| Stage | Finding |
|---|---|
| Editor state | "Use existing product image" sets the form to product and clears the custom address and crop. |
| Save payload | For product the editor sends **no** `post_registration` setting at all, and no image dimensions. |
| Stored offer | After the 21:20:04 UTC save the document had no setting and no custom address anywhere. |
| Publisher | The bucket keeps every render. The page was rendered with the product image at 20:44:58, no image at 20:56:47, the author's custom image at 21:09:52 and the **product image at 21:22:04**. Each render matches the mode saved before it. |
| Renderer | Product and none ignore any custom address (`funnels.post_registration_image`). |
| Cache | DEV serves the platform host with edge caching disabled (`x-cache: Miss`); the page's header is `max-age=0, must-revalidate`. Not the cause. |
| Public page | The page is published asynchronously: the re-render was requested at 21:21:58, the public host was resolved for a page load at 21:22:00, and the new file was stored at **21:22:04**. The registration was made at 21:22:44 and the next page load was at 21:24:50. |

**Root cause: the page that was registered on had been loaded about four seconds before the new render
existed.** A published page is a static file; the after-registration offer is part of that file; and the
file is written a few seconds after publishing is asked for. A page opened inside that gap is the
previous render, and registering on it shows the previous image. The earlier step of the same
walkthrough cleared the gap by one second (rendered 21:09:52, loaded 21:09:53).

How sure: the stored renders and the stored offer are direct evidence that the product image was
published and that no custom image survived anywhere. That the registering page was the earlier copy is
inferred from the request times, not seen on the author's screen. The host lookup is remembered for 60
seconds, so a reload inside that minute would not appear in those times; had there been one, it would
have fetched the new file.

Reproduced on DEV: in every one of the six runs below, the public page fetched immediately after the
re-render was requested still showed the previous mode; the new file followed 1.8 to 5.1 seconds later.

**The three modes are exclusive, as built.** Custom shows the offer's own image, as cropped when it was
chosen. Product shows the associated product's image and is stored as the *absence* of a setting, so no
earlier custom image or crop exists to override it. None shows no image. A document that carries an old
custom address beside "product" or "none" (the editor never writes one) is still rendered by its mode.

**Regression coverage: `tests/test_after_registration_image_transitions.py`, 17 tests.** The editor's
own functions are lifted from `Offers.vue` and run in Node (the existing harness; no new framework), so
the code that ships is what is tested. For all six directions: what a click makes the form, what the
save sends, that a previous custom address and its dimensions are not sent with product or none, what a
reload shows again, that the server accepts it, and that the rendered offer shows that mode and nothing
else. Also pinned: the offer's hero is identical through every direction; the card thumbnail and the
saved hero do not read the setting; the rendered offer is the same with or without a hero; an
unpictured product does not borrow the hero; the product and its prices are only read; an ordinary offer
sends no setting and no dimensions.

**The six directions on DEV.** Each: the offer saved in the shape the editor sends, read back, a
re-render requested, the new file awaited, then a **fresh registration** on the public page the author
used, at desktop and phone size.

| Direction | Stored | New file after | Fresh registration shows | Result |
|---|---|---|---|---|
| Product → Custom | custom + address | 3.0 s | the custom image, 1600×1200, shown 478×359 and 316×237 | Pass |
| Custom → None | none | 1.8 s | no image, no empty box | Pass |
| None → Product | no setting | 3.0 s | the product image, portrait, 222×360 | Pass |
| Product → None | none | 2.9 s | no image, no empty box | Pass |
| None → Custom | custom + address | 5.1 s | the custom image | Pass |
| Custom → Product | no setting | 4.9 s | the product image; **no custom image** | Pass |

In all six: registration `201`; title, description, image, price in that order; no sideways scroll; no
page error; no checkout request; the offer's hero unchanged; the product's images and its prices'
images unchanged; no custom address left in the document after leaving custom. The custom image used
was the author's own cropped upload, by its stored address. The fixture is left on the product image.

**The other checks asked for.**

| Check | Result |
|---|---|
| The setting does not change the offer or landing-page thumbnails | Pass, by the tests above and by the hero read back after each of the six saves. |
| Custom cropping remains functional | The cropped image the author saved is served and shown whole at its cropped shape. **Not exercised by me:** the crop control itself, which needs a signed-in editor; the author's walkthrough used it successfully. No code in it was changed. |
| Product and price-specific images are not modified | Pass. Read back unchanged after every save. |
| Ordinary transaction offers, including Security Mini Cam | Pass. Its test and live offers were last changed in October and November, keep their hero and carry no setting; the editor sends none for an offer without an after-registration product. The fixture offer is the only offer changed on DEV today. |
| Offers without the setting keep their behaviour | Pass. Absent means the product's image (existing test, and the "no setting" rows above). |
| Tenant and test/live isolation | Pass. The setting lives on the offer document, which is keyed by tenant and mode; the fixture offer exists once, in test mode, under this tenant. No isolation code was touched. |

**Tests and infrastructure.** Full suite: **11,616 passed**, 3 skipped (known), 1 deselected (known), 0
failed. DEV deploy from the gated run: **+0 bytes, +0 resources**, NORMAL. The deploy carried no
product-code change.

**Deviations and what is left for the author.**

1. **No correction was made to publishing.** The gap between asking for a publish and the file being
   live is how every published page on the platform works, not something the image setting introduced,
   and the dashboard does not say when the new file is live. Closing it (for example, the dashboard
   waiting for the render before it reports "published") is a change to publishing as a whole. It is
   reported here and not built.
2. An offer save still does not re-render a published page (§24.7, note 3). The author republished at
   each step, which is the supported route.
3. The editor rule that derives the hero from the first landing item is unchanged.
4. Persistence "after dashboard reload" is verified by running the editor's own load and save code and by
   reading the stored offer back, not by a signed-in reload, which I cannot perform.
5. The walkthrough document now says to wait a few seconds after publishing and to reload the public page
   before registering.
6. DEV data: the fixture's landing product gained its source image and the fixture's offer its hero; the
   offer was saved six times and the event re-saved six times to re-render; twelve simulator
   registrations were made on the fixture. No payment, no checkout session, nothing in live mode.

Unchanged: every production release blocker, the P7 requirements including registration abuse
protection (§24.10), the mandatory production re-render, and all accepted deviations. The 24-hour
reminder check (§24.10) is still open. **P4 is not closed. P5 is not started. Nothing was deployed to
production.**

### 24.12 The author's decisions on §24.11 and formal acceptance of the image feature (2026-12-17)

**Decisions (author, 2026-12-17).** The root-cause investigation and corrective work of §24.11 are
accepted.

| Decision | Consequence |
|---|---|
| The DEV fixture correction is accepted; the existing hero image derivation rule is retained. | The editor keeps deriving an offer's hero from its first landing item's first image. No change. |
| The six image state transition tests and the additional regression coverage are accepted. | `tests/test_after_registration_image_transitions.py` stays as written. |
| The manual crop verification completed in the author's walkthrough is accepted. | The crop control needs no further check. |
| The other malformed DEV fixtures stay unchanged, to preserve evidence; their limitations are documented. | See "Known limitations of the other P4 DEV fixtures" below. |
| The asynchronous publishing gap is deferred to a separate platform-wide improvement. | Recorded in `plans/TODO.md` with the four requirements below. Not built within P4. |
| No additional product code changes are authorized. | P4 product code stays frozen. |

**The publishing improvement, as required by the author (not built, not part of P4).** Publishing must:

1. report **actual completion**: the dashboard says a page is published when the new file is being
   served, not when the request was accepted;
2. confirm success **against the revision** that was asked for, so that an earlier render still being
   served is never reported as the new one;
3. handle **failure visibly**: a render that fails or does not finish is shown to the tenant, not left
   looking like a success;
4. offer a **View published page** action once, and only once, completion is confirmed.

The ten-second wait in the walkthrough document is acceptable for the current test procedure. It is not
the permanent solution.

**Known limitations of the other P4 DEV fixtures.** The fixture sets `none`, `post`, `room`, `both`,
`mail` and `mailb` were built by the same setup script as the `img` set and share its fault: each offer
carries the source offer's hero image, while its landing product was copied without its images. They
are left as built, because their documents are evidence for §24.3, §24.8 and §24.9.

- Opening one of these offers in the Offers editor and saving it removes its hero, and with it the card
  thumbnail in Offers and Landing Pages. This is the fixture's fault, not the product's (§24.11).
- They are therefore not valid subjects for any check of thumbnails, hero images or product images.
  Use the `img` set, which was corrected, or a fixture built with its product images.
- Nothing else about them is affected: registration, the room, purchases, attribution and the emails
  do not read the landing product's images.
- If one is saved in the editor by accident, the verified original reference is the one recorded in
  §24.11 (the source product's first image); restoring it is a two-field change.

**Final signed-in visual verification (author, 2026-12-17, with screenshots).** All three passed.

| Check | Result |
|---|---|
| The Offers dashboard thumbnail is restored | Pass |
| The Landing Pages dashboard thumbnail is restored | Pass |
| The published after-registration offer shows the existing product image, not the previously selected custom image, at its original aspect ratio | Pass |

These close the two items §24.11 listed as not seen by me (the cards on a signed-in dashboard, and the
public offer after a signed-in change).

**The after-registration offer image feature (§24.7) is formally ACCEPTED and complete (author,
2026-12-17).**

**What remains for P4.** The 24-hour reminder arrived and was checked on 2026-12-18 (§24.10: arrival and
appearance, done). What remains is the author's explicit closure.

Unchanged: every production release blocker, the P7 requirements including registration abuse
protection (§24.10), the mandatory production re-render (§24.9), all accepted deviations, and all
evidence and DEV test resources. **P4 is not closed. P5 is not started. Nothing was deployed to
production.**


### 24.13 P4 formally accepted and CLOSED (author, 2026-12-19)

**"I formally accept and authorize closure of P4."** P4, the whole journey from registration to the
room, the offer, the purchase, the receipt and the reminders, is **CLOSED**.

What the closure rests on, all recorded above: the scripted DEV runs in each configuration (§24.3); the
author's four test payments read back (§24.8); the deviation decisions (§24.9); the enumeration decision
(§24.10); the after-registration offer image, accepted after its signed-in checks (§24.11, §24.12); the
one-hour and 24-hour reminders, both delivered and both looked at (§24.10). There is no technical
acceptance item left in P4.

**The closure weakens nothing below. These are P7 production-release requirements carried out of P4, and
each stays open until it is met in P7:**

| Requirement | From |
|---|---|
| The room's exit from full screen when the offer appears, verified on a physical phone | §24.9 |
| Every published page with a registration form re-rendered at release, and its script verified against the deployed replies | §24.9 |
| **Mandatory:** registration abuse protection (enumeration, artificial seat exhaustion, repeated confirmation emails, excessive request volume), investigated, proposed to the author for approval and implemented before release | §24.10 |
| The distinguishable registration replies remain an accepted, documented privacy limitation, to be reviewed with the abuse protection | §24.10 |
| The test/live published-page isolation correction deployed to production and verified there | §20.6, §22.7 |

Also unchanged: the three `plans/TODO.md` items recorded in §24.10 (overlap validation for hand-added
sessions, the cancellation mail's suggested session, the next-session announcement without a link),
which are authorized for nothing; all evidence; and every DEV test resource, including the reminder
fixture `ev_P4mailDev1`, which is still not to be touched.

Closing P4 deployed nothing and changed no code. P5 and P6 remain open.

## 25. P5 report: the Webinar Builder (built and verified on DEV 2026-12-17; STOPPED at the acceptance gate for the author's review)

### 25.1 Authorization and scope

**Authorized by the author, 2026-12-17**, to begin while P4 awaits its last check: "P4 is functionally
complete, and the outstanding reminder verification is not a dependency of P5 implementation." P5
therefore runs **in parallel with P4's final acceptance gate**. P4 is not closed by this; if the reminder
check reveals a defect it is investigated separately and its effect on P5 assessed.

The author's conditions, and where each is answered:

| Condition | Answer |
|---|---|
| Reuse the Events, Products, Offers and Landing Pages primitives; no parallel webinar-specific implementations | §25.2, §25.5-1 |
| The approved six-step wizard and mock-ups | §25.2; screenshots in `plans/evidence/webinar_p5/` |
| Draft persistence, resumability, idempotency, publishing safeguards | §25.3 |
| The accepted after-registration offer image | §25.3 (row 11) |
| Every test/live isolation guarantee preserved | §25.6 |
| The P4 reminder registration, session, notification state and fixtures untouched; a DEV deploy must not compromise the check | §25.7 |
| CloudFormation capacity measured | §25.8 |
| Full regression suite; decisions and deviations documented | §25.9, §25.5 |
| DEV only; no production, no P6; stop at the gate | §25.11 |

### 25.2 What was built

| Area | What | Where |
|---|---|---|
| Chooser | "+ Create Event" asks Live Event / Automated Webinar / Advanced Setup. Live and Advanced are today's editor | `events/EventTypeChooser.vue`, `Events.vue` |
| The wizard | A modal with the shared step rail and six steps: Details, Recording & schedule, Registration, Sales, Landing page, Review | `events/WebinarBuilder.vue`, `events/builder/Step*.vue` |
| Its logic | Answers, the documents they become, the ledger, the run, retry, publishing order, reopening, deleting. Plain JavaScript: no Vue, no store, no network of its own | `composables/webinarBuilder.js` |
| Shared pieces lifted out, used by both the old screen and the builder | The product wizard; the schedule fields and next-sessions preview; the room offer's timing fields; the recording upload; the page document; the preset list; the event form | `products/ProductWizard.vue`, `events/ScheduleEditor.vue`, `events/RoomOfferEditor.vue`, `shared/VideoUploadField.vue`, `composables/pageDocument.js`, `composables/pagePresets.js`, `composables/eventForm.js`, `composables/productForm.js` |
| Draft and active | `event.status: draft \| active` (absent = active). A draft takes no registration, is skipped by the reminder sweep, and its page cannot be published | `domain/events.py`, `domain/webinar_sales.py`, `handlers/event_reminders.py`, `handlers/pages.py` |
| The ledger | `event.builder {step, goal, pending, run, resources}`, validated; the creation run is one tab's at a time (a 120-second lease, renewed by every step, given back at the end or on failure) | `domain/webinar_builder.py`, `handlers/events.py` |
| Readiness | The checklist of §9.2 as one function, a route that returns it with what "published" means derived from the two documents, and its enforcement at draft→active and at a page's publication | `domain/webinar_readiness.py`, `GET /events/{event_id}/readiness`, `handlers/events.py`, `handlers/pages.py` |
| Stripe cannot duplicate | Our own Stripe product id, a `lookup_key` and idempotency key per price, adopt-on-refusal, one sync in flight per product (a 60-second conditional mark). In the product sync itself, so the Products screen has it too | `handlers/product_sync.py`, `domain/stripe_products.py`, `repositories/documents.py` |

**What each step writes.** Nothing but the event until Review's "Create as draft". Then, bottom-up, each
through the endpoint its own editor uses: the registration product (`POST /products`, built by the
products store); the registration offer and the room offer (`POST /offers`); the event's pointer at its
room offer (`POST /events`); the page (`POST /pages`); its route (`POST /sites/{id}/pages`). Products
chosen from the catalogue are read and never written.

### 25.3 The acceptance list of §11, line by line

Tests: F = `tests/test_webinar_builder_flow.py` (the dashboard's logic run in Node against a stand-in for
the endpoints, its offer and page documents then given to the server's validators); B =
`tests/test_webinar_builder_backend.py`; S = `tests/test_product_sync_no_duplicates.py`; R =
`tests/test_webinar_builder_registration_product.py` (the products store as it ships, bundled and run);
U = `tests/test_webinar_builder_screen.py`. DEV = `plans/evidence/webinar_p5/builder_dev.json`.

| # | Acceptance line | Result | Evidence |
|---|---|---|---|
| 1 | Created with neither, either and both offers | PASS | F `CreationTests` (four cases, every document validated); DEV with both |
| 2 | With new and with existing products | PASS | F: an existing product is never rewritten and is marked Existing; one made in the product wizard is recorded as the builder's. R: the registration product the store builds is valid. The wizard opening over step 4 with "Sell something" preselected: local build, `builder_07_product_wizard.png` |
| 3 | A draft saved on leaving each of the six steps resumes there | PASS | F `DraftTests` (steps 1 to 6); DEV step 1 |
| 4 | A failure at each creation step leaves no duplicate and resumes from that step | PASS | F `RetryTests`: five steps, each failing before the write and after it (the answer lost). DEV: the first offer save's answer discarded, then retried after a reload: two offers, one page |
| 5 | A Stripe call that timed out after succeeding, retried, leaves one product and one price per price | PASS | S; DEV: `plans/evidence/webinar_p5/stripe_sync_dev.md` (1 product, 3 prices, after a lost answer and after three syncs at once) |
| 6 | Two tabs cannot both run creation; a stale tab's save is refused | PASS | F `TwoTabsTests`, B `TwoTabsTests`; DEV: `creation_in_progress`, `event_changed` |
| 7 | Page publish failing after activation, and activation failing: no broken public state, and Publish completes it | PASS | F `PublishingTests`, B `PublishingTests`, `PagePublishGateTests`; DEV: activation of an unready draft refused |
| 8 | Nothing is published by creation | PASS | F; DEV: event draft, page draft after the run |
| 9 | A product edited natively shows its new values in the builder | PASS | F `ReopeningTests`; DEV: reopened and read back |
| 10 | A deleted product is reported, not silently replaced | PASS | F: reported on reopening with no write; refused by name during a run |
| 11 | The after-registration image (none, the product's, custom) is what the page shows and what the Offers editor reads back | PASS, with one part resting on P4's evidence | F `AfterRegistrationImageTests`: the builder writes exactly the three stored forms of `presentation.post_registration`, validated, and reads them back; U: the card's fields. That the page shows each form is P4's accepted evidence (§24.11, `tests/test_after_registration_image_transitions.py`), unchanged. DEV: `product` written and read back |
| 12 | Deleting the webinar keeps every shared resource | PASS | F `DeletionTests` |
| 13 | The Products screen's own create flow is unchanged | PASS | The existing product tests (17 files retargeted to the extracted component, none weakened); `Products.vue` mounts the same `ProductWizard` |

**Not verified by me, and why.** The deployed dashboard was not driven on DEV: there is no signed-in
session in this environment. The screens were driven end to end in a browser on the local build against a
stand-in API (six screenshots in the evidence folder), and the logic was driven against the real DEV API.
What only a signed-in walkthrough shows is listed in §25.10.

### 25.4 Defects found on DEV, corrected, and covered

Each was invisible to the unit tests when it was found, and each has a test now.

| # | Found | Cause | Correction | Test |
|---|---|---|---|---|
| 1 | A finished webinar was told "The recording has no length" and that its room offer's timing was not a whole number | Stored numbers are DynamoDB `Decimal`; the fakes keep Python's own. The checklist is only ever asked about stored documents | The checklist converts what it reads | B `StoredReadinessTests`: every readiness row again on `Decimal`-typed documents (6 fail without the fix) |
| 2 | A created webinar, reopened and published before its documents were read, lost its room offer | A created webinar keeps no answers in its ledger, so the state knew of no offers and the save dropped the pointer | A reopened webinar's answers start from the event and its ledger; a save of changes before the documents are read is refused (`not_read`) | F `test_publishing_a_webinar_that_was_only_just_reopened_keeps_its_room_offer`, `test_changes_are_not_saved_over_documents_that_were_never_read` |
| 3 | After "save changes" the published page still showed the old registration button | The label a visitor reads is the page element's; the builder updated only the offer. And a published page cannot be modified (the platform's rule for every page) | Saved changes bring the page's two button labels and its after-registration element into line and touch nothing else on it. If the page is published and would have to change, the save is refused before anything is written, with the way on: unpublish, save, publish | F `test_saving_changes_keeps_what_the_native_editors_set`, `test_an_offer_added_after_creation_...`, `test_a_change_that_must_reach_a_published_page_is_refused_before_anything_is_written`, `test_the_refusal_wrote_nothing` |
| 4 | A save of changes that failed half-way left the webinar reopening as if never created; the next save blanked its answers | "Created" was read from the ledger's done marks, and saving changes cleared them while it worked | "Created" is the absence of pending answers. A save of changes repeats its steps from a list of its own and never clears a stored mark | F `test_a_save_of_changes_that_fails_half_way_has_unmade_nothing` |
| 5 | (Before DEV, by the server's validator in F) the room offer's `checkout.phone_number_collection` was a boolean | The field is `inherit \| enabled \| disabled` | `inherit`, as the Offers editor writes | F validates every offer the builder makes |
| 6 | (Author's signed-in walkthrough) Continue on step 1 refused with "Choose at least one day of the week." | Every draft save sends the whole event, and the server validated a draft's schedule as strictly as an active event's | A draft's schedule may be unfinished; each step asks only for its own answers; activation unchanged. Full account in §25.12 | F `IncrementalDraftTests`; every event the builder sends is validated by the server's own validator |
| 7 | (Author's signed-in walkthrough) An uploaded recording stayed at 0:00 with its controls disabled; the length stayed 60 | The image service's `pending` status already carries the address the file will have, and the wait loop took any status with an address as finished: the player asked the CDN before the file existed, got 403 and never asked again. Nothing read the recording's length | Wait for `complete`; a status card with four separately evidenced rows and retries that do not upload; `duration_seconds` behind one domain function; a bounded server check of Junior Bay recordings at readiness (§25.13) | `test_recording_field`, `test_recording_duration`, and additions to the builder's backend, flow and screen tests |

The DEV test webinar was damaged by defects 2 and 4 during the run and repaired through the builder's own
logic once they were fixed; one room offer orphaned by defect 2 was deleted. Both were mine.

### 25.5 Decisions and deviations

**Decisions made while building** (each is an internal choice the plan left open, or a correction to it):

1. **Reuse is by shared component, not by imitation.** The schedule fields, the room offer's timing, the
   recording upload and the product wizard were lifted out of `Events.vue` and `Products.vue` and both
   screens now mount them. The page document was lifted out of `LandingPages.vue`. One exception: the
   **offer documents** are built by the builder's own function, to the native editor's schema, because
   the editor's builder is entangled with that component's state and P4's code is frozen. Parity is held
   by giving every offer the builder makes to the server's validator; drift in the editor's shape would
   not be caught by that. Extracting it is recorded in `plans/TODO.md`.
2. **The readiness function is its own module** (`domain/webinar_readiness.py`), not part of
   `domain/events.py`, which it would have had to import in a circle.
3. **Stripe product ids are ours** (`jb_<product_id>`), and an existing Stripe product with that id is
   adopted only if its metadata names the same tenant and product. An archived price whose terms come
   back is reactivated, not recreated (Stripe refuses a second price on the same `lookup_key`).
4. **`ProductWizard.vue` carries the edit form as well as the create wizard**, so `Products.vue` has one
   product form. From the builder it is mounted for creation only.
5. **A failed run gives its lease back** at once (`run: {run_id, done: true}`), so "Try again" is not held
   off for two minutes by the attempt that just failed. If that write also fails, the lease runs out.
6. **Builder-made events carry `updated_at`**, stamped by the save, so the list can flag a draft nobody
   has touched in 30 days. Nothing is removed automatically.
7. **A product has no delete on this platform**, so deleting a webinar archives a product the builder made.

**Deviations from the plan as written. Each is for the author to accept or change.**

| # | Plan | Built | Why |
|---|---|---|---|
| D1 | The readiness checklist blocks publishing (§9.2) | Enforced **only for events that carry `status`**, which is every event the builder makes. An event made by hand in the Events editor is not asked | Hand-configured events predate the checklist and P7 requires them to "behave as before". Applying it to them would refuse publishes that work today |
| D2 | "A draft event is ignored by registration, reminders and publishing" (§8.2) | It is: registration is refused, the sweep skips it, its page cannot be published. But a **preview** of its page still shows its sessions | The preview is how the tenant checks the page before publishing; hiding sessions there would make the preview wrong |
| D3 | Management screen with the checklist, links and Publish (§9, mock-up E) | **Not built: it is P6.** Until then the Review step of a created webinar carries the checklist, Preview, Save changes, Publish and Unpublish, and the Events list row opens it ("Continue setup" / "Open webinar"; "Advanced" opens the editor) | P6 is not authorized. Publishing had to live somewhere |
| D4 | A second tab "waits or offers to take over once the lease has expired" (§8.2) | It is told the webinar is being created in another tab and to try again in a couple of minutes; after expiry its attempt simply succeeds. No take-over button | The lease is 120 seconds and is given back on failure; a button would be for a case that lasts at most that long |
| D5 | A missing limited-time price "is added in the product's own pricing card, opened from step 4" (§8.1) | Step 4 links to the product's editor on the Products screen. The draft is saved first and the builder closes | The pricing card is part of the product form; opening it alone over the wizard would be a second way to edit a product |
| D6 | "It names it and offers to pick or recreate" (§8.2) | A broken relationship is named above the steps with a Fix button that goes to the step where another product is picked. Nothing recreates a deleted document | Recreating silently is what the plan forbids; an explicit recreate was not designed |
| D7 | (not in the plan) | **After creation, a change that has to reach a published page is refused** until the webinar is unpublished: the registration button's text, the after-registration button's text, adding or removing the after-registration offer. Everything else saves while published | A published page cannot be modified: the platform's rule for every page, not a webinar rule (§25.4-3) |
| D8 | (not in the plan) | After creation the Landing-page step shows the page's address and links to the Landing Page editor; address and look are not editable in the builder | The page is the tenant's from the moment it exists; a second editor for it would be the parallel implementation the author ruled out |
| D9 | Recording "processing … publishing waits for ready" (§15.3-1) | The upload field shows uploading, processing, ready and failed, and the step says a draft can go on meanwhile. Publishing waits because the checklist needs a playable recording with a length; the server does not itself know a file is still processing | The media service is external (`docs/EXTERNAL_SERVICES.md`); it stores the address only once the file is there |
| D10 | Phone "only if lead capture supports it" (§8.1) | Step 3 shows name and email, both required and not editable | `register_event` collects name and email (P0) |
| D11 | (lint) | The dashboard lint ceiling for `vue/no-mutating-props` went 54 → 73 | The 19 are the schedule and room-offer fields moved out of `Events.vue` unchanged, where the same lines wrote a local ref. The builder's own step components write to an injected state and add none |

**Known limitations, recorded and not fixed.**

- Switching the in-webinar offer off after creation removes the event's pointer and the ledger entry but
  leaves the room Offer document in the catalogue (as an offer nothing points at).
- Three non-identities from extracting the shared components: the recording error is not cleared by
  "Reload this event" in the Events editor; the schedule preview runs once on opening; the product edit
  form seeds its refund override on every opening. None changes what is saved.
- The deletion confirmation, and the Events editor's, are the browser's own `confirm` dialogs, as before.

### 25.6 Test/live isolation

Nothing in P5 writes across modes. Every builder call carries the dashboard's mode, as every dashboard
call does; the offers, page and products it makes are in that mode's partitions. The event is
mode-independent, as it always was, so `status` is shared: a webinar is a draft or active in both modes.
Readiness is computed **for the mode asked** (`GET …/readiness` returns `mode`), and activation is checked
in the request's mode. The page publish gate reads the mode's own products and offers. Returning an
active event to draft is refused if a page showing it is published **in either mode**. The DEV run was
test mode throughout, and the published page was read back as test (`page modes: ["test"]`).

### 25.7 The P4 reminder check is not compromised

The reminder fixture (`ev_P4mailDev1`, its sessions, the author's registration, its notification state)
was not written by anything in P5. It was read before the first P5 deploy and after the last: the event
document's hash, its revision (5), every occurrence and every session's reminder and notice state are
**identical**. The fixture carries no `status` and no `builder`, so the sweep's one new rule (skip a
draft) does not apply to it, and readiness is never asked of it (D1). Since the deploys the sweep has run
8 times with 0 errors. No session of the fixture fell inside a deploy. The 24-hour reminder check itself
is still to be done after Friday 18 December, 11:00 AM PST.

### 25.8 Capacity (measured by the deploy)

| Stack | Before | After | Change | Status |
|---|---|---|---|---|
| App | 642,479 B, 325 resources | **645,168 B, 325 resources** | **+2,689 B, +0 resources** | NORMAL |
| Data | 48,810 B, 48 resources | unchanged | +0, +0 | NORMAL |

One route on the existing events function (`GET /events/{event_id}/readiness`); read grants on the
offers, products and events tables for the pages function (the publish gate) with their environment
variables. No table, no function, no alarm. The second app deploy (the readiness correction) measured +0.

### 25.9 Regression

Full suite, run before every deploy and after the last change:
**11,766 passed, 3 skipped (the three known), 1 deselected (the known video-gallery route test)**.
New: `test_webinar_builder_flow.py` (44), `test_webinar_builder_backend.py` (61),
`test_webinar_builder_screen.py` (23), `test_webinar_builder_registration_product.py` (5),
`test_product_sync_no_duplicates.py` (17). Dashboard: eslint 0 errors; production build passes.

### 25.10 For the author's review at the gate

A signed-in walkthrough on the DEV dashboard (sandbox, **test mode**) is the one thing I could not do.
Suggested: Events → + Create Event → Automated Webinar, through the six steps with a real recording
upload, the cover image crop, a product made in the product wizard from step 4, "+ New Site", Create as
draft, Preview, Publish; then reopen it from the list.

The DEV test webinar made by the verification is published in test mode at
`https://dev-test.juniorbay.com/published/0cKoYnknEGm` and appears on the Events list as
"P5 builder check … (DEV TEST)". It has no registrations.

Decisions asked of the author: the deviations D1 to D11 above, of which **D1** (hand-made events are not
asked for readiness), **D3** (publishing lives on the Review step until P6) and **D7** (a published
webinar's button text needs an unpublish) are the ones that change what a tenant experiences.

### 25.11 Status

**P5 is built, deployed to DEV and verified there, and STOPPED at its acceptance gate.** P4 remains
open, awaiting the 24-hour reminder check and the author's closure. P6 has not been started. Nothing was
deployed to production; no production data, configuration or record was touched; no live-mode Stripe
session or payment was made. Every production release blocker, the P7 requirements and all evidence and
DEV test resources stand as they were.

### 25.12 The walkthrough's first defect: step 1 refused for step 2's answer (corrected on DEV 2026-12-17)

**Reported by the author** in the signed-in walkthrough: with a title, a description, a cover image and
"Sell a product or service" chosen, Continue on step 1 answered "Choose at least one day of the week."
The draft was not saved. It blocked every new webinar.

**Root cause, both sides.**

- *Dashboard.* A new webinar's form starts on "Every week, on set days and times" with no day ticked
  (`eventForm`), and the draft saved on leaving ANY step is the whole event document, schedule included
  (`eventDocumentFor`). So step 1 sent `schedule: {kind: weekly_times, days: [], times: ["19:00"]}`.
  The builder itself asked nothing about the schedule on any step: it left that to the server.
- *Server.* `validate_event` ran `event_schedule.validate` on every save, and that refuses a weekly rule
  with no days. The validator's own comment said a draft "needs only a title" because "everything but
  the title was already optional". That was wrong for exactly this field.
- *Why P5's verification missed it.* The flow tests save to a stand-in endpoint that checked the
  revision and the run lease and nothing else about an event, and every test set its answers before the
  first save. My DEV run did the same: the schedule was filled in before the first draft was sent. No
  test, and no DEV call, ever sent step 1's document as step 1 leaves it.

**Correction.**

| Where | Change |
|---|---|
| `domain/event_schedule.validate(..., draft=False)` | For a draft, what has NOT BEEN CHOSEN yet (no days, no times, no first and last start, no time zone) is not refused. What HAS been chosen is held to the same rules as before (a day that does not exist, a malformed time, an end before the start, an interval that is not offered), and a finished rule is checked in full, overlap included. Without `draft` the function is unchanged, message for message |
| `domain/documents.validate_event` | Passes `draft=is_draft(document)`. Only an event whose `status` is `draft` gets the allowance; `active` and absent (every event from the Events editor) are validated as before |
| `handlers/events._status_change` | A save of a stored draft that merely leaves `status` out is an activation (absent means active) and is now asked the readiness question like any other. Before, it was waved through as "made in the Events editor": the one way a draft could go live unchecked. Found while tracing this defect |
| `composables/eventForm.scheduleGap` (new) | What a schedule still lacks, in the server's words. Pure |
| `composables/webinarBuilder` | `stepProblem` for step 2 now asks for the schedule (the step it belongs to). New `advance` (Continue: the step being left, then the save), `saveForLater` (Save & close: a title and nothing else), `firstGap` (the first step still missing something) |
| `WebinarBuilder.vue` | Continue and Save & close call those; the modal keeps no rule of its own. "Create as draft" goes back to the first step that still needs something instead of starting a run |
| `ScheduleEditor.vue` | An unfinished rule is no longer sent to the preview, so step 2 does not open on a red "Choose at least one day of the week." before anything is ticked. The neutral note that was already there is shown instead. Shared with the Events editor: its preview shows the same note; what it may SAVE is unchanged |

No scheduling default was invented and nothing is skipped globally: the draft stores `days: []`, exactly
what the tenant has (not) answered.

**What each step asks on Continue** (audit of all six; "server" is what the server can refuse on that
step's draft save, now that the schedule is not among them):

| Step | Asks | Was it asked prematurely elsewhere? |
|---|---|---|
| 1 Details | A title | **Yes: the schedule (this defect).** Nothing else: the other fields a draft carries at this point are defaults the server accepts (60 minutes, 15-minute late arrival, no replay, 3 sessions shown) |
| 2 Recording & schedule | A length; a finished schedule (days and times, or first and last start, or one date when the dates are picked by hand). A finished rule that is wrong (sessions overlapping the recording, none in the next year) is refused by the server here, on its own step | No. The recording itself is not required to continue (it may still be processing; publishing waits for it, §15.3-1) |
| 3 Registration | A button label | No |
| 4 Sales | A product for each offer switched on; a custom image if "custom" is chosen; the room offer inside the recording | No. These answers are held in the ledger until creation and the server does not judge them on a draft |
| 5 Landing page | A Site; an address | No |
| 6 Review | (Create) every step above, re-asked; then the server at each creation step | No |

**Save & close** saves whatever is answered on any step, finished or not, and needs only a title. With no
title it now says so ("Give the webinar a title so it can be saved as a draft.") instead of closing
silently on what was typed; × still closes without saving.

**Activation and publishing are validated in full**, by three things that this change leaves in place:
`validate_event` without the allowance the moment `status` is not `draft`; the readiness checklist, whose
schedule line already ran the full schedule validation; and the page publish gate.

**The Events editor ("Advanced Setup") is unchanged in what it may save.** Its events carry no `status`,
so they never get the allowance; `tests/test_event_schedule.py` passes unmodified, and the same
unfinished rule sent without a status is refused on DEV (below). One consequence to know: a builder
DRAFT opened in Advanced Setup keeps `status: draft` and may therefore also be saved there with its
schedule unfinished. That is the draft's rule, not the editor's.

**Tests** (each fails without the correction: 16 failures with the allowance switched off).

- `test_webinar_builder_flow.py` `IncrementalDraftTests` (10): step 1 continues on a title alone and
  stores `days: []`; every step-1 answer is kept; each of steps 1 to 5 is refused for its own reason
  only, moves nowhere and saves nothing, then continues once answered; steps whose defaults are complete
  are not held up; step 2 for each kind of schedule; Save & close on every step with nothing but a
  title; Save & close keeping half-answers; no title; **all six steps one at a time with a reload
  between each, then creation**; creation not started while a step has a gap. Every event document these
  send is **replayed through the real events handler** and must be accepted.
- The same file, every test: every event document the builder sends in any flow test is now given to the
  server's `validate_event`. The stand-in endpoint can no longer accept what the real one refuses. (That
  check found that the other tests had never chosen a day either.)
- `test_webinar_builder_backend.py` (+6): five unfinished rules accepted on a draft; the same five
  refused when active or by hand; seven WRONG rules still refused on a draft; nothing that reads a draft
  trips on an unfinished rule (sessions, registration, readiness, which still says the schedule is not
  finished); the handler saves such a draft and refuses to activate it either way; leaving `status` out
  does not activate a draft unchecked.
- `test_webinar_builder_screen.py` (+2): the modal calls the composable and holds no copy of the rules.

**Verified on DEV** (test mode, the builder's own step-1 document, sent to the deployed events function):
draft saved (201, `days: []`, step 2); activation refused, "Choose at least one day of the week.", with
`status: active` and with `status` left out; the same schedule with no status (the Events editor's shape)
refused; readiness not ready, naming the schedule; the test draft then deleted. I still cannot drive the
signed-in dashboard: the screen itself is the author's to confirm.

**Regression:** 11,784 passed, 3 skipped (the known three), 1 deselected (the known one). eslint 0
errors, 73 warnings (unchanged); production build passes.

**Infrastructure (measured by the deploy):** +0 bytes, +0 resources. App stack 645,168 B and 325
resources, NORMAL; data stack 48,810 B and 48 resources, not deployed. No template change.

**The P4 reminder fixture** (`ev_P4mailDev1`) was read before and after the deploy and is identical
(revision 5, no status, no builder). It carries no `status`, so nothing in this change applies to it.

**Status:** corrected and deployed to DEV (app and dashboard). P5 remains at its acceptance gate, not
closed; the walkthrough resumes from step 1. P6 not started; nothing deployed to production.

### 25.13 The walkthrough's second defect: the recording that would not play, and the recording's own length (corrected on DEV 2026-12-17)

**Reported by the author** on step 2: a 1.18 GB MP4 (57:02) uploaded, the player stayed at 0:00 with its
controls disabled, and the length stayed at 60 minutes. The investigation was reported first and its
findings accepted; this section records the correction and the improvements the author then approved.

**Root cause (accepted).** The image service's presign call writes a `pending` status row that already
carries `urls.original`, the address the file WILL have. The dashboard's wait loop took any status with a
URL as finished, so the player was given the address about a minute before the file existed there. The
CDN answered 403 (its answer for a missing key), the player gave up, and nothing ever asked again: the
CDN's log shows exactly one browser request, at 01:49:08, twelve seconds before the service reported
`complete`. The upload itself was sound (object present in both buckets, 1,178,371,906 bytes,
`video/mp4`, H.264 + AAC, 3421.55 s, ranges and CORS served). Not a P5 regression: the same loop predates
the builder, and the Events editor had the same defect. The length stayed at 60 because nothing read it.

**1. Upload and playback** (one shared component, so the builder and the Events editor both have it).

| Where | Change |
|---|---|
| `composables/recording.js` (new, pure) | `videoStatusAnswer`: only `complete` WITH an address is finished; `pending` and `processing` are waiting whatever they carry; `failed`/`error` is a failure. `pollVideo`: the wait loop (same pacing as before: 500 ms, ×1.3, capped at 3 s; six minutes), ending in a typed `VideoProcessingError` (`failed` or `timeout`) that keeps the upload's id |
| `api/uploads.js` | `pollVideoUrl` removed. `uploadVideo` reports `uploading` (with a percentage) and then `processing`, and returns only what `waitForVideo` returns. `waitForVideo(id)` is exported: asking again about an upload that is already made |
| `shared/VideoUploadField.vue` | Rewritten as the recording status card. The `<video>` element gets an address only once the service has said `complete`. A processing failure, a timeout, an address that answers 403, and a media error each show "Needs attention" with their own sentence and a retry ("Check again" asks the service about the same upload; "Try again" asks the address and reloads the player). Both say "Nothing is uploaded again." and neither uploads |
| `builder/StepRecording.vue`, `Events.vue` | Use the card. The schedule fields stay usable while the recording uploads and processes |

**2. The status card.** Four rows, each set by its own evidence and by nothing else:

| Row | Set by |
|---|---|
| Upload completed | The browser's PUT to storage returning (for "From a link": the service accepting the copy) |
| Recording processed and accessible | The service reporting `complete` AND the address answering a HEAD request from the browser |
| Video metadata loaded | The player's `loadedmetadata`, with a finite duration |
| Ready to play | The player's `canplay` |

Under the rows: *"Ready to play" means this browser can start playing it. The whole recording has not
been played through.* Nowhere is `canplay` called verification of the recording. Screenshot:
`plans/evidence/webinar_p5/builder_12_recording_ready.png` (local build, stubbed API, the real file from
the CDN).

**3. The recording's own length.**

- **One definition.** `domain/events.duration_seconds(event)`: `duration_seconds` when the event has it,
  otherwise `duration_minutes × 60`. `minutes_for(seconds)` is the ceiling. The dashboard's twin is
  `formSeconds(form)` in `composables/recording.js`.
- **Stored.** `duration_seconds` (optional; positive whole number, at most 24 hours),
  `duration_minutes` (kept; when seconds are present it MUST equal them rounded up, or the save is
  refused), and `duration_detected_from` (new, optional: the address the length was read from). For the
  author's recording: 3421.55 s is stored as **3422**, with `duration_minutes` **58**.
- **Stale lengths.** `duration_detected_from` must equal `video_url` or the save is refused ("The
  recording's length was read from a different recording. Read it again, or enter it."). The card drops
  the detected length when the recording is replaced or removed, so the next save carries no seconds; the
  server rule is the backstop for any other client.
- **Manual entry.** When the length cannot be read (an external recording whose host does not let the
  browser read it, or a file with no readable duration) the card asks for "Recording length (minutes)".
  A typed length stores `duration_minutes` only.
- **Readers audited and moved to the primitive:**

| Requirement | Reader | Now |
|---|---|---|
| Session endings | `events.ends_at` (and through it `state`, `is_joinable`, the room's `data-ends-at`) | seconds |
| The session running now | `events.live_occurrence`, `event_pages` session window | seconds |
| Recurring schedule overlap | `event_schedule.validate(..., duration_seconds=)` from `validate_event`, readiness and the preview route | seconds (the message still says minutes, rounded up) |
| Room-offer appearance | `webinar_sales` "appears inside the recording" check; the builder's and editor's `revealProblem` | seconds |
| Limited-time offer expiration | `webinar_sales` flash-window check and `offer_window` (capped by `ends_at`); `flashProblem` | seconds |
| Replay availability and expiration | Opens at `ends_at`, closes `replay_days` after it | seconds, through `ends_at` |
| Reminder and session lifecycle | `event_reminders` sweep window; `event_changes` session window and "still to come" | seconds |
| Calendar event duration | `ics` `DTEND` = `ends_at` | seconds, through `ends_at` |
| Frozen terms | `webinar_sales` `terms.recording.duration_seconds` | the exact seconds (it was minutes × 60) |
| Duration-change confirmation | `event_changes`: compares `duration_seconds(previous)` with `duration_seconds(incoming)` | unchanged rule, finer measure: 60 minutes → 57:02 on a booked webinar asks for the same confirmation as before |

  Left on minutes on purpose: the session-updated email's "It now runs for about N minutes", and the
  schedule-overlap message. Both are prose. The booking (appointments) domain has its own
  `duration_minutes` and is not touched.
- **Frozen sessions keep their terms.** A session frozen before this change holds
  `duration_seconds = minutes × 60` in its own terms and still ends when it said it would.
- **No migration.** No stored event was rewritten. An event without `duration_seconds` behaves exactly
  as before (tested).

**4. Publication readiness.**

- `domain/recording_check.py` (pure): the allowlist (`images.juniorbay.com`, `images.juniorbay.net`;
  https only, exact host, no port, no userinfo), and `judge(status, content_type)`.
- `repositories/recording_probe.py`: one `GET` with `Range: bytes=0-1023`, a 4-second timeout, redirects
  refused, at most 1,024 bytes read. It raises for any address that is not on the allowlist, so it
  cannot be pointed elsewhere by mistake.
- `webinar_readiness(..., recording_check=)`, called from the readiness route, activation and the page
  publish gate:

| Recording | Answer | Publishing |
|---|---|---|
| Junior Bay, 200/206 with a video type | "Recording ready, 57:02" | allowed |
| Junior Bay, 403/404/410 or a redirect | "The recording is not available yet." (`recording_missing`) | **blocked** |
| Junior Bay, answers but not a video | "The recording's address does not hold a video." (`recording_not_video`) | **blocked** |
| Junior Bay, timeout / network error / 5xx | "The recording could not be checked just now." (`recording_unverified`, `temporary: true`) | **blocked**, and said to be temporary |
| Elsewhere | "Recording linked from another site, 58:00" + warning "Junior Bay has not checked this recording. Make sure it plays before you publish." | allowed, with the warning. **Never fetched by the backend** |
| No check supplied | fails, not passes | blocked |

- **External recordings and known failures.** On the Review step the browser tries an external recording
  in a detached player. If it fails to load, Publish is held and the step says so; if it loads, the
  warning stays. Nothing about that attempt is stored or sent.
- **Persisting browser verification is NOT built**, as instructed. What it would mean, for the author's
  decision if it is ever wanted: (a) *security*: a "the browser saw it play" flag is a claim from the
  client, so any caller of the API could set it; the server could never treat it as proof, only as a
  hint, and a hint that unlocks publishing is the kind of gate built from a claim that this project has
  been bitten by before. (b) *lifecycle*: the flag describes one moment in one browser. The external
  file can be removed, replaced or blocked the next day and the flag would still say verified; it would
  need an owner that withdraws it (on every change of `video_url`, and on age), or it becomes a notice
  that outlives its cause. (c) the honest alternative is what is built: the server states that it has
  not verified an external recording, every time.

**5. Regression and acceptance.**

| Asked | Covered by |
|---|---|
| A pending status with a URL does not initialise the player | `test_recording_field` (status answer; the poll loop on the real pending → processing → complete sequence; the card gives the player no address before `done`); browser run: **0 CDN requests before `complete`** |
| Processing completion initialises the player | same file; browser run reached Ready |
| Processing failure and timeout | `pollVideo` raises `failed` / `timeout` with the id kept; the card's rows and retry kind; browser run: "Needs attention" → "Check again" → Ready with **one** upload made |
| Recovery from a 403 without re-uploading | card state `retryKind = load`; browser run in the Events editor with the CDN stubbed to 403, "Try again" → Ready |
| Automatic duration detection | 3421.553991 → 3422 / 58 / `00:57:02` (`test_recording_field`, `test_webinar_builder_flow` `RecordingLengthTests`); browser run saved exactly those |
| Replacement and removal | flow tests and browser run: the next save carries no `duration_seconds` and no `duration_detected_from`; server refuses a stale source |
| Manual duration fallback | `test_recording_field` (typing the length stores whole minutes and no seconds); flow test "step two needs a length however it was given"; server accepts minutes alone |
| Legacy events without `duration_seconds` | `test_recording_duration`: every reader gives the same answer as before |
| Exact session end and room-offer timing | `test_recording_duration`: a session ends when the recording does, not at the rounded-up minute; the offer must appear, and its limited-time price must end, inside the exact length |
| Recurring schedule overlap | same file: the gap between starts is measured against the exact length; a caller with minutes alone is answered as before |
| Replay and calendar | same file: replay opens at the exact end; `DTEND` is the exact end |
| Publication readiness | `test_webinar_builder_backend` `RecordingReadinessTests`, `RecordingBlocksPublishing`, the page gate; `test_recording_duration` for the allowlist, `judge` and the probe (range header, byte bound, timeout, no redirect, refusal of other hosts) |
| Builder and Events editor | `test_webinar_builder_screen` (both use the shared field; neither holds a rule of its own); browser run on both |

`tests/conftest.py` now refuses any real recording probe from a test: a test that forgets to pass a check
fails instead of calling the CDN. `tests/test_upload_feedback.py` reads the video wait's pacing from its
new home; its limits are unchanged.

**Full suite:** 11,865 passed, 3 skipped (the known three), 1 deselected (the known one). eslint 0
errors, 73 warnings (unchanged); production build passes.

**Verified on DEV** (test mode, through the deployed events function, with a test draft of mine that was
then deleted):

| Sent | Answer |
|---|---|
| Draft with the author's real recording address, 3422 s / 58 min / detected from it | 201, stored as sent |
| Readiness for it | recording line ok, "Recording ready, 57:02". This is the deployed function reaching the CDN |
| The same with `duration_minutes: 60` | 400, "Event duration_minutes must be duration_seconds rounded up to the minute (58)." |
| The same with the length read from another address | 400, "The recording's length was read from a different recording. Read it again, or enter it." |
| A Junior Bay address with no file | draft saved; readiness `recording_missing`; activation **409 `webinar_not_ready`**, the draft stays a draft |
| An external address, 58 minutes typed | 201; readiness ok with the "has not checked" warning, "58:00"; not fetched |

No errors in the events or reminders functions' logs after the deploy.

**Infrastructure (measured by the deploy):** **+0 bytes, +0 resources.** App stack 645,168 B and 325
resources, NORMAL; data stack 48,810 B and 48 resources, NORMAL, unchanged. No template change, no new
function, table, bucket, route, permission or environment variable. The check runs inside the existing
events and pages functions over the public internet, which they already had. Nothing in the image
service was changed.

**Preserved.** The author's recording (`events/0cKzpOu6ELY/original.mp4`) is untouched. The author's
draft (`ev_F624wNbmb1h`) is untouched: still a draft, revision 1, step 2, no recording attached, 60
minutes. The P4 reminder fixture (`ev_P4mailDev1`) was read before and after and is identical (revision
5, same content hash).

**Deviations and limitations, for the author.**

| # | What | Why |
|---|---|---|
| R1 | Continue on step 2 stays disabled while a recording is uploading or processing. The schedule fields are usable throughout; only leaving the step waits | Leaving would save the draft without the recording and unmount the card that is waiting for it. Save & close is available |
| R2 | For a recording ALREADY on an event (stored before this change, or typed length) the detected length is offered ("Use this length"), not applied | Applying it silently would change the length of a possibly booked webinar on opening its editor. A fresh upload applies it automatically |
| R3 | Manual entry is whole minutes | It is the fallback; the exact length comes from the file |
| R4 | The builder has no confirmation path for a length change on a PUBLISHED webinar with booked sessions; the server still refuses it without confirmation, and Advanced Setup has the dialog | Existing behaviour, unchanged; listed because detected lengths make such a change more likely |
| R5 | The server cannot tell "still processing" from "removed": both are 403 at the CDN | It says "not available yet" and names both. The card, which knows the upload's status, is where the difference shows |
| R6 | A temporary check failure also blocks publishing | "Block inaccessible or unfinished" cannot be met by letting an unchecked recording through. The wording is distinct and the answer carries `temporary` |
| R7 | The author's file has its index at the END (not "fast start"). It plays, and browsers fetch the index with a range request, but the first frame takes longer and a slow connection will feel it | Correcting it needs re-encoding or re-muxing, which is a transcode step and not authorized. An MP4 exported with "fast start / web optimised" avoids it |
| R8 | The player's own counter reads 57:01 where the card reads 00:57:02 | The player truncates 3421.55; the stored length is the ceiling, as instructed |
| R9 | The reminders function's older HEAD check at session freeze (`_recording_answers`, §14.2) is unchanged and is not restricted to the allowlist | It predates this work and belongs to frozen P4 code. Recorded here so it is not mistaken for the new check; moving it onto `recording_probe` is a small follow-up when P4 is closed |
| R10 | One docstring and two test comments were reworded after the deploy (a date) | Comment-only; the deployed code is otherwise the committed code |

**Resuming the walkthrough without uploading again.** The recording is already on the CDN at
`https://images.juniorbay.com/events/0cKzpOu6ELY/original.mp4`.

1. Reload the DEV dashboard (a hard reload, so the new build is loaded) and stay in test mode.
2. Events → "Digital Marketing Masterclass (DEV TEST P5)" → Continue setup. It opens on step 2.
3. Choose **From a link** and paste the address above. The service copies it server-side (nothing is
   sent from the author's computer); the card goes through Processing to Ready and shows 00:57:02.
   This makes a second stored copy of the file under the draft's own key.
4. Alternatively, on request, the existing address can be attached to the draft directly, with no copy.
   That is a change to the author's draft and is not done without being asked.

**Status:** corrected and deployed to DEV (app and dashboard). P5 remains at its acceptance gate, not
closed. P6 not started; nothing deployed to production.

#### 25.13.1 The author's review of §25.13, and what followed (2026-12-17)

**Decisions.** The recording correction and the automatic length are approved, subject to the rest of the
signed-in walkthrough. Deviations **R1, R2, R6, R7, R8 and R10 are ACCEPTED.** R3 and R5 are set out
below for review. R4 and R9 were to be corrected, and are.

**The author's draft now holds the recording** (authorized: attach the existing recording to
`ev_F624wNbmb1h`, no copy, no upload, no publication).

| Checked before the save | Found |
|---|---|
| Ownership | Read as the DEV tenant: found, and its `tenant_id` is that tenant. Read as another tenant: 404 |
| State | `draft`, revision 1, wizard on step 2, no recording, 60 minutes, schedule with no days chosen |
| Mode | The save was sent in test mode on the DEV stack. An event document is not partitioned by mode (§21: the event belongs to both; sessions, offers and products are per mode), so there is one draft and it was the one read. Nothing mode-specific was created |
| The recording | `events/0cKzpOu6ELY/original.mp4` on `images.juniorbay.net`: 1,178,371,906 bytes, `video/mp4`, the same ETag as in the investigation, answering 206 at the CDN. **The image service records no owner with an upload** (its object metadata holds the id and the `events` prefix only), so the association rests on the investigation (§25.13: uploaded during the author's walkthrough, the one browser request in the CDN log) and on the author naming it |

Saved through the events endpoint itself (`POST /events`, the stored document with four fields changed),
so the handler's validation, revision check and builder-ledger rules all ran. Read back:

| Field | Before | After |
|---|---|---|
| `video_url` | none | `https://images.juniorbay.com/events/0cKzpOu6ELY/original.mp4` |
| `duration_seconds` | none | 3422 |
| `duration_minutes` | 60 | 58 |
| `duration_detected_from` | none | the same address (so the card shows the length as detected, and the stale-length rule protects it) |
| `revision` / `updated_at` | 1 | 2 (the save itself) |

Everything else is identical, compared field by field: still a draft, still on step 2, the builder ledger
and the schedule untouched. Readiness answers "Recording ready, 57:02" for it. The bucket holds one object
under that key, as before: nothing was copied, uploaded or deleted, and nothing was published. **To
resume:** hard-reload the DEV dashboard in test mode, Events → the draft → Continue setup. It opens on
step 2 with the recording in the card. A tab that was open before the save holds revision 1 and must be
reloaded, or its next save is refused as stale.

**R3, in detail: manual entry is whole minutes.** It applies only when the length cannot be read: an
external recording whose host does not let the browser read its metadata, or a file that reports no
duration. The card then shows "Recording length (minutes)", a whole number, stored as `duration_minutes`
with no `duration_seconds`.

- *Consequence.* Such a webinar is treated as running N whole minutes. If the recording is really 57:02
  and 58 is typed, the session is "running" for up to 58 seconds after the recording has finished: the
  room stays in its live state, the replay opens 58 seconds late, the calendar entry is 58 seconds long.
  That is exactly how every webinar behaved before this change. If a number SHORTER than the recording
  is typed, the session ends before the recording does; that risk is also unchanged.
- *Alternative.* A minutes-and-seconds entry (or `mm:ss`) storing `duration_seconds` with no
  `duration_detected_from`. The server already accepts that combination; it is a small change to the
  card and its tests. Not built because the instruction was a manual fallback and whole minutes is what
  tenants have typed until now. **Decision for the author:** keep whole minutes, or accept `mm:ss`.

**R5, in detail: the server cannot tell "still processing" from "removed".** For a Junior Bay recording
the server's only evidence is the CDN's answer for the address, and the CDN answers 403 for any key that
holds no object, whatever the reason. So one line covers both: "The recording is not available yet. It is
still being processed, or it was removed. Open the recording step: it shows where the recording stands,
and you can upload it again there."

- *Why the server does not ask the image service.* Its status is keyed by an upload id that the event
  does not store (the event stores the address), and its rows are short-lived working state, not a
  record of what exists. Asking it would mean storing the upload id on the event and calling a second
  service from the readiness check.
- *Consequence.* Publishing is blocked either way, which is the safe outcome. What is lost is precision
  in the checklist's wording, for a state that lasts about a minute after an upload. The card on step 2
  DOES know the difference while the tab that uploaded is open (it holds the upload's status); a
  reopened draft whose recording was later removed shows the address failing, with "Try again".
- *Alternative.* Store the upload id beside `video_url` and let readiness ask the image service's
  status route when the CDN says 403. One more stored field and a cross-service call; no new
  infrastructure. **Decision for the author:** accept the combined wording, or ask for the distinction.

**R4, corrected: the length-change confirmation, in the builder.**

- The Events editor's handling was a block inside `Events.vue`. It is now one function,
  `composables/eventForm.saveWithLengthConfirmation(send, ask)`: send the save; if the server refuses
  with `confirm_duration_change`, put the server's own message to the tenant; yes sends the SAME save
  with `?confirm=duration`; no saves nothing ("Nothing was saved.").
- `Events.vue` calls it (same dialog, same words, same outcome as before). The builder's one event save,
  `webinarBuilder.saveDraft`, calls it too, so Continue, Save & close, saving changes and publishing all
  ask. The builder's dialog is the same browser confirmation, passed in as `deps.confirm`.
- Nothing on the server changed: the refusal, the count of booked people, the registrant notices and the
  frozen terms of existing sessions are `event_changes.review`, untouched. The answer is never sent
  unasked.
- Tests: `test_webinar_builder_flow.LengthChangeOnABookedWebinar` (yes saves the new length with the
  answer and moves on; no saves nothing and stays on the step; a save that changes no length asks
  nothing; Save & close asks too) and `test_webinar_builder_screen.TheLengthChangeQuestionIsOneImplementation`
  (only the shared function knows the server's question; both screens use it).
- *Not verified against real bookings on DEV.* The only DEV webinars with booked sessions are evidence
  fixtures that must not be altered, so the builder's side is proven against a stand-in that refuses as
  the server does, and the server's side by its existing tests. The author's walkthrough reaches this
  only by changing the recording of a published, booked webinar.

**R9, investigated and corrected: the reminder sweep's recording check.**

- *Finding: confirmed.* `handlers/event_reminders._recording_answers` sent a `HEAD` to the event's
  `video_url` with `urllib.request.urlopen`, for any address the tenant had saved, following redirects.
  `validate_event` requires only that the address start with `http://` or `https://`. So a tenant could
  make the reminders function request a destination of their choosing, or one a redirect chose, every
  time one of their sessions was frozen: server-side request forgery.
- *How bad.* Limited, and worth fixing. The function is not in a VPC, so there is no private network
  behind it; Lambda has no instance-metadata endpoint, and its credentials are not served over HTTP. The
  response was never returned: only a yes/no was kept, on the session's frozen terms
  (`recording.reachable`), which no screen shows. What remained was a blind request from the platform's
  address to arbitrary hosts and ports, including the function's own loopback, on a schedule.
- *Correction.* A recording on the allowlisted CDN is asked through the readiness check's own request
  (`repositories/recording_probe.probe_recording`: first kilobyte, four seconds, no redirects). Any other
  address is **not fetched** and answers "not checked". `webinar_sales.session_terms` now records "not
  checked" as no `reachable` key at all (it used to coerce any answer to yes/no). `urlopen` is gone from
  the handler.
- *Reminders are unaffected by construction.* The check's answer was only ever recorded and logged: it
  never stopped a freeze or a reminder, and still does not. An external recording freezes and its
  reminders go exactly as before, with no claim about the recording.
- *Two small differences for CDN recordings:* the request is a ranged `GET` where it was a `HEAD`, and an
  address that answers with something that is not video is now "not there" where a 2xx of any type used
  to count. A check that cannot run is "not there", as before.
- Tests: `test_recording_duration.TheCheckWhenASessionIsFrozen` (a CDN recording is asked through the
  bounded request, each state mapped; nine other addresses, including metadata, loopback, look-alike
  hosts, `file:` and `ftp:`, are never requested; the default is the shared probe and the handler no
  longer contains `urlopen`; an external recording freezes with no `reachable`).
- *The P4 fixture.* Its recording is on `images.juniorbay.com`, so its freeze is checked exactly as
  before, through the bounded request. Read before and after the deploy: identical (revision 5, same
  content hash, the same five sessions). P4's code was changed in these two places only, on the author's
  instruction.
- *Noted, not changed:* `video_url` may still be saved as `http://`. Nothing on the server fetches it any
  more; a browser will not play it on an https page. Tightening it is a validation change to every
  event, outside this correction.

**Regression:** 11,875 passed, 3 skipped (the known three), 1 deselected (the known one). eslint 0
errors, 73 warnings (unchanged; the first run of the gate stopped on a 74th, an unused directive of
mine, which was removed, not allowed for); production build passes.

**Infrastructure (measured by the deploy):** **+0 bytes, +0 resources.** App stack 645,168 B and 325
resources, NORMAL; data stack 48,810 B and 48 resources, NORMAL. No template change. No transcoding, no
storage copy, no new infrastructure.

**After the deploy:** the author's draft is exactly as read back above; the reminder fixture is
identical; the reminders sweep's first scheduled run on
the new code (03:09:48 UTC, 5.5 s) logged no error and no warning, and the fixture was identical again after it.

**Deviations in this round.** (1) `duration_detected_from` was set on the author's draft although the
instruction named only the address and the two length fields: without it the card would present 57:02
as a typed length and offer to "use" the detected one. (2) R4 is not exercised against real DEV
bookings (above). (3) R9 changed two places in frozen P4 code, as instructed.

**Status:** deployed to DEV (app and dashboard). Open for the author: R3 and R5 decisions, the rest of
the signed-in walkthrough, D1–D11. P5 remains at its acceptance gate, not closed. P6 not started;
nothing deployed to production.

### 25.14 Step 2 accepted; decisions on R3 and R5; three refinements (2026-12-17; BUILT, NOT YET DEPLOYED)

**Step 2 has PASSED authenticated DEV acceptance** (author, signed in): recording playback, pause, mute,
full screen, automatic length detection, the recording status indicators, recurring scheduling and
advancement to step 3 are confirmed working. The draft restoration, the R4 correction and the R9
security correction of §25.13.1 are approved, subject to authenticated manual verification.

**The author's decisions.**

| Item | Decision |
|---|---|
| R3 | Manual entry is hours, minutes and seconds, in the shared recording component (Builder and Advanced Setup). Stored exactly in seconds, with the rounded-up minutes kept for backward compatibility |
| R5 | The combined unavailable/processing condition is accepted. Neutral, accurate wording; no further service dependency |
| `duration_detected_from` | Approved |
| Media ownership | Added to the **P7 security review**: media ownership, and cross-tenant media association, replacement and deletion. Not redesigned within P5. (Background, §25.13.1: the image service records no owner with an upload, and an event accepts any address as its recording) |
| R4 limitation | Recorded: the Builder's booked-session length confirmation has not been exercised against actual DEV bookings. **To be verified with a DEDICATED fixture before P5 closure**, without modifying the existing evidence fixtures |
| The author's draft | Not to be modified again. It has not been touched since the attach of §25.13.1 |
| DEV deployments | To be coordinated with the author so the walkthrough is not interrupted |

**Built in the working tree and committed; NOT deployed.** DEV still runs the build of §25.13.1.

*R3: hours, minutes and seconds.*

- `composables/recording.js`: `setTypedLength(form, {hours, minutes, seconds})` stores `duration_seconds`
  (the total) and `duration_minutes` (rounded up), with no `duration_detected_from`, because nothing
  detected it. `hasTypedSeconds`, `lengthParts`, and `forgetEnteredLength`. `formSeconds` and
  `lengthFields` honour an entered length. Nothing entered is no length (the step asks for one), never a
  default. `setTypedMinutes` is gone.
- `shared/VideoUploadField.vue`: three boxes in place of the minutes box, shown exactly when the minutes
  box was (no detected length). One component, so the Builder and Advanced Setup both have it.
- *Stale entered lengths.* A detected length names its recording and is checked against it. An entered
  one names nothing, so the card itself drops its seconds when the recording is replaced or removed; its
  rounded minutes stay, as the rough figure they then are, until the new recording's length is read or
  entered. The server cannot check this for another client, exactly as it never could for typed minutes.
- A live event still carries minutes only. No server change was needed: the server already accepted
  seconds without a source, held to "minutes = seconds rounded up".

*R5: wording.* The checklist line is now "The recording is not available at its address." with "It may
still be processing, or it may have been removed. Open the recording step: it shows where the recording
stands, and you can upload it again there." It no longer says "yet", which promised an outcome the
server cannot know. Code `recording_missing` unchanged. (Server text: reaches DEV with the next deploy.)

*Weekdays, Sunday first.*

- `eventForm.DAY_ORDER = [6, 0, 1, 2, 3, 4, 5]` beside the unchanged `DAY_NAMES`. `ScheduleEditor.vue`
  draws its one set of day boxes in that order, each box still carrying its own identifier. That one
  set serves the weekly and the every-few-hours schedules, in the Builder and in Advanced Setup.
- The summaries that list days in words (the Events list, the Builder's review) use `dayWords`, Sunday
  first.
- **Presentation only.** A day's identifier is still 0 = Monday ... 6 = Sunday. What is saved is still
  sorted by identifier (`[2, 6]` for Wednesday and Sunday), stored schedules are untouched, and
  `domain/event_schedule.py` is not changed.

*The wizard's layout.* The title bar, the step rail and the footer (Back, Save & close, Continue) stay in
place; only the step's form scrolls. Before, the whole card scrolled, so a long step carried the buttons
off the bottom and the rail off the top. Scoped CSS and a re-nesting in `WebinarBuilder.vue`; the shared
modal styles are untouched, so no other modal changes.

**Tests.** `test_recording_field` (an entered length is exact and validates on the server; six ways of
entering it; nothing entered is no length; it does not stay on a replaced recording; the stale check does
not wipe it; a live event carries no seconds). `test_webinar_builder_screen` (`DAY_NAMES` untouched and
the order a separate list; the one schedule editor draws that order with the days' own values; what is
saved is sorted by identifier; the rail and footer are outside the scrolling body). 
`test_webinar_builder_flow` (days chosen as 0, 6, 2 are stored `[0, 2, 6]` and read "Sun, Mon, Wed").
`test_webinar_builder_backend` (the new wording).

**Full suite:** 11,886 passed, 3 skipped (the known three), 1 deselected (the known one). eslint 0
errors, 73 warnings; production build passes.

**Local browser run** (local build, stubbed API, 820-pixel-high window): days read "Sun Mon Tue Wed Thu
Fri Sat" with values 6,0,1,2,3,4,5 in both schedule kinds; ticking Sun and Wed saved `days: [2, 6]`;
0 h 57 min 2 s saved `duration_seconds 3422`, `duration_minutes 58`, no source; with the body scrolled to
its end the header, rail and footer had not moved. Screenshot:
`plans/evidence/webinar_p5/builder_13_layout_days.png`.

**Not done, and why.**

- **No DEV deployment.** The author is in the authenticated walkthrough. The deploy (app and dashboard;
  no template change, so +0 B / +0 resources is expected and will be measured) waits for the author's
  word. Until then DEV shows Monday-first days, the whole-minutes box, the old wording and the
  scrolling card.
- **No signed-in check** of these four changes: the author's to confirm after the deploy.
- **The R4 fixture** is not created yet (it would add a webinar and a registration to the DEV tenant
  while the walkthrough is in progress). Plan, for the author's agreement: a new, clearly named DEV
  webinar on the existing CDN recording, one test-mode registration to Amazon SES's mailbox simulator
  (a real, deliverable address that reaches nobody), then the Builder's own save code run against the
  deployed endpoint with a changed length: refused without the answer, saved with it. No existing
  fixture is read or written.

**Status:** P5 remains at its acceptance gate, not closed. Step 2 accepted; the walkthrough continues at
step 3. P6 not started; nothing deployed to production; every production-readiness condition stands.

### 25.15 The length-confirmation fixture, and what it proves (DEV, test mode, 2026-12-17)

**Decisions (author).** Everything in §25.14 is approved, pending authenticated visual verification. The
deploy of commit `30fb8d5b` is HELD until the author finishes the current walkthrough; the accumulated UI
refinements are then deployed and verified together. The dedicated fixture is authorized.

**The fixture, retained for the author's dashboard test.**

| | |
|---|---|
| Title | "Recording Duration Confirmation (DEV TEST P5)" |
| Event | `ev_P5rq8j8msy`, made and published by the Builder's own code (`composables/webinarBuilder.js`, run in Node against the deployed DEV API, test mode). Registration product `local_P5bsnxa8wb`, registration offer `offer_P5e5i05xta`, page `page_P52m27x74b` (published, positively verified as test mode before any registration), one Site route. No sales offers |
| Recording | The existing `events/0cKzpOu6ELY/original.mp4`. No copy: the bucket still holds one object under that key |
| Schedule | Every day at 20:20 Los Angeles time |
| Registrations | Two, both to Amazon SES's mailbox simulator (plus-tagged `success@simulator.amazonses.com`; it accepts mail and reaches nobody): one on the session of 17 Dec 20:20 PST, one on the session of **26 Dec 20:20 PST** |
| Length now | 59:00, entered (`duration_seconds 3540`, `duration_minutes 59`, no detected source), revision 10 |

Two registrations where the authorization said "the registration": one session had to be frozen and one
not, to show both safeguards. Both are simulator addresses.

**A. Server-side enforcement (the deployed events function; no dashboard involved).**

| Sent | Answer | Stored event |
|---|---|---|
| The changed length (60 → 59 minutes), no confirmation | 409 `confirm_duration_change`: "This changes the end time of 1 booked session with 1 registrant. Each of them will be sent a calendar update." (`sessions: 1, registrants: 1`) | unchanged |
| The same with `?confirm=yes` (not the answer) | the same 409 | unchanged |
| The same with `?confirm=duration` | 201 | revision 9 → 10, 3540 s / 59 min. The only fields that changed: the two length fields, `revision`, `updated_at`, the builder's step, and `pending_notices` (owed, then cleared when sent) |

**B. The Builder's save path (its real code: `advance` → `saveDraft` → `saveWithLengthConfirmation`,
against the same deployed function; the tenant's answer supplied by the script).**

| Tenant's answer | What the Builder did | Stored event |
|---|---|---|
| No | One `POST /events` (409). The server's sentence was put to the tenant, word for word. `not_confirmed`, "Nothing was saved."; the wizard stayed on step 2. The confirmation was never sent | **unchanged**, compared field by field |
| Yes | `POST /events` (409), asked once, then the SAME save with `?confirm=duration` (201) | the intended change and nothing else (table A, row 3). Still active, page still published, readiness still passing |

Repeated afterwards with another length (59 → 58), declined: refused by the server, declined in the
Builder, and no field of the stored event differed.

**C. Booked-session safeguards and frozen terms.**

- *The calendar update.* After the accepted change the booked session of 26 Dec ends at start + 3540 s,
  and its record shows the update for revision 10 as `sent` to 1 recipient, 1 attempt, none missed.
- *A frozen session cannot be changed, confirmed or not.* The registration on the session of 17 Dec
  20:20 was made 22 minutes before its start, so it was frozen at booking with terms
  `recording.duration_seconds 3540` and the recording's address. A further length change was then
  refused three ways with 409 `session_frozen` ("A session is about to start or is running, and what it
  shows is fixed until it is over. Change the recording length after it ends."): with no confirmation,
  WITH `?confirm=duration`, and through the Builder (which asked nothing, because the server had not
  asked). The stored event did not change, and both session records, the frozen one's terms included,
  were byte-identical before and after.
- The unfrozen session has no terms yet, as designed: it takes them when it freezes.

**D. What is NOT yet verified: the dashboard's dialog.** Parts A to C prove the server's rule and the
Builder's logic around it. They do not prove that a signed-in person sees the browser's confirmation
dialog, reads that sentence in it, and that Cancel and OK do what B shows. The "tenant's answer" in B was
a function in a script. That is the author's check, and it is not passed until done:

1. After **21:19 PST on 17 Dec** (when the frozen session is over; before that the dashboard will show
   the `session_frozen` sentence instead, which is safeguard C working), open Events →
   "Recording Duration Confirmation (DEV TEST P5)" in the Builder and go to step 2.
2. The card shows the recording with an entered length of 59 minutes and offers "The recording is
   00:57:02 long. Use this length". Press it, then Continue.
3. Expected: a browser dialog with "This changes the end time of 1 booked session with 1 registrant.
   Each of them will be sent a calendar update." **Cancel:** "Nothing was saved.", still on step 2,
   length unchanged after a reload. **OK:** saved, step 3, length 00:57:02.
4. The same in Advanced Setup is the original dialog (unchanged behaviour, now through the shared
   function), should the author wish to see both.

This works on the build DEV runs today and on `30fb8d5b`. It can be done once per change of length; the
booked session of 26 Dec keeps the question alive until then.

**Untouched.** The author's draft `ev_F624wNbmb1h` was not read for writing or written (it is now at a
later revision and step through the author's own walkthrough). No existing evidence fixture was read or
written by these scripts. The P4 reminder fixture is identical to its last snapshot (revision 5, same
content hash). No deploy was made. The fixture's simulator registrants will be sent the ordinary
reminders for their sessions, to the simulator.

**Status:** P5 remains at its acceptance gate, not closed. Open: the dashboard dialog check above; the
held deploy of `30fb8d5b` and its visual verification; the rest of the walkthrough; D1–D11. P6 not
started; nothing deployed to production.


### 25.16 The announced date did not follow the chosen session (found in the author's walkthrough, fixed on DEV 2026-12-17)

**Defect.** On a registration page with several sessions, the Date element (the yellow band) kept
showing the first available session after the visitor chose another in the form: "Friday … at 8:00 AM"
above a form holding the 10:00 session. Seen by the author on the preview of the Builder's page. It is
not a Builder defect: every webinar page, however it was made, renders through the same code.

**Root cause.** `render_event_date` (`runtime/html.py`) printed the next open session once, at
render, as fixed text. Its own docstring said why: "the answer never changes". That is true of a sale's
deadline and of a typed date, and false of a session the visitor chooses. Nothing in the page script
referred to the element, so no choice, however made, could reach it. The same cause had a second,
unreported effect: a recurring page published on Monday still announced Monday's session after it had
started, while the form (which the script rebuilds from the clock) had moved on.

The registration itself was never wrong. The request has always read the checked radio
(`[name="occurrence_id"]:checked`); the page was wrong about what it was doing, not the server.

**Correction (shared renderer, nothing in the Builder).**

- An `event_date` element whose source is the event's session is marked `data-event-date-follow`
  (with whether it shows the time). Elements showing a sale, flash-sale or typed date are not marked
  and render byte for byte as before.
- The page script gained one function, `announceSession`, and a `followChosenSession` step. The
  checked radio is the single source: the same one the request reads. The step runs on every `change`
  of the session choice and at the end of every `applyEventState` pass, which is where the page itself
  moves the choice (a session that started, one the server refused, the rebuilt list of a recurring
  event, a session in progress offered as "Join now").
- The words come from the session list the form is built from (`date` and `time`, in the session's own
  zone), so the band and the radio are the same sentence. An element deliberately set to a different
  zone carries its own words for each session, written by the same formatter at render, and only for
  sessions where they differ; the usual page carries no extra list.
- The machine-readable `datetime` attribute moves with the text.
- With no script the band still shows the first open session, which is the form's default.
- A page with one session has a hidden field and no radio, so nothing follows and nothing changes.

**Regression tests.** `tests/test_event_date_follows_session.py` (24 tests): the marking and what is
left unmarked; the emitted function run in Node against the renderer's own session facts, asserting
each choice reads exactly as its radio does; time hidden; another zone; an unknown session changes
nothing; two Date elements both follow; and the wiring order inside `applyEventState`.
Full suite: 11,910 passed, 3 skipped, 1 deselected.

**Verification in a browser (Chrome, desktop 1280 px and mobile 390 px).** Run first against a copy of
the fixture's published page carrying the new lines, then against the page as rendered by the deployed
DEV renderer (`POST /pages/render`, which reads and saves nothing). Every registration request was
answered by the test script, so nothing was registered on DEV.

| Criterion | Result |
|---|---|
| 1. Band shows the default session | Yes; band and checked radio identical on load |
| 2. Choosing another updates it at once, no reload | Yes; 2nd, 3rd, back to 2nd, each identical to its radio |
| 3. One source of truth | The checked radio, read by both the band and the request |
| 4. Date, time and zone consistent | Identical strings; `datetime` attribute moved too |
| 5. Choice moved by the page | Server refuses the chosen session (409): option removed, form moves to another, band follows, next request names the new one. Session starts: offered as "Join now", band stays on it; past the late-join cut-off: next session chosen, band follows |
| 6. Preview and published, desktop and mobile | Same renderer and script for both; run at both widths. See the limitation below |
| 7. Existing pages | Benefit when next rendered. See below |
| 8. Single session and non-webinar pages | Single session: no radios, band unchanged, request names its one session. Non-event dates unmarked |
| 9. The request names the chosen session | Chose the 2nd, posted `occurrence_id` was the 2nd (recurring and hand-scheduled, both widths) |

Evidence: `plans/evidence/webinar_p5/builder_14_banner_follows_session.png` (the DEV-rendered fixture
page with the second session chosen).

**Limitations, stated plainly.**

- **A page is a stored artifact.** A preview is rewritten when its page is saved and a published page
  when it is republished. Pages already stored on DEV still carry the old script until then. No
  existing page was saved or republished by this work, by instruction. The author's preview will show
  the correction after the next save of that page (any Builder step that saves it, or publishing).
- **Not yet seen on a stored preview or published URL** for that reason: the browser runs used the DEV
  renderer's output served to the browser by the test script. The author's check on their own preview
  after its next save is the outstanding confirmation.
- **A Date element in a different zone than its sessions** follows the choice in its own zone, so band
  and radio then differ by design (2:00 AM EST over 12:00 AM MST). That was already so before the
  choice moved; it is the tenant's setting, and is not changed here.

**Deployment.** App stack to DEV only, gated on the green suite: +0 bytes, +0 resources (645,168 B,
325 resources; data 48,810 B, 48; NORMAL). The dashboard was NOT deployed, so the held refinements of
§25.14 remain held. One server-side line of §25.14 did ride along because it lives in the app stack:
the readiness wording "The recording is not available at its address."

**Untouched.** The author's draft and its page; the fixture `ev_P5rq8j8msy` (page read back identical
after the render); the P4 reminder fixture (snapshot identical before and after the deploy). No P6, no
production.

**Status:** P5 remains at its acceptance gate, not closed.

### 25.17 The correction of §25.16 FAILED the author's acceptance test: a draft's preview was never re-rendered (fixed on DEV 2026-12-17)

**Failed test.** After §25.16 was deployed the author refreshed the dashboard, reopened the wizard,
saved, reopened the preview and refreshed it: the band still showed 8:00 AM with 12:00 PM chosen.
§25.16 had said the preview "will show the correction after the next save of that page (any Builder
step that saves it)". That was wrong, and it was asserted without being checked against a stored
preview. §25.16's browser runs used the renderer's output, not a preview URL; its own limitation note
said so and the claim about saving went beyond what had been verified.

**What the affected URL actually served.** `/preview/0cLRSzLznCC`, fetched as served: no
`data-event-date-follow` marker, no `announceSession`, the band as fixed text. The stored object was
written at 05:01:35 UTC, about twenty minutes BEFORE §25.16 was deployed, and had not been rewritten
since, although the webinar had been saved several times after the deploy (event revision 31; page
still revision 1). So: stale stored HTML. Not caching (the response is `max-age=60` and the object
itself was old), not a slow asynchronous render (none was ever requested), not the deployment (the
deployed renderer produced the marker and the script), and not a defect in the new JavaScript.

**Root cause.** A preview is a stored render, written by the publish stream when the PAGE document
changes. Two facts together left a draft's preview permanently behind:

1. The Builder saves the event on every step, and writes the page only when one of the three things
   it asks about on the page has changed (`pageWithAnswers`). "Save changes" with nothing new for the
   page writes no page, so nothing re-renders it. That is correct: the page is the tenant's.
2. Saving an event does ask for its pages to be rendered again (`event_pages.republish_pages_for_event`,
   §7.3), but only PUBLISHED pages. `pages_showing_event` skipped drafts with the comment "a draft has
   no artifact to go stale". A draft has one: its preview.

This is older and wider than the band. Reproduced on a separate test draft on the build §25.16 left on
DEV: its schedule was changed from 8:00/10:00/12:00 to 9:00/11:00/13:00 by an ordinary Builder save
(`POST /events` 201); the real preview URL went on offering 8:00, 10:00 and 12:00. A tenant who changed
the schedule after the page existed was previewing sessions that no longer existed.

**Correction (the shared re-render request; nothing in the wizard, nothing regenerated by hand).**

- `pages_showing_event(..., drafts=True)` also finds draft pages; `republish_pages_for_event` (the
  consequence of every event save, from the Builder or from Events) asks for them.
- The repository's narrow request, `request_republish(..., drafts=True)`, is conditional on the page
  being published OR draft. It still sets one attribute and writes nothing else back. An archived
  page is never asked for.
- The publish stream is unchanged: it renders the page as stored. For a draft that writes the preview
  and nothing else; nothing is published and the page's status and revision do not move.
- The horizon sweep (§7.2), which renews what visitors are served, still asks only for published pages.

Cost: one page render per save of an event that has a draft page. No new infrastructure, no new
permission (the events function already holds the one update it makes).

**Regression tests.** `tests/test_event_pages.py`: a draft is found when drafts are asked for and not
otherwise; an archived page never; saving an event records a request on the draft and leaves it a
draft; a page archived mid-way is refused; the real repository's condition expression in both forms.
Full suite: 11,916 passed, 3 skipped, 1 deselected.

**Deployment.** App stack to DEV only, gated on the green suite: +0 bytes, +0 resources (645,168 B,
325 resources; data 48,810 B, 48; NORMAL). Dashboard not deployed (§25.14 still held).

**Verification on the real DEV preview URL** (test draft "Preview Refresh Check (DEV TEST P5)",
`ev_P5u4tm3crm`, page `page_P5c0e2mwey`, test mode, created by the Builder's own code as a draft;
preview `/preview/0cLW0DVwOPI`):

| Step | Result |
|---|---|
| Before the deploy: ordinary save changing the times | Event saved; preview unchanged (the failure, reproduced) |
| After the deploy: the same ordinary save, nothing else done | Stored preview rewritten within 30 s; URL serves 9:00 / 11:00 / 1:00 PM |
| Page after the save | Still draft, revision 1, `updated_at` unchanged; `/published/` for it is 404 |
| Chrome, desktop 1280 px, page loaded from `dev-test.juniorbay.com` | Each of the 5 sessions chosen in turn: band identical to the radio every time |
| Chrome, mobile 390 px | The same |
| Registration request (answered by the test script, nothing registered) | Named the chosen (third) session |
| Page errors | None |

Evidence: `plans/evidence/webinar_p5/builder_15_real_preview_after_save.png`.

**The author's own preview was deliberately not regenerated.** It still serves the 05:01:35 render.
The author's next "Save changes" in the wizard (any step; it saves the event) will rewrite it through
the path above; allow up to a minute for the stream and the 60-second cache, then reload. That is the
outstanding acceptance check.

**Not covered here.** A draft page's preview can go stale from other documents too (its offer or
product changing without the page being saved). Not investigated or changed; recorded as a follow-up.
Published pages already stored still carry the old script until republished or renewed by the sweep.

**Untouched.** The author's draft (event revision 31, as they left it) and its page; fixture
`ev_P5rq8j8msy`; the P4 reminder fixture (snapshot identical). Created and retained: the test draft
above. No P6, no production. P5 remains at its acceptance gate.

### 25.18 Seat accounting on the author's two registrations: PASSED (investigation only, 2026-12-17)

**Report.** Two different people registered for the 18 Dec 10:00 AM MST session of the author's webinar
(capacity 5). After the first the page showed 4 left; after the second it still showed 4.

**Finding: the accounting is correct. The page was behind, and caught up by itself.** Nothing was
changed, corrected, republished or deleted.

| Check | Result |
|---|---|
| Both registrations exist | Yes: `lead_29ac293076e2ab18f64ad5d7` (05:51:24 UTC) and `lead_8b04d397bdb59c0ba2212221` (06:04:47 UTC); same tenant, TEST mode, `ev_F624wNbmb1h`, `occ_s1797613200`; neither cancelled |
| Registration markers | Two, one per person, each naming its registration |
| Authoritative seat counter | `registered: 2` on the test-mode session record; limit 5; 3 left. No live-mode record |
| Purchase path | The first registrant bought the after-registration offer: seat count unaffected (purchase figures are recorded beside it, never on it) |
| Decline path | The second registrant declined: seat count unaffected |
| Abandoned checkout | Not exercised here. By the code, nothing on the purchase path writes the seat count |
| Overbooking | Not possible from this: the registration, its marker and the seat are one transaction, conditional on the counter being below the limit at that moment |

**Timeline (UTC).** 05:51:24 first registration; 05:54:49 sweep, page re-rendered, shows 4; 06:04:47
second registration, page still shows 4; 06:09:50 sweep, page re-rendered (stored 06:09:48), shows 3.
Published page and preview both read 3 left when fetched at 06:10.

#### 25.18.1 Limitation: "N left" can be up to 15 minutes behind

A published page is a stored file. The seats left in each session are the count at its last render; the
sweep (`event_reminders.refresh_seat_counts`, §7.2) asks for a new render when the real count has
moved. Between a registration and the next sweep the page shows the older figure. The worst case is a
visitor who sees a seat, is refused by the server, and is asked to choose another session.

**Decision (author, 2026-12-17):** leave it as it is; no implementation changes before the scheduled
webinar acceptance test of 18 Dec. An evaluation of dynamic availability against scheduled and
event-driven rendering is recorded in `plans/TODO.md`; nothing is to be built before it is reviewed.

**Preserved:** both registrations, the session record and every existing fixture. No deploy. P5 remains
at its acceptance gate; no P6, no production.

### 25.19 The scheduled webinar acceptance test of 18 December: PASSED, and its read-only reconciliation (2026-12-18)

**The author's manual evidence (session of 18 December 2026, 4:00 PM MST, `occ_s1797634800`, test mode).**
Two attendees registered, each stayed in their own room until the end. Verified by the author by hand:

- the webinar moved to its completed state at about 4:57 PM MST;
- the video player was removed, as the no-replay setting requires;
- the buyer went on seeing the ownership confirmation;
- the non-buyer went on seeing the regular $5 offer, with no promotional price and no countdown.

**The author's correction on the missing download link.** The PDF was attached to "Clock Course (DEV
TEST)" and the product was not saved. **It is not a software defect and is not recorded as one. Room-offer
digital fulfilment was not exercised in this session.** The stored records agree: the room purchase was
paid at 4:03:47 PM and the product was saved with its file at 4:08:18 PM.

**Reconciliation (read-only, DEV: the stored records, a recount, and Stripe by GET in test mode, the key
confirmed to be a test key before any request). Nothing was written.**

| # | Asked | Found |
|---|---|---|
| 1 | The event and session | `ev_F624wNbmb1h`, active, revision 41 (unchanged since publishing); session `occ_s1797634800`, 4:00 PM MST, test partition. The event has two sittings in test and none in live |
| 2 | Two registrations | 2 (`lead_cd075c8c76642a331039bb87` 3:17:03 PM, `lead_270f10ec0a016462a3f0bfba` 3:19:02 PM), both test mode; seat counter 2 of 5 |
| 2 | Two unique attendees | 2: each registration carries its own attended mark (4:00:15 PM and 4:00:48 PM); counter 2 |
| 2 | One unique room buyer, one room purchase | 1 buyer record and 1 order record with source `webinar_room`, both the first registrant's; counters 1 and 1 |
| 2 | $2 in room sales | 200 cents, on the limited-time price; regular-price room sales 0 |
| 3 | The Stripe payment | Checkout Session complete and paid, `livemode: false`, one line "Clock Course (DEV TEST)" x 1 = $2.00, no tax, no discount; payment `pi_3UoABi21lLbLd4Y504jU3NqL` succeeded, $2.00 received, not refunded; application fee 14 cents, as expected (discrepancy 0) |
| 3 | Order attribution | The order and Stripe's metadata agree: this event, this session, this registrant, the room offer `offer_OZuZKxl776i`, source `webinar_room`, basis `flash`, page `page_zSdKFQ7JO3C`. In the test partition only. **No attend token in the metadata or in the session's return addresses** |
| 3 | Promotional pricing | The offer appeared at 2:00 into the recording and both rooms reported it within two seconds (4:02:01 and 4:02:02 PM). The buyer started checkout at 4:02:49 PM and paid at 4:03:47 PM, inside the 3-minute window that ended at 4:05:00 PM. Charged the frozen limited-time price `price_P2clkFlash1`, $2.00. The checkout was locked to Stripe's shortest life (expired 4:33:50 PM) |
| 3 | Stored counters against the underlying records | **A recount from the registrations, order records and buyer records equals the stored counters, with no difference**: attended 2, reached the offer 2, saw the offer 2, started checkout 1, room purchases 1, room buyers 1, room paid 200 |
| 4 | After-registration sales separate | The same registrant bought "Digital Marketing Starter Kit" for $2.00 at 3:17:49 PM, before the session (`pi_3Uo9TE21lLbLd4Y519LqMZwV`, paid, test mode, source `post_registration`, basis `regular`). It is its own order record, buyer record and counters, and is in no room figure. Session totals: 2 purchases, $4.00 paid, $0 refunded; of which room 1 / $2.00 and after registering 1 / $2.00 |
| 5 | Session completion | Start 4:00:00 PM plus the frozen recording length of 3,422 seconds is **4:57:02 PM MST**, which is when the author saw it complete. Completion is read from the clock and the frozen length; no "completed" flag is stored, by design. Replay days 0 |
| 5 | Frozen commercial terms | Frozen at 3:39:42 PM, about 20 minutes before the start: limited-time $2.00 for 3 minutes, regular $5.00 (`price_P2clkStd001`), appearing at 2:00, button "Yes, I want this course!", recording 3,422 s and reachable. The purchase was charged exactly these terms. The non-buyer's $5 after the window is the frozen regular price |

Also read: each of the three orders has one receipt and one delivery record, submitted once with no error.
The one-hour reminder for this session went to nobody, because both people registered inside the last
hour (accepted as designed, §24.10).

**Preserved as P6 analytics acceptance fixtures. None of these is to be altered, deleted or recounted into:**

| Fixture | What it holds | Why it is useful |
|---|---|---|
| 10:00 AM session `occ_s1797613200` | 2 registrations (`lead_29ac293076e2ab18f64ad5d7`, `lead_8b04d397bdb59c0ba2212221`), 0 attended, 1 after-registration purchase of $2.00; recount matches | Registered and never attended; a sale with no attendance |
| 4:00 PM session `occ_s1797634800` | 2 registered, 2 attended, 2 reached and saw the offer, 1 started checkout, 1 room buyer, 1 room purchase $2.00 at the limited-time price, 1 after-registration purchase $2.00; recount matches | A complete session: every scheduled-session stage, both sources, both price bases |
| The event, summed | 4 registrations, 2 attended, 3 purchases, $6.00 paid, $0 refunded: room 1 / 1 buyer / $2.00; after registering 2 / 2 buyers / $4.00 | What the management screen should print for this webinar once P6 is on DEV |

**Room digital fulfilment: is it already satisfied by earlier evidence?** No, not for a room purchase.

- *Never observed.* No room purchase on DEV has delivered a file. In P1 the room product had none (§18.5);
  today the file was saved 4 minutes 31 seconds after the payment, so the receipt was built without it.
- *What is evidenced.* The download link on a receipt comes from one shared function, which looks only at
  the product on the order and not at where the sale came from. Both after-registration purchases of this
  webinar (10 AM and 4 PM registrants) have a stored receipt carrying exactly one download link, for a
  product that had its file. The room purchase's receipt carries none.
- *So.* The mechanism is proven on this webinar through the same code, and it is unproven end to end for
  `webinar_room`. **Recommended: one targeted test**, now that the product has its file: one registration,
  one room purchase in a coming session, then read the receipt for its link and open it. It needs the
  author's payment; I do not pay test checkouts. The alternative is for the author to accept the shared
  path as sufficient. **Author's decision.**
- Not checked by me: that today's after-registration download links open. They are in the author's inbox.
- Once P6 is deployed, readiness refuses a room product that is a download with no file (§26.11), which
  is the guard against a repeat. The product now has its file, so that line will pass for this webinar.

**What remains before P5 can be formally closed:**

1. ~~The room digital fulfilment decision above~~ Targeted test run and PASSED 2026-12-19 (§25.20).
2. The author's decisions on deviations D1–D11 (§25.5). D3 is resolved by P6; D1 and D7 change what a
   tenant can do.
3. The held dashboard deploy of the §25.14 refinements and their visual check (exact manual length,
   Sunday-first weekdays, fixed wizard header and footer), which will ride the same dashboard deploy as P6.
4. The author's check of the length-confirmation dialog on the retained fixture `ev_P5rq8j8msy` (§25.15).
5. Whatever is left of the signed-in walkthrough (§25.10) that this session did not cover.
6. The author's explicit closure.

Nothing was deployed. P4, P5 and P6 remain open; P6 is not deployed; no production change.

### 25.20 Room digital fulfilment: the targeted test, PASSED (19 December 2026; read-only reconciliation)

**The author's manual evidence (session of 19 December 2026, 10:30 PM MST, `occ_s1797744600`, test mode,
through the customer-facing workflow).**

- "Clock Course (DEV TEST)" had its PDF saved, and that was confirmed by reopening the product editor
  before the purchase.
- Playback started.
- The room offer was bought for $2.00 at about 10:33 PM MST with Stripe's test Visa ending 4242. Order
  reference `a0usEais`.
- The purchase confirmation showed the right product, the amount and a digital download link.
- The receipt email arrived with the right payment details and a digital download link.
- The PDF downloaded and opened in PDF Expert. Expected file:
  `Pricing_AI_products_Lessons_from_leading_AI_companies.pdf`.
- The webinar stayed open in its own browser tab.

**Reconciliation (read-only, DEV: stored records, a recount, and Stripe by GET with a key confirmed to be
a test key first). Nothing was written. First read at 10:43 PM MST, while the session was still running.**

| Asked | Found |
|---|---|
| Registration | 1, `lead_c1b6a9b96de813eb9b9b8461`, test mode, 10:14:28 PM; seat counter 1 of 5. The session's terms were frozen in the same second, by that registration, since it fell inside the freeze window |
| Attendance | Attended mark at 10:30:08 PM; counter 1 |
| Room purchase | 1 order record and 1 buyer record, source `webinar_room`, basis `flash`, both this registrant's; counters 1 and 1; room paid 200 cents |
| The order reference | `a0usEais` is the start of the Checkout Session id `cs_test_a0usEais…`, which is this order. It matches |
| Stripe payment | Session complete and paid, `livemode: false`; one line "Clock Course (DEV TEST)" x 1 = $2.00; no tax, no discount; payment `pi_3UockB21lLbLd4Y50pzjAM9D` succeeded, $2.00 received, Visa 4242, not refunded; application fee 14 cents as expected (discrepancy 0) |
| Promotional pricing | The offer appeared at 2:00 (10:32:00 PM) and the room reported it at 10:32:01. Checkout started 10:32:14, paid 10:33:16, inside the 3-minute window ending 10:35:00. Charged the frozen limited-time price `price_P2clkFlash1`. Checkout locked to Stripe's shortest life (expires 11:03:16 PM) |
| Order attribution | Order and Stripe metadata agree: this event, this session, this registrant, room offer `offer_OZuZKxl776i`, `webinar_room`, `flash`, page `page_zSdKFQ7JO3C`. No attend token in the metadata or return addresses |
| Counters against records | A recount equals the stored counters, no difference: attended 1, reached the offer 1, saw the offer 1, started checkout 1, room purchases 1, room buyers 1, room paid 200 |
| Frozen terms | $2.00 for 3 minutes, regular $5.00, appearing at 2:00, recording 3,422 s; the purchase was charged these terms |

**The download entitlement belongs to the right paid order, tenant and mode.**

| Check | Found |
|---|---|
| The receipt | One stored receipt for this order, test mode, total $2.00, with **exactly one download link**, labelled `Pricing_AI_products_Lessons_from_leading_AI_companies.pdf`: the expected file. One delivery record, submitted once at 10:33:18 PM, no error |
| What the link names | This Checkout Session, this product (`local_P2clockDevTest`) and this tenant. The download endpoint serves a file only when that session's order is paid |
| The order behind it | Paid, not refunded, in the **test** partition and absent from live; its tenant is the webinar's |
| The file | The product is a Digital Download with a stored file of that name, kept under this tenant and this product. Saved 18 December 4:08 PM MST, a day before this purchase |

Not seen by me: the confirmation page, the email and the opened PDF themselves. Those are the author's
evidence above; the records agree with every part of it that leaves a record.

**Room digital fulfilment: PASSED.** A room purchase delivered its file end to end, and the records
confirm the entitlement. This closes item 1 of §25.19's remaining list.

**Preserved as an additional P6 analytics fixture; the earlier fixtures were not touched:**

| Fixture | What it holds |
|---|---|
| 10:30 PM session `occ_s1797744600` (19 Dec) | 1 registered, 1 attended, 1 reached and saw the offer, 1 started checkout, 1 room buyer, 1 room purchase $2.00 at the limited-time price, no after-registration sale: session conversion 1 of 1 |
| The event, summed, now three sessions | 5 registrations, 3 attended, 4 purchases, $8.00 paid, $0 refunded: room 2 purchases / 2 buyers / $4.00; after registering 2 / 2 / $4.00 |

The event is at revision 43 (41 at the previous reconciliation): the author's own schedule changes, which
is how this session came to exist.

**A refinement approved by the author (2026-12-19): the "In progress" dot pulses. BUILT LOCALLY, NOT
DEPLOYED; joins the pending UI refinements.**

- The white dot in the blue "In progress" pill above the player now carries the brand dot's own animation
  (`sl-brand-pulse`, 1.8 s, the keyframes the landing page's "Pulsate brand dot" uses). The room's styles
  are part of the same sheet, so it is one animation, not a copy.
- Wording, colours and position unchanged. CSS only: one rule and one line in the reduced-motion rule. No
  script, timer, polling, request or resource.
- **Only while in progress:** the pill exists in the room's live panel alone, and a hidden panel is not
  displayed, where an animation does not run.
- **Reduced motion:** stilled.
- Checked in Chrome on the real room markup and styles: no animation running while the panel is hidden,
  `sl-brand-pulse` running once it is shown, none again when hidden; with reduced motion forced, none in
  any state. The red dot beside the title and the other pills do not animate.
- Five regression tests (`tests/test_webinar_journey.py`, `TheInProgressDotPulses`). Full suite 12,003
  passed, 3 skipped, 1 deselected.
- It is a change to the shared room renderer (frozen P4 code), made on the author's explicit approval. It
  reaches a page when that page is next rendered after an app deploy.

**What remains before P5 can be formally closed:**

1. ~~Room digital fulfilment~~ Passed (this section).
2. The author's decisions on deviations D1–D11 (§25.5). D3 is resolved by P6; D1 and D7 change what a
   tenant can do.
3. The pending UI refinements, deployed to DEV and looked at: §25.14 (exact manual length, Sunday-first
   weekdays, fixed wizard header and footer) and the pulsing dot above. The dashboard part rides the same
   deploy as P6's dashboard; the dot needs an app deploy.
4. The author's check of the length-confirmation dialog on the retained fixture `ev_P5rq8j8msy` (§25.15).
5. Whatever is left of the signed-in walkthrough (§25.10).
6. The author's explicit closure.

Nothing was deployed. P4, P5 and P6 remain open; no production change. (Since then: P4 closed, §24.13;
items 1 and 2 of this list settled, §25.21.)

**The final read after the session ended** (read-only, 11:29:04 PM MST on 19 December, 122 seconds
after the session's end at 11:27:02 PM; start 10:30:00 PM plus the recording's 57:02):

| | Final | Against the read taken mid-session |
|---|---|---|
| Registrations | 1, test mode | the same |
| Attended, reached the offer, saw the offer, started checkout | 1, 1, 1, 1 | the same |
| Room buyers, room purchases | 1, 1 | the same |
| Paid, at the limited-time price | $2.00, nothing refunded | the same |
| Recount from the registration and the order | **matches, no difference** | matched |
| The order | Stored, test partition only; absent from the live partition | the same |
| Stripe (test key verified before the request; GET only) | Checkout complete and paid, $2.00, one line "Clock Course (DEV TEST)", no discount, no tax; `livemode` false; payment succeeded, not refunded; metadata names this event, session, registration, room offer, source `webinar_room` and basis `flash`; no credential in metadata or URLs | the same |
| Reminders | One-hour: sent (the registration was 16 minutes before the start, so it went at once). 24-hour: superseded, as designed for a late registration | |
| The webinar | Revision 43, active. 3 sessions with registrations; 5 registered, 3 attended, 4 purchases, $8.00 (room 2 / $4.00, after registering 2 / $4.00) | the same |

Nothing changed between the offer closing and the session's end: no further click, purchase, refund or
counter movement. **The 10:30 PM session's reconciliation is final and clean.** It stands as the third
analytics fixture, and the same figures were read back through the deployed P6 route after the DEV
deployment (§26.13).

### 25.21 The author's decisions on D1–D11, and the Unpublish correction (2026-12-19; built LOCALLY, NOT deployed)

**Decisions (author, 2026-12-19).** D1–D6 and D8–D11 are approved with the qualifications below. D7
required a correction before the next DEV deployment; it is built and is the second half of this section.

| # | Decision | What follows |
|---|---|---|
| D1 | **Accepted, for backward compatibility.** Hand-made events are not asked for readiness | The policy for automated webinars *newly* configured by hand is **a P7 decision** (added to §11's P7 paragraph). Nothing changes now |
| D2 | Accepted as described | A draft's preview shows its sessions |
| D3 | Accepted as described | Resolved by P6's management screen (§26), once deployed |
| D4 | Accepted as described | No take-over button |
| D5 | **Accepted: reuse of the existing editor. No parallel editor is to be created** | Step 4 goes on linking to the product's own editor |
| D6 | Accepted as described | A broken relationship is named, with Fix; nothing is recreated silently |
| D7 | **Correction required** | Below |
| D8 | **Accepted: reuse of the existing editor. No parallel editor is to be created** | The Landing-page step goes on linking to the Landing Page editor |
| D9 | Accepted as described | Publishing waits for a playable recording through the checklist |
| D10 | Accepted | Optional phone collection is **a future lead-capture enhancement** (`plans/TODO.md`), not a webinar feature |
| D11 | **Accepted at the current ceiling of 73**, as documented technical debt, with no further uncontrolled increase | `tests/test_dashboard_lint.py` already fails a build that adds a warning; its comment now says raising the number is the author's decision. The debt is in `plans/TODO.md` |

Also from the author: room digital fulfilment (§25.20) is **accepted**; the pulsing "In progress" dot is
approved; the three analytics fixtures (the 10 AM and 4 PM sessions of 18 December and the 10:30 PM
session of 19 December, with their registrations, orders, buyer records and counters) are preserved, and
**cancellation, deletion and every other destructive acceptance test uses separate disposable fixtures.**
A platform-wide published-page update capability is recorded in `plans/TODO.md` and is not to be built now.

**The preview's date band following the chosen session after an ordinary save: existing evidence
reviewed, no new test.** §25.17 holds it: on a real DEV preview URL an ordinary save that changed the
times rewrote the stored preview within 30 seconds, and in Chrome at 1280 px and 390 px each of the five
sessions was chosen in turn with the band matching the radio every time
(`plans/evidence/webinar_p5/builder_15_real_preview_after_save.png`); the rule is held by the regression
tests of §25.16 and §25.17. The author then verified it by hand on their own webinar. That is the
renderer, the publish stream and the dashboard's save, each exercised on the deployed stack, and nothing
in them has changed since. The item is settled.

#### D7: Unpublish must not be an outage

**The defect.** Unpublish took the page down and then asked the server to make the event a draft. The
server refuses that while anybody is booked on a session that has not finished
(`webinar_has_registrants`). So with people booked, the tenant got an error message **after** the
registration page and every registrant's room link (the same page address) had gone offline, and the
webinar stayed active behind it. Publish put it back, if the tenant thought to press it.

**The correction** (`dashboard/src/composables/webinarBuilder.js`, `unpublish`; no backend change):

1. **Ask first, with the page still up.** The event is offered to the server as a draft. The server's own
   rule answers and a refusal writes nothing. "People are booked" stops there: page and webinar exactly
   as they were. "Its page is still published" is the answer that means nobody is booked.
2. The page is taken down.
3. The event is made a draft. If that is refused or fails (somebody registered in between, or the network
   did), **the page is put back** and the tenant is told the webinar was not unpublished. If only the
   reply was lost and the event did become a draft, the stored event is read and the unpublish stands. If
   the page cannot be put back either, the message says exactly that: the webinar is still active, press
   Publish to put its page back.

The first step leans on an order the server already had: bookings are checked before the page. That
order is now held by a backend test, so it cannot be reversed without the test saying why it matters.

**One Unpublish, both screens.** The Builder's Review step and P6's management screen mount the same
`PublishPanel.vue`; its one button calls the Builder's one handler, which calls this one function. A test
holds each link, and that nothing else in the Builder takes a page down.

**Regression coverage** (13 new tests, one old one replaced; all pass):

| Asked for | Test |
|---|---|
| Protected bookings | Refused with the server's words; the page is never asked to change; page and event compared whole against a snapshot taken before |
| Successful unpublish, nobody booked | Ask, page, event, in that order; both end as drafts |
| Concurrent registration | A registration lands after the question and before the event's save: refused, the page published again, identical to before, the event active at its old revision |
| Partial-operation failure | The page will not come down: nothing changed. The event's save fails after the page came down: page put back. The reply is lost but the save happened: not undone. The page cannot be put back: the tenant is told where things stand, and Publish then finishes it |
| Half-published webinar | Active with its page already down: one save, no page to protect |
| The server's rule (real handler) | Bookings named first even while the page is published, nothing written; with nobody booked the page is named, nothing written; a registration after the page came down still refuses the event |
| Both screens | The panel, the handler and the function are each the only one |

The Node stand-in for the events endpoint now applies the server's two refusals in the server's order;
it had not applied them at all, which is why the old ordering test passed.

**Is a dashboard-only check sufficient? No, and it does not claim to be.** Asked to investigate
concurrency, direct API calls and failures between the two updates:

| Case | With this correction |
|---|---|
| People already booked | **Closed.** Refused before anything is touched |
| A registration during the unpublish | **Closed for any registration that completes before the page comes down or before the event's save.** The window is the time between two requests, and what falls in it is recovered by putting the page back. Residual: the page is down for about a second in that case |
| A failure between the page and the event | **Recovered** by putting the page back; if that also fails, the tenant is told and Publish restores it |
| The browser closes between the two requests | **Not closed.** The page is down and the webinar active until someone presses Publish. The screen says so ("active but its page is not published") |
| **The Landing Pages editor's own Unpublish, or a direct `POST /pages`** | **Not closed.** `handlers/pages.py` refuses *publishing* a page over a webinar that is not ready; it has no rule about *unpublishing* one that people are booked on. This existed before P5 and the Builder never touched it |

**What closing the last two would take: a proposal, not built.** The complete protection is a rule on
the page save itself, beside the existing publish gate (`webinar_publish_refusal`): *a published page
whose offer is a webinar with people booked on unfinished sessions cannot be made a draft.* That is the
shared mechanism, it covers every caller, and it would let the dashboard drop its ask-first step.

- It is **more than a small correction**: the pages function has no access to registrations. It needs
  `LEADS_TABLE` and read permission on that table (an environment variable and one policy statement on
  `PagesFunction`: no new resource, a few hundred bytes, to be measured), plus a read of the booked
  sessions on a page save that changes status.
- It **changes a shared screen**: the Landing Pages editor would refuse to unpublish such a page, and
  needs words for it. A tenant would cancel the booked sessions first, as on the webinar screen.
- It follows CLAUDE.md's ownership rule if the pages handler asks the events domain (the function
  `_status_change` already uses) and does not read the table itself.
- **Recommendation:** build it in P7, with the readiness work, as the server-side rule; keep the
  dashboard correction as it is until then.
- **The author's decision (2026-12-19): the dashboard correction is accepted as an interim solution for
  DEV, and the server-side protection is a MANDATORY P7 production release requirement** (recorded in
  §11's P7 paragraph). It must cover the Landing Pages editor, direct API calls, browser closure or
  network failure during the operation, concurrent registrations between validation and the state
  changes, and inconsistent page and event states. Nothing of it is to be built before P7. Note for
  that design: the last three cannot be met by a check before two separate writes; they need the page
  and the event to change together or not at all, which is a design question to bring to the author. Until it exists, the limitation is: *a webinar's page can be
  unpublished from the Landing Pages editor while people are booked.*

**Not touched.** No template, handler, schema or renderer. No DEV or production record: the correction
was exercised against the stand-in server and the real handler in memory, never against the author's
webinar or any fixture.

**What remains before P5 can be formally closed:** the combined DEV deployment (§26.12) and its checks
(the §25.14 refinements, the pulsing dot, Unpublish on a disposable fixture with and without a booking);
the author's check of the length-confirmation dialog on `ev_P5rq8j8msy` (§25.15); whatever is left of
the signed-in walkthrough (§25.10); the author's explicit closure.


### 25.22 Test 6: the browser's dialogs replaced by Junior Bay's own, and the wizard waits for the answer (2026-12-20; built LOCALLY, NOT deployed)

**Found by the author in signed-in Test 6**, on the fixture `ev_P5rq8j8msy`: the recording-length
confirmation was the browser's own `confirm()`, and step 3 was already showing behind it before the
change had been approved. Seven things were asked for. Built and tested locally; **nothing is deployed.**

**1. The existing dialog, reused.** `components/shared/ConfirmDialog.vue`, the dialog the Sites, Orders
and Collections screens already use. **No modal or confirmation component was created.** Two things were
added around it:

- *Three optional parts on the existing dialog* (`facts`, `lists`, `notice`), so a question can show what
  it is about. A screen that passes none of them is drawn exactly as before.
- *A helper, not a component* (`composables/confirmation.js`, `createAsk`): it makes that dialog
  awaitable, `await asking.ask({...})`, which is the one convenience the browser's dialog had and the
  reason it kept being reached for. It holds one question at a time and resolves once.

**2. The audit, P1 to P6.** Every dashboard file the webinar work created or changed (26), and the
public pages' scripts (the room, registration, the reminders' pages):

| Where | Was | Now |
|---|---|---|
| Webinar Builder: a new recording length on a booked webinar | `confirm()` | The dialog, with the content of point 3 |
| Advanced Events editor: the same question | `confirm()` | The same dialog and the same wording, from one function |
| Sessions list (both screens): cancel a session | `confirm()` | The dialog: "Cancel this session?", who is emailed, "Cancel session" / "Keep session" |
| Events list: delete an event | `confirm()` | The dialog: how many are registered, "Delete" / "Cancel" |
| Events list: delete a Builder-made webinar | `confirm()` with a typed list | The dialog, with what is also removed and what is kept as two lists |
| `alert()` and `prompt()` | none | none |
| Public webinar pages (room, registration) | none | none |

Errors on these screens were already shown in the page (`.field-error`), not in a dialog.

**Left alone, outside the webinar work** (the audit was scoped, as asked): the shipping-label
confirmation on the Orders screen, the AI image picker's, and the public appointment-management page's.
They are listed by file in the new test so they cannot multiply.

**3. What the recording-length dialog shows.** Title "Change the recording length?"; "This moves the end
time of sessions people are already booked on."; then

| | |
|---|---|
| Current length | the stored event's, as `00:59:00` |
| New length | the one being saved, as `00:57:02` |
| Booked sessions affected | the server's count |
| Registrants affected | the server's count |

"Each registrant will be sent a calendar update." (or "The registrant…" for one); **Cancel** and
**Confirm change**. The two counts are the ones the server sends with its refusal, passed on and not
recomputed; the two lengths are the stored event's and the document's.

**4. The navigation sequence.** *Cause:* Continue set the wizard to the next step, then saved, and set
it back if the save was refused. The server's question is a refusal of that save, so the next step was
on screen while the question waited. *Now:* the draft is saved **as** being on the next step (which is
what reopening it reads) and the screen moves only when that save has succeeded. This holds for every
refusal, not only this question.

| Asked | Now |
|---|---|
| Remain on Step 2 while awaiting confirmation | The step does not change until a save has succeeded |
| Cancel persists nothing, does not advance, sends no calendar update | Nothing is sent after the question: the confirming save (the only thing that triggers the updates) is never made. "Nothing was saved." on step 2 |
| Confirm saves before advancing | The same save is sent again with the answer; step 3 follows its success |
| A failed save leaves Step 2 with an application error | The error is shown in the wizard, on step 2; the stored event is unchanged |
| No duplicate submissions | A second question while one is open is refused; a second click on Confirm does nothing (the answer resolves once); a save in progress refuses another; the buttons are disabled meanwhile. The same in the Advanced editor and on a session's cancellation |

**5. Server-side protections: untouched.** No file under `src/` changed. The server still refuses an
unconfirmed length change on a booked webinar, still refuses any change on a frozen session, and still
sends the calendar updates itself on the confirmed save (§25.15). The dashboard only asks differently.

**6. Regression coverage: 24 tests added, 4 existing pins moved to the new wording, none weakened.**

- *The helper, run in Node (4):* resolves with the answer and closes; a second question while one is
  open is refused and does not replace it; three clicks on Confirm run the action once; an answer with
  nothing asked does nothing.
- *The wizard, the Builder's own code against the stand-in server (7):* still on step 2 while the
  question is open, for both answers, with nothing saved yet; the dialog's six parts; Cancel sends no
  confirming save, saves nothing and stays; Confirm saves once and only then shows step 3; a save that
  fails after Confirm leaves step 2 with the error and the event unchanged; any refused Continue leaves
  the step where it was; the order in the code itself.
- *The words (4):* the length question for one and for several registrants and from minutes or seconds;
  the counts are the server's; a session's cancellation keeps its sentences; deletion names who is
  registered, what goes and what stays.
- *The screens (5):* each of the three mounts the existing dialog once and answers through the helper;
  there is still exactly one confirmation component in the dashboard; the dialog's additions are
  optional; nothing is saved twice; both screens use the one wording.
- *The ratchet (4):* no native dialog in any webinar file; **the whole dashboard has no more than the
  two it had**, counted by file, so a new one anywhere fails the build; the scan is itself tested; the
  rule is in the project instructions.
- Full suite **12,071 passed, 3 skipped, 1 deselected**; `eslint` 0 errors, 73 warnings; `vite build`
  passes.

**7. The convention.** `CLAUDE.md` has a new section, "Dashboard dialogs": new dashboard functionality
never uses `alert()`, `confirm()` or `prompt()`; a question is the existing `ConfirmDialog.vue` (with
`createAsk` to await it), typed input the existing `PromptDialog.vue`, a notice an inline message or a
toast; the words of a question live in a composable; ask before acting, and act once. The test above
enforces it.

**CloudFormation impact: none.** Dashboard files, tests and `CLAUDE.md` only: no template, no function,
no backend code. Local estimate unchanged (645,253 B, 325 resources; measured 645,168 B at the last
changeset); data stack +0 B, +0 resources. A deployment would be the **dashboard alone**.

**Not verified.** The dialog has not been seen in a browser, here or on DEV: its layout inside the
existing confirm card, over the wizard and over the Advanced editor, is for DEV after a deployment.

**Fixtures.** Nothing on DEV was read for writing or written. `ev_P5rq8j8msy` is as the author left it:
if Cancel was pressed in Test 6 its length is unchanged; if OK was pressed, the change was saved by the
server as designed and its registrant was sent the calendar update (to the mail simulator).

**Status.** Built locally and committed; **not deployed.** P5 and P6 are not closed; P7 is not started;
nothing in production.


### 25.23 The Test 6 correction DEPLOYED to DEV, dashboard only; the fixture's state for resuming Test 6 (2026-12-20)

**Authorization (author, 2026-12-20):** deploy commit `b233ee2c` to DEV, dashboard only. Approved with
it: the reuse of the existing confirmation dialog, the wizard navigation correction, and the permanent
dashboard dialog convention in `CLAUDE.md` with automated enforcement.

**Deployed.** `./deploy/deploy-dashboard.sh dev`: DASHBOARD DEPLOY OK, cache invalidated. The served
bundle carries "Change the recording length?", "Confirm change" and "Keep session", and no call to the
browser's `confirm`.

**No backend or infrastructure change was deployed.** Compared before and after the deployment: the app
stack's status and last-update time are identical (UPDATE_COMPLETE, last updated by the deployment of
§26.15); the events function's code hash and last-modified time are identical; the data stack is
untouched since 8 December. No CloudFormation operation ran: +0 B, +0 resources (645,168 B, 325).

**The recording-duration fixture, as stored now** (`ev_P5rq8j8msy`, "Recording Duration Confirmation
(DEV TEST P5)", test mode; read only):

| | |
|---|---|
| Persisted length | **00:59:00** (3,540 seconds, 59 minutes), entered by hand, not read from the file |
| The recording's own length, offered by "Use this length" | 00:57:02 |
| Revision, status | 12, active; the Builder was last on step 2 |
| Booked sessions still to come | **1**: Saturday 26 December, 8:20 PM Pacific (9:20 PM Mountain), ending 59 minutes later; not frozen |
| Registrants on it | **1** (an Amazon SES mailbox-simulator address) |
| The other booked session | 17 December: over, frozen, 1 registrant. A length change does not touch it |
| Calendar updates recorded on the 26 December session | **One, for revision 10 (17 December, §25.15), sent to 1.** None since |

**So nothing was changed by the earlier Test 6 attempt.** The length is what §25.15 left (59:00), and no
calendar update has gone out since 17 December: the browser's dialog was not confirmed into a save.
(Revisions 11 and 12 are saves that changed no length.) The question is therefore still there to be
asked, and the new dialog should read: **Current length 00:59:00, New length 00:57:02, Booked sessions
affected 1, Registrants affected 1,** "The registrant will be sent a calendar update."

**Fixtures.** Nothing was written by the deployment or by these reads.

**Outstanding, the author's, signed in (Test 6 resumed):** the new dialog; Cancel (nothing saved, still
on step 2, no calendar update); Confirm change (saved, then step 3; the session's end moves to 57:02
after its start); the calendar update; the wizard's navigation.

**Status.** Deployed to DEV. P5 and P6 are not closed; P7 is not started; nothing in production.


### 25.24 Test 6 ACCEPTED: the author's signed-in result and the read-only reconciliation (2026-12-20)

**The author's result, signed in, after the deployment of `b233ee2c`.** All visual and functional checks
passed. The application's confirmation dialog displayed correctly. Cancel kept the wizard on Step 2, and
reopening showed the original 00:59:00. Confirm change advanced the wizard to Step 3, and reopening
Step 2 showed 00:57:02 as the automatically detected length.

**Read-only reconciliation** of `ev_P5rq8j8msy`, "Recording Duration Confirmation (DEV TEST P5)", test
mode. Nothing was written. Each line says what it rests on.

| # | Asked | Evidence | |
|---|---|---|---|
| 1 | Persisted length 3,422 s (00:57:02) | The stored event: `duration_seconds 3422`, marked as detected from the recording; the recording's address unchanged. Revision 17 | **Verified** |
| 2 | 26 December keeps its 9:20 PM MST start; end moves from 10:19:00 PM to 10:17:02 PM | The session's record: start unchanged (9:20:00 PM MST). The deployed sessions answer: ends 10:17:02 PM MST, 3,422 s after the start. Before (§25.23): 10:19:00 PM | **Verified** |
| 3 | The completed 17 December session unchanged | Its record: still frozen with the terms it ran on, **recording length 3,540 s**, frozen 8:57:43 PM MST on 17 December; no update slot; its registration carries no update mark; 1 seat. See the observation below | **Verified for the stored record** |
| 4 | Cancel triggered no calendar update | The 26 December session's record holds exactly two update slots: revision 10 (17 December, §25.15) and revision 16 (the confirmed change). There is none for any revision between. The registration carries exactly those two marks | **Verified** |
| 5 | Exactly one additional update, no duplicate | Slot for revision 16: state `sent`, **1 attempt, 1 recipient, 0 missed**, at 1:12:15 AM MST on 20 December. Nothing is left owed on the event (`pending_notices` empty), so no later sweep sends it again. The account's mail metric for the half hour around it: 1 message sent, no bounce, no rejection | **Verified** |
| 6 | Same calendar UID, a higher sequence, the right end time | The update's sequence is the revision that made it: **16**, above the earlier update's 10 and the confirmation's 0. The UID is derived from the session id alone (`occ_s1798345200@juniorbay`), so it cannot differ between the confirmation and an update. Rebuilt with the same function from the stored event: start 04:20:00 UTC on 27 December (9:20 PM MST), end **05:17:02 UTC** (10:17:02 PM MST); at the old length the same function gives 05:19:00 | **Verified from the records and the code. NOT verified: the bytes of the message itself.** It went to a mailbox simulator, which keeps nothing to read, and the platform does not store sent mail |
| 7 | Registrations, attendance links, seat counts, unrelated configuration intact | Both registrations: test mode, status as before, created 17 December, the documents' own `updated_at` still 17 December, each still holding its attendance credential (present; not printed). Seats 1 and 1; no live-mode record of either session. The event's schedule, seat limit, sessions shown, late-join minutes, replay days, page, offer, product and Site route are as in §25.15. The Masterclass is at revision 43 | **Verified, with one limit:** no copy of the credentials was kept before the test, so "unchanged" for them rests on the documents not having been rewritten, not on comparing values |
| 8 | No unexpected errors | Logs of the events function and the reminder sweep across the test: 36 invocations, **no error, traceback, timeout or failed-notice line** | **Verified** |

**All eight pass. Test 6 is ACCEPTED** (the author's signed-in result, with this reconciliation).

**One observation, not a failure of the test, nothing changed for it.** The sessions list computes every
session's end from the event's *current* length, including sessions that are over. So the completed
17 December session is now listed as ending 10:17:02 PM, though it ran, and is frozen, at 59:00 (it
ended 10:19:00 PM). Its record is right; the list's end time for a past session is not. It affects what
is displayed for finished sessions after a length change, never a booking, a reminder or a calendar
entry. Recorded in `plans/TODO.md`.

**Also seen, the author's own:** "Preview Refresh Check (DEV TEST P5)" was saved at 11:57 PM on
19 December (revision 11), during the signed-in walkthrough. Not part of this operation.

**Remaining before P5 can be closed.** Only what has not been reported to me as passed:

1. Signed in: Unpublish on a webinar with a booking shows the refusal and leaves the page up (verified
   through the API in §26.13, not seen on screen).
2. Signed in: the pulsing "In progress" dot, on a session in progress on a page rendered since the app
   deployment of §26.13.
3. Signed in: the §25.14 refinements (fixed header, rail and footer; Sunday-first weekdays; hours,
   minutes and seconds), if not already looked at in the walkthrough.
4. Anything left of the walkthrough of §25.10, and the new dialogs for cancelling a session and deleting
   a webinar, on a disposable fixture.
5. The author's explicit closure.

**Remaining before P6 can be closed:** §26.16's list (the rest of the management-screen walkthrough, the
readiness lines on screen, the Masterclass's sessions under "Earlier sessions" from about 21 December,
P5 closed first, the author's closure). The analytics refinement itself is accepted.

**Carried to P7, unchanged:** server-side Unpublish protection (mandatory), registration abuse
protection (mandatory), the D1 readiness decision, and P4's release requirements (§24.13).

**Status.** Nothing was modified or deployed for this section. P5 and P6 are open; P7 is not started;
nothing in production.

------------------------------------------------------------------------

## 26. P6 report: management and analytics (built LOCALLY 2026-12-17 under a parallel-development authorization; NOT deployed; awaiting authorization to deploy to DEV)

### 26.1 The authorization and its conditions (author, 2026-12-17)

The author authorized beginning P6 while the scheduled P5 webinar acceptance test (18 Dec) and the P4
24-hour reminder verification are still outstanding. **P4 and P5 remain formally open.** The conditions,
and how each was met:

| # | Condition | Met by |
|---|---|---|
| 1 | Review the P6 requirements and the current implementation first | §26.2 |
| 2 | Identify dependencies on P4 or P5 that are not yet accepted | §26.3 |
| 3 | Implement and test locally where those do not prevent safe progress | §26.4–§26.6 |
| 4 | Reuse existing primitives and shared components; no parallel webinar-specific implementations | §26.5 |
| 5 | Preserve both registrations, the session, recording, products, offers, page and every fixture | Nothing on DEV was written. Reads only (§26.7) |
| 6 | No deploy of P6 to DEV until authorized after the webinar test | Not deployed: no app deploy, no dashboard deploy |
| 7 | No seat-availability improvement, no other deferred P5 refinement | None built (§26.8) |
| 8 | Measure template size and resources | §26.9 |
| 9 | P4 and P5 stay open | Unchanged |
| 10 | No production changes | None |

"If P6 requires modifying shared registration, checkout, reminder or webinar playback behavior, identify
those changes separately before proceeding": **it requires none, and none was made** (§26.3).

### 26.2 What P6 asks for, and what already existed

P6 (§11) is the management screen (§9.1), the readiness checklist shown (§9.2; enforcement shipped in
P5), links to the native editors, and the funnel, buyers, purchases and revenue by event and by session
(§9.3), with the review requirements of §15.3 items 4, 5, 6 and 8 and the locked indicator of §15.1.

Already built, and reused as it stands:

- **The facts and the counters.** Flags on the lead, order and buyer records under the sitting, counters
  on the sitting record, `webinar_sales.counters / recount / net_figures` (P1, §18). P6 writes none of
  them.
- **Readiness.** `webinar_readiness` and its enforcement at activation and at page publish (P5, §25).
- **The sessions list with Cancel**, inside the Events editor (P3, §11: "P6's management screen reuses
  that component").
- **The checklist, Preview, Publish and Unpublish** on the Review step of a created webinar (P5, D3:
  "publishing lives on the Review step until P6").
- **The Leads screen's session filter** (`filterSession`, `event::occurrence`).
- **§17.6-15** (`replay_watched` counted when the replay page opened) was to be checked before a tenant
  sees the counters. It was corrected in the P1 review (§18.2) and is held by
  `test_opening_the_replay_page_is_not_watching_the_replay`. Nothing further to do.

### 26.3 Dependencies on phases that are not yet accepted

| Depends on | What | Consequence |
|---|---|---|
| **Shared registration, checkout, reminders, playback** | **Nothing.** P6 reads counters those paths already write. No file of theirs is changed | None |
| **P5 (open): the Review step** | Its created-webinar branch (checklist, Preview, Save changes, Publish, Unpublish, the external-recording probe) was moved, whole, into `builder/PublishPanel.vue`; the Review step now mounts it | Same panel, same behaviour; the P5 pinned tests were retargeted to the new file, none weakened |
| **P5 (open): how a created webinar opens** | It opened on the step it was left at. It now opens on the management screen; "Edit" on a row, or "Edit webinar", enters the steps; "Back to overview" returns | **User-visible change to un-accepted P5 behaviour.** This is P6's own requirement (§9.1) and resolves deviation D3. A new or unfinished webinar opens on the steps as before |
| **P3/P4 (P4 frozen): the Events editor's sessions list** | Moved into `events/SessionList.vue` with its helpers in `composables/eventSessions.js`, verbatim; the editor mounts it flat, as it always looked | Behaviour-preserving extraction of dashboard code. No server change. Listed here because it touches a screen of a frozen phase |
| **P5 decisions D1–D11** | Not decided | None is taken or pre-empted by P6, except D3, which P6 was always going to resolve |
| **The author's webinar test of 18 Dec** | Runs on what is deployed | Unaffected: nothing of P6 is deployed |

### 26.4 What was built

**Server (read-only).**

- `domain/webinar_performance.py`, a read model. `performance(stored, registered=…)` turns a sitting's
  counters into what a screen shows: three groups of stages (scheduled session, replay, after
  registering), each stage with its count, its own denominator and rate; sales by source with purchases,
  refunded purchases, buyers, refunded buyers, paid, refunded, net, and flash against regular price;
  totals. `session_performance`, `event_performance` (every sitting of the event, summed) and
  `recount_report` (stored against recomputed, the differences named, **nothing written**).
- `event_changes.session_list`: each row gains `performance`.
- `GET /events/{event_id}/sessions`: gains the event's `performance`; with `?recount=<occurrence_id>` it
  also returns that session's recount report. **No new route, function, table, index or permission.**

**Dashboard.**

- `events/WebinarManage.vue`: status and mode, the publish panel, the rows of §9.1 (each opens its step;
  the page row opens the Landing Pages editor), sessions, performance.
- `events/SessionList.vue`: one list for both screens. On the management screen it is grouped into
  Upcoming and Completed in time order, shows Locked from the stored state, "View registrants", a
  session's figures and "Check these figures"; Cancel is a quiet link there and still asks for
  confirmation in the same words.
- `events/PerformanceFigures.vue`: summary cards, the funnel beside them, the sales table. Presentation
  only.
- `composables/webinarManage.js`, `composables/eventSessions.js`: the screen's logic, pure, run in Node.
- `Leads.vue` accepts a `session` intent and sets its existing filter.

Local screenshots (the local build, a stand-in API, the figures of the tests' scripted run):
`plans/evidence/webinar_p6/manage_01_overview_local.png`, `manage_02_performance_local.png`.

### 26.5 Architectural decisions

1. **The figures ride an existing response.** A separate analytics route would have cost a route and
   bytes for one more read of the same partition. The sessions list is already what the screen loads.
2. **The server computes; the screen prints.** Rates, net figures and sums are produced in the domain
   module. No component divides, adds or rounds (held by a test). §15.3-8.
3. **A recount is a report.** It reads the facts and says whether the stored counters agree. It repairs
   nothing: a difference is something to look into, not to overwrite from a dashboard button.
4. **One implementation of each thing.** One publish panel (Review step and management screen), one
   sessions list (Events editor and management screen), one set of rows (`reviewRows`). The management
   screen is a view inside the existing builder modal and uses its injected context.
5. **Locked is the stored state** (`frozen`, i.e. the sitting's `terms`), never a countdown, and no
   wording promises a number of minutes. §15.1.
6. **Test and live are said wherever a figure is shown**, and are separate on the server by partition
   (held by a handler-level test).
7. **No word implies a presenter**: "Attended scheduled session", never "attended live".

### 26.6 Tests

| File | Tests | Holds |
|---|---|---|
| `tests/test_webinar_performance.py` | 33 | The screen's figures equal a recount for a scripted run; each rate has its own denominator; one registrant buying twice gives 2 purchases, 1 buyer; a refund moves revenue and purchases once however often it is redelivered; a post-registration sale is absent from session conversion; an event is its sessions summed; currency comes from the frozen terms; test and live apart; a recount writes nothing; another tenant gets 404 |
| `tests/test_webinar_manage.py` | 36 | The screen's JavaScript, run in Node on the server's own report: cards, stages, denominators, purchases beside buyers, refund beside sale; upcoming and completed; Locked; registrants intent; recount wording; one panel, one list; no arithmetic in a component; every failing readiness line carries a fix and a step; a created webinar opens on the overview |
| retargeted | 5 | P5 pins moved to `PublishPanel.vue` and `eventSessions.js` with the code they pin |

Full suite on the committed tree: **11,985 passed, 3 skipped, 1 deselected**. `eslint`: 0 errors, 73 warnings (the ceiling, unchanged). `vite build`: passes.

**Local browser run** (Chrome, the local build, every API call answered by a read-only stand-in replaying
the retained fixture `ev_P5rq8j8msy` as DEV serves it): the webinar opened on the overview; checklist,
rows, grouped sessions, cards, funnel and sales rendered the expected figures; a session's recount
reported a match; "Edit" entered step 3 and the rail returned; **no write was sent and no page error
occurred**. This is not a DEV verification: DEV does not serve the figures until P6 is deployed.

P6's acceptance lines (§11):

| Line | State |
|---|---|
| Each readiness failure blocks publishing and names its fix | Held by P5's row-by-row tests and enforcement tests, plus a structural test over every failing line |
| The screen's numbers equal a recount for a scripted run | Passes locally |
| Purchases and buyers differ when one registrant buys twice | Passes locally |
| Session and replay conversion use their own denominators | Passes locally |
| A refund moves revenue and purchases once however often redelivered | Passes locally |
| A post-registration sale is absent from session conversion | Passes locally |

### 26.7 What was touched on DEV

Nothing was written. Read once, through the existing API, for the local stand-in: the retained fixture's
event, readiness, sessions, product, offer, page and Site. The author's webinar, both registrations, the
session record, the recording and the P4 reminder fixture were not read for this and not written.

### 26.8 Not built, and limitations

| Item | Why |
|---|---|
| Seat-availability improvement (§25.18); D1, D2, D4–D11 | Excluded by condition 7 |
| Readiness lines for a room product with no file, and a registration offer whose page lacks the "Offer after registering" element (§18, "P6, if approved") | **Approved with qualifications 2026-12-18 and built locally (§26.11)** |
| **Registration rate** (§9.3: registered ÷ unique visitors) | The page's analytics count views, not unique visitors, and all-time, not per session. Dividing by it would print a rate that is not the one defined. The page's visits are shown as a count beside the figures instead. **Author's decision** whether a rate is wanted and on what denominator |
| Tax as its own figure (§18, item 10) | "Paid" is what the buyer was charged. Stripe Tax is off; undecided by the author |
| Currency | Counters carry no currency. The figure's currency is the frozen offer's, else the product's. A webinar sold in two currencies would be summed. No such webinar exists |
| Completed sessions | The list goes back as far as the sessions endpoint already does (the replay window and a few days). The event's totals cover every session ever held |
| The Events editor ("Advanced") | Keeps its flat sessions list without figures, as before |

### 26.9 Capacity

No template changed. `scripts/capacity_report.py --local`: app stack **645,253 B estimated, 325
resources, NORMAL**; the report's "+85 B against deployed" is the local estimator against the deployed
transform (645,168 B) for an unchanged template, not growth. Data stack **+0 B / +0 resources, NORMAL**.
`plans/CAPACITY_FORECAST.md` needs no change.

### 26.10 Outstanding before P6 can be accepted

1. The author's authorization to deploy to DEV, after the webinar test of 18 Dec. The deploy carries the
   app (the sessions response) and the dashboard, which also carries the held UI refinements of §25.14.
2. On DEV, signed in: the author's own webinar on the management screen, its figures against a recount
   (the two registrations and the one purchase are a real, small run), "View registrants", the Events
   editor's sessions list unchanged, Review's publish panel unchanged.
3. ~~The author's decisions in §26.8~~ Taken 2026-12-18 (§26.11).
4. P4 and P5 closed at their own gates. P6 does not close before them.

Committing this work does not deploy it. No P7, no production.

### 26.11 The author's decisions on §26.8, and what was built from them (2026-12-18; local, NOT deployed)

**P6 is provisionally approved on the report, subject to DEV verification and the outstanding gates.
P4, P5 and P6 remain formally open. No app or dashboard deploy; no seat-availability work; no production.**

**Decision 1: readiness checks, approved with qualifications.** Built in `webinar_readiness`, so the
checklist shows them and activation and page publishing enforce them (one function, §9.2):

| Check | Fails when | Fix named | Step |
|---|---|---|---|
| Room product's file | the product sold during the webinar is a **digital download** (digital, category "Digital Download") and has no file stored | "Attach its file on the Products screen, or choose another product in the Sales step." | 4 |
| Registration form | the landing page would not carry its registration form (the page's "Call to action" element removed or switched off) | "Switch "Call to action" back on in the page's editor: open the Landing page step and choose Open editor." | 5 |
| After-registration element | the registration offer has an after-registration product and the page has no "Offer after registering" element (§18.5: it would be offered to nobody) | "Save the Sales step again to add it, add it in the page's editor, or switch the after-registration offer off." | 4 |

- **No file is asked of anything else.** `downloads.promises_file` is true only of a digital product the
  tenant categorised as a download. A course, a membership, software, software as a service, "Other" or
  the tenant's own category is not held to a file; a service or a physical product never is (and a room
  cannot sell one, §16.1).
- **Why the category.** A product has no field saying how it is fulfilled, and the product editor treats
  the file as optional by design. Adding such a field is a data-model change and was not made. The
  category is required on every product and "Digital Download" is the tenant's own statement that the
  thing is a file. **Consequence to know:** a download the tenant filed under "Other" is not caught.
- **Reused.** The file test is the one the receipt's download link already makes (`digital_asset` with a
  stored key), now one predicate, `downloads.has_file`. The page is asked through the page composer
  (`composition.compose_page`), which is what the renderer obeys, so an element stored and switched off
  counts as absent. The existing receipt, checkout and publishing code was not changed.
- **Reading of "its required registration element".** The original recommendation (§18.5) was the
  after-registration element; the decision's words name the registration form. Both are required for the
  page to do what the webinar is configured to do, both are built, and either can be removed if only one
  was meant.
- **Order.** A page that is not on a Site is named before its form; an offer that cannot be sold as
  configured (missing, timing, clock) is named before its file.

**What these checks say about what is on DEV today** (read-only run of the working tree's function over
the stored documents, test mode; nothing written):

| Webinar | Result |
|---|---|
| The author's "Digital Marketing Masterclass (DEV TEST P5)" (`ev_F624wNbmb1h`, active) | **Would become "not ready" once deployed:** its room product, "Clock Course (DEV TEST)", is a Digital Download with no file. Every other line passes, including the registration form and the after-registration element. An active webinar stays active and editable (§25); what is refused until the file is attached, or another product chosen, is publishing its page again |
| `ev_P5gou0gaww` (P5 fixture, active), `ev_5XH1Ufyiron`, two hand-made P4 fixtures | The same product, the same line |
| `ev_P5rq8j8msy`, `ev_P5u4tm3crm` (retained fixtures) | Ready, unchanged |
| Three hand-made P3B fixtures | The after-registration element line. Hand-made events are not asked for readiness (D1), so nothing changes for them |
| No page on DEV | lacks its registration form |

The P4 reminder fixture is a hand-made event and is not asked. **The first row is a decision for the
author before the DEV deploy:** attach a file to that product, re-categorise it, or accept the line.

**Decision 2: registration conversion rate, approved as implemented.** No rate is computed from the page's
view count. Visits are shown as their own count. Accurate funnel conversion analytics is recorded in
`plans/TODO.md` as a platform-wide enhancement, not a webinar feature.

**Decision 3: tax, approved with a terminology clarification.** Built:

- The sales table's columns are **"Total paid"** and **"Net collected"** (were "Paid", "After refunds").
- Beneath it: "Total paid is what customers were charged, including any tax. Net collected is total paid
  less refunds. Neither is your earnings: processing and platform fees are not deducted here."
- The summary card's amount is labelled "net collected".
- Nothing on the screen says revenue, earnings or profit (held by a test). Net collected is paid minus
  refunded, derived on read (§18.3).
- Separate tax and fee reporting is deferred to a future shared financial reporting capability
  (`plans/TODO.md`).

**The shared publish panel and sessions list preserve existing behaviour.** Checked three ways:

1. *Line by line against the code they replaced* (commit `15bb8290`). Review step: every line of the
   created-webinar branch is in `PublishPanel.vue` or still in `StepReview.vue`, apart from imports and
   selectors split between the two files. Events editor: every line of the sessions block is in
   `SessionList.vue` or `eventSessions.js`, apart from the renamed state object and the event id arriving
   as a prop.
2. *Call sites.* The list loads when the editor opens a saved event and again after a cancellation, as
   before; a cancellation still updates the editor's revision and the session's status. One difference:
   an event saved for the first time now shows its sessions at once, where it used to show an empty list
   until the editor was reopened.
3. *Tests.* The P3, P4 and P5 screen tests that pin these strings pass against the new files, none
   weakened; the cancel confirmation's words are run in Node and compared.

Not done, and owed on DEV: clicking through both screens signed in.

**Tests.** 14 added (readiness: download with and without a file, six other categories and three other
product types not asked, form removed and switched off, element missing, ordering; money wording). Full
suite **11,998 passed, 3 skipped, 1 deselected**; `eslint` 0 errors, 73 warnings; `vite build` passes.

**Capacity.** No template changed: app 645,253 B estimated, 325 resources; data +0 B / +0 resources;
both NORMAL. **The "+85 B against deployed" is to be explained in the DEV deployment report from the
deployed template's actual measurement** (the changeset's own figure), not from this local estimate.

**Outstanding.** (1) The author's authorization to deploy app and dashboard to DEV. (2) The author's
choice for the room product above. (3) Signed-in DEV verification of the management screen, the figures
against a recount, both shared components, and the new checklist lines. (4) P4 and P5 closed at their
own gates; P6 after them.

### 26.12 The combined DEV deployment: prepared, NOT deployed, waiting for the author's authorization (2026-12-19)

**Nothing in this section has been deployed.** It is what one DEV deployment of the app and one of the
dashboard would carry, measured and tested locally, and it stops at the authorization gate.

**What it carries.**

| Part | Stack | Since | Section |
|---|---|---|---|
| Exact manual recording length (hours, minutes, seconds), Sunday-first weekdays, fixed wizard header, rail and footer | Dashboard | `30fb8d5b` | §25.14 |
| P6: the management screen, the shared publish panel and sessions list, performance figures | Dashboard | `adce6907`, `d4624b78` | §26.4, §26.11 |
| P6: the performance read model and `performance` on the sessions list (`?recount=` reads, writes nothing) | App | `adce6907` | §26.4 |
| Readiness: a download with no file; a page with no registration form; an after-registration offer with no element | App | `d4624b78` | §26.11 |
| The pulsing "In progress" dot | App (reaches a page when it is next rendered) | `001bf137` | §25.20 |
| **Unpublish protection (D7)** | Dashboard | this commit | §25.21 |

**Final local results.**

| Check | Result |
|---|---|
| Full suite | **12,015 passed, 3 skipped, 1 deselected** (4,274 subtests). The 3 skips and the 1 deselected test (the video gallery's dashboard route) are the known ones |
| `eslint` | 0 errors, **73 warnings**: at the ceiling, not above it |
| `vite build` | Passes |
| App stack, local estimate | 645,253 B, **325 resources**, NORMAL (64.5 % and 65.0 %) |
| App stack against deployed | **+85 B, +0 resources** |
| Data stack against deployed | **+0 B, +0 resources**, 48 resources, NORMAL |

**No template changed** in any of these commits: no function, route, table, environment variable,
permission or alarm. The deployment is code only. The **+85 B is not this change**: the local figure is an
estimate from the local transform (samtranslator 1.94.0) and the deployed figure (645,168 B) is the
service's own; the same 85 B showed before any of this was written. **The deployment report will give the
changeset's measured figure for the deployed template and explain the 85 B from that**, as instructed,
not from this estimate.

**What the deployment does and does not touch on DEV.**

- It writes no record. The three analytics fixtures, their registrations, orders, buyer records and
  counters are not read for writing by anything here; the management screen's recount is a read.
- The author's webinar: not saved, published, unpublished or re-rendered by the deployment. Its room
  product now has its file, so the new readiness lines find it ready.
- The three hand-made P3B fixtures without an after-registration element are not asked (D1).
- The pulsing dot appears on a page at that page's next render, not at the deploy.

**Verification after the deployment** (mine unless marked; none on a preserved fixture):

1. The changeset's byte and resource figures, and the 85 B explained.
2. Read-only: the sessions list's `performance` for the three analytics sessions against a recount.
3. **On a new disposable fixture**, made for the purpose and deleted after: publish; Unpublish with
   nobody booked (both become drafts); publish again, register a test address of mine, Unpublish (refused,
   page still served, event still active); cancel that session; Unpublish (succeeds).
4. *The author's, signed in:* the management screen and its figures; the §25.14 refinements; the
   length-confirmation dialog on `ev_P5rq8j8msy` (§25.15); the pulsing dot on a session in progress; the
   rest of the walkthrough (§25.10).

**Readiness.** Ready to deploy to DEV. Known and accepted going in: the Landing Pages editor and a direct
API call can still unpublish a webinar's page while people are booked (§25.21, proposed for P7).

**Not authorized, not done:** the DEV deployment itself; closing P5 or P6; anything in production.

### 26.13 The combined DEV deployment: DEPLOYED and verified (2026-12-19, authorized by the author)

**Authorization (author, 2026-12-19):** the combined app and dashboard deployment to DEV as described in
§26.12, commit `bd6e6814`. The dashboard's Unpublish correction is accepted as an **interim solution for
DEV**; the server-side protection is a **mandatory P7 production release requirement** (§11 P7, §25.21).
Nothing of it was built for this deployment. P5 and P6 stay open until the author accepts them; no P7
work; nothing in production.

**Deployed.** App: `./deploy/deploy.sh dev`, DEPLOY OK. Dashboard: `./deploy/deploy-dashboard.sh dev`,
DASHBOARD DEPLOY OK, cache invalidated. Deployed from `32dbe99d`, which is `bd6e6814` plus a commit of
documents only. No error, retry or rollback in either.

**Measured, from the changeset CloudFormation created (not an estimate).**

| | Before | After | Change |
|---|---|---|---|
| App stack, transformed template | 645,168 B | **645,168 B** | **+0 B** |
| App stack, resources | 325 | **325** | **+0** |
| Data stack | 48,810 B, 48 resources | not deployed, unchanged | +0 B, +0 |
| Status | NORMAL | **NORMAL** (64.5 % of bytes, 65.0 % of resources) | |

**The 85 bytes.** The local report had said "+85 B against deployed" (645,253 B). The changeset measured
the same template at 645,168 B, identical to what was deployed before. So the 85 B never existed in the
template: it is the difference between the local transform (samtranslator 1.94.0) and the service's own
transform of the same source, about 0.013 %, well inside the 0.5 % margin the capacity guard adds to a
local estimate for that reason. The deployment changed function code only.

**Stack health.** `jb-stripe-link-stack-dev` UPDATE_COMPLETE; the data stack UPDATE_COMPLETE and not
touched (last updated 8 December). The events function Active, last update Successful. No DEV alarm in
ALARM state. The served dashboard bundle carries the new Unpublish wording and the management screen.

**Unpublish, on a disposable fixture** ("Unpublish Protection Check (DEV TEST D7, disposable)", test
mode, made for this and deleted after; the Builder's own `publish` and `unpublish` functions run in Node
against the deployed API; the registrant an Amazon SES mailbox-simulator address):

| Case | What the Builder sent | Result |
|---|---|---|
| Publish | event to active (201), page to published (201) | Page served, 200, marked test mode |
| **Unpublish, nobody booked** | event to draft: 409 `webinar_page_published` (the answer that nobody is booked); page to draft 201; event to draft 201 | Both drafts. The page's address answers 404, as an unpublished page does |
| Publish again, one registration on a session four days out | | Registration 201 |
| **Unpublish, one person booked** | event to draft: 409 `webinar_has_registrants`, "1 registration on sessions that have not finished. Cancel those sessions first, so the people booked are told." **Nothing else was sent** | **Page still published, same `updated_at`; event still active, same revision** |
| The registration page after the refusal | | 200, the same 243,698 bytes, the form present |
| The attendee's own access after the refusal | The room request with that registrant's credential (read from the record, never printed) | Accepted, the room answered |
| Cancel the booked session, then Unpublish | 409 `webinar_page_published`, page 201, event 201 | Both drafts |

Clean-up: the Site route removed, the page, offer and event deleted (each then 404), the product
archived (products have no delete), no Site names the page. **Left behind, and it cannot be removed
through the API:** that one simulator registration, cancelled, on a webinar that no longer exists.
Not exercised on DEV, covered by the tests of §25.21 only: a registration arriving between the two
requests, and a failure half-way.

**The analytics fixtures are as they were.** Through the deployed sessions route (reads; `?recount=`
writes nothing), each stored figure against a recount from the registrations and orders:

| Session | Registered | Attended | Purchases | Total paid | Recount |
|---|---|---|---|---|---|
| 18 Dec 10:00 AM MST | 2 | 0 | 1 (after registering) | $2.00 | matches, no difference |
| 18 Dec 4:00 PM MST | 2 | 2 | 2 (1 in the room, 1 after registering) | $4.00 | matches, no difference |
| 19 Dec 10:30 PM MST | 1 | 1 | 1 (in the room) | $2.00 | matches, no difference |
| **The webinar** | **5** | **3** | **4** (room 2 / $4.00, after registering 2 / $4.00) | **$8.00**, nothing refunded | |

These are the figures of §25.19 and §25.20. The author's webinar is at revision 43, as before the
deployment: not saved, published, unpublished or re-rendered.

**Readiness, existing workflows.** The deployed check over all 16 webinars on DEV: every one that is
asked (the four the Builder made, the author's included) is **ready**, so the three new lines block
nothing that worked. The author's webinar passes the new download line: its room product has its file.
The twelve made by hand are not asked (D1); ten of them would fail on a line that predates this
deployment ("not on a Site"), and four P3B fixtures also show the new after-registration line. None was
changed and their pages are still served. On the disposable fixture the deployed publish gate refused a
page with no Site and then let the same page through once it had one. The published pages of the author's
webinar and of the retained P5 fixtures answer 200.

**Errors, regressions, unexpected changes: none in the deployment.** Two things of mine while building
the fixture, neither a product defect: the product document I cloned was refused twice for fields the
dashboard always sends (tags, sync), and my first registration was refused for lacking the headers a
browser sends (`registration_context_unverified`, which is that safeguard working).

**Not verified by me, the author's signed in:** everything on a screen. The list is in the hand-over
message and repeats §26.12's item 4.

**Status.** P5 and P6 are deployed to DEV and **not closed**. P7 is not started. Nothing was deployed to
production.

### 26.14 P6 refinement: the same analytics in the Advanced Events editor (author, 2026-12-20; built LOCALLY, NOT deployed)

**Found by the author in the signed-in P6 walkthrough.** An automated webinar can be opened two ways,
"Open webinar" and "Advanced", and only the first showed its performance. Both are to show the same
analytics. Ten points were asked for; it is a P6 refinement, not a P7 item. Built and tested locally;
**nothing is deployed.**

| # | Asked | Built |
|---|---|---|
| 1 | The existing performance component in the Advanced editor, immediately above the sessions | The management screen's performance block was lifted into one component, `PerformancePanel.vue`, which both screens mount. In `Events.vue` it sits directly above the sessions list, below the schedule fields |
| 2 | The same cards, conversion metrics, funnel and sales figures | It is the same component (`PerformanceFigures.vue` inside the panel), given the same object |
| 3 | Historical session statistics and View registrants | The editor's list gains "Figures" and "View registrants" on each session, and an "Earlier sessions" group. See **the finding** below |
| 4 | The upcoming sessions list, cancellation and Advanced configuration preserved | The flat list keeps its heading, rows, wording and its Cancel button; the additions are a prop (`figures`) that is off for every event that is not an automated webinar. No field of the editor moved |
| 5 | One API response, one calculation, shared components; no parallel analytics | The editor makes **no request** for the figures: they ride the sessions answer its list already loads (`GET /events/{id}/sessions`), and the panel is handed them. One place in the dashboard asks for that answer; no component computes a figure |
| 6 | Strict test/live and tenant isolation | Unchanged and re-tested: every record is read under the tenant's key and a mode-prefixed key; the two additions (history, buyer records) use the same prefixes. The heading says the mode, taken from the answer |
| 7 | Builder-made and hand-made webinars alike; not dependent on readiness | The panel's condition is "saved and automated" and nothing else. The server never looked at `status` for figures; a test now holds that on an event with neither `status` nor `builder` |
| 8 | A totals row; buyers deduplicated across categories if a combined count is shown | A "Total" row: purchases, total paid and net collected are the server's totals. **Buyers is people counted once**, from the buyer records, not the rows added up |
| 9 | "Net collected" explained in a tooltip, including fees | On the column heading: "Total paid less refunds. Processing fees and platform fees are NOT deducted, so this is more than your payout: it is what was collected from customers and kept, before fees." Total paid and Buyers have theirs too. The sentence under the table stays, because a tooltip cannot be reached on a phone |
| 10 | Better contrast for secondary analytics text | Labels, rates, notes and group headings move from `--text-muted` (#9ca3af, 2.5:1 on white) to the existing `--muted` (#6b7280, 4.8:1). No new colour |

**The finding: a finished session's figures disappeared after about two days, on both screens.** The
sessions list is "booked and upcoming": it lets go of a session once its room has been closed for a day
or two (the recording's length plus the replay days plus one). That is right for that list. But the
per-session figures and "View registrants" hung on those rows, so there was no way back to a finished
session from any screen; only the event's totals still counted it. Run against DEV's records (reads
only): the three analytics sessions are all listed today, and **none would be in five days**; the P3B
recurring fixture already shows nothing for its four past sessions.

*Built:* the sessions answer gains `history`: the event's earlier sessions in the mode asked for, built
by the same function from the same records, most recent first, capped at 100 with a count of any left
out. The management screen shows them at the end of "Completed"; the Advanced editor under "Earlier
sessions". A session is never listed twice. The handler already read every session record of the event
for the totals, so history costs no extra read.

**Buyers, on the real fixtures.** The event's sales rows say 2 buyers during the session and 2 after
registering. They are **3 people**: one registrant of the 4 PM session bought in both places. Adding the
rows would have said 4. The count costs one read of the event's buyer records per request. It is history,
like the rows beside it: somebody whose purchase was refunded still bought. A registration belongs to
one session, so the same person registering for two sessions is two registrants here, as everywhere else
in these figures.

**What changed, by file.**

| | |
|---|---|
| `domain/webinar_performance.py` | `unique_buyers`, `with_unique_buyers` (pure) |
| `domain/event_changes.py` | `session_history` (pure; calls `session_list`) |
| `domain/webinar_sales.py` | `event_buyers_prefix` (a key) |
| `handlers/events.py` | `_list_sessions` adds `history` and `totals.buyers` to the answer it already gave. No new route, parameter or write |
| `events/PerformancePanel.vue` | New: the block lifted out of `WebinarManage.vue` |
| `events/PerformanceFigures.vue` | Totals row, heading tooltips, contrast |
| `events/SessionList.vue` | `figures` prop; history; contrast |
| `Events.vue`, `WebinarManage.vue` | Mount the panel |
| `composables/webinarManage.js` | `salesTotals`, `COLUMN_HELP`, `withHistory`, `historyMoreText` |

**Regression coverage: 29 tests added, 5 existing pins moved with the code, none weakened.**

- *Server (12 in `test_webinar_performance.py`):* someone who bought in two places is one buyer; the
  count is history; per session, and the event is their sum; the other mode, another event and another
  tenant are not read; the totals carry it through the real handler, and the live dashboard sees none of
  a test buyer; a finished session stays reachable with its figures; history is this mode's only, writes
  nothing, is most recent first, capped, and never repeats a listed session; figures and history for an
  event with no `status` and no `builder`.
- *Dashboard (17 in `test_webinar_manage.py`, run in Node on the server's real report):* one panel
  mounted by both screens and neither carrying the figures component itself; immediately above the
  sessions and below the schedule; no second request; another event's figures never shown; no dependence
  on status, readiness or the Builder; the flat list's heading, rows and Cancel button as they were;
  figures and registrants in both arrangements; a non-webinar event's list untouched; history after the
  list without repeats; the totals are the server's; buyers are people; no server count means an empty
  cell, never a sum; no sales, no row; the tooltip says fees are not deducted; the sentence stays under
  the table; the readable grey.
- Full suite **12,044 passed, 3 skipped, 1 deselected**. `eslint` 0 errors, **73 warnings** (the
  ceiling, not raised). `vite build` passes.

**CloudFormation impact: none.** No template changed: no function, route, table, index, environment
variable or permission. The events function already reads the table these records are in. Local estimate
645,253 B and 325 resources, the same as before this work; the changeset of §26.13 measured that same
template at 645,168 B. Data stack +0 B, +0 resources. Both NORMAL. A deployment would be code only: the
app (the sessions answer) and the dashboard, together, because the dashboard's Total row and history read
what the new app sends. The old dashboard with the new app, or the reverse, shows what it shows today.

**Not verified.** Nothing on a screen: the panel in the editor, the tooltip, the totals row and the
contrast were not looked at in a browser, locally or on DEV. That is for DEV after a deployment.

**Limitations.**

- The tooltip is the browser's own (`title`), with the text also read to a screen reader. It does not
  appear on touch; the sentence under the table covers that.
- An event with more than 100 earlier sessions lists the most recent 100 and says how many are left out.
- A hand-made webinar shows no page visits in the editor: it records no landing page to read them from.
- Contrast was changed on the analytics components only. `--text-muted` is used for help text across the
  whole dashboard and fails the same measure there; that is not a webinar matter and is not touched.

**Fixtures.** The three analytics sessions were read, never written; nothing on DEV was changed by this
work.

**Status.** Built locally and committed; **not deployed.** P5 and P6 are not closed; P7 is not started;
nothing in production.

### 26.15 The P6 refinement: the author's clarifications, DEPLOYED to DEV and verified (2026-12-20)

**Authorization (author, 2026-12-20):** deploy the refinement of §26.14, app and dashboard together, to
DEV, with the clarifications below. Stop at the signed-in acceptance gate: the author verifies the
analytics on both screens before resuming Test 6. P5 and P6 stay open; no P7; nothing in production.

**1. Earlier sessions: what the limit of 100 is, confirmed.**

- It limits **the list returned** (`history.sessions`) and nothing else. `history.more` says how many
  older sessions were not listed.
- It is **not retention.** No record is deleted, expired or moved by it; listing writes nothing.
- It does **not** enter any calculation. The webinar's performance, sales totals and buyers are computed
  from **every** session record and every buyer record of the event in that mode, listed or not: the
  totals are computed first, from the whole read, and the list is cut afterwards.
- Held by a test: six earlier sessions, listed two at a time, and the webinar's figures still count all
  six sessions, their twelve registrations, six purchases and six buyers; nothing stored changes.
- Paging and date-range filtering for earlier sessions are in `plans/TODO.md`. Not built.

**2. Buyers: the exact meaning.**

| Where | "Buyers" is |
|---|---|
| A sales row, in a session | The **registrations** for that session with at least one purchase made in that place (during the session, from the replay, after registering) |
| The Total row, in a session | The registrations for that session with at least one purchase **anywhere**. A registration that bought in two places is one |
| A sales row, for the webinar | The sum of that row over its sessions |
| The Total row, for the webinar | The sum of its sessions' Total rows |

- A buyer is a **registration**, not a person. Webinar-wide buyers are therefore **deduplicated within
  a registration, and not across registrations**: someone who registers for two sessions and buys in
  both is two buyers, because nothing in these records says two registrations are one person.
- It is history: a registration whose purchase was refunded still bought. Refunds are in the purchases
  and money columns.
- **Buyer identity is not redesigned and no identity primitive is introduced.** The tooltip on the
  column says the same: "Registrations that bought, not purchases. In the Total row a registration that
  bought in more than one place is counted once. Someone registered for two sessions counts once for
  each registration." Two tests hold the two halves.

**3. Deployed** from `95bcd80c`. App: DEPLOY OK. Dashboard: DASHBOARD DEPLOY OK, cache invalidated; the
served bundle carries the panel, "Earlier sessions" and both tooltips. No error or retry. Before it:
full suite **12,047 passed, 3 skipped, 1 deselected**; `eslint` 0 errors, 73 warnings.

**Measured, from the changeset.**

| | Before | After | Change |
|---|---|---|---|
| App stack, transformed template | 645,168 B | **645,168 B** | **+0 B** |
| App stack, resources | 325 | **325** | **+0** |
| Data stack | 48,810 B, 48 resources | not deployed | +0 B, +0 |

Both NORMAL. `jb-stripe-link-stack-dev` UPDATE_COMPLETE; the data stack untouched since 8 December; no
DEV alarm in ALARM. Function code only.

**4. Verified after the deployment** (through the deployed API, reads only; a snapshot of the fixtures
was taken before the deployment and compared after):

| Asked | Result |
|---|---|
| Both screens use the same analytics component and return identical figures | **By construction, not by sight.** Both mount `PerformancePanel.vue`, and both are handed the `performance` of the one sessions answer; there is one request in the dashboard for it and one function on the server that builds it. There are not two sets of figures that could differ. **Not seen on a screen by me: the author's check** |
| Digital Marketing Masterclass: 5 registrations, 3 attendees, 4 purchases, 3 purchasing registrants, $8.00 | **5, 3, 4, 3, $8.00**, nothing refunded. Rows: 2 during the session, 2 after registering; Total 3. Revision 43, as before |
| Its three sessions | 10 AM: 2 registered, total buyers 1. 4 PM: 2 registered, rows 1 and 1, **total buyers 1** (the same registration bought in both places). 10:30 PM: 1 registered, total buyers 1. **Every figure identical to the snapshot taken before the deployment**; the only addition is the buyers total |
| Earlier session figures and View registrants stay accessible | The Masterclass's three sessions are still inside the list today, so its history is empty, correctly. On webinars whose sessions are older, the deployed answer returns them with their figures: `ev_P3BrecurDev1` four earlier sessions, `ev_P4bothDev1` two, `ev_5XH1Ufyiron` five. For each, the registrations of the most recent earlier session were read and match the row's count. The Masterclass's sessions will move to "Earlier sessions" from about 21 December |
| Hand-made automated webinars show analytics | Yes: those three are hand-made (no `status`, no Builder record). `ev_5XH1Ufyiron`: 15 registered, 7 purchases, 6 buyers, $15.90. `ev_P4bothDev1`: 2 registered, 2 purchases, **1 buyer**, $7.00 |
| Non-webinar events unaffected | **Not verifiable on DEV: all 16 events there are automated webinars.** Held by tests: the list's additions are off unless the event is automated, and the panel is not mounted. The API's answer is the same for every event |
| Test/live isolation | The Masterclass asked for in live mode: 0 registered, 0 purchases, 0 buyers, no booked session, no history |
| Tenant isolation | The same request as another tenant: 404 |

**5. Fixtures.** Nothing was written by the deployment or the verification. The three analytics sessions,
their registrations, orders, buyer records and counters are as they were (snapshot compared); the
author's webinar is at revision 43.

**Outstanding, the author's, signed in:** the analytics on both screens (the panel in the Advanced
editor above the sessions, the Total row, the tooltips, the contrast, Figures and View registrants on a
session, Earlier sessions on a hand-made webinar); then the walkthrough resumes at Test 6.

**Status.** Deployed to DEV. **P5 and P6 are not closed.** P7 is not started. Nothing in production.

### 26.16 The analytics refinement ACCEPTED by the author; what P6 still needs (2026-12-20)

**Accepted, signed in.** The author verified the P6 analytics refinement (§26.14, deployed §26.15) on
both screens on DEV and it is recorded here as **accepted**: the same performance panel behind "Open
webinar" and in the Advanced Events editor above the sessions; the cards, funnel and sales figures; the
Total row with buyers counted per registration; the "Net collected" explanation; the readable secondary
text; figures and registrants on a session; earlier sessions.

This acceptance is of the refinement only. **It does not close P6.**

**Remaining P6 acceptance requirements, kept apart from the above:**

1. The rest of the author's signed-in walkthrough of the management screen (§26.10, §26.13): the publish
   panel and its checklist, the rows that open each step, the sessions list and cancelling a session
   through the new dialog (on a disposable fixture, never on an analytics fixture).
2. The readiness lines added in §26.11, seen on screen with their fixes and steps.
3. Non-webinar events seen unaffected: not verifiable on DEV today, where every event is an automated
   webinar (§26.15).
4. The Masterclass's sessions seen under "Earlier sessions" once they leave the list (from about
   21 December).
5. P5 closed at its own gate (Test 6 and what follows it, §25.23). P6 does not close before it.
6. The author's explicit closure of P6.

**Raised in the same walkthrough, and NOT part of P6's acceptance** (each recorded separately in
`plans/TODO.md`, nothing built):

- **The Leads screen's count and session filtering**, as reached from "View registrants".
- **A redesign of the Leads screen**, a platform item that predates the webinar work.

**Status.** P5 and P6 open. P7 not started. Nothing in production.

### 26.17 Test 7 finding: a refused Unpublish said so out of sight. Corrected locally, NOT deployed (2026-12-20)

**The author's finding, signed in (Test 7).** Unpublish on "Digital Marketing Masterclass (DEV TEST P5)"
was **correctly refused**: an unfinished session has a registration. But the press appeared to do
nothing. The refusal was written at the foot of the management screen, below the sessions and the
performance figures, outside what was on screen.

**Cause.** The builder has one general error line, placed after the step being shown. That suits the
six steps, where it sits beside Continue. The management screen (P6) is much longer than a step, so the
same line ended up beneath everything.

**The correction** (dashboard only; no handler, template, route, table or stored record is touched):

| Asked | What was done |
|---|---|
| 1. Immediate feedback with the existing toast | The application's own toast (`stores/toasts.js`, shown by `ToastHost.vue`, which already sits above every dialog). No new component |
| 2. A lasting inline error under the publishing controls | A line directly beneath the Preview / View published page / Unpublish buttons, in the one publish panel the Review step and the management screen share |
| 3. Toast wording | "Unable to unpublish webinar." / "Upcoming sessions have existing registrations." Only when bookings were the reason. Any other failure says "Unable to unpublish webinar. The reason is shown under the publishing buttons.", so the toast never claims bookings it does not know about |
| 4. The server's explanation kept | The inline line is the server's own sentence, unchanged, with its count ("1 registration on sessions that have not finished. Cancel those sessions first, so the people booked are told.") |
| 5. No automatic scrolling | Nothing scrolls or moves focus; a test holds that |
| 6. Nothing about the refusal changes | The screen decides nothing. The button is not hidden or disabled for a booked webinar; the server refuses, as before. The order of §25.21 (ask first, page untouched) is unchanged and its tests are unchanged |
| 7. No stale error | Taken down when Publish or Unpublish is pressed again, when a session is cancelled from the screen (the thing the refusal asked for), on Edit / Fix / Back to overview / Reload, and it does not exist when the screen is reopened |
| 9. Existing components only | No browser dialog; no second notification primitive (a test counts them) |

The words are a composable's (`publishingFailure` in `composables/webinarBuilder.js`), so they are tested.
A failed **Publish** on the same panel had the identical defect and is corrected by the same change.

**8. The other management actions, reviewed.**

| Action | Found | |
|---|---|---|
| Publish (management screen) | Same defect: its failure went to the same line at the foot | **Corrected**, same change |
| Opening the screen when the page or offers cannot be read; "changed somewhere else, Reload" | Same line at the foot | **Corrected**: on the management screen the general line and Reload are now at the top. On the six steps they stay beside Continue |
| **Cancel session** (both screens) | **Worse than off-screen: a failed cancellation said nothing at all.** Its message was written above the list, and the reload that follows every cancellation cleared it a moment later | **Corrected**: said on the session's own row, kept through the reload, with a toast ("Unable to cancel session.") |
| Check these figures (a session's recount) | A failure replaced the whole sessions list with one line, away from the session | **Corrected**: said on the session's row; the list stays |
| Loading the sessions list | Its error is at the head of the list, where the list would be | No change needed |
| Readiness could not be checked | Shown inside the publish panel | No change needed |
| Edit webinar, Edit, Fix, Open editor, View registrants, Preview, View published page | Navigation; nothing to fail in place | No change needed |
| Advanced Events editor: Save | Its error is beneath the sessions list and the performance panel, beside the Save button at the foot of that form. Since the analytics were added above it (§26.14) the form is longer, but the error is still next to the button pressed | **Reported, not changed** |
| Events list: Delete webinar | Its error is at the head of the Events list; pressed from a row far down a long list, it is off-screen. The list is shared with every non-webinar event | **Reported, not changed** (outside the webinar screens) |

**Regression coverage.** New `tests/test_webinar_action_feedback.py`, 22 tests: the toast's words for a
booked webinar and that other failures do not borrow them; the inline line is the server's sentence with
its count; one key, so a second press does not stack a second toast; the line is directly beneath the
buttons with nothing between; refusals no longer go to the foot; the toast is the application's own and
there is still only one; nothing scrolls; the button stays the server's to refuse; one press, one
request; every way the line is cleared; a failed cancellation survives the reload and is on its own row.
One existing pin (`adoptEvent`, one line that became five) was retargeted to the same three behaviours.

**Checks.** Full suite **12,093 passed**, 3 skipped, 1 deselected. Lint 0 errors, 73 warnings (the
ceiling, unchanged). Dashboard build succeeds.

**CloudFormation impact: none.** Five dashboard files and tests. No template, handler or environment
variable. App stack as deployed: 645,168 B, 325 resources, NORMAL; the local estimate still reads +85 B,
the estimator's own difference (§26.13). Data stack untouched. A deployment would be **dashboard only**.

**Not verified.** Nothing here has been seen in a browser: there is no signed-in session on my side. The
placement, the toast over the dialog and the wording on screen are the author's to confirm after a
deployment. No DEV record was read or written for this section.

**Status.** Built locally, committed, **not deployed**; waits for the author's authorization. P5 and P6
open. P7 not started. Nothing in production.

### 26.18 The Test 7 feedback correction DEPLOYED to DEV, dashboard only (2026-12-20)

**Authorized by the author**, who also approved the additional corrections of §26.17 (Publish, the
management screen's loading failures, session cancellation, Check these figures). Commit `f5ab59ac`.

**The author's Test 7 result so far, signed in (before this deployment).** The functional part has
**passed**: Unpublish was refused, the webinar kept its Published status, and the public registration
page stayed accessible. **The one remaining Test 7 requirement is the corrected on-screen feedback.**

| Asked | Evidence | |
|---|---|---|
| 1. Deployment and cache invalidation | `deploy-dashboard.sh dev` ended "DASHBOARD DEPLOY OK (dev)". The CloudFront invalidation it created reached **Completed** (01:36 MST) | Verified |
| 2. The deployed bundle has the new behaviour | The entry script served by sandbox.juniorbay.com after the invalidation (1,516,726 bytes) contains, once each: "Unable to unpublish webinar.", "Upcoming sessions have existing registrations.", "The reason is shown under the publishing buttons.", "Unable to publish webinar.", "Unable to cancel session.", and the inline line's class. It contains no browser `confirm` | Verified for the served code. **Not verified: how it looks and behaves on screen** (no signed-in session on my side) |
| 3. Backend and infrastructure unchanged | Read before and after, identical: the app stack's status and last-update time, the data stack's (last updated 8 December), and the events function's code hash and last-modified time. No app deployment was run | Verified |
| 3. DEV fixtures unchanged | Read before and after through the deployed API, identical: all 17 events' ids, revisions, statuses and update times; the Masterclass at revision 43, active, with 4 purchases, 3 buyers, $8.00. Nothing was written | Verified |
| 4. The Events list's Delete feedback | Has its own entry in `plans/TODO.md`, with the Advanced editor's Save error beside it | Recorded |

**Signed-in acceptance, the author's** (remaining Test 7 requirement), on the Masterclass's management
screen, without scrolling first:

1. Press Unpublish. A toast appears at once: "Unable to unpublish webinar. Upcoming sessions have
   existing registrations."
2. Directly under the publishing buttons: "1 registration on sessions that have not finished. Cancel
   those sessions first, so the people booked are told." It stays after the toast has gone.
3. The screen did not scroll; the webinar still reads Published.
4. Close and reopen the webinar: the line is gone.

The corrected session-cancellation and recount failures cannot be produced on demand on DEV (they need
the server to fail); they are held by tests only.

**Status.** Deployed to DEV, dashboard only. Stopped at the signed-in acceptance gate. P5 and P6 open.
P7 not started. Nothing in production.

### 26.19 Test 7 ACCEPTED by the author (2026-12-20)

**Accepted, signed in on DEV, on commit `f5ab59ac`** (deployed §26.18). The author's result:

- The toast appeared immediately.
- The correct inline error appeared directly beneath the publishing buttons.
- No scrolling was necessary.
- The webinar remained published.
- The public registration page remained accessible (verified during the earlier functional test, §26.18).
- Closing and reopening the management screen cleared the error.
- The revised UI is approved.

**What the acceptance does not cover, as the author stated it:**

- That the inline error **stays after the toast fades** was not separately captured. It is held by the
  code (nothing but the events listed in §26.17 clears it) and by tests, not by an observation.
- The corrected feedback for a failed **session cancellation** and a failed **Check these figures**
  remains covered by automated tests only (§26.17); neither can be produced on demand on DEV.

Nothing was read, written or deployed for this section.

**Status.** Test 7 accepted. P5 and P6 open (what each still needs: §25.24 and §26.16; item 1 of §25.24's
P5 list, the Unpublish refusal seen on screen, is now done). P7 not started. Nothing in production.

### 26.20 FOUND: a cancelled session's registration link shows the NEXT session as reserved. Investigated, NOT corrected (2026-12-20)

**The author's finding, signed in on DEV** ("Disposable Webminar", `ev_sX4tdvEBs3n`, test mode). Registered
for the 4:00 AM MST session of 20 December; cancelled it from the management screen. The dashboard, the
public page and the cancellation email (recognized by Outlook as a cancellation) were right. But "Join
the session" in the original confirmation email opened a room for the **5:00 AM** session saying "Your
spot is reserved!", which contradicts the email ("not transferred automatically").

**Root cause: the page's room script, not the server.**

- A published page carries a list of the event's sessions, and **cancelled sessions are left out of it**
  (`runtime/html.py`); cancelling re-renders the page, so the 4:00 session is gone from it.
- The room picks "their" session with `slPickSession` (`runtime/webinar_room.py`): the one the link
  names, **else whatever is running, else the next to start**, else the last. That fallback was written
  for links older than session-naming links. A link that names a session the page no longer carries
  falls through it to the next session: 5:00.
- The room script **never reads the phase the server sends**. The server answers this registration with
  `phase: "cancelled"`; the script uses the answer only for the recording, the offer and the clock.

**What the server holds (read-only, 2:31 AM MST, nothing written):**

| Question | Evidence |
|---|---|
| Is the credential still bound to 4:00? | Yes. The registration's session is `occ_s1797764400` (4:00 AM); unchanged since it was made at 2:18:04 AM |
| Server or page falling back? | The page. The server's room answer for this registration, computed from the stored records, is `{"phase": "cancelled"}`: no recording, no offer |
| Was anything created for 5:00? | No. The 5:00 session has no record at all: no seat, no registration, no reminder slot, no attendance |
| The cancelled session's record | Cancelled 2:22:24 AM; still 1 seat and 1 registration (history kept); cancellation notice `sent`, 1 recipient; no reminder slot |
| Could the credential watch or buy at 5:00? | No. The recording's address and the offer are given only by the server, for the registration's own session; a room purchase is refused `session_cancelled`; no funnel stage is counted |

**Verdict: a presentation defect.** No access was granted and no accounting was changed. It is still a
serious one: it tells a person they hold a seat they do not, and offers them a calendar entry for it.

**Also found, by reading the code (not observed on DEV):**

1. **An already-open waiting room does not detect the cancellation.** While it shows the countdown it
   asks the server nothing; and whatever it is told later, it ignores the phase. At the start time it
   would show the session screen with nothing playing, asking every five seconds.
2. **Attendance is not guarded on the server.** A watch beacon from a cancelled registration would be
   folded into that registration's attendance record without the session being looked at. It cannot
   happen through the page (no recording is given, so nothing plays), and it counts toward no figure,
   but the rule should be the server's.
3. **"Cancel my seat" in the wrongly shown room** would mark the historical registration as given back.
   Its handling for a cancelled session is to be checked when the correction is built.

**Not yet verifiable at the time of the read:** that the one-hour reminder for the cancelled 4:00
session (due 3:00 AM) is not sent. The sweep skips cancelled sessions in code; the record is to be
re-read after that time. **Not verifiable at all:** the bytes of the cancellation's calendar file. In
code its UID is the session's id alone (the same as the confirmation's), `METHOD:CANCEL`,
`STATUS:CANCELLED`, and its sequence is the event's revision at sending (the confirmation carries 0).

**Proposed correction (not built; awaits the author).**

- *Server.* The room answer names the session it is about (id, start, zone), and for a cancelled one
  the next session open for registration, as the email already does. No attendance is recorded for a
  cancelled session. Giving back a seat on a cancelled session changes nothing.
- *Page.* A link that names a session is bound to it: no fallback (the fallback stays only for a link
  that names none). The server's phase is obeyed: `cancelled` shows a new **cancelled** panel in the
  existing room (same markup, classes and panel switch): the original date and time, no countdown, no
  Join, no calendar, no cancel-my-seat; the next session and "Choose another session", which opens the
  registration page without the credential. An open waiting room asks the server every few minutes and
  on returning to the tab, so it changes by itself.
- *Limit.* The room script is baked into each published page. The correction reaches a page when it is
  next rendered; a page already published keeps the old script until then.

**CloudFormation impact expected:** none in the template (renderer, one handler, domain code). An **app**
deployment; no dashboard change.

**Status.** Investigated only. No record repaired, nothing deleted, nothing deployed. P5 and P6 open.

### 26.21 The cancelled-link correction BUILT locally, NOT deployed (2026-12-20)

**Authorized by the author** (build locally, stop before deployment), with refinements: the two
server-side gaps of §26.20 are corrected too; a 60-second waiting-room check; session identity rules;
the cancelled panel's content; re-rendering documented; extra tests.

**What was built.**

*Server* (`handlers/leads.py`, `domain/webinar_sales.py`). No new endpoint: the existing registrant
request.

- **The room answer names its session**: `session: {id, start, end, replay_until, zone}`, always the
  registration's own, read from the id the registration recorded. Nothing a request says can change it.
- **A cancelled session is history.** A watch signal for it is not recorded (no attendance, no stage
  counted, the registration not rewritten). A request to give the seat back changes nothing: the
  registration keeps its status, the seat count and the marker stay. Both get the same bare answer as
  before, so nothing can be read from outside. Sessions that stand behave exactly as they did.
- Already refused before this, and now held by tests as well: a purchase from a cancelled session, and
  a credential used against another session.

*Page* (`runtime/webinar_room.py`, and the room's request function in `runtime/html.py`).

- **Whose session.** In this order and nothing after it: the session the server names for the
  credential; until the server has answered, the session the link names; and only for a link that
  names none, the page's own list (the old fallback). A named session this page does not list is shown
  from the server's times, or not at all. **It is never replaced by another session.**
- **Cancelled panel**, in the existing room (same card, date box and "what happens next" block): "This
  session has been cancelled", the webinar's title, the cancelled session's own date and time (struck
  through), the next session open for registration, "Your registration is not transferred
  automatically. Please reserve a new seat to attend.", and **Choose another session**, which makes the
  tab forget the registration and loads the registration page without it. With no later session: a
  sentence saying so, and no button. No countdown, Join, calendar, recording, offer or cancel-my-seat;
  a recording that was playing is stopped and let go.
- **Unavailable panel**: for a link whose session does not exist, or whose credential the server does
  not recognise (three such answers in a row, never one room). It offers the registration page.
- **Checking**: shown only when the page has no session of theirs to show while the server is asked.
- **The waiting room asks**: at once on opening; every 60 seconds while it is on screen; not while the
  tab is hidden, and at once on coming back; and **at the start time the session's screen waits for an
  answer given at or after the start**, for at most ten seconds. After "cancelled" or "not available",
  and once the server says a finished session is closed, nothing more is asked.
- **One request at a time** (none is sent while one is out, for at most 15 seconds), and **one timer**
  for the page however often its script runs. The room has no timer of its own.
- **A request that fails concludes nothing.** No connection, a timeout or an error page never cancels
  a session, never makes a link unavailable and never shows another session.

**Files changed.** `src/handlers/leads.py`, `src/stripe_link/domain/webinar_sales.py`,
`src/stripe_link/runtime/webinar_room.py`, `src/stripe_link/runtime/html.py`; new
`tests/test_webinar_cancelled_link.py`; `tests/test_event_pages.py` and `tests/test_webinar_journey.py`
(four pins that quoted the old fallback line, retargeted to the new rule). No dashboard file. No
template.

**Regression coverage: `tests/test_webinar_cancelled_link.py`, 51 tests.** The server half runs the real
handler against the in-memory store. The page half **runs the emitted room script** in node against a
small DOM and a scripted server (the script was previously only read as text).

| Asked | Held by |
|---|---|
| Cancelled registration links | The defect itself (page no longer lists 4:00: never 5:00, cancelled panel); own date and time in the host's zone; next session named; seat not moved; full or refused sessions not offered |
| Already-open waiting rooms | Learns within a minute untouched; hidden tab asks nothing, asks on return; the door does not open before the server is asked at the start; a playing recording is stopped |
| Recurring-session fallback | A link naming a session never falls back (five kinds of server failure); a link naming none still does; the server's session outranks both |
| Session-specific authorization | The answer is the registration's session whatever the request claims; no recording while another session runs; nothing created for the other session; purchase refused; other session refused |
| Invalid session IDs | Unknown id: unavailable; a session that no longer exists has no room |
| Mismatched credentials | Wrong credential learns nothing, cancelled or not; an edited link cannot move a registration; a credential the server does not know gets no room even for a listed session; other mode refused |
| Network failures | Failing, erroring, non-JSON and hanging requests never cancel and never make a link unavailable; recovery once reachable; a dead connection at the start delays the room ten seconds and does not close it |
| Repeated polling initialization | One timer; no timer in the room script; nothing sent while a request is out; a request that never returns cannot silence the room; pace of 60 s |
| Cancellation with no future session | Says so, no button |
| History preserved | Registration, seat, marker and session record byte-equal after a watch signal and after a seat-return on a cancelled session |
| Reminders and calendar | The sweep's skip of cancelled sessions; the cancellation file has the confirmation's UID, `METHOD:CANCEL`, and the event's revision as its sequence |

**Checks.** Full suite **12,144 passed**, 3 skipped, 1 deselected.

**CloudFormation, measured (`capacity_report.py --local`).** App stack: 325 resources (no change); the
local estimate reads +85 B against the deployed 645,168 B, which is the estimator's own standing
difference (§26.13), not this change: no template line was touched. Data stack: +0 B, +0 resources.
Status NORMAL. This needs an **app** deployment (handler and renderer code); no dashboard deployment.

**Expected polling overhead.** One open, visible waiting-room tab now sends one request a minute
(before: none until five minutes before the start, then one every 30 seconds; that last stretch is now
one a minute too). Each request is one invocation of the existing leads function and three document
reads (registration, event, session record), and writes nothing. A hundred tabs open for an hour is
about 6,000 requests and 18,000 reads: well under one US cent of Lambda, API and DynamoDB together, and
under two requests a second. Hidden tabs send nothing.

**Deviations and limits.**

1. **Existing published pages keep the old script.** The room script is baked into each published page.
   **Every published webinar page must be rendered again after the app deployment** for its registrants
   to get the correction; until then its links behave as in §26.20. The Disposable Webinar and the
   Masterclass are NOT re-rendered: that waits for the author's separate authorization. A production
   release needs this as a step (P7).
2. **The next session is taken from the page's own list**, not from the server: it is the same list
   the registration form they are sent to will offer.
3. **"Not available" needs three bare answers.** A server that fails three times in a row in the
   special way of answering without a room would be read as "not known". A failed request is not such
   an answer, and a reload asks afresh.
4. **A registration with no recorded mode** (from before modes were recorded) is told no room by the
   server, as before; its link now reads "not available" instead of a reserved room that could never
   play.
5. **Live-delivery webinars** are told no room by the server at all, so for them only a missing
   session is "not available"; a cancelled live-delivery session is not said to be cancelled by this
   change.
6. **At the start, when the server cannot be reached**, the session screen opens after ten seconds as it
   always did, with nothing playing (the recording is the server's to give).
7. **Nothing here has been seen in a browser.** The script was run in node against a stand-in DOM.

**Reminder suppression on DEV.** The author's message took the 3:00 AM deadline as passed; at the time of
the build the clock read 2:48 AM MST, so it had not. Read at 2:48 AM: the cancelled session's record
holds only the cancellation notice (sent, 1 recipient), no reminder slot; the registration is unchanged
since 2:18:04 AM; the 5:00 session still has no record. A re-read after the 3:15 AM sweep is recorded
below.

**Proposed DEV deployment and acceptance (awaits the author).**

1. App deployment to DEV (`deploy.sh dev`); report the measured changeset.
2. With the author's separate authorization, re-render the Disposable Webinar's page.
3. Signed in / in the browser: open the original 4:00 AM confirmation link: the cancelled panel, the
   4:00 AM date and time, the next session, no countdown / Join / calendar / cancel-my-seat. Choose
   another session opens the registration form; the old link still reads cancelled afterwards.
4. On a disposable session: register, leave the waiting room open, cancel the session from the
   management screen: the open tab changes to cancelled within a minute, untouched.
5. Read-only afterwards: no seat, registration, attendance or reminder on any other session; the
   cancelled registration and its seat unchanged.

**Status.** Built and committed locally. Not deployed. No DEV record written. P5 and P6 open; P7 not
started; nothing in production.


### 26.22 Six targeted corrections to §26.21, BUILT locally, NOT deployed (2026-12-20)

**The author substantially approved §26.21 and held its deployment** (commit `a0e89153`) for six
targeted corrections. The rest of §26.21 (the 60-second check, the historical-record protections, the
re-rendering strategy) is approved and unchanged.

**1. The next available session is the server's.** §26.21 took it from the session list baked into the
published page. It is now part of the server's answer for a cancelled session:

- `room.next = {id, start, zone}`: the soonest session somebody could register for **right now**,
  decided by the same rule that decides a registration (`_decide` → `registration_decision`): the
  event's current schedule, its cancellations, whether it is still published, registration cut-off, and
  the seats taken in the registration's own mode. Never the cancelled session; never one that has
  started. Read from this tenant's event and this mode's records only. At most 8 upcoming sessions are
  tried (`NEXT_SESSION_CANDIDATES`).
- `room.next = null`: there is nowhere to register. The page says "No other sessions are scheduled
  right now." and shows **no button**.
- `next` left out: it could not be worked out (a read failed). The cancellation is still said; the page
  says neither sentence, shows no button, and asks again within a minute.
- The page never uses its own list to offer a session. It uses its list only for the *wording* of a
  session the server named and the page happens to list; otherwise the server's time, in the host's zone.

**2. The three-response rule is removed.** §26.21 read three answers without room information as
"unavailable". Silence is also what a failure looks like, so that was a guess. Now:

| What the room receives | What it is | What the room does |
|---|---|---|
| `room.phase = "cancelled"` | authoritative cancellation | the cancelled panel; stops asking once `next` is known |
| `room.phase = "unavailable"` | authoritative invalid or unavailable registration | the unavailable panel; stops asking |
| no connection, a timeout, an error page, a reply that is not JSON | temporary failure | keeps the last confirmed state, retries |
| a reply with no room, or a room with no phase | unexpected or incomplete | the same: keeps the last confirmed state, retries |

The server now **says** `unavailable` (`{"phase": "unavailable", "now": …}`, nothing of any session)
when the credential is not an active registration it can show: ids missing, unknown registration, wrong
token, a page of the other mode, a seat already given back, or a prerecorded webinar's registration
whose session no longer exists. One identical answer for all of them, so it still cannot be used to find
which registrations exist or why one was refused (the oracle test is kept, retargeted: without the
token, a registration that exists answers exactly as one that does not). A request to give a seat back
keeps its bare answer. A **failure on the server** (the session could not be read, the room could not be
built) is never `unavailable`: it stays bare, which the page treats as "not known yet".

**3. The door opens only on an answer.** §26.21 opened the session screen ten seconds after the start
time if the server had not answered: an empty room. Now there is no timeout. At the start time a
prerecorded webinar's room shows the starting screen for the first 5 seconds, then **"Connecting to
your webinar…"** (the author's reference screen: spinner, "We're having trouble connecting to the
webinar. Your registration is still reserved.", "We're automatically retrying. Please keep this page
open.", "Waiting for connection"), and stays there until the server answers: live → the session;
cancelled → the cancelled panel; unavailable → that panel. "Your registration is still reserved" is said
only when the server has confirmed this registration earlier in the tab's life; otherwise the text makes
no such promise. Retries are bounded: a few seconds apart at first, doubling after each miss, to a ceiling
of one every 30 seconds (one every 60 before any answer was ever received, away from the start time); one request at a time (a request that never returns is
abandoned after 15 seconds); none while the tab is hidden; at once on coming back. Somebody already
watching is not put out by a lost connection. Same room markup, same endpoint, no new timer.

**4. Reminder suppression.**

- *DEV, read-only, 3:18 AM MST 20 Dec* (the 60-minute reminder for the cancelled 4:00 AM session of the
  Disposable Webinar fell due at 3:00 AM; the reminders function next ran at 3:09:50 AM): the session
  record carries **only** the cancellation notice (sent, 1 recipient); no reminder slot was written; the
  registration is unchanged since 2:18:04 AM (only the cancellation mark, no attendance); the 5:00 AM
  session still has no record; 0 errors in the function's log. **No reminder was sent.** (The 24-hour
  reminder was never due: the session was created less than a day ahead.)
- *Test.* The source-reading test is replaced by behavioural ones that run the real sweep
  (`event_reminders.handler`) with in-memory stores against a session cancelled the way the product
  cancels it (`event_changes.cancellation` + `session_notices.mark_cancelled`): a control (the same
  session, not cancelled, IS reminded); no reminder at either lead time once cancelled; cancelled after
  the first reminder → the second is not sent; another session of the same event is still reminded.

**5. Live-delivery webinars: the same presentation defect can occur. Not corrected; scope not
expanded.** From reading the code, not observed on DEV:

- The room script and its session-picking fallback are shared, and a live-delivery page also drops
  cancelled sessions from its list. So a live-delivery registrant's link to a cancelled session can show
  the next session as theirs, exactly as §26.20.
- It cannot be corrected by the page alone the way this was: the server gives a live-delivery
  registration **no room answer** (no phase, no session), so the page has nothing authoritative to go
  on. A correction needs the server to answer for live-delivery registrations too. That is new scope.
- Consequence today: presentation only as far as seats and records go (no seat or registration is
  created for the other session). The join link on a live-delivery page is the **event's** one link, not
  a session's, so the wrong screen gives no access the registrant did not already have. The server-side
  protections of §26.21 (no attendance, no seat return on a cancelled session) apply to prerecorded
  webinars only.
- What was done here: nothing, deliberately. A live-delivery room behaves exactly as before this work
  (tests pin that, including the fallback itself, so that changing it is a decision). The one visible
  difference on the server: a live-delivery page asking with a bad credential now gets `unavailable`
  like everybody else, which its room ignores. **Awaiting the author's decision** whether to correct it.

**6. Results.**

- `tests/test_webinar_cancelled_link.py`: 85 tests (39 subtests), all passing: the server's answers, the
  next session (full / cancelled / unpublished / other mode / none / unreadable), the sweep, and the
  emitted room script run in node against every kind of non-answer. Older tests that pinned the bare
  answer or the old script lines were retargeted, not weakened (`test_webinar_room_state.py`,
  `test_webinar_attendance.py`, `test_registration_on_the_other_modes_page.py`, `test_event_pages.py`).
- Full suite: **12,178 passed**, 3 skipped (known), 1 deselected (known).
- CloudFormation, measured (`capacity_report.py --local`): app stack 325 resources, **+0 resources**,
  +85 bytes (the estimator's standing difference from the deployed template; no template is touched);
  data stack **+0 bytes, +0 resources**. Both NORMAL.
- Overhead: unchanged while waiting (one small request a minute per open, visible waiting room). While
  the server cannot be reached at a start time: at most 2 requests a minute per open tab. The `next`
  lookup runs only in a cancelled answer (at most 8 seat reads), and the room stops asking once it has it.

**Limitations.** (a) Pages already published keep their old script until re-rendered (unchanged, P7
release step). (b) An old page asking a new server: a bad credential now receives `unavailable`, which
the old script ignores. (c) Live-delivery, as in 5.

**Proposed DEV deployment and acceptance** (each needs the author's authorization): as §26.21 (app
only, no dashboard, no template change; then the fixture re-render, separately authorized), plus: with
the waiting room open through a start time and the network cut in the browser's developer tools, the
"Connecting to your webinar…" screen appears and the session opens by itself when the network returns.

**Status.** Built and committed locally on top of `a0e89153`. Not deployed, not pushed. No DEV record
written, no fixture re-rendered. P5 and P6 open; P7 not started; nothing in production.

### 26.23 §26.21 + §26.22 DEPLOYED to DEV, app only (2026-12-20). Published pages NOT re-rendered

**Authorized by the author:** deploy commits `a0e89153` and `4dbe5165` to DEV, app only. All six
corrections of §26.22 accepted at the implementation level. No dashboard deploy, no template change, no
fixture re-render, no manual change to DEV records, nothing in production.

**Deployed** with `./deploy/deploy.sh dev`, 3:25 AM MST (10:25 UTC).

1. **CloudFormation.** `jb-stripe-link-stack-dev` UPDATE_COMPLETE. Measured from the changeset:
   **645,168 bytes, 325 resources, +0 bytes, +0 resources**, NORMAL. Nothing added or deleted; the
   changeset has the same shape as the previous DEV deploy's (function code, plus the entries SAM
   re-lists on every deploy). Data stack untouched (last updated 8 Dec).
2. **Lambda code.** New code on 79 of the 84 DEV functions (they share one package); the leads and
   reminders functions Active, last update Successful. **Proof that the new handler is live:** a request
   with a credential that matches nothing now answers `room.phase = "unavailable"`, and the same
   request to give a seat back still answers bare. Neither reads or writes any record.
3. **Errors.** Since the deploy: 0 Lambda errors and 0 throttles across the account's functions; 0
   error, traceback, access-denied or timeout lines in the leads, reminders and events logs. The first
   reminder sweep on the new code ran at 3:39:49 AM MST without error.
4. **Fixtures**, read before and after and compared: **identical.** 17 events, same digest. Disposable
   Webinar: revision 15, 2 session records, 2 registrations. Masterclass: revision 43, 3 session
   records, registrations and performance totals unchanged.
5. **The cancelled 4:00 AM registration**: unchanged since 2:18:04 AM (status new, no attendance, only
   the cancellation mark). Its session record: cancelled, **seat count 1**, cancellation notice sent, 1
   recipient, 1 attempt, 0 missed. No reminder slot.
6. **Other sessions**: no registration, attendance or reminder record appeared anywhere. The 5:00 AM
   session still has no record.
7. **Published pages**: all 123 objects in the DEV pages bucket have the same content fingerprint and
   modification time as before the deploy (newest: 2:24:57 AM MST, an hour before it). **Nothing was
   re-rendered**, so every published page still carries the old room script: the Disposable Webinar's
   cancelled link still shows the wrong screen until its page is re-rendered.

**Live-delivery (the author's decision on §26.22-5):** kept in TODO. To be corrected before production
release, as a separate, explicitly authorized correction after the automated-webinar acceptance tests,
reusing the same cancellation panel and session-status contract. Not started.

**Status.** Deployed to DEV. Waiting for the author's separate authorization to re-render the
Disposable Webinar's page. P5 and P6 open; P7 not started; nothing in production.

### 26.24 The Disposable Webinar's published page RE-RENDERED on DEV (2026-12-20). No other page

**Authorized by the author:** re-render only the Disposable Webinar's published page on DEV, with the
existing mechanism, keeping its URL and TEST mode, without unpublishing or republishing.

**How.** The product's own narrow request (`event_pages.request_republish`, the one the Events screen
and the horizon sweep use): one timestamp, `republish_requested_at`, set on the page only while it is
still published. The page document is not put back; the publish stream renders it as stored. Asked for
one page only: `page_LW7B6Wse3Gk` (`/published/0cSd7tVwevI`), the only page showing the event (published,
TEST; no draft, no live-mode page). Requested 3:51:02 AM MST.

**Rendering completed, not merely accepted:** the page's stored HTML changed 6 seconds later (3:51:08
AM MST, new content fingerprint), and the public URL serves that exact file (byte-identical, HTTP 200).

1. **The published HTML carries the corrected room script**, stored and served alike: the `cancelled`,
   `unavailable` and `connecting` panels, "Connecting to your webinar…", the server's `next` in use, the
   miss counter in place of the removed three-answer rule (no trace of the old one). The cancelled 4:00
   AM session is not in the page's list, and the 5:00 AM one is: the exact condition of the defect.
2. **The cancelled 4:00 AM session and its registration: intact.** Session record cancelled, seat count
   1, cancellation notice sent to 1 recipient; registration unchanged since 2:18:04 AM, no attendance.
3. **Still published**, same URL, TEST mode. `published_at`, `updated_at` and revision of the page
   unchanged; only the request timestamp moved. The event is still revision 15.
4. **Nothing else changed.** Of the 123 objects in the DEV pages bucket, 2 changed: this page and its
   own thank-you page (one render writes both). The other 121, the Masterclass's included, are
   identical. The fixture snapshot (17 events, both fixtures' session records, registrations and totals)
   is identical to the one taken after the deploy. No record on the 5:00 AM session.
5. **No errors.** No error, traceback, access-denied or timeout line in any DEV function's log since
   the request.

**Browser acceptance, for the author** (nothing below has been done):

1. Open the original 4:00 AM confirmation link: "This session has been cancelled", the webinar title,
   the 4:00 AM date and time, the next available session, "Choose another session"; no countdown, Join
   webinar, Add to my calendar or cancel-my-seat.
2. "Choose another session" opens the registration page with nothing reserved; the old link still
   reads cancelled when opened again.
3. On another session of this webinar: register, keep the waiting room open, cancel the session from
   the management screen: the open tab changes to cancelled within a minute, untouched.
4. With a waiting room open through its start time and the network cut in the browser's developer
   tools: "Connecting to your webinar…", never an empty room; the session opens by itself when the
   network returns.

**Status.** Deployed and re-rendered on DEV. Waiting at the browser acceptance gate. P5 and P6 open;
P7 not started; live-delivery not started; nothing in production.

### 26.25 The cancelled-link correction ACCEPTED by the author in the browser and reconciled. COMPLETE for automated webinars (2026-12-20)

**Browser acceptance, by the author, on DEV (Disposable Webinar, TEST mode). All four passed.**

- **9A, the original cancelled link.** The 4:00 AM confirmation link shows the cancellation panel with
  the original date and time; the next available session read 5:00 AM; no countdown, Join webinar,
  calendar or seat-return control.
- **9B, back to registration.** "Choose another session" opens the registration page: the cancelled
  session is not offered, every session shows 10 seats, the form is empty. The original link still
  reads cancelled when opened again.
- **9C, cancellation noticed by an open tab.** Registered for 6:00 AM with the same address; the
  waiting room showed 6:00 AM; cancelling that session from the management screen changed the open tab
  to the cancellation panel with no refresh, still naming 6:00 AM, next session 5:00 AM. The dashboard
  kept one registration on each cancelled session.
- **9D, network cut and recovery.** Registered for 5:00 AM. 4:59:09 AM offline, countdown continued;
  5:00:12 AM "Connecting to your webinar…" with the reassurance and retry text; 5:01:27 AM back online,
  202 answers resumed, media loaded, playback began. No refresh, no false cancellation, no unavailable
  state, no empty room.

**Read-only reconciliation on DEV, 5:11 AM MST** (after the sweep that followed the 6:00 AM session's
reminder deadline). Nothing was written.

1. **The cancelled sessions keep their history.** 4:00 AM: cancelled 2:22:24 AM, seat count 1, one
   registration (made 2:18:04 AM, never touched since). 6:00 AM: cancelled 4:11:13 AM, seat count 1, one
   registration (made 4:08:05 AM, never touched since). Neither has attendance.
2. **5:00 AM has exactly one registration**, made 4:14:29 AM through the registration page (its own
   confirmation sent at that second, its own credential), seat count 1. It was created three minutes
   after the 6:00 AM cancellation, by an explicit registration: nothing moved to it.
3. **Attendance belongs to 5:00 AM only.** First seen 5:01:32 AM, last seen 5:03:42 AM, 130 seconds
   watched; "attended" counted once on the 5:00 AM session. The two cancelled registrations have no
   attendance and no stage. (The 2:00 AM session's own earlier attendance is a different registration
   and is unchanged.)
4. **No duplicates, no transfers, no inflation.** 4 registrations in all, one per session (2:00, 4:00,
   5:00, 6:00 AM), no address twice on one session; the address used in the tests holds three, one on
   each session it registered for. Each of the four sessions has seat count 1. Dashboard: registered 4,
   attended 2 (2:00 and 5:00 AM), 0 purchases, 0 buyers. The event is at revision 16 (15 + the 6:00 AM
   cancellation).
5. **6:00 AM notification and reminders.** Cancellation notice: sent 4:11:13 AM, 1 recipient, 1
   attempt, 0 missed, and marked on the registration. *Before* the cancellation: the 24-hour slot was
   settled at 4:09:42 AM with **0 recipients** (the session was less than a day away), so no reminder
   email went to anybody. *After* the cancellation: **none.** The one-hour reminder fell due at 5:00 AM;
   the sweeps of 5:09:49 AM and before wrote no slot for it. The registration carries only the
   cancellation mark. (For completeness: the 5:00 AM session's one-hour slot was settled at 4:24:42 AM
   with 0 recipients; its only registrant had registered ten minutes earlier, inside the hour. Reading,
   not verified: a registration made after a reminder's time is not sent that reminder.)
6. **Playback position: consistent with the schedule; the exact position at reconnection cannot be
   established.** The server keeps only the furthest position and the last time seen, not a position
   per request. Two reads: position 191 s at 5:03:13 AM (193 s after the start) and 220 s at 5:03:42 AM
   (222 s after). So the recording was playing about 2 seconds behind the clock, i.e. it joined the
   session where it stood and did not start from the beginning at 5:01:27 AM. What it showed in the
   first seconds after reconnecting is the author's observation, not in the records.
7. **Backend health.** Since the re-render (3:51 AM): 530 Lambda invocations, **0 errors, 0
   throttles**; API **0 server errors**; no error, traceback, access-denied or timeout line in any DEV
   function's log; no registrant request refused. **The network cut was the browser's:** the leads
   function received no request in the 4:59 and 5:00 AM minutes and four in 5:01 AM, matching the
   offline window exactly; nothing failed on the server. *Not attributed:* 10 client-error (4xx)
   responses out of 430 API requests, nine of them between 4:45 and 4:55 AM. There are no API access
   logs to say which requests; the registrant endpoint answers 202 and logged one clean request in that
   window, so they are not it. Most requests then were the dashboard's.
8. **Masterclass and everything else.** Masterclass: revision 43, its three session records,
   registrations and totals identical to the snapshot taken before the deploy. 17 events. In the pages
   bucket only the Disposable Webinar's own page (and its thank-you page) changed since §26.24:
   re-rendered by the product itself at 4:24:55 AM during the tests. The other 121 objects are identical.

**Result: reconciliation passes. The cancelled-link correction (§26.20–§26.25) is COMPLETE for
automated (prerecorded) webinars on DEV.**

**Still open, and not part of this:** re-rendering every published webinar page at release (P7 release
step; the Masterclass's page still has the old script); the live-delivery correction (§26.22-5; before
production release, separately authorized, same panel and session-status contract).

**Status.** P5 and P6 open pending their remaining acceptance requirements. P7 not started.
Live-delivery correction not started. Nothing in production.

### 26.26 The cancelled-link correction formally ACCEPTED as complete on DEV (author, 2026-12-20)

**The author's acceptance.** The automated webinar cancellation correction is formally accepted as
complete on DEV: all four browser tests (9A–9D) and the read-only reconciliation of §26.25.

- The playback telemetry is accepted as sufficient evidence of synchronized recovery, with the recorded
  limitation that the exact position at reconnection cannot be established.
- The 10 unattributed 4xx responses are **not an acceptance blocker**. The missing API access logging is
  recorded in `plans/TODO.md` for separate consideration. No logging enabled, no infrastructure changed.

**Release requirements retained by the author:**

1. Live-delivery cancellation behaviour corrected before production release, under separate
   authorization (§26.22-5; same panel, same session-status contract).
2. Every applicable published webinar page re-rendered during the release process.
3. The Masterclass and Disposable Webinar fixtures preserved as acceptance evidence.

**Status.** Nothing was built, deployed or written for this section. P5 and P6 open; P7 not started;
nothing in production.

### 26.27 The remaining P5 and P6 acceptance requirements, reconciled against earlier evidence (2026-12-20)

**Read-only.** Nothing built, deployed or written to DEV. The author reconciled the list of §25.24 and
§26.16 against what has already been seen; the records below were read to support it.

**Accepted by the author in this round, not to be repeated:**

- **The pulsing "In progress" dot** (§25.21): seen pulsing on the Disposable Webinar with a session in
  progress.
- **The session-cancellation dialogs** (§25.22): seen and used for sessions with and without
  registrations, both "Keep session" and the confirmed cancellation; records and notifications
  reconciled (§26.25).
- **Wizard refinements, in part** (§25.14): the fixed header and footer, and the hours:minutes:seconds
  presentation of a length.
- **The signed-in journey** (§25.10): the Digital Marketing Masterclass was built through the wizard,
  with registration and sales, its landing page, preview, publish, registrations, purchases, digital
  fulfilment and reopening.

**What the Masterclass's own record adds** (the Builder's record of what it made, read today):

| §25.10 action | The record | Result |
|---|---|---|
| Six steps, Create as draft | Builder record complete to step 6; every resource done. Creation publishes nothing (§25.3-8), and this webinar was a draft from 17 December until it was published | **Covered** |
| A product made in the product wizard from step 4 | The after-registration product is recorded as **created** in the Builder; the room product as **selected** (an existing one) | **Covered**, both kinds (§25.3-2) |
| "+ New Site" | The Site is recorded as **selected** (an existing Site), on the Masterclass and on the Disposable Webinar | **Not covered** |
| Cover image crop | Not determinable from the event's record | **Open unless the author recalls it** |
| Preview, Publish, reopen | The author's statement; §25.17, §25.19, §25.20 | **Covered** |

**The acceptance matrix now.**

| # | Requirement | State |
|---|---|---|
| P5-1 | Pulsing dot | **Accepted** |
| P5-2 | Wizard refinements | Header, footer, h:m:s presentation **accepted**. **Open:** the fixed navigation rail; Sunday-first weekdays. The h:m:s *entry* fields: see below |
| P5-3 | Signed-in walkthrough | **Accepted** except **cover image crop** and **"+ New Site"** |
| P5-4 | Draft restoration and R9 | **Open**; criteria below |
| P5-5 | Dialogs | Cancellation **accepted**. **Open:** the deletion dialog |
| P6-1 | Management screen | Analytics, Unpublish refusal, cancellation **accepted**. **Open:** a checklist row opens its step and "Back to overview" returns; Publish from the panel; upcoming and completed sessions in time order; the Locked indicator; test mode visibly marked |
| P6-2 | Readiness lines | **Open**, all three, each with its explanation, fix, destination step, and readiness restored. On the new disposable fixture only |
| P6-3 | Non-webinar events | **Open.** The author approved a disposable ordinary-event smoke test: create, edit, reopen, delete. No existing fixture touched |
| P6-4 | Masterclass under "Earlier sessions" | **Open** until 21 December; read-only pre-check first, then the author's look |
| Closure | P5, then P6 | The author's |

**The h:m:s entry (R3) cannot be produced on demand.** The fields appear only when a recording is in
place and the browser cannot read its length. An uploaded recording, and one imported by link (the
image service copies it), both report their length, so automatic detection supersedes the entry in
every ordinary case. Held by tests. For the author: accept on tests, or supply a file that reports no
duration.

**P5-4, the exact criteria.**

*Draft restoration* (§25.3-3, §25.13.1): a draft saved on leaving a step resumes on that step with what
was entered. The specific case of §25.13.1 (the author's own draft reopening on step 2 with its
recording in the card) is the draft that became the Masterclass. Manual check: in the new webinar, at
step 3 or 4, leave for another screen, reopen it from the Events list with "Continue setup": the same
step, the entries intact.

*R9* (§25.13.1), the correction of a server-side request forgery in the reminders function. Three parts:

1. A recording on Junior Bay's CDN is checked, when a session's terms are frozen, through the bounded
   request (first kilobyte, four seconds, no redirects).
2. **Any other address is never requested**, and the session records no answer for it.
3. Freezing and reminders go on exactly as before, whatever the check says.

It has **no on-screen manifestation**: no screen shows the answer. So a signed-in check is not possible
in the usual sense. What exists and what would be needed:

- Parts 1 and 3, read today: the Masterclass's two sessions frozen by the sweep carry "recording
  reachable: yes" for the CDN recording, and their reminders and sessions ran (§25.19). (A session first
  frozen by a registrant's visit carries no answer either way; absence alone proves nothing.)
- Part 2 cannot be reached from the dashboard at all: the recording card uploads, or has the image
  service import a link, so a tenant's recording is always on the CDN. Only a direct API call can store
  an outside address. Verifying it on DEV would take a disposable event saved through the API with an
  outside address, a registration, a freeze, and a host whose own log shows that nothing arrived. Held
  today by tests (nine addresses, including metadata, loopback and look-alike hosts, never requested;
  the handler no longer contains the request function).
- **Recommendation:** accept parts 1 and 3 on the DEV records, and part 2 on its tests, with media
  ownership already in the P7 security review (§25.14); or authorize the API fixture. The author's
  decision. Nothing was created.

**Analytics decisions (author, 2026-12-20). Recorded; nothing to be built yet.**

1. **Registration rate: approved in principle**, as registrations ÷ page visits, provided both figures
   have compatible scope: event, mode, page and reporting period. Page visits must be clearly
   distinguished from unique visitors. No new tracking infrastructure. (Known from §26.8: today's page
   figure is all-time and per page, not per session; the proposal must settle that before any rate is
   shown.)
2. **Tax: approved in principle as a separate figure.** The existing sales, refund, tax and net-revenue
   semantics are to be reviewed first and the exact presentation proposed. Existing accounting data
   reused.

**Status.** P5 and P6 open. No implementation, deployment, production change, P7 work or live-delivery
correction authorized. The Masterclass and Disposable Webinar fixtures are preserved; one new
disposable webinar will be made by the author through the signed-in wizard for what remains.

### 26.28 R9 and the h:m:s entry ACCEPTED for P5; the shortened walkthrough approved (author, 2026-12-20)

**R9 is accepted for P5** on the existing DEV records and the automated regression coverage. No
external-address API fixture is to be created at this stage. The author's qualifications:

- The successful CDN recording checks, session freezing and reminder processing are supported by DEV
  records (§26.27).
- The bounded-request constraints and the rejection of outside addresses are accepted on automated
  regression coverage.
- Authenticated manual verification is not applicable: there is no dashboard interface for it.
- **This acceptance does not replace the P7 security review.**

**Retained for the P7 security review: explicit SSRF verification**, covering server-side CDN
restrictions, URL parsing and canonicalization, redirect prevention, bounded request behaviour, and
independence from frontend validation. The review is to judge whether the existing regression coverage
adequately addresses bypass scenarios **before** deciding whether an additional controlled integration
test is needed. (Beside the media-ownership item already there, §25.14.)

**The hours, minutes and seconds fallback entry is accepted** on automated regression coverage.
Automatic duration detection was verified in the signed-in walkthrough.

**The shortened P5/P6 walkthrough of §26.27 is approved.** The author will perform it on one new
disposable webinar. What remains open after this section:

- P5: the fixed navigation rail; Sunday-first weekdays; cover image crop; "+ New Site"; draft
  restoration; the deletion dialog; the author's closure.
- P6: the five management-screen actions; the three readiness lines; the ordinary-event smoke test;
  the Masterclass under "Earlier sessions" (read-only pre-check on 21 December, then the author's
  look); P5 closed first; the author's closure.

**Status.** Decisions recorded; nothing built, deployed or written. Masterclass and Disposable Webinar
fixtures preserved. No implementation, deployment, production change, analytics implementation,
live-delivery correction or P7 execution is authorized. Waiting for the author's signed-in results.

### 26.29 P5 walkthrough: inline Site creation stopped by the plan's Site limit. Investigated read-only; BLOCKER open (2026-12-20)

**Fixture:** "Webinar Acceptance — Final DEV Test" (the author's new draft), DEV, TEST mode. Not touched
by this investigation. Nothing was written anywhere.

**Verified by the author, signed in (acceptance evidence):**

- "+ New Site" opens inside step 5.
- An address already in use is detected; an available address is detected.
- **The plan's limit refuses the creation**, with: "Your plan includes 3 Sites per mode. Archive one you
  are not using, or upgrade to add more." The wizard stays on step 5 with steps 1–4 still complete.
- Confirmed from the records: the refusal left nothing behind. No Site was created and the address
  `webinar-acceptance-dev-test` is not reserved (the limit is checked before the address is claimed).

**Still UNVERIFIED (the blocker):** a *successful* inline Site creation, and the new Site being attached
to the webinar automatically.

**Findings.**

1. **Plan, entitlement, usage.** The tenant has no subscription: billing status `trial`, tier `free`, no
   Stripe customer or subscription, and **no Site allowance stored**. The limit of 3 is the code's
   fallback for a tenant that is not lapsed and has no stored number (`DEFAULT_PLAN_SITES`). The
   allowance is one number applied **separately in each mode**. Usage: **TEST 3 of 3** (all active);
   **LIVE 1 of 3** (one active; one archived, which does not count).
2. **The three TEST Sites, all carrying acceptance fixtures:**

   | Site | Created | Pages | Event fixtures on it |
   |---|---|---|---|
   | Quill | 7 Oct | 14 | `ev_5XH1Ufyiron`, `ev_P4imgDev1` (hand-made, published) |
   | Poliaxis Nutrition | 11 Oct | 4 | the three P5 fixtures: `ev_P5gou0gaww`, `ev_P5rq8j8msy`, `ev_P5u4tm3crm` |
   | Tech Mart | 29 Nov | 2 | the Masterclass and the Disposable Webinar |

   None is free to archive.
3. **A tenant-specific increase is supported by the mechanism, but there is no screen for it.** The
   enforcement reads one field on the tenant's profile, `sites`, which the billing webhook normally
   copies from the plan. Storing `sites: 4` there makes the allowance 4 for this tenant only. Neither the
   dashboard nor the Admin Site edits that field for a single tenant (the Admin Site edits plans), so
   applying it is a direct, narrow update of one attribute on the DEV tenant-profile record.
4. **It cannot be isolated to TEST mode.** The one number applies to each mode. LIVE on DEV would also
   allow 4; it holds 1, so nothing there changes unless someone creates LIVE Sites.
5. **Procedure (proposed, NOT applied).** Apply: read and keep the profile; set `sites` to 4 only if the
   field is absent; confirm the allowance resolves to 4 and no Site is locked. Reverse: remove `sites`
   only if it is still 4; confirm the allowance resolves to 3 again.
6. **Restoring 3 with four active TEST Sites locks the newest one**, the disposable Site: it could not
   be edited and its pages could not be re-rendered, though published pages keep serving. The three
   older Sites are unaffected (the oldest stay inside the limit). So the order is: finish the
   walkthrough, delete the disposable webinar, archive or delete the disposable Site, then restore.
   Archiving keeps its address reserved; deleting releases it.
7. **Implications.** Billing, subscription, Stripe: none (no Stripe call; there is no subscription whose
   webhook would overwrite the field). Security: it is a write outside the product's interfaces, by
   hand, on DEV; enforcement itself is not bypassed, it reads the new number. Cross-mode: as in 4. Not
   considered: the billing exemption (unlimited Sites, and it also changes the paywall, AI allowance and
   subscription handling), a test subscription (a Stripe payment), or changing the plan or the code
   default (every tenant).

**Alternatives.** Accept successful inline creation on its automated coverage and the refusal seen
today; or defer it to a tenant with a free slot. The author's decision.

**Separate finding, not corrected: the "Copy to Live" wording is hardcoded.** The address check says
"You already use this address on another Site of yours — use Copy to Live to bring it here." whenever
the address belongs to the same tenant, whatever the mode (`handlers/sites.py`, `check_subdomain`). In
TEST mode it is wrong in both cases it covers: if the address is the tenant's LIVE Site's, the action is
"Copy to Test", started from Live; if it belongs to another of the tenant's Sites in the same mode,
there is nothing to copy and the address is simply in use. The dashboard's own copy button already
names the right direction. Recorded in `plans/TODO.md`.

**Observation.** This tenant's status is `trial` with no end date and resolves to the paid fallback of 3
Sites. Not investigated further; outside this task.

**Status.** Blocker open, waiting for the author's decision. P5 and P6 open; P7 not started; nothing
in production.

### 26.30 TEMPORARY: the DEV tenant's Site allowance raised from 3 to 4. MUST BE ROLLED BACK (2026-12-20)

**Authorized by the author**, for the inline Site creation test of §26.29, accepting that the number
applies to both TEST and LIVE on DEV. One record written; no code, no deployment.

**What was done.**

1. The original tenant profile was read and kept (20 attributes, no `sites` field; a local copy outside
   the repository, not committed: it holds personal details).
2. `sites` was set to 4 with one narrow update, conditional on the profile existing and the field being
   absent. The DEV table was confirmed by name before the write.
3. Verified, reading back:
   - The effective allowance resolves to **4** (through the same function the Sites gates use).
   - **The only attribute that differs is `sites`.** The other 20 are identical to the copy.
   - All Sites as before, compared whole: TEST 3 Sites, 3 counted, all active, none locked; LIVE 2
     Sites, 1 counted (1 active, 1 archived), none locked.
4. Nothing else was written: no other profile field, no subscription or billing record, no Stripe call,
   no Site, page, event or registration.

Not done, deliberately: the Sites list was not requested through the deployed API to confirm it, because
loading that list can itself refresh and save a Site's indexing state.

**The author creates the Site, signed in, through the Webinar Builder.** Not created on the author's
behalf.

**MANDATORY ROLLBACK, in this order, only on the author's explicit authorization:**

1. Delete the disposable webinar ("Webinar Acceptance — Final DEV Test").
2. Archive or delete the disposable Site, after checking what depends on it.
3. Remove `sites` from the profile, only if it is still 4.
4. Verify the allowance resolves to 3, no Site is locked, the profile equals the kept copy, and the
   Masterclass, Disposable Webinar and other fixtures are unaffected.

If step 3 were done before step 2, the newest Site (the disposable one) would be locked. Until the
rollback, this tenant may hold 4 Sites per mode on DEV.

**Status.** Adjustment in place, rollback owed. The "Copy to Live" wording stays a separate TODO and
does not block the test. P5 and P6 open; P7 not started; nothing in production.

### 26.31 P6 walkthrough finding: no way back to the overview from a step. Corrected, DEPLOYED to DEV dashboard only (2026-12-20)

**The finding (author, signed in, P6 walkthrough).** "Edit" beside Registration on the management
overview opened step 3 with every saved setting intact, which is right. There was no "Back to overview":
that button existed on the Review step only, so looking at one step meant walking through the rest.

**What was built** (commit `ece8aa2b`; dashboard only, no server, schema or template change).

- **"Back to overview" on all six steps** of a webinar that has an overview (one that has been created).
  Never on a webinar still being created, where there is no overview. Footer as the author drew it:
  Back to overview on the left; Back, Save & close and Continue on the right. The fixed header and
  footer are untouched; the button is in the footer, not in what scrolls.
- **Nothing changed: it returns at once**, asks nothing, writes nothing.
- **Something changed: the tenant is asked**, in the application's existing dialog: "Save your changes?"
  with **Save and return**, **Discard changes** and **Keep editing**. A click outside the dialog is Keep
  editing. Nothing is saved or discarded without an answer.
  - *Save and return* is the Review step's own "Save changes" (the same requests in the same order,
    held by a test), behind every step's own rule. Then the overview is read again: the documents, the
    readiness checklist, and the sessions and figures (the overview is mounted afresh).
  - *Discard changes* writes nothing and shows what is stored.
  - *Keep editing* leaves the step as it is.
- **A save that does not happen leaves the tenant on the step they were on**, with what they typed and
  the reason: a step that still needs something (the wizard moves to that step and says what), a
  published page that would have to change (the platform's existing rule and sentence: unpublish first;
  nothing was saved), a failed request, a webinar changed in another tab.
- **Back, Continue and Save & close are unchanged**, line for line.

**How "changed" is decided.** What the steps held when they were entered from the overview is compared
with what they hold now, **and** the tenant must have clicked or typed in a step since. Both, because a
step can change something by itself as it loads (a recording's length is read from the file), and nobody
should be asked whether to save what they did not do. A save or a reload resets it.

**Reused, nothing new.** The existing `ConfirmDialog` was extended with an optional third button
(`otherLabel`), and `createAsk` with a third answer; every existing two-button question is exactly as
before (tested). No new modal, no browser dialog. The words of the question are the composable's.
The logic is `composables/webinarBuilder.js` (`returnToOverview`, `hasUnsavedEdits`, `discardEdits`).

**Two things to know.**

1. *Continue saves as it goes*, as it always has. If the tenant pressed Continue on an earlier step and
   then chooses Discard changes, what Continue stored stays stored, and the screen shows that, not the
   older value. Discard removes what was never saved.
2. *A published webinar*: a change that has to reach the page (the button's text, for example) is
   refused by Save and return exactly as the Review step refuses it. Changes that do not touch the page
   are saved.

**Tests.** `tests/test_webinar_back_to_overview.py`, 36 tests, the composable run in Node against the
stand-in endpoints: all six steps clean and changed; each of the three answers on each step; what was
saved is what a reload reads; nothing made twice; a step's rule, a published page, a failed request at
three points with a second try, a stale tab; a webinar still being created on every step; the third
answer on the dialog and every other question unchanged; the footer, the fixed layout, and Back,
Continue and Save & close unchanged. Two existing pins retargeted, not weakened. Full suite: **12,211
passed**, 3 skipped, 1 deselected (both known). `eslint` 0 errors, 73 warnings (the ceiling). Build passes.

**CloudFormation.** No template touched. Measured: app stack 325 resources, **+0 resources**, +85 bytes
(the estimator's standing difference); data stack **+0, +0**. Both NORMAL. Nothing was deployed to either.

**Deployed** with `./deploy/deploy-dashboard.sh dev`: DASHBOARD DEPLOY OK; invalidation
`I3000JPIRYTN9A487WL61YER5E` Completed; the served bundle (`index-D34OlGZZ.js`) carries the question,
its three answers and the button, and no browser `confirm`.

**Verified after it.**

- Both stacks: same status and update time as before. Every DEV function: same code hash. The backend
  was not touched.
- Masterclass: revision 43, 3 session records with the **same content digest as before this morning's
  first deployment**, 5 registrations. Disposable Webinar: revision 16, its four sessions and four
  registrations as reconciled in §26.25.
- 18 events: the 17 of this morning and the author's "Webinar Acceptance — Final DEV Test".
- The temporary allowance is in place: 4, with **4 TEST Sites, all active, none locked** (the author's
  new Site among them); LIVE unchanged.

**An honest correction to my own evidence.** My working folder for DEV checks was emptied by a routine
cleanup while this deployment ran. Two consequences. (a) The before-and-after fixture comparison I had
set up compared two empty files; I discarded it and re-read the fixtures instead, comparing the
Masterclass with the digest recorded this morning. A dashboard deployment cannot write to a table in any
case. (b) **The copy of the original tenant profile kept for §26.30 is lost.** It was verified at the
time that `sites` was the only attribute that differed. The profile has been captured again (21
attributes: the original 20 plus `sites`), into a private folder outside the repository that is not
cleaned. The rollback will be verified against that: `sites` removed, the other 20 identical.

**Not verified by me:** anything on screen. For the author, signed in, on "Webinar Acceptance — Final
DEV Test": Edit beside Registration, then Back to overview with nothing changed; change the button
text, Back to overview, and each of the three answers in turn.

**Status.** Deployed to DEV, dashboard only. The author's fixture, its new Site and the four-Site
allowance are untouched. P5 and P6 open; P7 not started; nothing in production.

### 26.32 "Back to overview" ACCEPTED by the author, signed in; read-only reconciliation (2026-12-20)

**The author's result on DEV, commit `ece8aa2b`,** on "Webinar Acceptance — Final DEV Test":

- The button's placement and visibility on the Registration step.
- Returning with nothing changed shows no dialog.
- Keep editing keeps the unsaved change.
- Discard changes returns to the overview with the stored values.
- Save and return stores the changed registration button text; reopening Registration shows it.
- The landing page's preview shows "Claim my free webinar seat."

Seen on the Registration step; the other five steps rest on the automated tests of §26.31.

**Read-only reconciliation** of `ev_gbSQTcQ45Jq`. Nothing was written.

| Asked | Found |
|---|---|
| Still a draft, in TEST mode | Event status `draft` (revision 27). Its page `draft`, never published. Offer, page and registration product exist in TEST only; nothing of it in LIVE. No session record and no registration |
| The button text is stored | "Claim my free webinar seat" on the registration offer and on the page's own button |
| No duplicates from saving | Exactly **one** registration product for this event, **one** offer, **one** page, **one** route (on the Site "Webinar Acceptance Test"). The Builder's record names those same ids, each complete, with no unfinished run. No other product, offer or page carries the webinar's name |
| Unrelated settings unchanged by the save | Length 19:32 (1,172 s), hourly 8 AM to 11 PM America/Denver, late join 5 minutes, 10 seats, 3 sessions shown, no room offer, after-registration product still the one chosen. (Read as they are now; there was no earlier copy of this fixture to compare with.) |
| Existing fixtures | Masterclass, Disposable Webinar and the cancelled 4:00 AM session: identical to the snapshot taken after the dashboard deployment (both files checked to be non-empty). Revisions: Masterclass 43, Disposable 16, `ev_P5rq8j8msy` 17, `ev_P5u4tm3crm` 11. 18 events |
| The temporary allowance | Still 4; four TEST Sites, all active. Not rolled back |

**Two things the records show, for the cleanup later.**

1. **The after-registration product of this webinar is the Masterclass's** (`local_jVA69ZKCroi`, chosen
   as an existing product). Deleting the disposable webinar must keep it. The Builder's deletion keeps
   anything it did not make or that something else uses (§25.3-12); to be confirmed in the deletion
   dialog's "kept" list before confirming.
2. **A Site made with "+ New Site" is recorded as "selected", like an existing one.** So the Builder's
   record cannot tell the two apart, and my reading in §26.27 (that the Masterclass's "selected" Site
   showed "+ New Site" had not been used) was not a sound inference. For this webinar the Site itself is
   the evidence: "Webinar Acceptance Test", created 6:15 AM today at the address the author chose, with
   this webinar's page as its one route.

**Result.** "Back to overview" is **accepted**. **P5 and P6 remain open.**

**What remains** (accepted items of §26.27, §26.28 and this section are not repeated):

- **P5:** the fixed navigation rail; Sunday-first weekdays; cover image crop; inline Site creation and
  its automatic association (the records above support both; the author's word closes it); draft
  restoration; the deletion dialog; the author's closure.
- **P6:** Publish from the panel; upcoming and completed sessions in time order; the Locked indicator;
  test mode visibly marked; the three readiness lines (explanation, fix, destination step, readiness
  restored); the ordinary-event smoke test; the Masterclass under "Earlier sessions" (read-only
  pre-check on 21 December, then the author's look); P5 closed first; the author's closure.
- **Owed afterwards, on authorization:** the cleanup and allowance rollback of §26.30.

**Status.** Nothing published, deployed or rolled back. P7 not started; nothing in production.

### 26.33 P5 acceptance finding: the cover image cannot be re-cropped. INVESTIGATED, read-only; NOT corrected (2026-12-20)

**Reported by the author, signed in.** Crop on an existing webinar's cover says "This image was added before
cropping existed, so it cannot be cropped."; after re-uploading, "Use this photo" appears to do nothing; the
error sits behind the cropping dialog.

**What the records show (read-only: function logs, the image bucket listing, the registration products).**

- Two crop requests reached DEV today and BOTH succeeded: 5:49:49–5:50:03 AM MST (Sales-step image,
  1600×1600) and 5:57:06–5:57:18 AM MST (this webinar's cover, 1600×1200, i.e. 4:3). The second is the image
  stored on the registration product. No upload or crop request reached DEV after 5:57:18 AM.
- No 16:9 crop request was ever received. Any later attempt failed in the browser, before a request.
- Each crop took 12–15 s (cold start, three formats incl. AVIF). The first took 14.9 s at the proxy, whose
  upstream timeout is 15 s (`handlers/upload.py call_image_service`).
- None of the three webinar registration products (this draft, Masterclass, Disposable) carries
  `image_assets` or `image_crops`. Their originals still exist in the image bucket.

**Root cause: both. The shared field has the defects; the wizard never gives it what it needs.**

1. *Wizard integration (the stated error).* `StepDetails.vue` mounts `ImageUploadField` with `bake` but
   without `:crop` or `@update:crop`, and the wizard's answers hold only `cover_image` and `cover_dims`.
   `registrationProductForm` writes neither `image_assets` nor `image_crops`. The image id therefore lives
   only in the field's local `asset` ref and dies when the step unmounts: changing step, Back to overview,
   or reopening. After that every crop throws in `cropImage` before any request. The message is wrong for
   this case: the image was not "added before cropping existed", its id was never kept. `StepSales.vue` has
   the same loss (its `crop` is a local ref).
2. *Shared field, `ImageUploadField.vue`.* (a) The error is a `<p class="field-error">` in the field, behind
   the cropper, and the cropper stays open, which reads as "nothing happened". (b) The Crop button shows
   whenever there is an image, with no check that it can be cropped (the product form has `canCrop`).
   (c) The error is cleared only by a new upload or a new apply, never on opening or cancelling the cropper.
   (d) With no `crop` bound and `ratios[0] === "original"`, `previewRatio` falls back to 1, so the thumbnail
   stays a centre-cut square whatever was chosen: a successful 4:3 or 16:9 crop looks unchanged.
   (e) A new upload emits `update:crop null`, so a parent that does persist the crop loses the image id
   unless a crop is then applied.
3. *Toasts would not help today.* `.toast-host` is `z-index: 1000`; the cropper backdrop is 1200.

**Answers to the questions asked.**

- Original missing? No. The original file exists; only the id that names it was not stored.
- Do new crops keep the original reference? Not in the Webinar Builder (Details or Sales). Yes in Products,
  Services, the Offers after-registration image and the landing builder, which persist it.
- Cumulative degradation? None when the id is known: the service always reads `original.*` for the id
  (`image-processing/src/onDemandResize.js`). Separate from that, one enlargement happens per crop: the
  output box is always 1600 on the long edge and the service resizes with `withoutEnlargement: false`; this
  cover's original is 1254×1254, so its 4:3 crop was enlarged about 28%.

**Proposed correction (not built).**

- *Shared field:* an `error` prop on `ImageCropper.vue` rendered inside the dialog; the field passes its crop
  and upload failures to it and to the existing toast store; toast layer raised above dialogs; error cleared
  on open, cancel, retry and success; Crop offered only when a source id is known, otherwise a note:
  "The original of this image is not available, so it cannot be cropped again. Upload it again to crop it.";
  in bake mode a new upload emits the asset identity (`image_id`, `original_url`) instead of `null`; the
  thumbnail takes its shape from the crop. A failed or cancelled crop changes nothing stored.
- *Wizard:* `cover_crop` in the answers, bound to the field; `registrationProductForm` writes the product's
  existing `image_assets` / `image_crops` maps (the Products shape, no new fields); `answersFromDocuments`
  reads them back. Same for the Sales-step image, stored where the Offers screen already stores
  `after_registration.image_crop`.
- *Existing images without an id:* recover the id from the stored CDN URL in one shared helper, since the
  original is still held. Depends on the id being the URL's path segment: to be verified before relying on it.
- *Open decision for the author:* cancelling the cropper after a NEW upload. Today the new image is kept
  uncropped. Alternative: nothing is stored until "Use this photo".

**Regression coverage proposed.** Harness tests: a cover uploaded, cropped, saved and reopened can be cropped
again with the same image id and original; step change keeps the id; registration product carries both maps;
a legacy cover recovers its id or shows the accurate note. Source pins: error rendered inside the cropper,
toast raised on crop and upload failure, toast layer above the cropper, error cleared on open/cancel/success,
Crop gated, failed crop emits nothing. Existing crop tests stay as they are.

**CloudFormation impact.** None expected: dashboard files only, +0 bytes, +0 resources on both stacks; to be
measured with `scripts/capacity_report.py --local` and `--stack data` when built.

**Adjacent findings, NOT in the proposed scope.** The 15 s proxy timeout against 12–15 s crops (a slightly
larger image fails with the file still being written); enlargement of small originals.

**Status.** Nothing changed on DEV; no code changed. Fixtures untouched. P5 and P6 open.

### 26.34 Cover image re-crop: CORRECTED locally in the shared field. NOT deployed (2026-12-20)

Authorized by the author: build locally; nothing stored until "Use this photo"; verify the URL-to-id
assumption first; no new image primitive. Commit `876eee01`.

**A correction to §26.33.** It said Products and the Offers screen "persist" the crop record and proposed
writing the product's "existing" `image_assets` / `image_crops` maps. Wrong: those maps exist only in the
dashboard's form state. `Product.schema.json` has no such fields and refuses unknown ones, and the Offers
screen reloads `image_crop: null`. Storing them would have been a data-model change. It was not needed.

**The assumption, verified.** The image service files everything for one upload under a folder named after
the upload's id, and its read-only status endpoint confirmed that for all three webinar covers
(`baseKey: products/<id>/`, status complete, original present) and answered 404 for an id that does not
exist. So the id is in every stored image URL, including a baked crop's own URL.

**What was built.**

- `dashboard/src/utils/imageAsset.js` (new, no imports): the id from a URL (our hosts and the service's own
  file names only), and the service's answer checked against the URL's folder before it is believed.
- `dashboard/src/composables/imageField.js` (new): what the shared field does. Nothing is emitted until
  "Use this photo", for a new upload as for a re-crop, in both baked and placement modes. A crop always
  names the original's id. An id is trusted only for the URL it was learned for. Failures set one message
  and raise one toast; opening, retrying, cancelling and succeeding withdraw it. "Could not ask" is not
  reported as "the original is gone".
- `ImageUploadField.vue` draws that: Crop only when there is something to crop from, otherwise a note;
  the message inside the cropper while it is open; a baked image shown in its own shape, not a square cut.
- `ImageCropper.vue`: an `error` prop rendered inside the dialog.
- `ToastHost.vue`: above every dialog (it was below the cropper and the icon picker).
- `api/uploads.js`: `uploadedImageId`, `recoverImageAsset` (404 is "none", any other failure throws); the
  untrue "added before cropping existed" message is gone.
- `StepDetails.vue`: the cover's crop bound for the life of the step, as the Sales step already did.
  The builder has no cropping code of its own. Nothing new is stored on any document.

**Scope.** Every screen using `ImageUploadField` gets the correction (webinar Details and Sales, Services,
Offers, landing builder, store avatar). `MediaListField` / the product wizard open the cropper themselves
and keep their own `canCrop`; giving them the same recovery is a follow-up, not done here.

**Checks.** `tests/test_image_field_flow.py` (new, 40 tests, logic run in Node by
`tests/image_field_harness.mjs`); three pins in `tests/test_cropper_busy_state.py` retargeted to where the
busy flag now lives, with one added. Full suite 12,252 passed, 3 skipped, 1 deselected. Lint 0 errors,
73 warnings. Dashboard builds. Capacity: app +85 B estimate (the standing difference), +0 resources; data
+0 / +0.

**Not done.** Not deployed. Not seen in a browser. The 15-second proxy timeout against 12-15 second crops
and the enlargement of small originals (§26.33) are untouched.

### 26.35 Playback falls behind the session after buffering. REPRODUCED in Chrome; correction PROPOSED, not built (2026-12-20)

The author's direction: a functional correctness defect of this plan, not a `VIDEO_TRANSCODE.md` matter.

**Cause (code).** The player script (`runtime/html.py`, "AUTO-WEBINAR PLAYBACK") seats the video at the
session position on `loadedmetadata` and on `play`, and its one-second timer only restarts a PAUSED
player. A stall does not pause a video, and nothing listens for `waiting` / `playing` or compares the
playhead with the clock. So a viewer resumes where they stalled and stays late by every stall added up.
At the scheduled end the clock stops the player, wherever it is.

**Reproduction.** Real Chrome (headless), the page's own player script extracted verbatim from `html.py`,
a local 7-minute test video at 2.7 Mbps (the DEV recording's bitrate, index at the end like it), joined
60 s late into a 4-minute session. Chrome's DevTools throttle did not slow the media element's requests in
this setup, so the limit was applied at the local server. Nothing on DEV was touched. Harness and samples:
the private `dev-tooling/playback` folder.

| Connection | Player today | Prototype of the proposal |
|---|---|---|
| 1.2 Mbps for 90 s, then normal | 28.5 s behind, and still 28.5 s behind 70 s after recovery; stopped 28.3 s before the end | at most 16 s behind; back within 1 s ten seconds after recovery; stopped 0.1 s before the end |
| 2.0 Mbps for the whole session (too slow for the file) | 56.9 s behind at the end | 3 corrections, 15 / 30 / 60 s apart; 14.3 s behind at the end |
| ... seconds with nothing playable | 52 | 59 |
| Connection dead for 30 s | the 15-25 s already buffered absorbed it; no measurable difference | same |

Late joining works today (seated at 60 s in every run). A first prototype that corrected after 3 quiet
seconds made things worse (its back-off grew on every stall and it never caught up after recovery); the
rule below is the second, measured one. Background-tab behaviour was NOT reproduced: a headless browser
cannot stand in for a real hidden tab.

**Proposed correction, bounded to the player script.**

- Every second while the session is on and the player is playing, compare the playhead with the session
  clock (the same `liveEdge()` the seat uses, server-skew corrected).
- **Tolerance 4 s:** inside it, nothing happens. (The seat's own tolerance is 2 s; a player sits about 1 s
  behind in normal running.)
- **Correct only when the connection is carrying the video:** playable, and no stall for 10 s. Then seek to
  the session position.
- **Ceiling 30 s:** further behind than that, correct even without the 10 quiet seconds.
- **No seek/buffer loops:** at least 15 s between corrections; a stall within 10 s of a correction doubles
  that (once per correction) to at most 120 s; 60 s in step resets it.
- **Returning to the tab** runs the same check at once.
- **Unchanged:** the forward-seek guard, no controls, the clock ending the session, offers and the
  countdown on the server's clock, the replay player (a separate element with its own controls), the
  position beacon, the live-delivery path.

**What it cannot do.** On a connection permanently slower than the recording, a viewer still misses
content: the correction keeps them near the session (and the offer near the pitch) instead of a minute
behind, at the price of the skipped seconds. Only smaller renditions fix that
(`plans/VIDEO_TRANSCODE.md`).

**Acceptance tests proposed.**

- *Automated (new `tests/test_webinar_playback_sync.py`):* the emitted script run in Node against a
  stand-in video element and a controlled clock: nothing inside 4 s; one correction after a stall ends and
  10 quiet seconds pass; none while stalled; the ceiling; the 15 s floor; doubling once per correction, cap
  120; reset after 60 s in step; the tab-return check; no correction while paused, seeking, before the
  start or after the end; the forward-seek guard and replay element untouched; constants named once.
- *Browser, on DEV, after an authorized app deploy and re-render of one disposable published page:* with
  DevTools throttling, (1) slow for 90 s then normal: back in step within about 15 s; (2) slow throughout:
  corrections visibly spaced out, never a loop; (3) join late; (4) hide the tab two minutes, return; (5)
  the offer appears at the pitch; (6) the session ends on time and the replay still behaves as now.

**CloudFormation impact.** None expected: one runtime module, +0 resources. Published pages carry the
script, so existing pages need a re-render to get it (as §26.24).

**Status.** Proposed. No application code changed for this item; nothing deployed.

### 26.36 Cover image re-crop DEPLOYED to the DEV dashboard; playback correction BUILT, not deployed (2026-12-20)

**Cover image re-crop (§26.34).** Authorized: rerun the complete suite, then the DEV dashboard only.

- A first rerun was invalid: files of the playback work below changed while it ran (three failures, two of
  them unrelated tests that pass alone). A run of the committed code in a temporary worktree failed four
  tests only because that worktree had no installed dashboard packages. The run that counts, in the main
  tree with nothing changing: **12,284 passed, 3 skipped, 1 deselected** (it includes the playback work).
- Deployed with `./deploy/deploy-dashboard.sh dev`; invalidation `IB1BRZ4ZU27WF4CVTO39K35SUH` completed.
  The served bundle `index-BcLebKpr.js` carries the new messages and not the old one.
- Unchanged, checked after: the app stack (last update 2026-12-20T10:25 UTC), the image service stack
  (2026-12-02), the Site allowance (4, four TEST Sites active, none locked). No record was written.
- **Stops here for the author's signed-in check.** The product wizard's own cropper stays a TODO.

**Playback synchronization (§26.35).** Authorized: build locally with coverage; thresholds as named
internal constants; no tenant setting. Commit `59400fbd`. Not deployed.

- `runtime/webinar_room.py`: seven `PLAYBACK_*` constants (tolerance 4 s, steady 10 s, ceiling 30 s, gap
  15 s growing to 120 s, relapse 10 s, reset 60 s), each with its reason.
- `runtime/html.py`, the player script: `keepInStep`, run by the existing one-second timer and when the tab
  is shown again. It reads the same server-corrected `liveEdge()` the seat uses, never corrects while
  paused, stalled or seeking, and only ever seeks TO the session position. One change from the proposal:
  the quiet period is counted from when the picture came back (`playing`), not from when it froze.
- Unchanged and pinned: the forward-seek guard, no controls, the clock ending the session, the replay
  element, offers and the countdown (the player script names none of them).
- **Analytics.** `watched_seconds` is the time between reports, not the distance the playhead moved, so a
  skip adds nothing; the room's "really played" counter credits at most 1.5 s a tick and nothing during a
  seek. `furthest_position` does advance past skipped content: it is a position, as it already was for a
  late arrival. All three are pinned.
- `tests/test_webinar_playback_sync.py` (new, 32 tests): the emitted script run in Node against a stand-in
  video and a controlled clock. One older pin in `tests/test_event_pages.py` retargeted to the new timer line.
- Full suite as above. Capacity: app +85 B estimate (the standing difference), +0 resources; data +0 / +0.

**The built script in Chrome** (same local harness as §26.35):

| Connection | Before | Built |
|---|---|---|
| 1.2 Mbps for 90 s, then normal | 28.5 s behind to the end; cut off 28.3 s early | up to 28.3 s behind during the slow spell, in step 6 s after recovery; ends 0.1 s from the end |
| 2.0 Mbps throughout | 56.9 s behind at the end; 52 s with nothing playable | 2 corrections (at 33 s and 139 s); 14.7 s behind at the end; 55 s with nothing playable |

**The trade-off on a persistently slow connection, as observed.** Synchronization improves (about 15 s
behind instead of 57), and the viewer pays for it: each correction skips what they had not yet seen (10
and 33 seconds in that run) and costs a rebuffer, and the total time with nothing playable was slightly
higher (55 s against 52 s). They are kept near the session, the offer and the end; they do not see
everything. Only smaller renditions remove the cause (`plans/VIDEO_TRANSCODE.md`).

**Not done.** No deployment. Published pages carry the script, so they need the app deployed and a
re-render before any browser test. Background-tab recovery is covered in Node only, not in a real browser.

### 26.37 Playback correction on DEV: deployed, one page re-rendered, browser acceptance in Chrome (2026-12-20)

**Deployed.** App to DEV: changeset 645,168 bytes, 325 resources, +0 bytes, +0 resources. Of 123 stored
page objects the deploy changed none. Only the Disposable Webinar page and its thank-you page were then
re-rendered (`page_LW7B6Wse3Gk`); the fixture snapshot before the deploy and after the re-render is
identical. Nothing in production.

**Method.** A visible Chrome with a throwaway profile, two registrants on the same session of the
Disposable Webinar (recording 1,172 s, about 1.05 Mbps), sampled every second. Two sessions:

- **6:00 PM** (`occ_s1797814800`): slow spells applied after the start. Chrome had already buffered the
  whole recording, so nothing fell behind. Accepted by the author as a **partial pass**.
- **7:00 PM** (`occ_s1797818400`): connections slowed before the recording loaded. Viewer A at 1,200 kbps,
  300 kbps from +240 s to +330 s, then 1,500; tab hidden with 150 kbps from +480 s to +600 s. Viewer B at
  800 kbps, slower than the recording, for the whole session.

**Results.**

| Check | Result |
|---|---|
| Session start | Both sessions: room live 2 to 3 s after the start. |
| Late join (reload at +2 min, 6:00 PM) | Seated at the session clock within 2 s. |
| Recovery after a slow spell (A, 7:00 PM) | Fell 9 to 17 s behind four times in the first five minutes; corrected each time (at 33, 86, 147 and 267 s), then within 2.1 s of the clock for the remaining 15 minutes. Ended 0.5 s from the end. |
| Corrections bounded (A and B) | A: 4 corrections, gaps 53, 61 and 120 s. B: 10 in 20 minutes, never closer together than 61 s; the gap grew to 121 to 132 s after repeated relapses, as designed. No loop. |
| Persistently slow (B, 7:00 PM) | As documented in §26.36: it cannot keep up. 322 s stalled, 781 s actually played of 1,172, up to 76 s behind between corrections, 29.7 s behind when the session closed. |
| Hidden tab | 6:00 PM and 7:00 PM: two minutes hidden, playback stayed 2.0 to 2.3 s from the clock. **Recovery from a stall while hidden was not produced in a browser**: the buffer covered the slow spell both times. That case remains covered in Node only. |
| Session end | Both sessions, all four viewers: the room switched to "ended" 1 to 2 s after the end and the player paused, including the viewer who was 29.7 s behind. |
| Offer alignment | **Not observable**: this fixture has no in-session offer. |
| Replay | **Not observable**: this fixture has no replay days. |

**Attendance.** Recorded by the server from the room's beacons, read back from the four records:

| Viewer | Actually played | Stalled | Recorded watched | Recorded furthest position | In the room |
|---|---|---|---|---|---|
| 6:00 PM A | 1,166 s | 2 s | 1,163 | 1,168 | 1,163 s |
| 6:00 PM B | 1,169 s | 2 s | 1,140 | 1,145 | 1,140 s |
| 7:00 PM A | 1,111 s | 45 s | 1,144 | 1,168 | 1,144 s |
| 7:00 PM B | 781 s | 322 s | 1,121 | 1,127 | 1,121 s |

- **A synchronization seek adds nothing.** `watched_seconds` equals the time between the first and last
  beacon in every case and never exceeds it; ten forward jumps (B) added no seconds. Furthest position is
  kept separately and differs from watched in every row.
- **Found, and older than this correction: `watched_seconds` is time in the room, not time played.** It
  counts the seconds between beacons, so it includes buffering. For the slow viewer it says 1,121 where the
  recording advanced for 781. The room already measures seconds actually played (`played`, which never
  counts a jump) and sends it, but the server uses it only for the five-second "attended" threshold. Whether
  analytics should show presence, played time or both is an analytics decision (§26.27), not made here.

**Left on DEV by these runs.** Six test registrations on the Disposable Webinar, all on Amazon's mail
simulator addresses: four on the 6:00 PM session (two from a first launch that failed and never watched)
and two on 7:00 PM. They belong in the cleanup accounting of §26.30.

**Still open.** Offer alignment and replay need a fixture that has them; a stall while the tab is hidden
was not produced in a browser. P5 and P6 remain open. Nothing in production.

### 26.38 Offer, late join, price lock, session end and replay on a separate disposable fixture (DEV, 2026-12-20)

**Fixture.** A second disposable webinar, made for this test and separate from the Disposable Webinar,
which was not touched: event `ev_DISPofferDev1`, registration product `local_DISPofferDev1`, offer
`offer_DISPofferDev1`, page `page_DISPofferDev1` (published without a Site, short code `0cV6npskTyq`). Test
mode. A 6-minute recording, late joining for 3 minutes, replay for 1 day, and an in-session offer (the
existing "Clock Course (DEV TEST)": $5.00, limited-time $2.00) that appears 90 seconds in and holds its
limited-time price for 2 minutes. It runs the same room, authorization, pricing and checkout code as a
builder-made webinar; being hand-made it is exempt only from the builder's readiness gate, whose one
failing check is "The landing page is not on a Site."

**Run.** The 8:08 PM session, three registered viewers in Chrome sampled every second: A held to 300 kbps
until +170 s, B reloaded twice, C bought. No payment was made in any checkout, so **purchase attribution
and fulfillment are not verified by this run.**

| Check | Observed |
|---|---|
| Offer appears on the session clock | +92 to +93 s for all three (sampled each second). A's player had not played a frame and was 92 s behind; the offer appeared anyway. |
| Countdown is the session's, not the viewer's | Every countdown reading on all three viewers pointed at the same end, +211 to +212 s. |
| Synchronization corrections | A was moved forward at +122 s and +171 s; its countdown did not change by a second. |
| Late join / reload inside the limit | B reloaded at +125 s, was seated at the live position within 3 s, and its countdown resumed at 1:24, not 2:00. |
| Expiry | Card changed from "$2.00, was $5.00, ends in 0:01" to "$5.00", no countdown, at +211 s on all three. |
| Checkout opened inside the window | C at +195 s (17 s left): Stripe checkout for **$2.00**. Reopened 5.5 minutes after the window closed: still open, still $2.00. An existing checkout keeps its price until Stripe expires it (set to about 31 minutes after creation). Reopened 32 minutes after creation: Stripe shows it as expired, while the two $5.00 checkouts were still open. |
| New checkout asking for the expired price | C at +222 s asked the server for the limited-time price: refused, HTTP 409 `offer_ended`, "This offer has ended.", no checkout created. The card showed the message. |
| New checkout after the window | B at +245 s: Stripe checkout for **$5.00**. |
| Session end | Ended panel at +361 s (session is 360 s), with "Watch the replay" and "Replay available until Monday, December 21." |
| New checkout after the session | B at +405 s: Stripe checkout for **$5.00**. |
| Replay | A opened it at +379 s: plays from the start with controls, offer card at $5.00 with no countdown from the first second. A jumped to 200 s of the recording (inside the stretch where the live price had been limited) and played through 210 s and on to 248 s: the card stayed $5.00, no countdown, no "was" price. Replay neither restarts nor extends the offer. |
| Replay closes | Computed, one day after the session; not observable today. |

**Observed, for the author to judge.** A registered viewer who reloads AFTER the late-join limit while the
session is still running (B at +185 s, C at +223 s; limit 180 s) gets the ended panel with "Watch the
replay" straight away, three minutes before the session ends. During the limited-time window that panel
still showed the offer at $2.00 with its countdown, and it expired on time at +211 s. Whether a returning
viewer should be re-seated, and whether the replay should open before the session ends, was not decided
here and nothing was changed.

**Attendance** again recorded presence: A shows 324 watched seconds although its recording did not move
for the first 171 s.

**Left on DEV by this run.** The four fixture records above; the test-mode Stripe product synced for
`local_DISPofferDev1`; three registrations on Amazon's mail simulator addresses (session
`occ_disp1797822480`); three unpaid test-mode Stripe Checkout sessions (one at $2.00, two at $5.00), which
expire on their own. An earlier launch for the same session failed before registering and left nothing.
All belong in the cleanup accounting of §26.30. P5 and P6 remain open. Nothing in production.

### 26.39 Admission: registering is not being let in (built 2026-12-20; on DEV since §26.40)

**Why.** §26.38 found that a registered viewer who reloads after the late-join cut-off is shown "ended"
while the session runs. The cause was wider: nothing recorded that a viewer had been let in (only a
variable in the page, lost on reload), the cut-off for a registered viewer was applied by the page alone,
and the server gave every registration the recording, the offer and the limited-time price for the whole
session. The author's decision: a viewer once admitted may reload or reconnect for as long as the session
runs; one never admitted is subject to the cut-off, is told ENTRY CLOSED rather than "ended", and gets
nothing of the session until it is over.

**The rule (`domain/webinar_sales.py`, "Admission").**

- A registration is ADMITTED the first time its room asks while its session is running and before the
  cut-off (exclusive: the second the cut-off names is too late; with no cut-off, the whole session).
- It is recorded on the registration, which is already one tenant's, mode's, event's, session's and
  person's: `admitted_at` and `admitted_occurrence_id`. It is believed only for the session it names, on a
  registration that is for that session.
- One conditional write of those two attributes. Asking again writes nothing. When the write is refused
  (two requests at once), the stored registration is read again and believed only if it admits to this
  same session. If it can be neither written nor read, the reply carries no room at all and the page
  asks again: the recording and the offer are given only after admission is recorded or confirmed.
- A registration accepted while its session runs (the late-join rule) is admitted in the same commit.
- Never admitted, after the cut-off, session running: the room answer is `phase: "entry_closed"` with the
  session's times and nothing else. No recording address, no offer, no reveal time, no limited-time
  price, no replay phase. Its beacons add no attendance and no funnel stage. A purchase from the room is
  refused (`entry_closed`, before the offer is looked at, so the refusal says nothing about what is for
  sale). At the scheduled end it is a registrant like any other: replay, regular price.
- Compatibility for a session running when this is deployed: a registration that already holds the
  server's "attended live" mark for this exact session counts as admitted. That mark needs five seconds
  of playback, so a viewer who had been inside for less than that at the moment of deployment does not
  qualify and is judged by the cut-off. Production deployment is therefore to be made outside any
  running session.
- Admission is not attendance and not playback. It says the door was opened.

**Unchanged.** The offer's window and deadline, the limited-time refusal, the checkout price lock, replay
expiry and the regular price in replay. A checkout that already exists is Stripe's: the webhook and the
checkout handler do not look at admission, and a payment for a registration with no admission is
recorded as before.

**The page.** The room of a prerecorded webinar applies no cut-off of its own; it follows the server. A
new panel, "Entry to this session has closed", with when the replay opens if there is one; it becomes
the ended panel at the scheduled end. "Watch the replay" appears, and works, only when the server's phase
is replay: the address of a running session's recording is never played as a replay. The public page,
for a visitor with nothing left to register for while a session still runs, says "This session is in
progress and entry has closed." in place of "already taken place", and goes back to its own words at
the end. A live-delivery webinar's room keeps the page's own rule (the server tells it nothing).

**Code.** `domain/webinar_sales.py`, `handlers/leads.py`, `runtime/webinar_room.py`, `runtime/html.py`.
`handlers/registrant_checkout.py` and the webhook are untouched.

**Tests.** `tests/test_webinar_admission.py`, 48 tests: who is let in; the exact start, cut-off and end
seconds; no replay phase while a session runs and replay closing when it always did; ten repeated
requests (one write, seats, funnel counters and attendance unchanged); two requests at once; a refused
write confirmed, and one that cannot be; a failed write disclosing nothing; the write touching two
attributes and overwriting nothing written meanwhile; isolation across tenants, modes, events,
registrations and sessions; the compatibility fallback and its limit; direct room and purchase requests
from a viewer shut out; an existing checkout's payment recorded with no admission; the emitted room
script run in Node. Fixture registrations in three older test files are now admitted ones, because a
running session's room and offer are for those admitted. Full suite: 12,343 passed, 3 skipped,
1 deselected.

**Capacity.** No template change: no table, route, function, environment variable or permission.
+0 resources; the local report reads 645,705 bytes and 325 resources, NORMAL.

**Old published pages against the new backend.** A published page is a static file and keeps its old room
script until it is re-rendered.

| Viewer on an OLD page | With the new backend |
|---|---|
| Admitted, stays in the tab | Unchanged. |
| Admitted, reloads after the cut-off | As today: the page says "ended" by its own clock and its replay control plays the recording early. Not made worse; corrected only by re-rendering the page. |
| Never admitted, arrives after the cut-off | The page says "ended" as today, but the server now gives it no recording and no offer, so the replay control does nothing and no offer shows. At the end the page's next request gets the replay. |
| Arrives before the cut-off | Admitted by the server; unchanged. |
| The tenant shortened the cut-off after publishing | The page may open the session screen while the server says entry closed: a screen with no recording, asking again every five seconds. Re-rendering corrects it. |

The reverse (a NEW page against the old backend) would leave the cut-off unenforced for registrants, so
the order is: backend first, then pages. Rolling the backend back is safe: the old code ignores the two
new attributes. Before production, an inventory of published prerecorded-webinar pages and a controlled
re-render are required; the two lifecycle contracts are not to be left apart.

**Not closed by this.** The recording is one public file address, the same for the session and its
replay. An admitted viewer's browser holds it, and anyone who has it can fetch the whole file. Entry
closed withholds it from a viewer who was never let in; it does not protect the file. That is the
protected-playback gate of the video primitive (`plans/VIDEO_TRANSCODE.md` D5).

**Consequences to know.** A registrant whose waiting-room tab was asleep from before the start until after
the cut-off was never admitted and finds entry closed. The public page's new sentence also shows on a
live-delivery webinar's page, which shares the island.

**Next.** Authorization for a DEV deploy and for re-rendering the two disposable fixtures only; then the
browser run of §26.38 repeated with a reload after the cut-off and a first arrival after it. P5 and P6
remain open. Nothing in production.

### 26.40 Admission on DEV: deployed, two fixture pages re-rendered, lifecycle verified in Chrome (2026-12-20)

**Deploy.** Commit `640e1c26` to the DEV app stack, changeset inspected before execution: the code of 81
functions and nothing else. The other entries the changeset listed (the API body, seven schedule rules and
their permissions, one role) were re-evaluations of references to those functions; the processed template
is identical apart from the code locations. UPDATE_COMPLETE in 71 s, no replacement, no failure.
645,620 bytes and 325 resources before and after (+0, +0), NORMAL. The +85 bytes the local report showed
in §26.39 was the local estimate against the deployed figure, not a change. Backend first: an ended
session's room was asked and answered (replay, regular price) before any page was touched. No function
errors since the deploy.

**Pages.** Re-rendered through the product's own narrow request: `page_DISPofferDev1` and
`page_LW7B6Wse3Gk`, and no other. The bucket listing before and after differs in those two pages' files
only. The offer fixture's event was given one more session (9:36 PM, revision 2) so that its last session
could show the public page's wording; the Disposable Webinar's event was not touched.

**Run, 9:23 PM session** (6 minutes, cut-off 3 minutes in, offer at 90 s with a 2-minute limited price).

| Check | Observed |
|---|---|
| Normal admission | A, in the waiting room at the start: admitted at +0 s, recorded on the registration for this session. |
| Reload after the cut-off | A reloaded at +200 s and +300 s: "connecting" for one second, then back in the session, 1 to 2 s behind the session clock. Never "ended". |
| Countdown across reload and corrections | A was held 100 s behind on a slow connection and moved forward at +101 s; reloaded at +200 s with 0:05 left. Every countdown reading pointed at +211 s. |
| First entry after the cut-off | B registered before the start and first opened the room at +190 s: "Entry to this session has closed", with "A replay will be available here when the session ends, at 9:29 PM." No offer, no replay control. |
| What the server told B | Eight answers between +191 s and +352 s (the page's and direct requests): `entry_closed`, with no recording address, no offer, no limited-time price and no reveal time in any of them. |
| Purchase by B | Direct requests at the regular and at the limited-time price: both refused, 409 `entry_closed`, no checkout created. |
| Registration just before the cut-off | C registered through "Join now" at +166 s: admitted in the same second as the registration, in the session at once, still in after a reload at +232 s. |
| A registration for a later session at that moment | D registered for the 9:36 PM session at +166 s of this one: no admission recorded. |
| Ten admission requests at once | E (registered, never opened the room) sent ten together at +60 s: all ten answered with the session, one admission recorded (+60 s). Seats: 4 before and after, equal to the registrations. |
| Attendance and funnel | E: none (asking is not watching). B: none while shut out, including three direct watch beacons claiming 100 to 160 s played. A: 307 s over 360 s in the room with two reloads. "Attended live" counted twice in the session, once each for A and C. |
| Session end and replay | B: ended panel at +361 s, "Watch the replay" one second later when the server said the replay was open, replay playing from the start. |
| Replay price | $5.00, no countdown, no "was" price; a checkout opened from it showed $5.00 (not paid). |

**Public page.** On the fixture's last session (9:36 PM), a visitor with no registration: the form with
"Join now" until the cut-off; from +181 s "Registration has closed. This session is in progress and entry
has closed."; from +362 s the page's own "This session has already taken place. Check back for the next
one." The same page with its clock set, and told it is a live-delivery webinar (served to the test browser
only, nothing written): form before the start, the join block during the session, the same two sentences
after the cut-off and after the end. DEV has no live-delivery webinar, so no tenant page of that kind
exists there to regress.

**Not verified.** Purchase attribution and fulfillment (nothing was paid); replay closing after a day; a
failed admission write (not producible on DEV on demand; covered by tests).

**Found, older than this work.** A viewer whose tab stays open after the session ends is counted as having
opened AND watched the replay without opening it: any request in the replay phase counts "replay opened",
and "replay watched" reads the seconds played in the visit, which include the session. A and C show both
marks and never opened it; the session's replay-watched count is 3 where one person watched. It belongs
with the attendance proposal; nothing was changed.

**Production inventory.** 13 published pages in production; none carries the registrant room (the webinar
room has never been released there). There is therefore no old production room to reconcile: the room and
this rule reach production together. Strategy for that release: backend first and outside any running
session; then list every published page that shows a prerecorded webinar (the same listing as here, by
content), re-render them one at a time through the narrow request, and compare the bucket before and
after. On DEV, 16 fixture pages still carry the old room (behaviour as in §26.39's table) and are left
as they are.

**Left on DEV by this run.** Five registrations on mail-simulator addresses (four on 9:23 PM, one on
9:36 PM); one unpaid test checkout at $5.00; the fixture event's extra session. Added to §26.30's
accounting. P5 and P6 remain open. Nothing in production.

### 26.41 Admission accepted on DEV; the sleeping-tab case is a known limitation; what remains (2026-12-20)

**Accepted by the author.** The admission lifecycle correction (§26.39) and its browser acceptance on DEV
(§26.40) are complete. The zero-byte CloudFormation impact is confirmed. A failed admission write is
covered by the automated tests and is not to be reproduced on the shared DEV environment.

**Policy, as decided.** A viewer once admitted may reconnect for as long as the session runs. A viewer
not yet admitted is subject to the late-join cut-off. Registration alone establishes nothing.

**Known usability limitation, deferred.** A registrant whose waiting-room tab was asleep or hidden from
before the start until after the cut-off was never admitted and finds entry closed, with the replay
offered at the session's end. A mechanism recording waiting-room requests before the start was
investigated and NOT adopted: no additional attributes, timing exceptions, background polling or
conditional writes for this case. To be revisited only if customer feedback justifies it.

**Replay counting (found in §26.40).** To be corrected as part of the attendance analytics proposal, not
separately: a viewer still in the room when the session ends must not count as having opened or watched
the replay. `watched_seconds` keeps its historical meaning and no historical playback figure is invented.

**Still to verify.** A completed purchase from the webinar offer (attribution and fulfillment), by a
controlled test payment made by the author; and the replay actually closing. The server's replay
closing times for the offer fixture: the 8:08 PM session's at 8:14:00 PM MST on 21 December 2026
(1797909240), the 9:23 PM session's at 9:29:00 PM (1797913740), the 9:36 PM session's at 9:42:00 PM
(1797914520). Both fixtures are kept until then.

**Rollout.** Production has no page with the registrant room; the backend-first strategy and the
controlled page inventory stand for the eventual release. The remaining DEV fixture pages are not
re-rendered. P5 and P6 remain open.

### 26.42 Engagement analytics corrected: playback measured, the replay entered not drifted into (built locally 2026-12-20, not deployed)

**Authorized by the author for local implementation only.** No deployment and no page re-render. The
purchase `engagement_context` field is excluded until its impact has been reviewed (below).

**Eight things, kept apart.** Registration; admission (§26.39); live attendance (five seconds really
played in a session the registration was let in to); time present in the room
(`attendance.watched_seconds`, unchanged in meaning and in how it is written); the recording actually
played during the session (`live_playback`); explicitly entering the replay (`replay_opened`); a watched
replay (`replay_watched`: five seconds on a counter that starts at zero on entry); the replay actually
played (`replay_playback`). Admission is not attendance and not playback.

**The defect corrected.** After a session, every request from an open tab counted as the replay opened,
and the seconds played during the session counted as the replay watched. Now nothing is replay
engagement unless the page says the viewer pressed "Watch the replay" and the replay player exists.
Reaching the offer, seeing it and starting checkout in the replay need that same context.

**After the session, without the replay.** Two new stages, each counted once per registration through
the same conditional write as every other stage: *Saw the offer after the session* and *Started checkout
after the session*. They are their own group in the figures, counts only, and are in none of the replay's
rates. The card counts as seen only while it is on screen in a tab that is not hidden.

**Playback measurement.** Each page load is a visit with its own id and reports a running count of the
seconds the recording advanced. The server keeps the highest value per visit, so a repeated or
out-of-order beacon changes nothing.

- *Retention.* Eight visits are kept one by one. A ninth folds the oldest into a consolidated base; the
  total never decreases. The ids of the last 32 folded visits are remembered and a late beacon from one
  is ignored.
- *Concurrency.* The record is written with a revision check and one retry, on its own attribute; it
  never puts back attendance, admission, purchases or stages. A write lost twice is dropped; the next
  beacon carries the same running count.
- *Bounds.* A visit cannot have played longer than it has existed (ten seconds' allowance). In total:
  during the session, no more than the session's length and the time since admission; in the replay, no
  more than the time since it was entered, which may exceed the recording's length.
- *Accepted measurement limitations (author, first release).* Two tabs playing at once, and a beacon
  delayed past the remembered folded visits, can inflate playback within those aggregate bounds.
- *What it is.* A DURATION of playback. It is not unique coverage of the recording and is never to be
  described or shown as a completion percentage.
- *Unavailable is not zero.* A registration that was never measured has no figure. Summaries say
  "measured for N of M" and give no total or average when N is zero. No historical figure is invented.

**Older published pages.** A re-rendered page says which runtime it is on every request. A page that does
not is an older one: during the session it still counts attendance as before but its playback is not
measured; after the session its replay engagement is NOT counted (an undercount, never a false count).
Each such registration is marked once (`older_runtime`), which the session's record counts.

**How a session's figures are labelled.**

| Quality | Meaning |
|---|---|
| `legacy` | Frozen before this counting. Never relabelled, whatever is counted on it later. Its replay figures stay visible with the caveat that they include viewers who stayed after the session. |
| `mixed` | Counted this way throughout, but at least one registration was on an older page. |
| `current` | Neither. |

A session is stamped `metrics_version` only when it is frozen by this code. A webinar's figures are
`current` only when every session is. The count of registrations on older pages is history and is kept;
what a rollout watches is the start of the most recent session that had any, which stops advancing once
every page is re-rendered. The caveat is shown beside the replay figures on the existing management
screen; there is no new dashboard. The session recount (existing endpoint) also reports playback.

**Rollout order.** Backend first, then pages re-rendered one at a time under separate authorization.
Until a page is re-rendered its sessions read `mixed` and undercount replay engagement.

**Purchase source.** `webinar_room` and `webinar_replay` are unchanged, on the Checkout Session and on
the order. `webinar_replay` therefore means *bought after the session*, whether or not the replay was
opened. Distinguishing live / after-session / replay on the purchase itself is assessed, not built.

**Tests and measurement.** 49 new tests (`tests/test_webinar_metrics.py`), four earlier tests updated to
the new replay rule; full suite 12,392 passed, 3 skipped, 1 deselected. `template.yaml` is untouched:
645,705 bytes and 325 resources, NORMAL (the local report's +85 bytes is the same estimate difference
reconciled to +0 in §26.40).

**Not done.** Not deployed. No page re-rendered. P5 and P6 remain open.

### 26.43 Purchase engagement context; "After-session sales"; the replay closing checks (built locally 2026-12-20, not deployed)

**Accepted by the author:** the analytics correction of §26.42 (commit `802f9727`), including that the
after-session offer counts as seen only in a visible tab and that an older page's after-session click is
counted as neither stage.

**`engagement_context`: `live`, `after_session` or `replay`.** Analytics metadata on a purchase, beside
`offer_source` and `price_basis`, which are unchanged.

- *Who decides.* During the session the server's own lifecycle decides: `live`, whatever the page says and
  whichever page it is. After the session the server cannot see whether the replay player was open, so
  the page's word is taken, only from the current runtime and only `after_session` or `replay`.
- *Unknown.* Anything else has no value: an older page after the session, no value, a value that
  contradicts the lifecycle (`live` after the session), a value that is not one of the three. A sale
  after registering has none. Unknown is an ABSENT key, never an empty one, never inferred, never
  backfilled. Checkouts and orders from before this field stay as they are.
- *Frozen at checkout creation* as Stripe Checkout Session metadata, and carried by the existing path to
  `order.attribution`, the session's purchase record and the registration's purchase entry. A payment
  delivered twice is one purchase with the context it was first recorded with.
- *Reads nothing, decides nothing.* It is worked out after the purchase is authorized and priced. Nothing
  in authorization, pricing, the limited-time lock, expiry, payment or fulfilment reads it. No counter was
  added.

**Label.** The sales row for `webinar_replay` reads **After-session sales**: that source holds purchases
from the ended screen and from the replay player alike.

**Tests and measurement.** 19 more tests in `tests/test_webinar_metrics.py` (68 in all). Full suite 12,411
passed, 3 skipped, 1 deselected. `template.yaml` untouched: 645,705 bytes, 325 resources, NORMAL.

**The two approved test payments** stay valid for the original attribution and fulfilment contracts.
Their checkouts were created before this field, so their engagement context is, correctly, unknown.

**Replay closing checks: procedure, so they can be resumed.** Read-only, on 21 December 2026 (MST), for the
offer fixture `ev_DISPofferDev1`:

| Session | Occurrence | Replay closes (MST) | Unix second |
|---|---|---|---|
| 8:08 PM | `occ_disp1797822480` | 8:14:00 PM | 1797909240 |
| 9:23 PM | `occ_disp1797826980` | 9:29:00 PM | 1797913740 |
| 9:36 PM | `occ_disp1797827760` | 9:42:00 PM | 1797914520 |

For each, start about two minutes before the closing second:
`python3 replay_boundary.py <occurrence> <unix second>` from the project's private dev-tooling folder
(add `--dry` to see what it would do and send nothing). It asks the room what it shows one second before
the close, at the close and two seconds after, then asks for a NEW checkout after the close. Expected:
before, phase `replay` with a recording; at and after, no recording, no offer and no replay phase; the new
checkout refused, so nothing is created. It asks before the close only with a registration that already
carries the replay-opened stage, so the question writes nothing, and it never asks for a checkout before
the close. Results are saved beside the script as `fixture/replay_boundary_<occurrence>.json`. If the
times are missed, the after-close half can still be run at any later time; the before-close half cannot.
Checkouts created while the replay was open keep their established contract. Opening the recording's
public address directly is not covered: protected media delivery remains deferred to D5.

**Not done.** Not deployed; no page re-rendered. P5 and P6 remain open.

### 26.44 Analytics correction and engagement context deployed to DEV (2026-12-20, 10:58 PM MST)

**Authorized by the author.** Commits `802f9727` and `3896ad0d` on top of `640e1c26`, DEV application
stack only. The `engagement_context` field and the "After-session sales" label are accepted. **The
webinar analytics scope is frozen:** no further analytics, counters, dashboards or attribution
refinements unless acceptance testing finds a material defect.

**Changeset `samcli-deploy1797832610`, inspected before execution.** 81 changes, all `Modify` on Lambda
functions, each the `Code` property only, static, no replacement. No resource added or removed; no role,
permission, environment variable, parameter, output or condition differs. The proposed processed
template differs from the deployed one in the 81 code keys and nothing else. No session was running or
due within the hour.

**Result.** `UPDATE_COMPLETE` at 05:58 UTC on 21 December, no failed event. 645,620 bytes and 325
resources before and after: +0 and +0. The local report's 645,705 is an estimate 85 bytes above the
processed template; the deployed figure is the measure. All 81 functions active. No Lambda error and no
permission failure since the deployment. The deployed packages hold the committed files byte for byte.

**Verified, reading only.**

- An ended session's room: phase replay, the recording and the offer at its regular price. The question
  wrote nothing (the registration and the session's record are identical before and after).
- Every existing session of the three fixtures reads `legacy`, none stamped, none upgraded; the replay
  figures carry the legacy caveat; the sales row reads "After-session sales".
- The two approved test checkouts are still open and unpaid at $5.00 with their original source and price
  basis; the purchase snapshot equals the one taken before.
- The published-page bucket listing is identical before and after: no page file changed.
- The replay closing check asks as the current runtime without a replay marker, which writes nothing
  under the deployed rules.

**Not exercised on DEV, by instruction** (no analytics events generated on the fixtures): the live
restrictions, older-page classification and the engagement context on a real payment. They are held by
the automated tests on the same code that is deployed.

**Not done.** No dashboard build, no page re-rendered, nothing in production. P5 and P6 remain open.

### 26.45 Sandbox dashboard deployed; the two fixture pages re-rendered; the browser acceptance procedure (2026-12-20, 11:05 PM MST)

**Authorized by the author:** the sandbox dashboard build and the re-render of `page_DISPofferDev1` and
`page_LW7B6Wse3Gk`, nothing else. The DEV backend deployment of §26.44 is accepted.

**Sandbox dashboard.** Built (lint and build passed) and deployed to the DEV dashboard only. The previous
sandbox build was made after the last dashboard commit before this one, so the one difference is the
caveat line under a funnel group's title: the script grew by 92 bytes, the stylesheet is the same size,
the other assets are unchanged. The production dashboard bucket listing is identical before and after.
The label "After-session sales" and the caveat text come from the API. The screen shows no playback
figure at all, so nothing unmeasured can be shown as zero there; the session recount returns unmeasured
playback as null.

**Pages.** Both re-rendered through the product's own narrow request. The bucket listing differs in
exactly four files, each page's `index.html` and thank-you page; no other file changed. Of the published
pages that hold a room, exactly these two carry the current runtime, in the bucket and as served. The
session records of both fixtures are byte-identical before and after: none stamped, none upgraded, no
historical engagement rewritten. No Lambda error since the deployment.

**Browser acceptance procedure (accepted in principle, NOT authorized to run).** It needs one new session
on the offer fixture, four simulator registrations and three unpaid test checkouts, one of which the
author pays. Nothing of it exists yet.

1. Add one session to `ev_DISPofferDev1` about fifteen minutes ahead (the fixture's five-minute recording,
   offer at 90 seconds, three-minute late-join cut-off, six-minute replay). The event save re-renders
   its own page. Capture the bucket listing before and after.
2. Register four viewers through the page, named for this run.
   - **A, live with a reload.** Joins at the start, plays, reloads at about +100 s, plays to the end,
     closes the tab at the end.
   - **B, stays.** Joins at the start, plays to the end, leaves the tab open and visible on the ended
     screen for two minutes, never presses "Watch the replay".
   - **C, replay.** Never opens the page during the session. Opens it after the end, presses "Watch the
     replay", plays 60 seconds, reloads, presses it again, plays 30 seconds.
   - **D, older page.** No browser: three requests shaped as the previous page sent them (no runtime, no
     visit), one during the session and two after it.
3. Checkouts, created by pressing the page's own button, never paid by the tooling: A during the session
   after the offer appears; B on the ended screen; C inside the replay player.
4. Expected, read from the records afterwards.
   - The session's record is stamped and reads `mixed` (because of D); without D it would read `current`.
     Every earlier session still reads `legacy`.
   - A: attended; live playback about the time played, in two visits, the total after the reload not
     lower than before it and not above the time since admission; no replay stage.
   - B: attended; NO replay stage of any kind; "Saw the offer after the session" once; after its click,
     "Started checkout after the session" once.
   - C: not attended; replay opened once, watched once; replay playback about 90 seconds across two
     visits; no live playback (unavailable, not zero).
   - D: counted once as on an older page; attendance as before; no playback measured; no replay stage.
   - Replay rates divide by 1 (C alone). The after-session group shows 1 and 1.
   - Checkout Session metadata: A `webinar_room` / `live`; B `webinar_replay` / `after_session`;
     C `webinar_replay` / `replay`. `price_basis` as the card showed.
   - The recount of the session matches what is stored.
5. Payment. The author pays C's checkout with Stripe test credentials. Afterwards the order's
   attribution, the session's purchase record and the registration's purchase entry each carry `replay`;
   one purchase, one buyer, in "After-session sales"; nothing added to the scheduled session's sales; the
   room thanks the buyer. A and B stay unpaid and expire by themselves.
6. Nothing is cleaned up; the new session, registrations and checkouts are added to the cleanup inventory.

### 26.46 Analytics browser acceptance on DEV: results, one timing error of the test, one playback discrepancy (2026-12-20, 11:22 PM MST session)

**Authorized by the author:** one new session on `ev_DISPofferDev1`, four simulator registrations, three
unpaid test checkouts. Created: session `occ_disp1797834120` (11:22:00 PM MST, event revision 3). The
event save re-rendered the fixture's own page and its thank-you page; the bucket listing changed in
those two files only, and in nothing during the run.

**An error in the test script, not in the product.** The script assumed the session ends at +300 s; it
ends at +360 s. So viewer B's checkout (+345 s) was started DURING the session, B spent 68 s on the ended
screen instead of two minutes, and D's second and third older-page requests (+318 s) fell during the
session; two more were sent after it (+503 s) inside the replay window. **Not verified in the browser as
a result: a checkout started on the ended screen (`after_session` context and the "Started checkout after
the session" stage).** Both are held by the automated tests only. Verifying them needs one more session
and one more unpaid checkout, which are not authorized.

**Metrics version.** The session was stamped when it froze and read `current` at +40 s (API and record),
with every earlier session `legacy` and the webinar as a whole not `current`. D's first older-page
request (+60 s) turned it `mixed`, with the older-page caveat returned by the API. Five older-page
requests from D in all counted as ONE registration. Everything the current pages did afterwards left it
`mixed`. Earlier sessions stayed `legacy`.

**Playback, recorded against observed** (observed = seconds the player advanced, sampled once a second):

| Viewer | Recorded | Observed | Difference |
|---|---|---|---|
| A, live, reload at +100 s | 274 s (88 + 186) | 289 s (97 + 192) | 15 s under |
| B, live | 350 s | 358 s | 8 s under |
| C, replay, reload after 59 s | 102 s (35 + 67) | 132 s (59 + 73) | 30 s under |

- What was accumulated before a reload is kept: A's 88 s and C's 35 s stayed in the total afterwards.
- A duplicate of the last pre-reload beacon, an earlier one sent late and the duplicate again changed
  nothing, for A and for C: same total, same per-visit values, same revision.
- **The discrepancy is always an undercount and comes from the tail of a visit:** the page reports every
  thirty seconds while playing and sends nothing when it is reloaded or closed, so up to thirty seconds
  per visit go unreported (C lost 24 s at its reload). It weighs most on short visits.
- C and D have no live playback and D no playback at all: reported as unavailable (live measured for 2 of
  4, replay for 1 of 4), never zero. Time present (`watched_seconds`) kept its own values.

**Replay and after-session engagement.**

- B stayed on the ended screen with the replay control and the offer in view, never pressed it: no replay
  stage of any kind, no replay marker on any of its requests; "Saw the offer after the session" once.
- C was never in the session (entry closed while it ran, as §26.39). Replay opened and watched came only
  with the press: its first replay-marked request is at the second of the press, with zero seconds.
  Reaching the offer in the replay stayed 0, correctly: C never played past the offer's 90 s.
- C also carries "Saw the offer after the session": it was on the ended screen with the card for a second
  before the first press and four seconds before the second. That is what happened, so the after-session
  group reads 2 where §26.45 predicted 1.
- D: attended as before, counted once as on an older page, no playback, no replay or after-session stage
  from its two after-session requests that claimed the offer was seen.
- Recount of the session: matches the stored counters, no differences.

**Checkouts (Stripe test mode, connected account, all open and unpaid).**

| Viewer | Where | Charged | `offer_source` / `price_basis` / `engagement_context` |
|---|---|---|---|
| A | during the session, limited-time price on the card | $2.00 | `webinar_room` / `flash` / `live` |
| B | during the session (see the timing error) | $5.00 | `webinar_room` / `regular` / `live` |
| C | inside the replay player | $5.00 | `webinar_replay` / `regular` / `replay` |

A's expires at 11:55:32 PM MST on 20 December (the limited-time lock); B's at 11:27:46 PM and C's at
11:29:37 PM MST on 21 December (1797920977). C's is the one the author may pay.

**Errors.** None: 0 Lambda errors over 212 invocations, no warning from the room or checkout functions.

**Added to the cleanup inventory (nothing cleaned up).** Session `occ_disp1797834120` on
`ev_DISPofferDev1` (now revision 3, six sessions); four registrations "Disposable Analytics Test A1–D1";
three test checkouts (`cs_test_a0Dn9nEP…`, `cs_test_a0lMBLUg…`, `cs_test_a02hOPg8…`).

P5 and P6 remain open. Nothing in production.

### 26.47 Ended-screen checkout verified on DEV; where the analytics acceptance stands; the playback undercount is a defect (2026-12-21)

**Authorized by the author as two narrow exceptions to the scope freeze:** one more session, registration
and unpaid checkout for the ended-screen case; and an investigation, with a proposal before any build,
of the playback undercount, which the author judges a MATERIAL DEFECT (viewer C lost about 23%).

**Ended-screen checkout: PASSED, accepted by the author 2026-12-21 (session `occ_disp1797881040`, 12:24 PM MST, event
revision 4).** The engagement context on an actual PAYMENT is a separate criterion and is still outstanding. One viewer
attended the whole session and stayed.

- The checkout was started only after the SERVER's answer said the session was over (phase `replay`, its
  clock at the session's end or later).
- The ended screen showed the offer at the regular price, $5.00, with no limited-time price or countdown,
  and the "Watch the replay" control. The viewer never pressed it: no replay player before or after the
  purchase press, and no request marked as replay.
- Checkout Session (test mode, open, unpaid, $5.00): `webinar_replay` / `regular` / `after_session`.
  Expires 22 December 2026, 12:30:15 PM MST.
- "Started checkout after the session" went from 0 to 1 and stayed 1. "Saw the offer after the session"
  1. Every replay figure 0, before and after. The session reads `current`. Recount matches.
- The event save re-rendered the fixture's own page and thank-you page; no other file changed.

**Where the acceptance stands.**

*Verified in the browser on DEV (§26.46 and here):* a new session stamped and `current`; older-page
activity turning it `mixed`, once per registration, and staying so; earlier sessions staying `legacy`;
the caveat returned by the API; live and replay playback recorded separately and kept across a reload;
duplicate and late beacons changing nothing; unmeasured playback unavailable; no replay engagement from
staying on the ended screen; replay engagement only from the press and qualified playback; the two
after-session stages, once each; all three engagement contexts frozen on the Checkout Session with the
server's prices; recounts matching.

*Held by automated tests only:* the engagement context carried from a PAID checkout to the order, the
session's purchase record and the registration (awaits the author's payment of viewer C's checkout);
eight-visit consolidation; the aggregate bounds under concurrent tabs; a lost playback write; a session
frozen before the deployment and counted on afterwards; an invalid or contradictory context value.

*Not yet verified by the author:* the signed-in view of the caveat on the sandbox dashboard.

*Defect, open:* playback is undercounted at the end of every visit (15 s of 289 for A, 8 of 358 for B,
30 of 132 for C, about 32 of 357 for the viewer here). Cause, found by reading the page: it reports
every thirty seconds while playing; the parting request that already exists for the live player carries
the position but not the seconds played, so the server has nothing to add; the replay player has no
parting request at all; and at the session's end the last seconds are sent on a request the server does
not measure. A bounded correction is proposed to the author and NOT built.

**Added to the cleanup inventory (nothing cleaned up).** Session `occ_disp1797881040` (the event now has
seven sessions, revision 4); registration "Disposable Analytics Test E2"; test checkout
`cs_test_a0YvHusl…`.

P5 and P6 remain open. P7 is not authorized. Nothing in production.

### 26.48 Playback undercount corrected: the last seconds of a visit are reported (built locally 2026-12-21, not deployed)

**Authorized by the author as a bounded correction of a material defect; the analytics scope freeze
otherwise stands.** Commit `e26851aa`. Not deployed; no page re-rendered.

**The page.** The thirty-second reporting interval is unchanged, and so is how seconds are counted (only
while the player's position advances, a step counting for at most a second and a half: nothing for
paused, buffering or skipped content). Added:

- *A last report as the page goes*: when the tab is hidden and on page hide (reload, navigation, close).
  Sent only when there are seconds the server has not acknowledged and that are not already queued, so
  hidden-then-gone is one report. For the running session it is the watch beacon, with the position and
  the seconds played; for the replay it is the replay report. The earlier parting request for the live
  player, which carried the position only, is replaced by it.
- *Delivery*: `navigator.sendBeacon` first; when the browser has none, or refuses to queue the report,
  the same request by `fetch` with `keepalive`. Both were checked against the DEV endpoint with a
  registration that does not exist (nothing written): it answers a JSON body sent as plain text, and the
  JSON preflight. Authorization is unchanged: the credential is in the body.
- *Queued is not acknowledged.* Only a request the server ANSWERED raises what the page takes as known. A
  queued report raises nothing; coming back to the tab forgets it, and the page's ordinary request on
  returning carries the whole count again. If that is not answered either, leaving again says it again.
- *A replay pause, and the recording reaching its end*, are reported at once by the ordinary request when
  there is something unacknowledged.
- *The session's end*: the request the page already makes at that moment carries the session's count.

**The server.** A reporting grace of 60 seconds (`PLAYBACK_REPORT_GRACE_SECONDS`) after a session ends and
after a replay closes.

- Taken only from the current runtime, with a visit and a count above zero; for the session only from a
  registration that was admitted; for the replay only from one that had already entered it.
- Folded exactly as every other report: the highest count per visit, so final reports in any order, or
  repeated, give the same total, and a repeat writes nothing. A higher count is taken even when an earlier
  final report arrived first.
- The bounds stop at the session's end and at the replay's close.
- A number and nothing else: no stage is counted from it, and admission, the recording, the replay, the
  offer and checkout end exactly when they did. A count that was never measured stays unavailable.

**Still best-effort.** A browser that is killed, or a connection that is lost, still loses the tail of a
visit. Playback remains a measured duration, not an exact one.

**Cost.** At most one more request per visit as it leaves (for the live player it replaces one that was
already sent), and one per replay pause or end when something is unacknowledged. At most one conditional
write per such report; a repeat or an empty one writes nothing. The session-end count rides on an
existing request.

**Tests and measurement.** 27 more tests in `tests/test_webinar_metrics.py` (95 in all): the page's last
report through the queue, the keepalive fallback when queuing is refused or absent, queued-not-acknowledged
followed by a return and resumed playback, one report for hidden-then-gone, none when nothing is
unreported, pause and end of the replay, the session's end; on the server, final reports out of order,
a higher count inside the grace, a report outside it, the bounds, never-admitted and never-entered
registrations, older pages, no stage from a late count, nothing reopened in the grace (room and
checkout), the recount. Full suite on the committed revision: 12,438 passed, 3 skipped, 1 deselected.
`template.yaml` untouched: 645,705 bytes (local estimate), 325 resources, NORMAL; +0 expected.

**To take effect** it needs the DEV backend deployment and a re-render of the fixture pages, each under
separate authorization, then a browser check of recorded against observed playback.

### 26.49 Playback undercount correction deployed to DEV (2026-12-21, 12:57 PM MST)

**PASSED: the deployment verification was accepted by the author 2026-12-21.** The three-way distinction
below (actual template changes, dynamic dependency entries, observed resource operations) is now the
standard reporting procedure: `deploy/README.md`, "Reporting a deployment".

**Authorized by the author for the DEV application stack only.** Commit `e26851aa`, changeset
`samcli-deploy1797882513`, executed as created (not regenerated, nothing added). No page re-rendered; no
session, registration, checkout or payment created; data stack, dashboard and image service untouched;
production untouched.

**Actual template changes and dynamic dependency entries are two different things.** The changeset listed
97 entries. They are of two kinds, and only the first is a change:

- *81 actual changes*: the `Code` of the 81 Lambda functions (a static modification, the new package).
  The processed template differs from the deployed one in these and nothing else.
- *16 dynamic re-evaluation entries*: resources whose definition is IDENTICAL in the old and new processed
  template but which refer to a function's `.Arn`. CloudFormation cannot tell before execution whether
  that value will change, so it lists them: 7 `AWS::Lambda::Permission` (on `SourceArn`; shown as
  "Replacement: Conditional"), 7 `AWS::Events::Rule` (on `Targets`), `RestApi` (on `Body`) and
  `ProductsFunctionRole` (on `Policies`). A code update does not change a function's ARN, so nothing
  follows from them. The author accepted the residual risk of conditional replacement of the seven invoke
  permissions before execution.

**What happened to the 16.** Stack events from the start of execution: 81 functions updated, the stack's
own three events, and **no event at all for any of the 16** — none updated, none replaced, none deleted
or created. Their physical state, read before and after, is identical:

| Resources | Result |
|---|---|
| 7 schedule rules (AiJobReaper, FeeReconciliationSweep: 5 min; CartRecovery, EventReminder, Reminder, ReviewInvite: 15 min; DomainHealthSweep: daily) | untouched; each ENABLED, same schedule, one target, same function |
| 7 invoke permissions for those rules | untouched; each function's policy still carries its one statement, same rule ARN |
| `RestApi` | untouched; 218 paths, 247 methods, same definition hash, same deployment on the stage, one authorizer |
| `ProductsFunctionRole` | untouched; the same 4 inline policies (same hash) and 2 managed policies |

**Qualification of the previous deployment summary (§26.44).** That deployment (changeset
`samcli-deploy1797832610`, 2026-12-20) was reported as "81 code-only changes". The count was of the actual
changes; the summary did not show dynamic entries, and that changeset very probably carried the same 16.
What is established for it is the outcome, not the listing: its stack events show only the 81 functions
updated and none of these 16 resources touched. From now on a changeset is reported with both counts.

**Verification after execution.**

- Stack `UPDATE_COMPLETE`; no failed, rollback, delete or create event.
- Deployed processed template equals the proposed one: **645,620 bytes, 325 resources, NORMAL** (+0, +0).
- Code: the source files of five functions (Leads, Checkout, StripeWebhook, Events, EventReminders), 302
  files, are identical to commit `e26851aa`; all 81 functions Active with a successful last update.
- Scheduled work, over the 19 minutes after execution: both 5-minute rules fired on every cycle (4 each)
  and all four 15-minute rules fired on theirs (1 each), at the same minutes as before the deployment;
  every firing has its function invocation; 0 failed rule invocations. The daily rule was not due; it is
  shown intact, not exercised.
- All 81 functions since execution: 24 invocations, 0 errors, 0 throttles; 81 log groups scanned, no
  access-denied, not-authorized, time-out, traceback or error line.
- Data against the snapshots taken before execution, compared again after the sweeps had run: the
  published-page bucket listing identical (125 entries); the session records identical; the 28
  registrations identical; the purchase records identical. So the scheduled sweeps wrote nothing to these,
  and nothing here is attributable to the deployment. The pending checkouts are open and unpaid as before.
- Existing pages against the new backend: both fixture pages are served; the room's question, asked as
  the pages ask it, is answered for an older session and for the newest one (recording and regular price)
  and writes nothing; the performance read answers for every event, session qualities unchanged
  (offer fixture: current 1, mixed 1, legacy 3).

**A correction of my own reading.** I expected those two rooms to answer "closed" and they answered
"replay". They are right: the fixture's replay stays open for one day after the session's end
(`replay_days = 1`), not for six minutes. The closing times in §26.43 already follow that rule.

**Not yet in effect on any page.** The published pages still carry the earlier page code; the last-seconds
report needs a re-render of the fixture pages, then a browser check of recorded against observed
playback. Each needs its own authorization. P5 and P6 stay open; P7 is not authorized.

### 26.50 The two fixture pages re-rendered with the last-seconds report (2026-12-21, 1:38 PM MST)

**PASSED: accepted by the author as complete, 2026-12-21.**

**Authorized by the author for the two designated DEV fixture pages only**: `page_DISPofferDev1` (offer
fixture) and `page_LW7B6Wse3Gk` (Disposable Webminar). No session, registration, checkout or payment
created; no analytics or fixture record altered by hand.

**Before.** Expected artifacts: each page's `index.html` and its thank-you `index.html`, four files.
Captured: their hashes, the bucket listing (125 entries), the session records of both fixtures, the 28
registrations with their credentials, the purchase records, the state of the eight checkouts. No
conflict: a re-render rewrites static files at the same addresses and writes no registration, session
or checkout record; the replay closing checks ask the server, not the page; no session was running.

**Completion, not acceptance of the request.** Both requests were taken at 1:38:44 PM; the four files
were rewritten in the bucket at 1:38:49 and 1:38:50 PM. The two room pages changed in content; the two
thank-you pages were rewritten byte-identical. The other 121 entries are untouched (same keys, same
contents, same times).

**What changed in the two room pages**, read from the previous version of each file kept by the bucket:
the playback code (the earlier parting request removed, the last report added) and the schedule written
into the page, which every render refreshes (sessions that have passed are no longer offered). Nothing
else.

**The served code** (bucket and both public addresses, HTTP 200):

- the last report is present once: on tab hidden and on page hide;
- `navigator.sendBeacon` to the reporting address, with the `keepalive` request as fallback;
- the acknowledged-count bookkeeping is present; the earlier parting request is gone;
- the reporting interval expression is character-for-character the one served before (30 seconds while
  playing); the runtime marker is still 2.

**Unaffected.** Session records identical. The 28 registrations identical, credentials included. Purchase
records identical. Checkouts as before: six open and unpaid, two expired, none paid. The room's question,
asked with an existing registration of three earlier sessions, is answered `replay` with the recording
and the offer, and wrote nothing. Since the request: 18 invocations across the stack, 0 errors, 0
throttles, no access-denied, time-out or error line. The replay closing checks stay scheduled for 8:12,
9:27 and 9:40 PM MST.

**Next, not authorized:** the final browser acceptance of recorded against observed playback. P5 and P6
stay open.

### 26.51 Final playback browser acceptance on DEV: 14 criteria pass, criterion 11 FAILS (2026-12-21, 1:56 PM MST session)

**Authorized by the author:** one new six-minute session on `ev_DISPofferDev1` (`occ_disp1797886560`,
event revision 5, 8 sessions), four simulator registrations ("Disposable Analytics Test F3, G3, H3, I3"),
the fixture's own page re-render from the event save. No checkout, no payment. Nothing implemented or
deployed after it.

**How "observed" was measured.** An observer of the test's own in each page, independent of the page's
counter: every 200 ms, the media seconds by which the player's position actually advanced. No advance
(paused, buffering) counts for nothing; a jump larger than the wall time allows (skipped) counts for
nothing. It is read at the last moment before the test ends a visit. No seek occurred in the run.

**Per viewer and visit** (recorded = the visit's own count in the stored record):

| Viewer, visit | Context | Final reporting trigger | Observed | Recorded | Difference | Result |
|---|---|---|---|---|---|---|
| F, visit 1 | live | reload | 116.9 s (read up to ~1.5 s before the page actually unloaded) | 118 s | +1.1 s (0.9%) | within 3 s; "not above observed" not strictly shown, see below |
| F, visit 2 | live | tab closed | 126.9 s | 125 s | -1.9 s (1.5%) | pass |
| G | live | session end, then 74 s on the ended screen, then navigation away | 357.5 s | 356 s | -1.5 s (0.4%) | pass |
| H | live | session end | 357.3 s | 356 s | -1.3 s (0.4%) | pass |
| H, replay to the pause | replay | replay pause | 39.0 s | 39 s | 0.0 s | pass |
| H, replay whole | replay | tab closed | 74.3 s | 73 s | -1.3 s (1.7%) | pass |
| I | live | tab hidden for 40 s, return, navigation away | 77.8 s | 77 s | -0.8 s (1.0%) | pass |

Before the correction the same kinds of visit were short by 8 to 30 seconds (§26.46, §26.47).

**By criterion.**

1. *Recorded not above observed*: holds for six of seven rows. For F's first visit the recorded 118 s is
   1.1 s above my last reading; the reading was taken before the reload was issued and the old page went
   on playing until it unloaded (by position, at most 118.9 s by then). Consistent, not demonstrated: a
   limit of the test's reading, not evidence of over-counting.
2. *Within about three seconds*: all seven rows, largest 1.9 s.
3. *Paused, buffered, skipped excluded*: H paused for 20 s; observed 39.0 to 39.2, recorded stayed 39.
4. *Before a reload preserved*: F's first visit stayed 118 s to the end; total 243 s of 243.8 observed.
5. *Session-end report*: G and H went from 327 s (the last interval report) to 356 s on the request made
   at the end, which the server took after the end, inside the grace.
6. *Ended screen adds nothing*: G stayed 74 s on it; 356 s throughout, observer unchanged at 357.5.
7. *Live and replay separate*: H live 356 s unchanged while the replay record grew to 73 s.
8. *Replay pause and final*: the pause report arrived one second after the pause (35 to 39); the report
   as the tab closed carried 47 to 73.
9. *Hidden tab and return*: the hidden-tab report went by `sendBeacon` (seen as such by the browser's
   network log) with 20 s; the player kept playing while hidden; the request on return carried 60 s;
   total 77 s against 77.8 observed. No double count.
10. *Duplicates, lower, out of grace; higher in grace*: G's last report repeated and an earlier lower one,
    inside the grace: no change (same revision). A count higher by 2, 76 s after the end (G) and higher by
    3 (I): no change. A count higher by 2 inside the grace (I, 8 s after the end): taken, 77 to 79. These
    were requests replayed by the test, not sent by a page; G and H in criterion 5 are the page's own.
11. ***FAILS.*** The replayed in-grace report for I was shaped like the page's live report and carried
    "offer seen". It created no live stage (I still has neither the pitch nor the live offer stage) and no
    position, but it DID create `after_session_offer_seen` for I, who left 280 s before the end and never
    saw the ended screen; the session's count went 2 to 3. Cause, read in the code and not changed:
    `beacon_flags` takes any current-runtime request after the session with "offer seen" and no replay
    marker as the ended screen's, without telling the ended screen's own request from a late live report.
    A real page can do this only when its last live report, with the offer showing, is sent as the viewer
    leaves in the final moments and arrives after the end. The automated test "no stage from a late
    count" did not send "offer seen", so it missed it. Evidence kept: `acc_3_after_end.json`,
    `acc_3_in_grace.json`, the run's log. No change proposed here.
12. *Recount*: matches, no differences. Playback: live measured 4 of 4, replay 1 of 4.
13. *Stamped current*: yes, from the first reading at +35 s to the end.
14. *Existing sessions*: the 11 existing session records and the 123 existing registrations are
    byte-identical before and after.
15. *Lambda errors*: 177 invocations, 0 errors, 0 throttles, no error or permission line.

**Browser-verified** (a real Chrome page did it): reload, tab close, navigation away, tab hidden and
return, the session's end, the ended screen, replay entry, replay pause and resume, `sendBeacon` delivery
of the hidden-tab report. **Verified on DEV by replayed requests** (the server's behaviour, not a page's):
duplicates, a lower count, out-of-grace, a higher count in the grace, the failure in 11. **Automated
only**: the `keepalive` fallback when `sendBeacon` is refused or absent, the grace after a REPLAY closes
(this replay closes a day later), the eight-visit consolidation, reports out of order, older pages.
**Not decided by this run**: whether F's tab-close report was needed (its last interval report had
landed 3 s earlier); whether a final report at reload or navigation travelled by `sendBeacon` or by the
fallback (the browser's log loses requests made while a page is torn down; the server received them).

**Side effects of the replayed requests, on this run's disposable registrations only:** I's playback is
79 s (77 measured, 2 from the test's request), I carries the after-session stage described in 11, and
the presence figures of G and I were moved by those requests (presence is the older, unchanged figure).

**Unaffected.** Bucket: only this fixture's page and thank-you page, from the event save. The eight
checkouts as before (six open and unpaid, two expired). Playback stays a measured duration, best-effort
when a browser is terminated: not exact coverage.

**Cleanup inventory, added (nothing cleaned):** session `occ_disp1797886560`; registrations
"Disposable Analytics Test F3, G3, H3, I3".

### 26.52 Playback measurement accepted; criterion 11 is a material defect: investigation and proposal (2026-12-21, nothing built)

**Accepted by the author:** the playback measurement improvement, on the browser results of §26.51. All
seven checkpoints are within the three-second tolerance. **Criterion 1 is recorded as not fully
demonstrated**: the observer's final reading preceded the actual termination of the page (F's first
visit); there is no confirmed evidence of over-counting. The full run is not to be repeated for this.

**Criterion 11 is a material analytics integrity defect.** The reporting grace exists to recover playback
seconds and nothing else.

**Values affected by the test's replayed (synthetic) requests. Kept as evidence, not to be corrected:**

| Registration (session `occ_disp1797886560`) | Value | Measured | Stored | From the synthetic requests |
|---|---|---|---|---|
| I3 | live playback | 77 s | 79 s | +2 s (in-grace report) |
| I3 | stage `after_session_offer_seen` | absent | present | created (this is the defect) |
| I3 | presence | 73 s | 141 s | +68 s |
| I3 | presence record's furthest position | 78 | 200 | the position the test sent |
| G3 | presence | 322 s | 360 s | +38 s |
| the session | `n_after_session_offer_seen` | 2 | 3 | +1 (I3) |
| the session's recount | live playback total | 1,032 s | 1,034 s | +2 s |

F3 and H3, and every playback figure of G3 and H3, are as the pages reported them.

**How late reports are classified today** (`src/handlers/leads.py`, `webinar_sales.beacon_flags`):

- The number and the stages are already two separate steps: `_measure_playback` takes the count, then
  `beacon_flags` is asked independently what the same request is evidence of. The grace lives only in the
  first. The second knows nothing about it: after the session's end it reads ANY current-page request
  with "offer seen" and no replay marker as the ended screen's.
- Two real request shapes reach it carrying the LIVE player's "offer seen":
  1. *the live report itself* (no `action`): sent every 30 s, and as the page leaves. It arrives after the
     end only when the viewer leaves in the last moments. This is what the test reproduced.
  2. *the first request at the end* (`action: room`, sent while the page still shows the live player): it
     is how the last live seconds arrive (criterion 5), and it copies the live player's "offer seen".
     Found by reading; not separately reproduced. G3 and H3 received the stage on this request, and then
     really were on the ended screen with the offer.
- A late REPLAY report (after the replay closes) creates no stage today: the phase is then closed and no
  stage is counted in it.
- The ended screen's own request and every replay request are `action: room`; neither is ever a live
  report. So the shape tells them apart, with no timestamp from the page.

**Presence.** `record_attendance` adds the time since the previous report (up to 90 s) for every request
that is not `action: room`, and records its position, with no regard to whether the session is still
running. A page sends such requests only from the live player, so real presence is right, except that a
live report arriving after the end adds the seconds up to its ARRIVAL, not up to the end. The test sent
several after the end, 68 s apart, and they were added as time in the room. This predates the playback
correction and was not changed by it. It does contradict the definition (presence is time in the room
during the session): nobody was in the room.

**Proposed correction, server-only, no page change, no new field, no new counter:**

- *A.* After the session's end, a request shaped as a live report is a number and nothing else:
  `beacon_flags` returns no stage for it (an older page is still marked as older).
- *B.* A request from which a late live count is TAKEN (it raises that visit's stored count, inside the
  grace) is likewise a number only: no stage is counted from that request. The ended screen's later
  requests carry the same count, raise nothing, and count the after-session stage as now.
- *C.* Presence stops at the session's end: time is added up to the end and no further, and a report
  after the end does not move the presence record's position.

**Known residue of B, stated:** the first request at the end creates the after-session stage from the
live flag when it carries no new second (the last interval report landed within the same second, about
one session-end in thirty) or is a retry after a lost answer; and it matters only if the viewer then
does not see the ended screen's offer. Closing it exactly needs the page to say which screen it is on (a
page protocol addition and a re-render); not proposed.

**Cost.** No additional request or write; a late report now writes fewer items. Code only: +0 bytes, +0
resources; a changeset would show the 81 function `Code` changes and the 16 dynamic entries.

Nothing built, deployed or re-rendered. Awaiting the author's decision.

### 26.53 Parts A and C built locally; Part B revised: the page must say it is on the ended screen (2026-12-21, not deployed)

**Approved by the author:** A and C for local implementation; B to be re-proposed, not tied to whether a
request raises the stored count. Commit `9b5c4f66`. Not deployed; no page re-rendered.

**A, built.** After the session's end a request shaped as a live report (no `action`) counts seconds
inside the grace and no stage (`beacon_flags`). An older page is still marked as older.

**C, built.** Presence stops at the session's end, by the server's clock (`record_attendance(...,
until=)`, the end passed by the handler for a scheduled session only). A report after the end adds the
time up to the end and no further, does not move the presence record's position, starts no record for a
registration that had none, and writes nothing when it changes nothing. During the session, and for an
event with no scheduled session, presence is counted exactly as before. No stored record is touched.

**Tests.** 15 more (13 in `tests/test_webinar_metrics.py`, now 108; 2 in `tests/test_webinar_attendance.py`): the
exact DEV failure with "offer seen" present; the same repeated and after the grace; the ended screen
still counted once, also after a late live report; the replay still entered and watched; an older page;
a late replay report (a number, no stage, no presence); the recount; presence during the session, at the
end, after it however the reports are spaced, with no prior record, and with no scheduled session. Each
new test was checked to FAIL with its fix switched off. Full suite on the committed revision: 12,453
passed, 3 skipped, 1 deselected. `template.yaml` untouched: 325 resources, NORMAL; the local estimate is
the usual 85 bytes above the deployed measure, so +0 bytes and +0 resources expected.

**A correction of §26.52.** I wrote that the first request at the session's end "copies the live
player's offer seen". For the ordinary case that is wrong. The page switches to the ended screen by its
own (server-corrected) clock BEFORE it asks, and that request says "offer seen" only when the card is on
that screen in a tab that is being looked at. G3's and H3's stage came from exactly that: the run's
samples show both on the ended screen, card showing, tab visible, in the second of the request. Their
stage is genuine.

**What the existing protocol can and cannot tell apart.**

| Request | How it is known today |
|---|---|
| live playback report | no `action` (now a number only after the end: A) |
| replay engagement | `action: room` with `replay: true`, the page's statement that the viewer entered the replay |
| ended screen | `action: room`, no replay marker |
| a question asked from the live screen (paused player; within a second or two of the end) that lands after the end | `action: room`, no replay marker: THE SAME as the ended screen, and it carries the live player's "offer seen" |

The last two cannot be told apart, by shape or by anything the server stores: it keeps no record of
which screen it last sent a registration to. So the existing protocol is not enough.

**Revised B, proposed, NOT built: the page says when it is on the ended screen**, as it already says
when the viewer has entered the replay.

- *Page*: the after-session request carries `screen: "ended"` when, and only when, the page is showing
  the ended screen. One expression, beside the existing replay marker. Nothing else in the page changes.
- *Server*: the after-session "offer seen" stage is counted only when ALL hold: the request is
  `action: room`; it carries `screen: "ended"` and "offer seen"; it is from a current page; it carries no
  replay marker; the SERVER's clock puts the session after its end with the room not closed; the session
  is frozen with an offer; the registration is the proven one, not archived. The statement is never
  believed against the clock: "ended" said during the running session counts nothing after-session.
- *A request without the statement* (the question from the live screen, a retry of it, one with or
  without new seconds) is a number where it carries one, and no stage. No dependence on stored counts.
- *Someone who leaves in the transition*: if the page never showed the ended screen, nothing says
  "ended" and nothing is counted. If it did show it, with the card, in a visible tab, that IS the offer
  seen on the ended screen, as every "seen" stage is an instant and not a dwell.
- *Older pages*: below the current runtime, exactly as now (marked older, nothing counted). Pages of the
  current runtime rendered BEFORE this change do not say "ended", so they stop counting the
  after-session "offer seen": an undercount, never a false count. Only DEV fixture pages are in that
  state (no production page carries the current runtime), and they are re-rendered with the change.
- No new endpoint, service, counter or stage. Checkout attribution, the replay stages, playback and the
  recount are untouched.

**Tests for B (to be written with it):** the end request with new seconds, and with none; the same
request retried after a lost answer; the ended screen saying "ended" (counted once); "ended" said while
the session still runs (not counted after-session); a viewer gone before the ended screen; the question
from the live screen landing after the end with "offer seen" (no stage); a current page that does not
say it; an older page; and, in the page harness, that the page says "ended" on the ended screen and
never on the live, waiting or replay screens.

**Cost.** A few more bytes per after-session request; no additional request or write. Code only, +0
bytes and +0 resources. Either order of deployment and re-render is safe: a page saying "ended" to
today's server is ignored; a page not saying it to the new server undercounts until re-rendered.

### 26.54 Revised Part B built locally: the page says it is on the ended screen (2026-12-21, not deployed)

**ACCEPTED: the local implementation of parts A, B and C was accepted by the author 2026-12-21, subject to
deployment and final acceptance. The temporary after-session undercount between the backend deployment
and the re-render is accepted for the two designated DEV fixture pages only.**

**Approved by the author.** A and C (§26.53) accepted, subject to deployment and final acceptance. Commit
`3cd23ccb` (on `9b5c4f66`). Not deployed; no page re-rendered; no session, registration, checkout or
payment created.

**The page.** The after-session request carries `screen: "ended"` when, and only when, the page is
showing the ended screen, the replay has not been entered and the tab is being looked at. Never from the
live, waiting or replay screens. When "offer seen" is said is unchanged: the card on screen, in a
visible tab.

**The server.** The after-session "offer seen" stage is counted only when all of this holds: the request
asks what to show (it is not shaped as a live report); it says `screen: "ended"` and "offer seen"; it
carries no replay marker; it is from a page of the current runtime; this server's clock puts the session
after its end with the room still open; the session is frozen with an offer; and, as for every request,
the registration is the proven one, in its own mode, not archived. Counted once per registration, as
before. Whether a request raises a stored count decides nothing; the seconds are taken, or not, by
`_measure_playback` on its own rules. The statement reaches `beacon_flags` and nothing else: the room's
answer, the recording, the offer and checkout never see it.

**Compatibility: a temporary undercount, stated.** A page of the current runtime rendered BEFORE this
change cannot say "ended", so against the new backend it stops counting the after-session "offer seen".
There is no fallback to the ambiguous reading. It is an undercount, never a false count, it is not
flagged in the figures, and it lasts until that page is rendered again. Pages in that state: the DEV
pages rendered since 2026-12-20 (the two designated fixture pages; the offer fixture's was last rendered
by its event save at 1:49 PM on 2026-12-21). No production page carries the current runtime. Pages below
the current runtime are handled exactly as before (marked older, nothing counted). **Sequence preferred by
the author:** backend first, then the two fixture pages re-rendered, each under its own authorization.
Between the two steps the undercount applies to those pages.

**Tests.** 19 more (127 in `tests/test_webinar_metrics.py`): the request at the end with new seconds, and
with none; the same retried; someone gone in the transition; the ended screen counted once over repeated
reports; the ended screen carrying the last seconds (both taken, each on its own rule); "ended" with no
"offer seen"; with a replay marker; while the session still runs; after the room has closed; shaped as a
live report; a current page that does not say it; an older page that does; a session frozen with no
offer; the room's answer identical with and without the statement at five moments; no checkout from it
once the room has closed; the recount; and in the page harness: said on the ended screen with every
"offer seen", never before the end, never on the live, waiting or replay screens, never from a hidden
tab. The server rule and the page statement were each switched off, and the statement forced always on:
the tests fail each time. All A and C tests pass unchanged apart from the ended-screen requests in them
now saying so.

**Measured.** Full suite on the committed revision: 12,472 passed, 3 skipped, 1 deselected.
`template.yaml` untouched: 325 resources, NORMAL; local estimate the usual 85 bytes above the deployed
measure: +0 bytes, +0 resources expected. A changeset will list the 81 function `Code` changes and the
16 dynamic entries. Cost: one short field on after-session requests from the ended screen; no additional
request or write.

**Next, each needing authorization:** the DEV backend deployment of `3cd23ccb`; the re-render of the two
fixture pages; the two-viewer targeted acceptance.

### 26.55 Parts A, B and C deployed to DEV (2026-12-21, 2:39 PM MST)

**PASSED: the deployment verification was accepted by the author 2026-12-21.**

**Authorized by the author for the DEV application stack only.** Implementation through commit `3cd23ccb`
(later commits are documentation only: no difference under `src/`, the templates, `deploy/` or
`scripts/`). Changeset `samcli-deploy1797889045`, executed 21:39:11 UTC. No page re-rendered; no session,
registration, checkout or payment created; data stack ("no changes to deploy"), dashboard and image
service untouched; production untouched.

**Before execution.** Working tree clean. No session running; the next one on DEV starts in about 11
days. Tonight's replay closing checks are more than five hours later. Snapshots taken: bucket listing
(125 entries), the two fixture pages' file hashes, the session records of both fixtures, all 127
registrations with their credentials (the F3 to I3 evidence among them), purchase records, the state of
the eight checkouts, the processed template, the physical state of the 16 dynamically evaluated
resources.

**Reported as `deploy/README.md` requires.**

1. *Actual template changes*: 81, the `Code` of the 81 Lambda functions (`S3Key`), and nothing else.
   325 resources before and after; parameters, outputs, conditions and mappings equal; +0 bytes.
2. *Dynamic dependency entries*: 16, the same set as in the accepted changeset `samcli-deploy1797882513`,
   and every entry's details identical to it: 7 `AWS::Lambda::Permission` (`SourceArn`, replacement
   conditional), 7 `AWS::Events::Rule` (`Targets`), `RestApi` (`Body`), `ProductsFunctionRole`
   (`Policies`). Their definitions are identical in both processed templates. (One of the 81 functions,
   `ProductsFunction`, also carries a dynamic `Role` detail beside its code change, as it did before.)
3. *Observed resource operations*: 81 functions updated; the stack's own three events; **no event for any
   of the 16**: none updated, replaced, created or deleted. No failed or rollback event.

**After execution.**

- Stack `UPDATE_COMPLETE`. Deployed processed template equals the proposed one: **645,620 bytes, 325
  resources, NORMAL** (+0, +0).
- The 16, physically, before against after AND against the state after the previous deployment:
  identical. Seven rules ENABLED on their schedules, one target each, the same function; each function's
  policy carries its one invoke permission for its rule. `RestApi`: 218 paths, 247 methods, same
  definition hash, same deployment on the stage, one authorizer. `ProductsFunctionRole`: the same 4
  inline policies (same hash), the same 2 managed policies, the same trust policy.
- Code: the 302 source files of each of five functions (Leads, Checkout, StripeWebhook, Events,
  EventReminders) are identical to the commit, and carry both new rules; all 81 functions Active with a
  successful last update.
- Scheduled work in the 17 minutes after execution: both 5-minute rules on every cycle, all four
  15-minute rules on theirs, at the same minutes as before; one function invocation per firing (one pair
  falls either side of a minute boundary; one sweep began in the very second of the execution and
  completed). The daily rule was not due: intact, not exercised. 0 failed rule invocations.
- All 81 functions since execution: 17 invocations, 0 errors, 0 throttles; no access-denied,
  not-authorized, time-out, traceback or error line in any of the 81 log groups.
- Data against the snapshots, compared after the sweeps had run: bucket listing identical; the two
  fixture pages' files identical by hash; session records identical; all 127 registrations identical,
  credentials and the contaminated F3 to I3 values included; purchase records identical; the eight
  checkouts in the same states (six open and unpaid, two expired). The sweeps wrote nothing to any of
  these, so nothing is attributable to them or to the deployment.
- Existing pages against the new backend: both fixture pages served; the room's question, asked as the
  pages ask it, is answered `replay` with the recording and the offer for three earlier sessions and
  wrote nothing; the performance read answers for the three fixture events, session qualities unchanged.

**The temporary compatibility interval began at 2:39 PM MST on 2026-12-21** and lasts until the two
designated fixture pages are rendered again. Both pages, as served, do not yet say `screen: "ended"`.
Until then a viewer of either page who sees the offer on the ended screen is NOT counted in the
after-session "offer seen" stage: an accepted undercount, on these two DEV pages only. Nothing else is
affected: no viewer is on either page, and no session is due.

**Next, needing authorization:** re-render of `page_DISPofferDev1` and `page_LW7B6Wse3Gk`. P5 and P6 stay
open.

### 26.56 The two fixture pages re-rendered with the ended-screen statement; the compatibility interval closed (2026-12-21, 3:14 PM MST)

**Authorized by the author for `page_DISPofferDev1` and `page_LW7B6Wse3Gk` only.** No session,
registration, checkout or payment created.

**Before.** Captured: the four files' hashes, the bucket listing (125 entries, unchanged since the
deployment), session records, the 127 registrations, purchase records, checkout states: all still
identical to the snapshots taken before the deployment. The closing checks ask the server and the
checkout links are Stripe's: neither depends on these files.

**A correction of my "no session is running" checks.** They read each event's explicit list of sessions.
The Disposable Webminar (`ev_sX4tdvEBs3n`) also has an hourly RECURRING schedule, which those checks did
not see. Its 3:00 PM session (about 19.5 minutes long) was inside its window when the pages were rendered
at 3:14 PM. Nobody is registered for it: that fixture's registrations are for six sessions, the latest
of which started on 2026-12-20, so no viewer was or could have been in a room. The 2:39 PM deployment
fell between two of those hourly sessions. The statement that should have been made each time is "no
session with a registration is running", and that held.

**Completion.** Requests taken at 22:14:10 UTC; files rewritten in the bucket at 22:14:15 (offer fixture)
and 22:14:17 (Disposable Webminar). The two room pages changed; the two thank-you pages were rewritten
byte-identical; the other 121 entries are untouched.

**What changed in each room page**, from the previous stored version: the one added line (the statement)
and the schedule every render refreshes (sessions that have passed are no longer offered). Nothing else.

**The served code** (bucket and both public addresses, HTTP 200):

- the statement is present once, in the after-session request only, under exactly this condition: the
  page is showing the ended screen, the replay has not been entered, and the tab is not hidden. There is
  no other place a page says `screen: "ended"`;
- unchanged: the last report on tab hidden and on page hide, `navigator.sendBeacon` with the `keepalive`
  fallback, the acknowledged-count bookkeeping, the reporting interval expression character for
  character (30 seconds), the runtime marker.

**Unaffected.** Session records identical. All 127 registrations identical to the pre-deployment
snapshot: credentials, analytics and the contaminated F3 to I3 values. Purchase records identical. The
eight checkouts in the same states. Since the request: 21 invocations, 0 errors, 0 throttles, no
permission, time-out or error line.

**The compatibility interval: 2:39:11 PM to 3:14:17 PM MST on 2026-12-21, 35 minutes 6 seconds** (to
3:14:15 for the offer fixture's page). In it the registration endpoint's function ran ten times, at
21:57:14 to 21:57:25 and 22:13:50 to 22:13:56 UTC: all ten are this work's own verification reads and
its three read-only room questions (none said "offer seen"). No registration was updated in the
interval. **No engagement report from any viewer was received, so no actual undercount occurred.**

**Next, not authorized:** the targeted two-viewer acceptance of A, B and C.

### 26.57 Targeted acceptance of parts A, B and C on DEV: PASSED on every criterion (2026-12-21, 3:44 PM MST session)

**PASSED: formally accepted by the author 2026-12-21.** See §26.58 for the closure and its qualifications.

**Authorized by the author:** one new six-minute session on `ev_DISPofferDev1` (`occ_disp1797893040`,
event revision 6, 9 sessions), two simulator registrations ("Disposable Analytics Test J5, K5"), the
fixture's own page re-render from the event save, the specified synthetic requests. No checkout, no
payment; nothing implemented, deployed or cleaned. Before it: sessions overlapping the run were checked
from the written lists AND the recurring schedules: none.

**J: left early, never saw the ended screen.** Watched to +112 s (offer seen during the session at
+91 s), then navigated away. Captured immediately after leaving, before any synthetic request:

| J | Observed | Recorded |
|---|---|---|
| live playback | 108.8 s | **108 s (measured)** |
| presence | | 104 s, furthest position 108 |
| stages | | live attended, live pitch, live offer seen |

Then, with J's own credential, sent by the test (synthetic):

| When | Request | Live playback | Stages | Presence / furthest | Result |
|---|---|---|---|---|---|
| +200 s, session running | question saying `screen: "ended"`, "offer seen" | 108 | unchanged | 104 / 108 | pass: the server's clock decides |
| end + 8 s | live report shape, "offer seen", position 300, +2 s | 110 | unchanged | 104 / 108 | pass (A, C) |
| end + 14 s | live-screen question, no statement, "offer seen", +1 s more | 111 | unchanged | 104 / 108 | pass (B, new seconds) |
| end + 20 s | the same, no new seconds | 111 | unchanged | 104 / 108 | pass (B, no new seconds) |
| end + 26 s | the same again (a retry) | 111 | unchanged | 104 / 108 | pass (B, retry) |
| end + 75 s | live report shape, +3 s more | 111 | unchanged | 104 / 108 | pass (out of grace) |

**J's playback is 108 s measured and 3 s synthetic (stored: 111 s).** J never received the after-session
stage. One thing the first post-session request did change, stated: the presence record's internal
"last seen" time moved from +112 s to the session's end (+360 s). No time was added (the gap is beyond
the 90 s tolerance) and the position did not move. That time is bookkeeping: nothing reads it but the
next presence calculation, and no screen shows it.

**K: the genuine ended screen.** Watched to the end, stayed 46 s on the ended screen (card showing, tab
visible, replay not entered), then left.

- K's page said `screen: "ended"` on exactly two requests, at +360 s and +390 s, both after the end,
  both questions, both with "offer seen". None of its 22 requests before the end said it. J's page
  never said it.
- The last live seconds: 327 s (last interval report) to 356 s on the request at the end; observed
  357.2 s (1.2 s under).
- The after-session "offer seen" stage: counted on the first of the two requests, and once.
- On the ended screen: live playback stayed 356 s, presence stayed 322 s (it comes from the live
  reports, the last at +330 s; under the session's 360 s), observer unchanged at 357.2 s.

**The session.** After-session "offer seen": **exactly 1, K's**, at every reading from the end to the
last. Live stages 2/2/2 as when J left. Stamped current throughout. Recount: matches, no differences
(live playback 467 s = 356 + 111, measured 2 of 2; replay unavailable, not zero).

**Everything else.** The 12 existing session records and the 127 existing registrations (F3 to I3
included) byte-identical. Bucket: only this fixture's page and thank-you page, from the event save.
Checkouts unchanged. 93 invocations, 0 errors, 0 throttles, no error or permission line.

**Kinds of evidence.** Browser-verified: K's statement, its timing, the genuine stage, the session-end
seconds, the ended screen adding nothing; J's measured playback and departure. Verified on DEV by
replayed requests: every row of J's table. Automated only: the cases in §26.54 not exercised here (a
session with no offer, the room closed, an older page, a replay marker beside the statement).

**Procedure.** `deploy/README.md` now requires the session check before a deployment or re-render to
read computed recurring sessions as well as written ones, and to report registrations per overlapping
session.

**Cleanup inventory, added (nothing cleaned):** session `occ_disp1797893040`; registrations
"Disposable Analytics Test J5, K5" (J5 carries 3 synthetic seconds).

### 26.58 Three analytics defects CLOSED; what P5 and P6 still need (author, 2026-12-21)

**Closed by the author:** the playback undercount (§26.47 to §26.51), the late-report engagement
classification (§26.51 criterion 11, §26.52 to §26.57) and the presence boundary (§26.52, §26.53). Parts
A, B and C are accepted as implemented, deployed and verified on DEV (commit `3cd23ccb`). No further
playback or engagement testing is required. The deployment procedure's recurring-session check is
accepted.

**Qualifications that stay with this acceptance:**

- Playback duration is measured, and best-effort when a browser is terminated. It is not guaranteed
  exact, not unique coverage of the recording and not a completion percentage.
- Criterion 1 of §26.51 (recorded never above observed) is not fully demonstrated: for one visit the
  observer's last reading preceded the page's actual termination. No over-count was confirmed.
- Coverage is of three kinds and is recorded as such in §26.51 and §26.57: verified in a browser,
  verified on DEV by replayed (synthetic) requests, and held by automated tests only.
- J5's stored playback is 108 measured seconds plus 3 synthetic seconds.
- The F3 to I3 records carry values from synthetic requests (§26.52). They are historical test evidence
  and stay as they are until an authorized cleanup.
- **Accepted implementation detail, not to be corrected:** a live report that arrives after the session's
  end moves the presence record's internal "last seen" time to the session's end. It adds no presence,
  moves no position, creates no stage and reaches no customer-facing figure.

**Remaining acceptance gates for P5 and P6** (mandatory unless marked otherwise; reconciled from §26.32,
§26.36, §26.41, §26.47):

*1. Test payments, the author's, in Stripe test mode.*

| Checkout | What it proves | Expires (MST) |
|---|---|---|
| `cs_test_a0YLyDMH…`, in-session offer, $5.00 | a completed purchase from the webinar offer: order attribution, session and registration records, fulfilment, the room's thanks. Engagement context must stay unknown (created before the field existed) | 2026-12-21 8:12:06 PM |
| `cs_test_a02Fx9g5…`, after-session, $5.00 | the same for an after-session purchase; engagement context likewise unknown | 2026-12-21 9:29:41 PM |
| `cs_test_a02hOPg8…` (viewer C1), from the replay, $5.00 | the engagement context `replay` carried from a PAID checkout to the order, the session's purchase record and the registration; "After-session sales" one purchase, one buyer | 2026-12-21 11:29:37 PM |

Not asked to be paid, and expiring unpaid by design: `cs_test_a0u6inkc…` (8:14:46 PM), `cs_test_a0lMBLUg…`
(11:27:46 PM), `cs_test_a0YvHusl…` (2026-12-22 12:30:15 PM). No replacement checkout is to be created.

*2. Signed-in dashboard checks, the author's.*

- P5: the fixed navigation rail; Sunday-first weekdays; cover image crop, including the re-crop
  correction of §26.36; inline Site creation and its automatic association (the records support both;
  the author's word closes it); draft restoration; the deletion dialog.
- P6: Publish from the panel; upcoming and completed sessions in time order; the Locked indicator; test
  mode visibly marked; the three readiness lines (explanation, fix, destination step, readiness
  restored); the ordinary-event smoke test (create, edit, reopen, delete); the Masterclass under
  "Earlier sessions"; the caveat note on a session's figures on the sandbox dashboard (§26.45).
- Read-only pre-check for "Earlier sessions", done today: the Masterclass's two 18 December sessions
  (10:00 AM and 4:00 PM, two registrations each) have left the main list and are returned as history,
  so they should now be under "Earlier sessions"; the 19 December session is still in the main list.

*3. Tonight's replay closing checks* (read-only, procedure in §26.43): 8:12 PM for the close at
8:14:00 PM, 9:27 PM for 9:29:00 PM, 9:40 PM for 9:42:00 PM MST. They run only while the working session
that scheduled them stays open; otherwise they are resumed by hand from §26.43. Results, with the D5
limitation, are recorded after the last.

*4. Other mandatory criteria.* After each payment: the read-back (order attribution, registration and
session purchase records, counters once, receipt and delivery evidence, the room's thanks). Then the
author's closure of P5, and of P6 after it.

*5. Afterwards, each on explicit authorization:* the fixture cleanup from the inventory, and the Site
allowance rollback in the order of §26.30 (disposable webinar, then the disposable Site, then `sites`
removed only if still 4, then verification that 3 is restored and nothing is locked).

**Not gates. Deferred, in `plans/TODO.md` or for P7:** the registration rate and the separate tax figure
(approved in principle, not to be built); the sleeping-tab admission limitation; the live-delivery
cancelled-link screen; the product wizard's own cropper; the "Copy to Live" wording; protected media
delivery (D5); the image-service steps (Step 1 awaits the author's signed-in upload and crop; Steps 2
and 3 unauthorized); and the P7 items: server-side Unpublish protection, the SSRF and media-ownership
security review, the controlled re-render of every published webinar page after the backend.

### 26.59 The dashboard checklist of §26.58 reconciled against earlier evidence (author, 2026-12-21)

The inventory of §26.58 is accepted by the author, subject to this reconciliation. Read-only; nothing
built, deployed, created or cleaned. The three test checkouts were handed to the author for payment
(links not recorded here); a before-payment snapshot was taken.

**Closed on the author's statement of 2026-12-21** (seen in the earlier signed-in walkthrough; no later
correction touched them):

- the fixed navigation rail;
- Sunday-first weekdays;
- inline Site creation and its automatic association, exercised when the final acceptance fixture was
  made (the records of §26.32 agree: the Site "Webinar Acceptance Test", with that webinar's page as its
  one route).

**Already accepted in the record, not to be repeated:** the pulsing "In progress" dot, the fixed header
and footer, the h:m:s presentation and entry, R9 (§26.27, §26.28); the session-cancellation dialogs
(§26.25); Test 6, the dialogs replacing the browser's own (§25.24); Test 7, the refused Unpublish
(§26.19); a checklist row opening its step and "Back to overview" returning, with the saved value shown
on reopening (§26.32); the analytics panel and its Advanced-editor copy (§26.16); the signed-in journey
of the Masterclass: wizard, inline product, preview, publish, registrations, purchases, fulfilment,
reopening (§26.27).

**Needs a look BECAUSE of a later correction:**

- *Cover image crop.* The first attempt found the defect; the correction (§26.34) is on the DEV
  dashboard since §26.36 and has not had its signed-in check. One upload and crop on the sandbox
  dashboard also completes the image service's Step 1.
- *The caveat note on a session's figures* (§26.45): added by the analytics correction, never seen
  signed in.

**Never verified, no evidence in the record:**

- P5: draft restoration (leave a draft at a step, "Continue setup", same step, entries intact); the
  deletion dialog.
- P6: Publish from the panel; upcoming and completed sessions in time order; the Locked indicator; test
  mode visibly marked; the three readiness lines; the ordinary-event smoke test; the Masterclass's two
  18 December sessions under "Earlier sessions".

**State of the final acceptance fixture, read today and not touched:** still a draft, never published,
no session. So Publish from the panel, the session order, the Locked indicator and the readiness lines
are all still ahead of it. The deletion dialog is the first step of the cleanup of §26.30 (its "kept"
list must show the Masterclass's product), so one deletion, when authorized, serves both.

### 26.60 The three test payments read back (author paid by hand, 2026-12-21, 4:20–4:24 PM MST)

Read-only. Nothing created, deployed, re-rendered or cleaned; no replacement checkout was made.

| | In-session | After-session | Viewer C, in the replay |
|---|---|---|---|
| Session | 8:08 PM, 20 Dec | 9:23 PM, 20 Dec | 11:22 PM, 20 Dec |
| Stripe | complete, paid, test mode, $5.00 received | the same | the same |
| Order | one, paid, `webinar_room` / `regular` | one, paid, `webinar_replay` / `regular` | one, paid, `webinar_replay` / `regular` |
| Engagement context: Stripe, order, session's order record, registration | no key on any of the four | no key on any of the four | `replay` on all four |
| Session counters | 1 purchase, 1 buyer, $5.00 in the room | 1, 1, $5.00 after the session | 1, 1, $5.00 after the session |
| Registration | one purchase, holds the product | the same | the same |
| Receipt | one group, one receipt, one delivery handed to the mailer | the same | the same |

- **Counted once.** Stripe raised one `checkout.session.completed` per checkout, none left pending. Three
  orders exist for the event, one per checkout. The webhook function ran 24 times in the ninety minutes
  around the payments with no error, timeout or throttle.
- **Unknown stays unknown.** The two checkouts made before the engagement context existed carry no such
  key anywhere, as required; nothing was inferred.
- **Viewer C's session** shows "After-session sales" as one purchase by one buyer, and one replay buyer in
  the stages. The event's totals went from nothing to three purchases, three buyers, $15.00.
- **Not exercised:** a redelivered webhook for these three (redelivery was proven earlier on this
  fixture); a refund. The room's "thanks" state was read as its predicate (the registration holds the
  product), not opened in a browser; the author saw all three confirmation pages.
- The three paid checkouts and their orders, receipts and session order records join the cleanup
  inventory.

**Accepted (author, 2026-12-21).** The three payment reconciliations are formally accepted and the payment
acceptance gate is closed, with the qualifications above: no redelivered webhook and no refund were
exercised for these three, and the room's "thanks" state was read as its predicate. The phone-collection
settings found to be ignored at Checkout are a separate functional defect, recorded in `plans/TODO.md`; they
are not a webinar acceptance criterion and nothing is to be built now. Remaining: the signed-in dashboard
checks of §26.59 and tonight's replay closing checks.

### 26.61 Cover image re-crop: signed-in acceptance passed and reconciled; the correction of §26.34 CLOSED (2026-12-21)

The author's signed-in walkthrough on "Webinar Acceptance — Final DEV Test" (sandbox dashboard, 4:38–5:02 PM
MST) passed every check: crop to 16:9, persistence across save and reopen, the whole original recovered
without re-uploading, a 1:1 crop applied and then discarded, a crop cancelled, a fresh upload applied and
saved. Read-only reconciliation afterwards; nothing built, deployed or cleaned.

- **Operations.** The image service answered 15 requests, all 200: three crops of the existing photograph
  (16:9 at 4:39 PM; 1:1 at 4:46 and 4:55 PM), one upload at 5:00 PM and its 16:9 crop at 5:01 PM, the rest
  status reads. The upload proxy ran 15 times, one per request. The walkthrough describes two crops of the
  existing photograph; the service shows three, the third most likely a repeat.
- **Originals.** Both originals are in place in source and delivery storage, one version each, no delete
  marker: the existing photograph untouched since 20 December, the new one written once at 5:00 PM.
- **Final reference.** The registration product holds one image, the new upload's 16:9 derivative. It is
  served as a 1600 × 900 WebP. The new original is 1376 × 768, so the derivative is slightly enlarged.
- **Discarded and cancelled crops.** Their files exist in storage and no document refers to them. Storage
  keeps no history of a document, so the restored thumbnail after "Discard" is the author's observation;
  what is read back is that the last write (5:01:47 PM) holds the saved image and nothing else.
- **Errors.** None: 186 invocations across the DEV app in the window, the image service's functions 16, no
  error, timeout, throttle or refusal.
- **Unchanged.** Of 19 events, 47 products, 36 offers and 39 pages, only this webinar, its own registration
  product and its own registration offer were written. The shared product it sells, every other fixture and
  all 129 registrations were not. No stack changed.

**Two observations, not investigated (nothing authorized):** the webinar's draft page document was last
written on 20 December and still names the earlier 4:3 crop; the registration product carries no
`image_dims` entry for the new cover.

**Closed (author's condition met):** the P5 cover image correction, and the image service's Step 1
acceptance gate. Steps 2 and 3 remain unauthorized.

**Cleanup inventory, added:** the new cover upload and its derivatives (they go with the fixture); on the
existing photograph, three derivative sets made today, two of them referenced by nothing.

### 26.62 The three observations of §26.61 clarified (read-only, 2026-12-21)

The author accepted §26.61 with its qualifications and asked for a narrow, read-only clarification. Code
read, plus one fetch of the draft's preview page. Nothing built, deployed, re-rendered or written.

**1. The draft page still names the earlier photograph: a FUNCTIONAL DEFECT.**

- *Cause.* When the wizard creates the page it copies the cover into the page's own hero element
  (`webinarPageSections`: `hero_media.images`). After that, a save brings only the two button labels and the
  after-registration element into line (`pageWithAnswers`), by design: the page is the tenant's once it
  exists. The cover is not among them. The renderer uses a hero element's own images before the offer's or
  the product's (`hero_media_images`).
- *Observed on the preview, fetched today.* The hero shows the EARLIER photograph (the 4:3 crop of
  20 December). The social image (`og:image`), the image preload hint and the page's embedded offer data
  all name the NEW photograph, because they are read from the product and the offer.
- *So:* Preview page and Publish would both show the old photograph on the page, and the new one when the
  link is shared. A cover changed in the wizard after the page exists does not reach the page, and the
  preload fetches a picture the page does not display. The same holds for a re-crop: the 16:9 crop saved
  and reopened today was never on the page either.
- *Not established:* whether it should be corrected by writing the cover to the page on save (the page
  being unpublished) or by the hero deriving its picture. A design decision; nothing proposed here.

**2. No `image_dims` entry on the registration product: EXPECTED for a cropped image, with one small gap.**

- *Cause.* The dashboard records an upload's dimensions under the upload's own address and, on save,
  keeps only the entries that match an image the product still holds (`imageDimsForUrls`). A cropped
  image has its own address, which matches no entry, so none is saved. This is the shared products store,
  not the wizard; every cropped product image behaves the same.
- *Nothing downstream is missing it for the page:* the renderer reads a crop's size from its address
  (`crop_url_dims`), and the preview's hero image carries `width` and `height` accordingly.
- *The gap:* the social image's size tags (`og:image:width` / `height`) are read from the stored entry
  only, so a cropped cover is shared without them. Minor, platform-wide, not specific to webinars.

**3. The third crop.** Recorded as unexplained: a second 1:1 crop of the existing photograph at 4:55 PM,
processed by the image service, referenced by no document. No cause is asserted. In the cleanup inventory
with the other derivatives made today on that photograph: `custom_1600x900_cc7ca92472`,
`custom_1600x1600_e158755c88`, `custom_1600x1600_da2d641d53` (three formats each).

### 26.63 P5 cover image criterion REOPENED; a correction PROPOSED, not built (2026-12-21)

The author accepted §26.62 and decided: the cover image criterion of P5 is reopened for one defect, the
wizard not carrying a saved cover to an existing page. Cropping itself stays accepted and the image
service's Step 1 gate stays closed. The dimensions gap is a platform-wide backlog item (`plans/TODO.md`).
The third crop is accepted as recorded. Preferred direction: extend the wizard's page synchronization, not
the renderer's precedence. This section is a proposal. Nothing is built, deployed, repaired or re-rendered.

**Where the cover is meant to appear, and what reads it today.**

| Place | Read from | Follows a changed cover today |
|---|---|---|
| Registration product | its own first image | yes |
| Registration offer (`presentation.hero_image_url`) | written by the wizard on save | yes |
| Social image (`og:image`), preload hint | the product | yes |
| Landing page hero | the page's own hero element, a copy made at creation | **no** |
| The page's stored `seo.image` | a copy made at creation (the page editor's fallback) | **no** |
| Confirmation step, room, registration email | none of them shows the cover | n/a |

**Does the model tell a wizard-managed image from a customized one?** No. The hero element stores a list
of addresses and nothing else. The only evidence is equality: the page's hero holds exactly the one image
the wizard last knew as the cover.

**Proposed correction (dashboard only).** In `pageWithAnswers`, beside the button labels:

1. The wizard remembers, in memory only, the cover as it was read from the registration product when the
   documents were read. Nothing new is stored on any record.
2. If the page's hero element holds exactly that one image, it is the wizard's: it is set to the new cover.
   A re-crop is the same case, since a crop has a new address.
3. If the cover was removed, a hero element that is the wizard's is removed (creation makes none for a
   webinar without a cover). If there was no cover and no hero element and one is added, the element is
   inserted where creation puts it.
4. The page's `seo.image` follows by the same test.
5. Anything else (several images, or another image) is the tenant's own choice from the page editor and is
   left alone. No page write is made for the cover.
6. Unchanged behaviour it inherits: nothing is written when the page already agrees (idempotent); a
   published page refuses the save before anything is written, with the existing message; every save path
   (Continue, Save & close, Save and return, Review's Save changes) already goes through `applyChanges`.

**Preview and published page.** The draft's preview is rendered when it is opened, so it follows the page
record at once: no stale preview. A published page is a rendered file and cannot be changed while
published; publishing renders it from the corrected record.

**What this does NOT repair.** A page that has already drifted, like this fixture's, holds an image that is
not the remembered cover, so the rule reads it as the tenant's own and leaves it. Only DEV has webinars.
The fixture needs either the author's own change in the page editor or a separately authorized correction.

**Other wizard-written page fields with the same defect (code reading, not exercised):** the page's name
and `seo.title` ("<title> Landing Page", which the renderer uses as the browser title), `seo.description`,
and the date band's stored `timezone`, which overrides the session's zone when present. Each is copied at
creation and never brought into line. Not part of this proposal unless the author adds them.

**Files.** `dashboard/src/composables/webinarBuilder.js` (the rule and the remembered cover);
`tests/webinar_builder_harness.mjs` and `tests/test_webinar_builder_flow.py`. No backend, schema, renderer
or template file.

**Regression tests.** Change, re-crop, removal and addition of a cover reach the hero and `seo.image`; a
customized hero (another image; several images) is untouched and no page write is made; a second save
writes nothing; a published page refuses before any write; the button-label and after-registration cases
are unchanged; a creation run is unchanged; mutation checks with the rule off.

**CloudFormation impact.** None: 0 bytes, 0 resources. A dashboard build and deploy only.

### 26.64 The page follows the builder: BUILT locally, NOT deployed (2026-12-21)

Authorized by the author: build §26.63 locally with five fields, equality as a conservative inference, no
new stored field, no renderer change. Commit `6b1c8d26`. Two files: `dashboard/src/composables/webinarBuilder.js`
and `tests/test_webinar_builder_flow.py`. The harness needed no change. Nothing deployed, no record
written, the fixture not repaired.

**The five fields.**

| On the page | Authoritative source | Wizard default or customizable |
|---|---|---|
| Hero element's picture | the cover: the registration product's first image | a default the page editor can replace or add to |
| `seo.image` | the cover | a default; the page editor's fallback picture |
| Page name, `seo.title` | "<webinar title> Landing Page" | a default; each can be rewritten in the page editor |
| `seo.description` | the webinar's description | a default; can be rewritten in the page editor |
| Date band's `timezone` (a band with `source: event` only) | the schedule's zone | a default; the page editor has a zone selector |

**The rule.** A stored value is the builder's own copy only if it equals a value the builder itself last
held for that field; then it is set to the current value. Anything else is the tenant's and is not
touched. What the builder "last held" comes from two places:

1. *This tab's memory*: what the documents and the event said each time the tab read them, replaced by the
   current values after each page step.
2. *The stored registration offer* (hero image, headline, subheadline). A save of changes now writes the
   page BEFORE the offer (`SAVE_ORDER`; creation keeps its order). So the offer is the last record to take
   a new value, and after a save that stopped, or a wizard that was closed, a page still showing the old
   value is recognised as the builder's stale copy and not as a customization.

**The cases the author named.**

- *Product or offer saved, page failed, wizard reopened:* recognised through the stored offer; the next
  save brings the page into line. Tested for a failure at the product, the page and the offer.
- *Retry in the same tab:* recognised from the tab's memory. Tested at the same three points.
- *Tenant removed the hero element:* not put back. An element is added only when the builder held no cover.
- *Page edited after the wizard opened:* the page is read again inside the save, so the editor's changes
  are what is merged onto. Theme, another element's text, an own description and an own hero are kept.
- *Several images, or another image:* the tenant's; left.
- *Other properties of the hero element:* only `images` is written. A removed cover removes a bare
  element and leaves one that carries anything else.

**Tests.** 23 new tests in `ThePageFollowsTheBuilderTests`, covering every item of the author's list.
Eleven mutation checks, each switching one part off or ignoring ownership, each failing tests: hero rule
(13), stored offer not consulted (3), save order (5), title (10), description (10), zone (7), ownership
ignored for the hero (3) and for the description (3), shared image (12), hero re-added whenever missing
(1), tab memory not refreshed (1). Wizard file: 108 passed. **Full suite: 12,495 passed, 3 skipped,
1 deselected.** Dashboard lint: 0 errors, the 73 accepted warnings. Build succeeds. Capacity: 325
resources, NORMAL, no template touched (the local estimate reads its usual 85 bytes above the deployed
figure).

**One existing test changed, because behaviour changed.** A published page cannot be modified, and the
wizard already refuses a save that must reach one. The description is now such a change, as are the title,
the cover and the zone: on a PUBLISHED webinar each is refused with the existing "Unpublish the webinar…
Nothing was saved" message, where before the product and offer were saved and the page silently kept the
old value. `test_a_published_webinars_other_changes_are_saved_without_unpublishing` no longer changes the
description. With people booked, Unpublish is itself refused, so these four cannot then be changed until
the sessions finish. **The author's decision before deployment.**

**Limitations.**

1. *The zone has no stored record.* The event is saved as the steps go (Continue), so nothing stored says
   what zone the page was last in line with. A zone changed, saved by Continue, and followed by closing the
   tab before any save of changes, is afterwards taken to be the tenant's and left. Pinned by a test so it
   is not read as a guarantee. Not resolvable without a stored marker or a renderer change; reported, not
   worked around.
2. *The page endpoint has no revision check.* The page is read and written within one step, so the window
   is one request wide, but a page-editor save landing inside it would be overwritten. Existing behaviour
   of every page save on the platform.
3. *A webinar that never had a cover and a hero element the tenant removed look the same* once the cover is
   also gone. A cover added later then adds the element.
4. *Pages already out of line are not repaired* (by decision: no migration). See below.
5. *Equality is an inference.* A tenant who typed exactly the old default into the page editor is
   indistinguishable from the default and would be followed.

**The drifted fixture: proposed one-off correction, NOT performed.** Page `page_gg1e2JZJDAc` (draft, TEST).

- Two values change, both from the earlier 4:3 crop
  (`…/products/0cTApNAsa2a/custom_1600x1200_445f60c076.webp`) to the saved cover
  (`…/products/0cY1hXVLWTI/custom_1600x900_9dee535949.webp`): `sections[1].images[0]` (the hero element)
  and `seo.image`. Its name, title, description and zone already agree with the webinar.
- Method: read the page, change those two values, save it through the app's own page endpoint (the one
  the page editor uses), once. No other record is written; no stack, no re-render (a draft's preview is
  rendered when opened).
- Verification: the page read back differs from the saved copy in those two values and `updated_at`
  only; the preview's hero shows the new picture and no longer names the old one; the event, product,
  offer, Site route and registrations are unchanged; no function error.

**Proposed DEV acceptance (after a separately authorized dashboard deploy to DEV).** On a disposable draft
webinar, signed in on the sandbox dashboard:

1. Change the cover, Save and return: the preview's hero and the shared image show it.
2. Re-crop it: the preview follows.
3. Change the title and description: the browser tab and the page description follow.
4. Change the schedule's zone and save in the same visit: the date band announces the session in it.
5. In the Landing Pages editor give the page its own hero image and its own description; change the
   cover and description in the wizard: the page keeps its own.
6. Remove the cover: the hero goes. Save twice: the second writes nothing (read-back).
7. Publish, then try a cover change: refused with the unpublish message, nothing saved.
8. Read-only reconciliation of each step, and of every other fixture.

### 26.65 Decisions on §26.64; the time zone limitation investigated; a correction PROPOSED, not built (2026-12-21)

**The author's decisions.** (1) The refusal on a published page is accepted for now; safe editing and
republishing of published content is a platform-wide backlog item (`plans/TODO.md`), not P5, and the
Unpublish protections are not to be weakened. (2) The time zone limitation is NOT accepted: an incremental
save must not leave an obsolete zone on the page. (3) The equality inference and the cover/hero ambiguity
are accepted; the page endpoint's missing revision check is recorded in `plans/TODO.md`; no migration.
(4) The implementation of §26.64 is provisionally accepted subject to the zone; the fixture's one-off
correction is approved in principle and not authorized; the DEV procedure gains a zone change followed by
closing and reopening the wizard before the save. Read-only investigation follows. Nothing built.

**What the investigation found.**

- The renderer already has the answer to "which zone": a band with `source: event` and NO stored zone
  announces each session in that session's own zone (`render_event_date`). For a booked session that is
  the zone it was booked in, which is exactly its frozen terms.
- An event save already re-renders the event's published pages (`handlers/events.py`,
  `_republish_pages`).
- The page editor keeps a band without a zone as it is: it loads `""` and saves no zone unless the tenant
  picks one.
- At the moment the wizard saves the event (Continue, Save & close, every save), it holds the event AS
  STORED beside the one it is about to send. So the old zone is known right there, with nothing kept in
  memory across visits.
- On DEV today all six builder-made pages have one such band, and each stores exactly its webinar's
  schedule zone (two drafts, four published). None has drifted.

**Three ways to correct it.**

| | A. Stop keeping a copy | B. A stored marker | C. Copy the new zone at the event save |
|---|---|---|---|
| How | The wizard removes the band's stored zone where it is the builder's copy; new pages store none. The band then follows the session. | The event's builder ledger records the zone the page was last in line with. | When the event save changes the zone, the page's copy is rewritten first, then the event. |
| New stored field | none | one, on the event; the server's ledger shape and its validation change | none |
| Backend change, app deploy | no | yes | no |
| Can a later save leave the page stale | no: there is nothing to go stale | no, while every writer keeps the marker | yes, the other way round: page rewritten, event save then refused or discarded |
| A zone changed in Advanced Setup, outside the wizard | followed | not followed | not followed |
| Booked sessions | each announced in its own frozen zone | announced in the schedule's new zone | announced in the schedule's new zone |

**Recommended: A.** It removes the thing that goes stale instead of tracking it. Proposed shape:

1. **At every event save from a created webinar, when the zone being saved differs from the stored one:**
   the page is read; a band with `source: event` whose stored zone equals the STORED (old) zone is the
   builder's copy, and the page is saved with that zone removed, BEFORE the event. If the page write fails,
   the event is not saved and the step says so. If the event save is then refused, the band simply keeps
   following the stored schedule, which is still correct. Covers Continue, Save & close, closing the
   browser, another browser session, partial failure and retry, and publishing later: nothing is
   remembered between visits.
2. **At the page step of a save of changes:** a band whose stored zone equals the schedule's zone has the
   copy removed, on a draft page only. This converts existing pages the first time they are saved, and is
   skipped (never refused) on a published page.
3. **A new webinar's page stores no zone on its band.** This changes creation for that one field.
4. **Left alone:** a zone that differs from the schedule's (the tenant's own choice), a band about
   anything other than the event, the band's style, label, icon and "include the time".
5. **Published page that still holds a copy, and the zone is being changed:** refused with the existing
   unpublish message before anything is saved, as decided in (1). Once a page holds no copy, a zone
   change needs no page write, and the event save re-renders the page.
6. The in-memory zone rule of §26.64 is removed: nothing is left for it to do.

**Tradeoffs of A, stated.**

- A tenant who chose in the page editor the same zone the schedule has is indistinguishable from the
  default; the copy is removed and the band looks the same until the schedule's zone changes, then follows.
- In the page editor the band's Time zone selector shows no selection for such a band. Choosing one makes
  it the tenant's own from then on. The editor is not changed.
- A one-time page write for each existing draft webinar at its first save; published ones convert only
  when they are next unpublished and saved, or their zone change is refused as in 5.
- Sessions, registrations, credentials, frozen terms and history are not written: only the page, and only
  that one key.

**Files.** The same two: `dashboard/src/composables/webinarBuilder.js`,
`tests/test_webinar_builder_flow.py`. No backend, renderer, schema or template file. CloudFormation: 0
bytes, 0 resources.

**Tests it would add or change.** Zone changed then Continue; then Save & close; then reopen (a new tab's
state built from the stored event only); a second tab; page write failing at Continue (event not saved);
event save refused after the page write (band still right); publish later; a tenant's own zone kept; a
band about something else kept; band properties kept; published page with a copy refused, without a copy
not refused and not written; repeated saves write nothing; creation stores no zone; the test pinning the
old limitation is replaced by one proving it gone; mutation checks for each part.

### 26.66 The date band keeps no zone of its own: BUILT locally, NOT deployed; the combined correction (2026-12-21)

Authorized by the author: alternative A of §26.65, locally, in the same two files. Commit `f11c54a2` (on top of
`6b1c8d26`). Nothing deployed; no fixture record normalized, repaired or re-rendered.

**What was built.**

- A new webinar's page stores no zone on its date band.
- `withoutZoneCopy`: a band with `source: event` whose stored zone EQUALS a zone the builder's copy could
  hold loses that one key. Any other zone, any other kind of band, and the band's style, label, icon and
  "include the time" are untouched.
- Before every event save that moves the schedule's zone (Continue, Save & close, any save), the page's
  copy of the OLD stored zone is removed first. Page write fails: the event is not saved. Event save then
  refused: the band follows the stored schedule, still correct. Published page holding the copy: refused
  with the existing unpublish message before anything is written.
- At the page step of a save of changes, a draft page's copy of the schedule's zone is removed. On a
  published page this is skipped, and never a reason to refuse.
- The in-memory zone rule of §26.64 is gone.

**The combined correction (§26.64 and this section).** Four copied fields are kept in line where they are
still the builder's (hero picture, `seo.image`, name and browser title, description), recognised by
equality with this tab's memory or the stored offer, which a save of changes now writes after the page.
The fifth, the zone, is no longer copied.

**A correction to §26.65.** Its table said that under A each booked session is "announced in its own
frozen zone". That is true of the registration form's list, and of the band for the session it opens on.
It is NOT true of the band when a visitor chooses another session in a different zone: the renderer
prints every session of one band in ONE zone, the zone of the session the band opened on (shown by
rendering it). The moment is always right; the zone's name can differ from the form's line for that
session. This happens only while sessions in two zones are open together, which is the interval after a
schedule's zone changes while earlier sessions are still booked. It is the renderer's behaviour, which
this work does not change, and it is pinned by a test so it is not read as fixed.

**Tests.** Wizard file: 124 passed (was 85 before §26.64). The ten requirements, each with a test:
Continue then close and reopen (same and another tab); Save & close then another browser, finished and
published later; page write failing stops the event save; page normalized then event save failed, and
refused as stale, with the band rendered in the original zone by the real renderer; retry after each;
booked session in the old zone and a new one in the new zone; choosing between sessions in different
zones; a tenant's own zone, a custom date and a sale's date kept; a schedule moved in Advanced Setup
after normalization, followed with no page write; published page with the copy refused, without the
copy not written, and never refused for the housekeeping; repeated saves write the page once. The test
that pinned the old limitation is replaced by one proving it gone.

**Mutation checks: 20, every one fails tests.** Zone: copy not released before the event save (12
failures), published page not refused (1), housekeeping off (2), housekeeping on a published page (1),
ownership ignored (3), source ignored (4), creation storing the zone again (8), the band losing more than
its zone (3), a failed page write swallowed (1), the published pre-check counting the housekeeping (1).
The ten of §26.64 again: 13, 3, 5, 11, 10, 3, 3, 12, 1, and the tab-memory one, which no longer failed
after the zone rule left and now has a test of its own (1).

**Full suite: 12,511 passed, 3 skipped, 1 deselected.** Dashboard lint 0 errors, the 73 accepted warnings;
build succeeds. Capacity 325 resources, NORMAL; no template touched (the local estimate reads its usual
85 bytes over the deployed figure).

**Remaining limitations.**

1. One zone per band while sessions in two zones are open together (above). The renderer's.
2. A tenant who chose the schedule's own zone in the page editor is indistinguishable from the default
   (accepted).
3. The page editor's zone selector shows no selection for a band without a zone (accepted).
4. A published page that still holds the copy keeps it until it is next unpublished and saved; a zone
   change on it is refused until then (the author's decision on published pages).
5. Equality as inference, the cover/hero ambiguity, the page endpoint's missing revision check
   (accepted or recorded in `plans/TODO.md`).
6. No migration: pages are normalized only as their own webinar is saved. On DEV today that is two draft
   pages (at their next save) and four published ones (item 4).

**Proposed DEV deployment.** Dashboard only: `./deploy/deploy-dashboard.sh dev` from the committed tree,
after the session check of `deploy/README.md` (explicit and recurring). No app stack, no data stack, no
image service, no page re-render. Verify: the served bundle carries the new save order and the zone
release; the app and image stacks' last-update times unchanged; no record written; the Site allowance
still four.

**Proposed DEV acceptance (signed in, sandbox dashboard, a disposable draft webinar).**

1. Change the cover and Save and return: preview hero and shared image follow. Re-crop: follows.
2. Change the title and description: browser tab and page description follow.
3. In the page editor give the page its own hero and description; change both in the wizard: kept.
4. Remove the cover: the hero goes. Save twice: the second writes nothing (read-back).
5. Change the schedule's zone and click Continue; close the wizard; reopen it; complete the save: the
   date band announces the session in the new zone, and did so already after Continue (read-back).
6. Change the zone and Save & close; reopen in another browser session: the same.
7. Give the band its own zone in the page editor; change the schedule's zone: the band keeps its own.
8. Publish; try a cover change: refused with the unpublish message, nothing saved.
9. Read-only reconciliation after each step, and of every other fixture.

The one-off correction of `page_gg1e2JZJDAc` (§26.64) stays approved in principle and not authorized.

### 26.67 The combined correction accepted; dashboard DEPLOYED to DEV; acceptance fixture proposed (2026-12-21)

**Accepted by the author:** the combined synchronization correction of §26.66. The one-zone-per-band
behaviour is a non-blocking limitation while the moment shown stays right; the renderer improvement is a
backlog item in `plans/TODO.md`. Authorized: a DEV dashboard-only deployment from `f11c54a2`.

**Before.** 6:11 PM MST. Tree clean at `226296b0`, whose dashboard and backend sources are identical to
`f11c54a2` (only the plan differs). Sessions, written and computed, for all 19 events: four computed
recurring sessions overlap the next twenty minutes (the Masterclass 6:30 PM, and the 6:00 PM sessions of
three hourly fixtures), **none with a registration**; no written session is in its window.

**Deployment.** `./deploy/deploy-dashboard.sh dev`, 01:11:55–01:12:12 UTC (6:11:55–6:12:12 PM MST).
Bundle `index-Cn61Hpk5.js` replaced by `index-Cv--oZHj.js`. Invalidation `I4O5VNDW7PQ56LA9K624B4U1X3`:
Completed.

**Verified after.**

- The served bundle is byte-identical to the local build of the committed tree and carries both
  corrections: the save order with the page before the registration offer (and the creation order beside
  it), the cover rule, the page-name rule, and the zone release with its message.
- App stack (last update 2026-12-21 21:39:13 UTC), data stack (2026-12-08) and image service stack
  (2026-12-21 01:37:56 UTC): unchanged. All 81 backend functions: code hashes and modification times
  unchanged.
- Records: 19 events, 47 products, 36 offers, 39 pages, 129 registrations and the 172 items of the events
  table (session records included) are identical before and after, by content.
- Site allowance: 4, four TEST Sites active, none locked. Unchanged.
- Nothing normalized, repaired, re-rendered or cleaned.

**Acceptance fixture, proposed and NOT yet touched.** Of the six builder-made webinars only two are
drafts. "Webinar Acceptance — Final DEV Test" is the one with the historical drift and is excluded. The
other is **"Preview Refresh Check (DEV TEST P5)"** (`ev_P5u4tm3crm`, page `page_P5c0e2mwey`): a draft with
a draft page, no registration, no cover and no hero element, every copied field in line, a date band
that still holds the copy of its schedule's zone (America/Denver), and a passing readiness checklist. It is
on the list of fixtures to preserve, so using it needs the author's word. A copy of its event and page as
they stand is saved privately for the read-backs.

**A note on the identifier.** The page of the drifted fixture is `page_gg1e2JZJDAc` (§26.64). The author's
message of this evening wrote it with one letter missing; any future correction uses the identifier of
§26.64, checked against the stored record first.

### 26.68 Acceptance fixture authorized; baseline taken; a correction about the preview (2026-12-21)

**Authorized by the author:** "Preview Refresh Check (DEV TEST P5)" (`ev_P5u4tm3crm`, product
`local_P5f25xwduc`, offer `offer_P5rfdx3v25`, page `page_P5c0e2mwey`) for the signed-in walkthrough of
§26.66, as a limited exception to the preservation instructions: cover added, changed, re-cropped and
removed; title and description changed; hero and description customized in the page editor; schedule
zone changed; date band zone customized; published in TEST; the refusals tried. Each step is reconciled
read-only before the next. Nothing is restored, repaired or deleted afterwards. Every other fixture,
payment record, registration and the Site allowance stay protected.

**Baseline, 6:17 PM MST, before any step.** Draft webinar and draft page, revision 11, no registration.
Title, page name, browser title and description all agree. No cover: the product has no image, the offer
no hero image, the page no hero element and no `seo.image`. Date band: `source: event`, stored zone
America/Denver, the schedule's zone. Private copies of the event, product, offer and page are kept.

**A correction to §26.63, §26.64 and §26.66.** They said a draft's preview "is rendered when it is
opened", so it could not be stale. Wrong. The preview behind `/preview/{code}` is a STORED file. It is
rendered again, asynchronously, when the page is written and when an event save asks for it
(`domain/event_pages.py`, `republish_pages_for_event`). The baseline shows it: this fixture's stored
preview still announces "Sunday, December 20 at 9:00 AM", the session that was next when it was last
rendered. So after a save the preview follows within the time the render takes, not instantly, and a
draft nobody has saved keeps an old render. The observation of §26.62 (hero old, shared image new) stands:
that preview had been re-rendered by the 5:01 PM save. The walkthrough's read-backs therefore check the
stored records first and the rendered preview second, allowing for the render.

**Cleanup inventory, added:** this fixture's changes as the walkthrough makes them, and every image it
uploads or derives (to be listed step by step).

### 26.69 Synchronization acceptance STOPPED at test 1: the crop failed with "Failed to fetch". Root cause established (2026-12-21)

The author uploaded a photograph to "Preview Refresh Check (DEV TEST P5)" between 6:36 and 6:39 PM MST;
applying the crop failed with "Failed to fetch" (inline and toast). Read-only investigation. Nothing
retried, implemented, deployed, repaired or deleted.

**What the servers recorded.**

| Time (MST) | Request | Image service | Upload proxy |
|---|---|---|---|
| 6:36:28 | upload | 200 | ok |
| 6:36:31–6:36:40 | six status reads | 200 | ok |
| 6:37:12 | crop to 1600×900 | **200 after 16.5 s** | **failed at 15.0 s**: read timed out |
| 6:38:04 | crop to 1600×900 (another framing) | **200 after 15.7 s** | **failed at 15.0 s** |
| 6:38:38 | crop to 1600×1200 | **200 after 20.9 s** | **failed at 15.0 s** |

**Root cause.** The upload proxy waits 15 seconds for the image service (`handlers/upload.py`,
`call_image_service`, `timeout=15`, unchanged since 2026-06-08). The service needed 15.3 to 20.9 seconds
to crop this photograph, a 4000 × 3000, 3.2 MB JPEG. Each time the proxy gave up first; the timeout is
not one of the errors it catches, so the function failed outright and the app's API answered 5xx (three
are counted in that interval). The image service then finished each crop successfully, unseen.

- **The crops were made.** Three derivative sets exist in storage. The browser was told nothing useful.
- **Not signing, not permissions:** every request was accepted with 200 by the image service; no refusal
  anywhere.
- **Not the dashboard deployment:** no backend code changed (verified §26.67), the limit is six months old,
  and the upload and the status reads worked. The same path succeeded this afternoon because those
  photographs were smaller: 1254 × 1254 took 5.2 and 10.4 s, 1376 × 768 took 11.1 s (§26.61). The margin
  was already thin.
- **"Failed to fetch"** is what a browser reports when the answer carries no cross-origin headers, which
  an error raised by the gateway itself does not. That last link is inferred from the 5xx count and the
  function's failure, not observed in the browser; the Network tab would show the crop request ending in
  502 at about 15 seconds.

**Records.** The event, product, offer and page of the fixture are identical to the baseline of §26.68, as
are every other fixture and all 129 registrations.

**Cleanup inventory, added (referenced by nothing):** upload `products/0cYFOwpTVWy` (original 3.2 MB and
its standard renditions) with three derivative sets: `custom_1600x900_1f89524a2d`,
`custom_1600x900_a112c626ff`, `custom_1600x1200_0344932eb0`.

**Not proposed here.** A correction belongs to the upload proxy (a backend change and an app deployment)
or to the image service's processing time (not to be modified). Neither is authorized.

### 26.70 Proposal: the crop that outlasts the upload proxy. Read-only; nothing built (2026-12-21)

The author accepted §26.69, recorded the large-image crop timeout as a separate defect and a
production-release gate (`plans/TODO.md`), and asked for a correction proposal. A 4000 × 3000, 3.2 MB JPEG
is a normal customer photograph.

**What the investigation added to §26.69.**

1. **Where the time goes.** The image service makes each crop in three formats, one after another: AVIF,
   then WebP, then JPEG. In all nine crops made today, the AVIF file was written at the end of nearly the
   whole duration and the other two within one or two seconds after it. Tonight: 16 s, 15 s and 20 s to
   the AVIF, then both others inside 2 s. The time is the AVIF encode, and it grows with the size and
   detail of the OUTPUT, not the upload: the 1600 × 1200 crop took a third longer than the 1600 × 900 ones.
   Inferred from the files' write times; the service logs no per-format figure.
2. **Nothing reads the AVIF or the JPEG of a crop.** The dashboard stores the WebP address; the renderer
   never derives a sibling format. The service already accepts a `format` parameter that makes one format.
3. **A longer wait alone is not reliable.** The limits above the proxy: the app's API answers within 29 s
   and its function runs 30 s, so the proxy can wait about 25 s. The limits below it: the image service's
   function and its API both stop at 30 s. A square crop (1600 × 1600) of tonight's photograph has a third
   more output than the 20.9 s one: about 28 s by proportion, past the proxy's 25 and close to the
   service's own 30. Supported uploads are images up to 10 MB (the dashboard's check; the service allows
   100 MB) and crops up to 2048 px an edge (the dashboard asks 1600 on the long edge).
4. **A retry does not duplicate.** A derivative's name is its output size plus a hash of the crop
   rectangle in pixels, so the identical crop writes the same three files again. It is not reused either:
   the service does not look first, so a retry costs the whole time again. Tonight's two 1600 × 900 sets
   have different names because the framing differed.
5. **No status endpoint knows about crops.** `GET /upload/status` reports the upload's standard sizes
   only. A crop whose answer was lost can be recovered only by asking for it again.
6. **The unhandled error.** A timeout while READING the answer is raised as `TimeoutError`, which is
   neither of the two errors `call_image_service` catches (a timeout while CONNECTING is, by accident of
   the library). The function crashes, the gateway answers 502 with no cross-origin headers, and every
   consumer shows the browser's own "Failed to fetch". The gateway has cross-origin headers configured for
   its 401 and 403 answers only.

**A. The smallest immediate correction (proposed).** All in `src/handlers/upload.py` and its tests.

| Change | Effect |
|---|---|
| The crop asks the service for WebP only (`format=webp`) | One encode instead of three; by the write times, about 2 to 4 s for tonight's photograph instead of 15 to 21. Same file name as today's WebP |
| The crop's wait becomes 25 s; upload and status keep 15 s | Room for the worst case, 4 s under the gateway. Other calls are not slowed when the service hangs |
| Read and connection timeouts are caught | A structured 504 with the handler's usual cross-origin headers, code `crop_outcome_unknown`, and words the tenant can act on: the crop may have been made; apply it again |
| A refusal by the service keeps its own status and message, code `crop_failed` | A confirmed failure and an unknown outcome are told apart by code and by wording |

- **Retry after an unknown outcome** is safe (point 4) and, at WebP only, cheap. No automatic retry in the
  proxy: two waits would not fit under the gateway.
- **Behaviour that changes unseen:** crops no longer get AVIF and JPEG siblings. Nothing reads them today
  (point 2). The dashboard falls back to JPEG only when the answer has no WebP, which cannot happen here.
  If a later feature wants a JPEG for social sharing, it asks for one.
- **No dashboard change.** Every consumer already shows the message the API sends: products, services,
  offers, landing page heroes, store avatar, social composer, webinar builder (two code paths:
  `composables/imageField.js` and `MediaListField.vue`). Upload and status are untouched.
- **Tests** (`tests/test_upload_crop.py`, fakes for the service as today): a crop asks for WebP only and
  returns its address; a slow answer inside the limit succeeds and the wait passed is 25 s; a read timeout
  and a connection timeout each give 504 `crop_outcome_unknown` with cross-origin headers, never an
  exception; a service refusal (400, 404, 500) keeps status and message as `crop_failed`; the same crop
  sent twice sends the identical request; upload and status still wait 15 s and a timeout there is also
  answered, not raised.
- **Deployment:** app stack, code only. Template unchanged: 0 resources, 0 bytes; the function's timeout
  and memory stay. The image service, the data stack and the dashboard are not touched.
- **Not proven until measured.** The 2 to 4 s is inferred. Acceptance is one crop of the 4000 × 3000
  photograph at 16:9 and at 1:1 on DEV after deployment, with the service's logged duration read back.

**B. Optional, separate, same deployment if wanted.** A cross-origin header on the gateway's own 5xx
answers (`GatewayResponses`, DEFAULT_5XX): any function that crashes or times out would show the dashboard
a real status instead of "Failed to fetch". A template change of a few hundred bytes, no resources,
affecting every route; to be measured with `capacity_report.py` if approved.

**C. Longer term, not proposed now.** Asynchronous crops: the request answers at once with a job, the
work runs outside the 30-second limits, and the dashboard polls a status that knows about crops. This
needs changes to the image service (not to be modified), and becomes necessary only if crops must
again carry AVIF, or if output sizes grow. Reuse of an existing derivative instead of re-encoding belongs
there too.

**Not done.** No crop retried, nothing implemented, deployed, repaired or deleted. The fixture is unchanged
from the §26.68 baseline as of 6:45 PM; Test 1 resumes with a photograph about 1,400 px wide.

### 26.71 The crop correction, built locally. Not deployed (2026-12-21)

Approved by the author for local implementation only (§26.70 A). Commit `602d44cc`; two files,
`src/handlers/upload.py` and `tests/test_upload_crop.py`.

**What changed.**

| | Before | Now |
|---|---|---|
| Formats a crop asks for | none named: AVIF, WebP, JPEG | `format=webp` |
| The proxy's wait for a crop | 15 s | 25 s (upload and status stay 15 s) |
| Read timeout, or connection lost while reading | unhandled exception, gateway 502 without CORS | 504 `crop_outcome_unknown`, "The image is taking longer than expected to process. Please try applying the crop again." |
| Connection timeout | 502 `crop_failed` with the library's words | the same 504 `crop_outcome_unknown` |
| Service never reached | 502 `crop_failed` with the library's words | 502 `crop_failed`, "The image service could not be reached. Please try applying the crop again." |
| The service's own refusal | its status and words, `crop_failed` | unchanged |

Every answer comes from the handler's usual response helper, so it carries the CORS headers. The exception's
type is logged; nothing of it reaches the tenant. No automatic second attempt.

**One change beyond crops, stated plainly.** The timeout is caught in the helper upload and status share,
so an unanswered upload or status request is now answered 504 (`upload_failed` / `upload_status_failed`,
"The image service is taking longer than expected. Please try again.") instead of crashing the function.
Their requests, waits, refusals and the unreachable-service answer are as they were, and tested so.
Signing and the video import are untouched.

**Compatibility, confirmed by reading.**

- Three callers crop, all through `cropImage` (`dashboard/src/api/uploads.js`): the shared image field
  (products, services, offers, store avatar, social composer, webinar builder), the landing page hero
  list, and the product wizard. It takes the WebP address first. No dashboard or renderer code builds an
  AVIF or JPEG address from a crop's.
- On failure both dialog paths keep the cropper open with its image and adjustments and show the API's
  message; that code is unchanged.
- A derivative's name is the output size and a hash of the rectangle, not the format list, so the WebP has
  the address it would have had, and an identical retry has the same one. Existing originals and
  derivatives are not touched by anything here.

**Checks.** 19 new tests (successful crop, slow crop inside the wait, read and connection timeouts, lost
connection, no leaked exception text, no second attempt, refusals at 400, 404 and 500, invalid answer,
identical and different requests, upload and status unchanged). 18 mutation checks, each failing a test.
Full suite **12,530 passed**, 3 skipped, 1 deselected. Capacity: no template touched, 325 resources,
NORMAL, +0 resources (the +85 B is the local estimate's standing offset).

**Not verified.** The 2 to 4 seconds is still an estimate from file write times. Whether the service's
`format` parameter gives the same WebP in a fraction of the time is proven only by a crop on DEV.

**Proposed DEV deployment (not authorized).** App stack only, from commit `602d44cc`.

1. Before: no session with a registration running (written and computed recurring sessions); record,
   code and stack fingerprints (`deploy_guard.py`).
2. `./deploy/deploy.sh dev`. Expected: no template change, no resource operations beyond function code;
   report actual template changes, dynamic dependency entries and observed resource operations.
3. After: the same fingerprints; records identical; data stack, image service stack and dashboard bundle
   unchanged; the proxy's deployed code carries the new wait.
4. Acceptance, by the author, with the 4000 × 3000 photograph that failed: crops at 16:9, 4:3 and 1:1.
   Read back for each: the service's logged duration, the proxy's duration, browser completion, one WebP
   derivative and no new AVIF or JPEG beside it, the original intact.

The defect stays a production-release gate until that acceptance.

### 26.72 The crop correction deployed to the DEV app stack and verified (2026-12-21)

Authorized by the author: commit `602d44cc`, `./deploy/deploy.sh dev`, DEV app stack only. The structured
timeout answer for upload and status is accepted.

**Before (7:18 PM MST).** The deployed code package differed from the commit in one file,
`handlers/upload.py`. No session with a registration was running: four computed recurring sessions were
in the window (Masterclass 6:30 PM; the 7:00 PM sessions of three fixtures), none written, none with a
registration. The 8:12 PM closing check was 50 minutes away.

**Deployment (7:19 to 7:23 PM MST).**

| | |
|---|---|
| Processed template | 645,620 bytes, 325 resources, NORMAL; +0 bytes, +0 resources |
| Actual template changes | none |
| Changeset entries | 97: 81 functions (new code package), and 16 dynamic dependency entries (7 schedule rules, 7 permissions, 1 role, the API) |
| Observed resource operations | 81 function code updates; nothing else. No failure, no rollback |

**After.**

- The deployed proxy's `handlers/upload.py` is byte-identical to the commit: crops ask `format=webp` and
  wait 25 s; upload and status wait 15 s. Function timeout 30 s and memory unchanged.
- Data stack and image service stack unchanged. Dashboard bundle unchanged (`index-Cv--oZHj.js`).
- Records identical: 19 events, 47 products, 36 offers, 39 pages, 129 registrations, 172 events-table
  items. The acceptance fixture is still at its §26.68 baseline. Site allowance 4.
- No Lambda errors or throttles since the deployment.

**Not yet verified.** That a WebP-only crop is fast. Acceptance is the author's, with the 4000 × 3000
photograph, at 16:9, 4:3 and 1:1; the 16:9 save also resumes synchronization Test 1. The two results are
kept separate. The defect stays a production-release gate until then.

### 26.73 First signed-in test after the crop correction: two results, kept apart (2026-12-21)

The author cropped the large photograph on "Preview Refresh Check (DEV TEST P5)" by 7:29:48 PM MST, saved
at 7:31, and saw the photograph in the landing page preview at 7:32. Read-only reconciliation.

**A. Large-image cropping.**

| | Failed attempts (6:37 to 6:39 PM) | This crop (7:29:08 PM) |
|---|---|---|
| Image service, function time | 15.3 s, 15.6 s, 20.9 s | **1.3 s** (cold start) |
| Image service, whole request | 16.5 s, 15.7 s, 20.9 s | **2.5 s** |
| Upload proxy | failed at 15.0 s | **2.7 s** (cold start), answered |
| Files written | AVIF, WebP, JPEG each time | **one WebP**, 555,240 bytes |

- Original: 4000 × 3000 JPEG, 3,231,699 bytes; same bytes in both buckets as at upload, one version, no
  delete marker. The dialog was still open, so no second upload was made.
- The derivative is `custom_1600x1200_7b51a7c81e.webp`, 1600 × 1200, a new rectangle (2655 × 1991 px of
  the source). No AVIF or JPEG beside it. No error in the proxy or the service.
- **The crop the servers received was 4:3, not 16:9.** One crop request was made, for 1600 × 1200. The
  last failed attempt in that dialog was also 1600 × 1200. So the 4:3 case is measured; **16:9 and 1:1
  are still to be done.** The one same-shape comparison: 4:3 took 20.9 s before, 1.3 s now.

**B. Wizard synchronization, test 1 (a cover added to a webinar that had none).**

- One address everywhere: the product's image, the registration offer's hero, the page's hero image (a
  hero-media section inserted above the headline), and the page's stored social image.
- Saved in the order of §26.64: product 7:31:38, page :42, offer :43, event :44.
- The stored preview was re-rendered: hero image with `width="1600" height="1200"`, `og:image` and the
  preload on the same address, large summary card, `noindex`. No `og:image` size tags (the known gap in
  `plans/TODO.md`).
- Also changed, as designed: the date band's stored zone copy was removed (§26.66); the band still reads
  MST. The preview's date moved to the next session, Tuesday, December 22; the baseline's was an older
  render. Event revision 11 → 16 with no other field different.
- Draft, TEST mode on product, offer and page. Every other event, product, offer and page, and all 129
  registrations, identical to the §26.68 baseline. No errors on DEV in the half hour.
- **Why it looks square.** The page's stylesheet shows every hero image in a 1:1 box and trims what does
  not fit. A 4:3 picture loses an eighth of its width on each side. Not the derivative, and not the
  synchronization; investigated separately in §26.74.

**Cleanup inventory.** `products/0cYFOwpTVWy/custom_1600x1200_7b51a7c81e.webp` is now REFERENCED by the
fixture (not for deletion while it is). The three sets from the failed attempts stay unreferenced. The
fixture's changes are those listed here.

### 26.74 Investigation: the landing page hero is always square. Read-only; nothing built (2026-12-21)

Asked by the author, separate from §26.73.

**1 and 2. What fixes the shape.** One stylesheet rule in the shared renderer (`runtime/html.py`):
`.sl-hero-slide img, .sl-hero-slide video { width:100%; height:auto; aspect-ratio:1/1; object-fit:cover }`.
The markup is `render_hero_media` → `render_media_slide` → `responsive_img`. Fixed at 1:1; `object-fit:
cover` trims the centre to fit: a 4:3 picture loses 25% of its width, a 16:9 one 44%.

**3. The picture's size is known.** The `<img>` already carries `width` and `height`, read from a crop's
own address (`custom_1600x1200_…`) or from the stored size sidecar. The rule overrides them. An uncropped
upload with no sidecar, or a pasted address, has none.

**4. No setting.** Neither the page schema nor the editor has a hero shape. But the cropper offers the
hero Original, 16:9, 4:3 and 1:1 (`image_ratios.json`, `asset.hero_media` and `asset.product`, since
2026-09-06), and the page then discards all but 1:1. That file's own note calls a cropper that frames a
shape the page does not render "worse than no cropper". `plans/IMAGE_CROPPER.md` had intended 16:9.

**5. Every landing page.** There is one template and one rule: images and uploaded videos, single or
carousel, including a listicle's. Embedded players and the themed band have their own boxes.

**7. History.** 2026-06-02, first template: 4:3 (`014bac19`). The same day, "Match universal bundle
template layout" (`9e01cd80`) made it 1:1, to match a product-photo example. Carried unchanged through
the carousel (07-10) and video (07-13). The legacy template (`stripe-cart/templates/bundle.html`) had no
box at all: `.hero img { width:100%; height:auto }`, the picture's own shape.

**6. What respecting the picture's shape would touch.**

- Desktop and mobile: the hero is one column, at most 52rem wide, on both. A wider shape is shorter, so
  more of the page is above the fold. A tall "Original" needs a limit.
- Carousels: slides of different heights make the track jump as it scrolls. A carousel needs one shape.
- The avatar: anchored to the bottom edge of the hero and its reserved margin, so it follows any height.
- Published pages: stored files. Nothing changes until a page is next rendered (saved or published).
- Pictures without a known size: no shape to respect.
- DEV today: 17 hero images on 39 pages; 12 uncropped or pasted, 3 cropped 4:3, 1 cropped 1:1, 1 another
  shape; one carousel.

**Proposed, backward-compatible (A).** The hero takes the shape of a picture the tenant CROPPED, and
stays square otherwise.

- A single hero image whose address states its size gets that shape (the rule reads a variable the
  renderer sets on the slide, default 1/1). A crop is a choice the tenant made in a dialog that offered
  those shapes.
- Uncropped, pasted and sizeless pictures, videos, and carousels whose slides do not all share one
  cropped shape stay square, exactly as today.
- Existing pages with a non-square crop change at their next render, to the shape their author chose.
  Nothing is re-rendered for it.
- Files: `src/stripe_link/runtime/html.py` and tests. No schema, dashboard, data or template change;
  an app code deployment. CloudFormation: 0 bytes, 0 resources.

**Alternatives.** (B) An explicit hero shape setting on the page (Auto, 1:1, 4:3, 16:9), default square:
no existing page ever changes, but it adds a schema field, an editor control and a second place to choose
a shape already chosen in the cropper. (C) Every hero takes its picture's own shape, as the legacy did:
simplest, and changes every existing page whose hero is not square, including uncropped ones.

**Risks and tests.** Layout shift (the size attributes already reserve the box); the avatar and brand
overlays at each shape; carousel arrows, dots and swipe; a listicle's slide-to-tier sync; the preload and
`og:image` (unaffected); a tall Original. Tests: each offered shape renders its own box; uncropped,
pasted, video and mixed carousel stay square; a uniform cropped carousel takes its shape; overlays
present at each; output byte-identical for a page with no cropped hero.

Not built. Not part of the crop or synchronization acceptance.

### 26.75 Record corrected; proposal for the hero that keeps a cropped picture's shape. Nothing built (2026-12-21)

**Acceptance record, corrected.** The author accepted §26.73 and §26.74. The successful crop of the large
photograph at 7:29 PM was **4:3** (1600 × 1200), not 16:9; wherever this plan or the walkthrough called
it the 16:9 crop (§26.72's "the 16:9 save"), read 4:3. Accepted: the 4:3 large-image crop (whole request
20.9 s → 2.5 s; function 20.9 s → 1.3 s) and synchronization test 1 in full. **Still required: the 16:9
and 1:1 crops of the large photograph.**

**Hero shape: option A approved in principle.** A platform-wide improvement to the shared renderer, not
a webinar change. Proposal only.

**The rule.** A hero takes a shape when every one of its slides is an image whose address states a crop
size (`custom_<w>x<h>_…`, read by the existing `crop_url_dims`) and all those sizes are one ratio. Then
the hero's box is that ratio and the picture is shown whole. Otherwise nothing changes.

| Hero | Today | Proposed |
|---|---|---|
| One image cropped 16:9, 4:3 or any other landscape shape | square, sides trimmed | its own shape, nothing trimmed |
| One image cropped 1:1 | square | square, identical output |
| One image cropped tall (an Original from a portrait photograph) | square, top and bottom trimmed | the whole picture, centred in the square box it has today, narrower than the column |
| Uncropped upload, pasted address, picture with no known size | square | unchanged |
| Carousel, every slide cropped to one ratio | square | that shape |
| Carousel with mixed ratios, an uncropped slide, a video or a placeholder | square | unchanged |
| Uploaded video, embedded player, themed band | as now | unchanged |

- **Why the address and not the size sidecar.** A sidecar exists for uncropped uploads too, and those
  must stay square. A crop address exists only because the tenant used the cropper.
- **Tall pictures.** The box is never taller than today's square: a taller box would push the headline
  off a phone's first screen. Inside it the picture is contained, not covered, so the tenant's selection
  is complete and its displayed width is what shrinks. The overlays keep the box they have now. A very
  wide picture (beyond 3:1) is likewise contained in a 3:1 box, so the hero is never a sliver.
- **Layout shift.** The stylesheet is inline in the page and the ratio is on the element, so the box is
  reserved before any image byte arrives. The `width`/`height` attributes are already emitted.
- **Carousel, listicle, overlays.** The script measures widths only (`scrollLeft / clientWidth`); slide
  indexes and `data-conv-index` are untouched. The avatar and brand chip are placed against the section
  and the figure, whose width does not change; a shorter hero moves them up with its bottom edge.
- **Editor and customer page agree** by construction: the editor's Live Preview is the published
  renderer (`POST /pages/render`), and the webinar builder's preview is the stored render.

**Exact change.** `src/stripe_link/runtime/html.py` only, plus tests.

```css
/* added after the existing .sl-hero-slide rule, which stays as it is */
.sl-hero-shaped .sl-hero-slide img{aspect-ratio:var(--sl-hero-ar);object-fit:contain}
```

```python
HERO_SHAPE_MIN, HERO_SHAPE_MAX = 1.0, 3.0   # the box: never taller than the square, never a sliver

def hero_shape(images) -> float | None:
    """The one ratio every slide was cropped to, or None: then the hero is square, as it always was."""
    ratios = []
    for url in images:
        dims = crop_url_dims(url)
        if not dims:
            return None          # uncropped, pasted, sizeless, a video, the band, a placeholder
        ratios.append(dims[0] / dims[1])
    if not ratios or max(ratios) - min(ratios) > 0.01 * min(ratios):
        return None              # mixed: slides of different heights make the track jump
    ratio = sum(ratios) / len(ratios)
    return None if abs(ratio - 1) < 0.005 else ratio   # a square crop renders byte-identically
```

In `render_hero_media`, both the single-image and the carousel track: when `hero_shape(images)` gives a
ratio, the track is `class="sl-hero-track sl-hero-shaped" style="--sl-hero-ar:<clamped ratio>"`. Nothing
else in the markup changes. The same inline-variable pattern already carries the Before/After and video
shapes.

**Compatibility, stated plainly.** No bulk re-render and no migration: published pages are stored files
and keep their square hero until next rendered. A page whose hero is a non-square crop WILL change
presentation at its next render, and not every render is a tenant's action: besides a save or publish
of the page, existing code re-renders stored pages when an event is saved, on the event schedule's own
timer as sessions pass (`handlers/event_reminders.py`), and from Site, collection and domain changes. So
a webinar page with a non-square cropped cover would change within a day of deployment without anyone
touching it. It changes to the shape its author chose in the cropper. On DEV that is five
pages today, the acceptance fixture among them. Accepted in principle by the author.

**Tests** (new `tests/test_hero_shape.py`; nothing of that name exists):

- 16:9, 4:3 and a custom landscape crop each render their own ratio; the picture is contained.
- A 1:1 crop, an uncropped rendition, a rendition with a sidecar size, a pasted address, a video, an
  embed and the themed band render exactly today's markup (compared with the current output).
- A tall crop gets the square box; a 4:1 crop gets the 3:1 box; neither is covered.
- Carousel: uniform crops take the shape; mixed ratios, one uncropped slide, one video, a listicle with a
  placeholder stay square. Slide count, `data-conv-index`, arrows, dots and counter unchanged in each.
- Avatar (overlay, bottom, top, inline) and brand chip markup present and unchanged at each shape.
- The `<img>` keeps `width`, `height`, eager loading and priority; `og:image` and the preload unchanged.
- A page with no cropped hero renders byte-identical HTML to the current renderer.
- `/pages/render` (the editor's preview) and the publish path emit the same hero for one document.
- Mutation checks on the rule's branches; the full suite; capacity report.

**Visual acceptance (DEV, after a separately authorized deployment), by the author** in the landing page
editor's Live Preview and the stored preview, at phone width and on desktop: the large photograph cropped
16:9, 4:3, 1:1 and Original; a portrait photograph cropped Original; each with the avatar in its
positions and the brand chip in a corner; a two-image carousel with matching crops and one with mixed;
an uncropped image, a video and an embed for "unchanged"; a listicle. Each read back against the stored
render.

**CloudFormation.** No template change: 0 bytes, 0 resources. An app-stack code deployment.

Not built, not deployed.

### 26.76 The hero that keeps a cropped picture's shape, built locally. Not deployed (2026-12-21)

Approved by the author for local implementation (§26.75, option A). A platform-wide renderer improvement,
separate from the crop and synchronization acceptance. Commit `688383a7`; two files,
`src/stripe_link/runtime/html.py` and the new `tests/test_hero_shape.py`.

**What was built.**

- `hero_crop_ratio(url)`: the shape of a picture cropped in the platform's cropper, or nothing. It
  requires https, one of the image service's two host names (the existing exact list in
  `domain/recording_check.py`), and the service's exact file name, `custom_<w>x<h>_<ten hex>.<image
  extension>`, as the last part of the path.
- `hero_shape(images)`: one ratio when every slide is such a crop and all agree within 1%; nothing for
  an uncropped, pasted or sizeless picture, a video, an embed, the band, a placeholder, mixed shapes, or
  a square crop.
- `render_hero_media`: when there is a shape, the track carries `sl-hero-shaped` and the ratio as an
  inline variable. That is the only markup difference. Two stylesheet rules were added; the square rule
  is untouched.

| Crop | On the track | Result |
|---|---|---|
| 16:9, 4:3, any landscape up to 3:1 | `--sl-hero-ar` | the hero is that shape, full width |
| Taller than square | `--sl-hero-ar`, `--sl-hero-w` (the ratio as a percentage) | the picture is as tall as the old square and narrower, centred |
| Wider than 3:1 | `--sl-hero-ar`, `--sl-hero-box:3` | the whole picture, centred in a 3:1 slide |

**Deviations from §26.75, reported.**

1. **How a contained picture is drawn.** §26.75 put the picture inside a box with `object-fit: contain`.
   That would have drawn the hero's border and background around the empty space. Instead the picture
   itself is sized and the slide only centres it: the frame stays on the picture and the space beside it
   paints nothing, so the page's own background and theme show. Same selection, same heights.
2. **Hosts are an exact list**, not the configured asset address: a setting must not be able to widen
   what counts as the platform's crop. A crop served from any other host stays square.
3. **The complete page is not byte-identical**: the stylesheet on every page is 238 bytes longer.
   For an unaffected hero the hero markup is identical; 36 renderings were compared with the renderer as
   it was before the change, none differed.

**Limitations.**

- **Overlays on a contained picture.** The avatar hangs off the section and the brand chip off the figure;
  both are unchanged and tested so at every shape, placement and corner. On a narrowed tall picture they
  are therefore at the corners of the old square, which can be beside the picture rather than on it; on
  a picture wider than 3:1 the chip's corner is the 3:1 slide's. Whether that looks right is a visual
  judgment for DEV acceptance, not something these tests can say.
- **No browser was run.** Desktop and phone coverage is structural: the rules are in no media query,
  none overrides them, and nothing in them is a fixed length.
- **Compatibility, as accepted:** a page whose hero is a non-square crop changes at its next render,
  including the automatic ones. No bulk re-render, no migration, no stored marker.

**Checks.** 32 new tests (123 sub-cases): each shape; tall and very wide; what stays square; 20 addresses
that must not count as a crop; carousel agreement with a pixel of rounding, and disagreement at 2% and
10%; carousel parts and the listicle's slide indexes; overlays; widths; the whole page's size attributes,
loading priority, preload and social image; the editor's preview route and the publishing path being the
one `render_page`. 21 mutation checks, each failing a test. Full suite **12,562 passed**, 3 skipped, 1
deselected. Capacity: no template touched, +0 resources, NORMAL.

**Proposed DEV deployment (not authorized).** App stack only, from this commit, with the checks of
§26.72. Then the author's visual acceptance of §26.75 in the editor's Live Preview and the stored preview.
Deploying alone re-renders nothing; the acceptance fixture's page takes its 4:3 shape at its next save or
at the event schedule's next automatic render.

### 26.77 Replay closing check 1 of 3: the 8:14:00 PM close (2026-12-21)

Read-only, by the procedure of §26.43, on session `occ_disp1797822480` (three registrations, all with the
replay already opened, so the question before the close wrote nothing).

| Asked | Server's clock against the close | Phase | Recording | Offer |
|---|---|---|---|---|
| One second before | −2 s | replay | given | given |
| At the close | 0 s | **closed** | withheld | withheld |
| Two seconds after | +2 s | closed | withheld | withheld |

A new checkout asked for after the close was refused: 409 `webinar_closed`, "This webinar is no longer
available.", no checkout address given, so nothing was created.

The D5 limitation stands and is recorded with the last check: this shows the room and the checkout
closing on the second, not that the media file itself is protected. Checks 2 and 3 remain scheduled for
9:27 and 9:40 PM MST.

### 26.78 The cropped-shape hero deployed to the DEV app stack and verified (2026-12-21)

Authorized by the author: commit `688383a7`, `./deploy/deploy.sh dev`, DEV app stack only; the three
deviations of §26.76 accepted. Started only after closing check 1 was recorded (§26.77).

**Before (8:09 PM MST).** The deployed code package differed from the commit in one file,
`stripe_link/runtime/html.py`. No session with a registration was running: three computed recurring
sessions (8:00 PM, three fixtures), none written, none with a registration. The 9:27 PM check was 73
minutes away.

**Deployment (8:14:22 to 8:18:46 PM MST).**

| | |
|---|---|
| Processed template | 645,620 bytes, 325 resources, NORMAL; +0 bytes, +0 resources |
| Actual template changes | none |
| Changeset entries | 97: 81 functions with a direct code change, and 16 dynamic dependency entries (7 schedule rules, 7 permissions, 1 role, the API) |
| Observed resource operations | 81 function code updates; nothing else. No failure, no rollback |

**After (8:19 PM).**

- The renderer in the deployed page-render, page-publish and events functions is byte-identical to the
  commit: crop detection, the shape rule and both stylesheet rules.
- Data stack and image service stack unchanged. Dashboard bundle unchanged (`index-Cv--oZHj.js`).
- Records identical: 19 events, 47 products, 36 offers, 39 pages, 129 registrations, 172 events-table
  items. The acceptance fixture as reconciled in §26.73. The three accepted payments read back identical
  to §26.60. Site allowance 4.
- No Lambda errors or throttles since the deployment.
- **Deploying re-rendered nothing.** All 39 stored renders (38 readable, as before) have the same hash as
  at 8:09 PM; none carries the new stylesheet rule yet and none has a shaped hero. Any that changes from
  here on is a normal render (a save, a publish, or the event schedule's timer), to be told apart with
  `hero_render_snap.py` against this snapshot.

**Not yet verified.** How it looks. Visual acceptance (§26.75) is the author's. Hero presentation, the
large-image crops (16:9 and 1:1 still owed) and wizard synchronization stay three separate criteria.

### 26.79 The three standard ratios: crops, synchronization and hero shape reconciled, each on its own (2026-12-21)

The author's signed-in desktop walkthrough on "Preview Refresh Check (DEV TEST P5)", 8:27 to 8:42 PM MST,
with the one 4000 × 3000 photograph: the 4:3 cover saved without re-cropping, then re-cropped 16:9, then
1:1. Read-only reconciliation. The evidence that made the 16:9 step recoverable is the preview bucket,
which keeps every version of a stored render.

**A. Large-image cropping.**

| Crop | Requested | Image service function | Whole request | Proxy | Status | File written |
|---|---|---|---|---|---|---|
| 4:3 (7:29:08 PM, §26.73) | 1600 × 1200 | 1.3 s, cold | 2.5 s | 2.7 s, cold | 200 | WebP, 555,240 B |
| 16:9 (8:37:16 PM) | 1600 × 900 | 1.2 s, cold | 2.5 s | 2.5 s | 200 | `custom_1600x900_a1cd6d84d3.webp`, 295,682 B |
| 1:1 (8:41:02 PM) | 1600 × 1600 | 1.5 s, cold | 2.6 s | 2.6 s | 200 | `custom_1600x1600_ec121614f3.webp`, 681,230 B |
| Failed attempts (6:37 to 6:39 PM) | 1600 × 900 twice, 1600 × 1200 | 15.3, 15.6, 20.9 s | 16.5, 15.7, 20.9 s | gave up at 15.0 s | 200, never delivered | AVIF, WebP, JPEG each |

- Each file's stored dimensions equal the request: 1600 × 900 from the full width of the source
  (4000 × 2248 px), 1600 × 1600 from a 3000 × 3000 px square. New rectangles, not those of the failed
  attempts.
- WebP only: the two files above are the only objects written under `products/` since 8:20 PM. No AVIF,
  no JPEG.
- The original was not uploaded again: the cropper recovered it by two status reads (8:36:24, 8:40:32).
  3,231,699 bytes, same bytes in both buckets as at 6:36 PM, one version, no delete marker.
- No error, timeout or refusal in the proxy or the service.
- All three ratios of the large photograph: 1.2 to 1.5 s where the same work took 15 to 21 s.

**B. Wizard synchronization.**

- **Now (1:1).** Product image, registration offer hero, page hero image and page social image are all
  `custom_1600x1600_ec121614f3.webp`. Saved product 8:41:20, page :21, offer :23, event :24, the order
  of §26.64. The stored preview's final render (8:41:26) has the hero, `og:image` and preload on it.
- **16:9, from history.** The stored render of 8:37:54 PM has the page's hero image, `og:image` and
  the preload all on `custom_1600x900_a1cd6d84d3.webp`. The hero comes from the page's own section and
  the other two from the product, so page and product were in step. **No longer independently
  verifiable:** the records themselves at that minute (they keep no history), so the page's stored
  social image, the registration offer's hero, and the exact save order of that step. The function log
  shows products, pages, offers and events all invoked between 8:37:41 and 8:37:53, which is consistent
  with a full save and proves no order.
- Same three records throughout (`local_P5f25xwduc`, `offer_P5rfdx3v25`, `page_P5c0e2mwey`); still 47
  products, 36 offers, 39 pages, 19 events: no duplicate. Event revision 16 → 27.
- Draft; TEST mode on product, offer and page; no registration on the fixture.
- Every other event, product, offer and page, and all 129 registrations, are identical to the 6:17 PM
  baseline (§26.68). Scheduled activity changed none of them. Stacks and deployed code as §26.78; Site
  allowance 4; no errors in 254 DEV invocations.

**C. Hero presentation.** Every version of the fixture's stored preview this evening:

| Stored at | Renderer | Hero track | Image |
|---|---|---|---|
| 7:31:48 PM | before the change | square | 4:3 file, `width="1600" height="1200"` |
| 8:26:38 PM | new | **shaped, 1.3333** | the same 4:3 file: no re-crop, only a save |
| 8:37:54 PM | new | **shaped, 1.7778** | 16:9 file, `width="1600" height="900"` |
| 8:41:26 PM (current) | new | **square: the bare track, no class, no ratio** | 1:1 file, `width="1600" height="1600"` |

- In each: eager loading and high priority on the image; the preload and `og:image` on the same
  address; the avatar's reserved space unchanged. No `og:image` size tags (the known gap, `plans/TODO.md`).
- Between steps of a save the preview is rendered more than once and is briefly a step behind (8:41:21
  still showed 16:9, five seconds before the final render). Existing behaviour of the multi-step save.
- No other page's stored render has changed since the deployment (38 readable, same hashes).
- **Recorded: the author's desktop visual acceptance of the 4:3, 16:9 and 1:1 hero** (compositions match
  what was selected; default avatar position, rounded corners and surrounding layout correct). The
  preview opened from the Landing Pages list was verified.

**Still open, hero presentation.** The editor's own Live Preview; Original and portrait; a very wide
picture; phone width; brand overlays; carousels; listicles; unchanged legacy heroes (uncropped, video,
embed). No overlay positioning change is requested.

**Cleanup inventory, updated. Nothing deleted.** Under `products/0cYFOwpTVWy`:

- Referenced by the fixture: `custom_1600x1600_ec121614f3.webp`, and the original.
- Unreferenced: `custom_1600x1200_7b51a7c81e.webp` (the 4:3, replaced), `custom_1600x900_a1cd6d84d3.webp`
  (the 16:9, replaced), and the three sets of the failed attempts (`custom_1600x900_1f89524a2d`,
  `custom_1600x900_a112c626ff`, `custom_1600x1200_0344932eb0`, each AVIF, WebP and JPEG).
- Also kept: the earlier versions of the fixture's stored preview in the preview bucket.

### 26.80 Acceptance decisions on §26.79 (author, 2026-12-21)

The author accepted the reconciliation of §26.79 (commit `bf8072ea`) and decided:

**Large-image cropping.**

- **The large-image cropping defect is CLOSED FOR DEV.** All three standard ratios passed signed-in
  browser acceptance and backend reconciliation.
- **The production-release gate is retained** until a production deployment and its verification are
  separately authorized and completed. `plans/TODO.md` says so.

**Wizard synchronization.**

- **Synchronization test 2, re-cropping an existing cover, is ACCEPTED** (test 1, adding a cover, was
  accepted in §26.75).
- The limits of the historical evidence for the 16:9 step are accepted. For that step, the page's stored
  social image, the registration offer's hero and the exact save order were NOT independently verified:
  the records keep no history. What was verified is the stored render of 8:37:54 PM.
- The preview being briefly a step behind during a save is associated with the existing platform-wide
  item on publishing completion feedback (`plans/TODO.md`), not with this correction.
- The remaining steps of the synchronization procedure of §26.66 stay open.

**Hero presentation.**

- **Desktop presentation of 4:3, 16:9 and 1:1 crops is ACCEPTED**, with the transitions between all
  three and the default avatar position at each.
- **Still open:** the editor's own Live Preview; Original and portrait; a very wide picture; phone
  width; brand overlays; carousels; listicles; unchanged legacy heroes (uncropped, video, embed).

**Preserved.** The original photograph, every derivative, the earlier versions of the stored preview and
the cleanup inventory. Nothing implemented, deployed, repaired, re-rendered, deleted or cleaned up.

P5 and P6 remain open. P7 and image service Steps 2 and 3 remain unauthorized. Production untouched.
The 9:27 and 9:40 PM closing checks remain scheduled.

### 26.81 Original landscape and portrait reconciled; two defects found: Save & close, and the tall cropper (2026-12-21)

The author's signed-in desktop walkthrough on "Preview Refresh Check (DEV TEST P5)", 8:57 to 9:06 PM MST.
Read-only. Nothing implemented, deployed, repaired, re-rendered or deleted.

**A. Recorded: desktop visual acceptance of the Original landscape and Original portrait hero** (the
author's observation). Kept apart from the two defects below.

**B. Reconciliation.**

| Time (MST) | What the servers show |
|---|---|
| 8:58:06 | Crop of the large photograph, Original: 1600 × 1200 from the whole source (4000 × 3000). Service 1.4 s (cold), whole request 2.5 s, proxy 2.5 s. One WebP, `custom_1600x1200_ed55363446.webp`, 390,134 B |
| 8:58:23–8:58:36 | Full save. Stored preview: shaped hero, ratio 1.3333, on that file |
| 9:02:12 | Upload 1 of the portrait photograph: `products/0cYaEKlnFtA`, 1365 × 2048 JPEG, 183,347 B |
| 9:02:29 | Crop, Original: 1066 × 1600 from the whole source. Service 0.46 s, proxy 0.50 s. One WebP, 100,354 B |
| 9:02:37–9:02:47 | **One event save and its re-render; no product, offer or page write.** Stored preview re-rendered at 9:02:42 with the landscape cover unchanged |
| 9:03:13 | The webinar is read again (reopened) |
| 9:03:45 | Upload 2 of the same photograph: `products/0cYaRsYLAtE`, same bytes |
| 9:03:52 | Crop asked for: **404** from the image service, 0.1 s, two seconds before its processing of the upload finished (9:03:54) |
| 9:04:04 | The same crop again: 200, 0.40 s service, 0.44 s proxy. One WebP, `custom_1066x1600_a8d05720de.webp`, 100,354 B |
| 9:05:34–9:05:43 | Full save: product 9:05:35, page :38, offer :39, event :40. Stored preview at 9:05:43: shaped hero, ratio 0.66625, picture width 66.625%, image `width="1066" height="1600"`, `og:image` and preload on the same file |

- WebP only throughout; no AVIF or JPEG written. Stored dimensions equal the requests.
- Originals intact: the large photograph untouched since 6:36 PM; both portrait uploads present, one
  version each, no delete marker.
- Now: product image, registration offer hero, page hero and page social image all reference
  `0cYaRsYLAtE/custom_1066x1600_a8d05720de.webp`. Draft, TEST mode, no registration on the fixture.
- Every other event, product, offer and page, and all 129 registrations, identical to the 6:17 PM
  baseline. No errors in 252 DEV invocations.
- Image dimensions: the product keeps no size record for a cropped cover; the page reads the size from
  the crop's address, which is why the hero and its `width`/`height` are right.
- **A third observation, not reported by the author:** the 404 at 9:03:52. A crop asked for within
  seconds of an upload can arrive before the image service has finished recording the upload. The second
  attempt, twelve seconds later, succeeded. Recorded as seen; not investigated further.

**C. Defect 1: Save & close does not keep a new cover on a webinar that already exists. A persistence
failure, not preview lag.**

The three ways of saving do different things once a webinar has been created
(`dashboard/src/composables/webinarBuilder.js`):

| Button | Function | Writes |
|---|---|---|
| Continue | `advance` → `saveDraft` | **the event only** |
| Save & close | `saveForLater` → `saveDraft` | **the event only** |
| Back to overview → Save and return | `returnToOverview` → `applyChanges` | products, page, offers, event: everything, with the page synchronization of §26.64 |
| Review step → Save changes | `applyChanges` | the same |

- For a webinar still being created, `saveDraft` stores every answer in the event's draft ledger
  (`builder.pending`), so Save & close keeps all of it. That is the case the existing tests cover.
- Once created, the ledger is deliberately emptied ("the documents are the truth"), and `saveDraft` has
  nowhere to put an answer that lives in a document. Save & close then saves the event, closes, and the
  next opening reads the documents: the old cover.
- **It is not only the image.** Lost the same way on Save & close: the cover image, the registration
  button's words, the after-registration offer's image setting and claim button, the page's style, and a
  changed product for the after-registration or in-room offer. And the event's own fields ARE saved,
  alone: a new title or description reaches the event but not the product, the offer or the page, which
  is the drift §26.64 corrected for the other path.
- **Continue has the same half-save.** It is hidden while the tenant stays in the wizard, because the
  answers are still in the tab; it shows if the tab is then closed with ×.
- Evidence for 9:02:37: the code; the function log (one event save and reads, no product save and no
  product sync, where a full save shows all of them); the stored preview unchanged at 9:02:42; the second
  upload that followed. Not available: the request list itself, because the app's API keeps no access
  log, and the records at that minute.

*Proposed correction (not built).* On a created webinar, **Save & close does what "Save and return"
does**: the steps' own checks, then `applyChanges`, then close. One meaning of "save" for a webinar that
exists. A refusal (an incomplete step, a published page) leaves the tenant on the step with the reason,
as it does today on the other path. Unfinished drafts keep today's behaviour. Files:
`dashboard/src/composables/webinarBuilder.js`, `tests/test_webinar_builder_flow.py`, and the button's
handler in `dashboard/src/components/events/WebinarBuilder.vue` if the progress display is to be shown.
Dashboard deployment only; no backend, schema or template change.

*A decision for the author: Continue on a created webinar.* (a) Leave it: it saves the event as it goes,
and closing with × afterwards leaves the event ahead of its documents. (b) Recommended: on a created
webinar Continue only moves between steps and saves nothing, so nothing is stored until Save & close,
Save and return or Save changes, each of which saves everything; × then needs the existing "Save your
changes?" question. (c) Continue saves everything at every step: always consistent, and about ten
seconds of writes and a page render per step.

**D. Defect 2: the cropper is taller than the window for a portrait picture.**

`ImageCropper.vue` sizes its frame from the window's WIDTH only: 420 px wide (less on a phone), and as
tall as the shape requires. A 2:3 portrait makes the frame 630 px tall; with the title, the shape
buttons, the zoom row, the action buttons and the padding the panel is about 830 px. The panel is
limited to the window and scrolls inside, so on a shorter window Cancel and "Use this photo" are below
the fold. (Read from the code; not measured in a browser.) Every screen that crops shares this component.

*Proposed correction (not built).* The frame is fitted to the window in both directions: as wide as
today, unless that makes the panel taller than the window, in which case the height is the limit and the
width follows from the shape; recomputed when the window is resized. The shape buttons, zoom row and
action buttons stay outside the frame and always visible. The crop is unaffected: what is sent is the
selected rectangle as fractions of the source and the shape, and the output size comes from the shape
alone (`cropBox`), so a smaller frame gives the same file. Files: `ImageCropper.vue`, with the frame
arithmetic moved to a small composable so it can be tested, and a test. Dashboard deployment only.

**Cleanup inventory, updated. Nothing deleted.**

- Referenced by the fixture: `products/0cYaRsYLAtE` original and `custom_1066x1600_a8d05720de.webp`.
- Unreferenced, new: `products/0cYaEKlnFtA` (the first portrait upload, its standard renditions and
  `custom_1066x1600_a8d05720de.webp`); on `products/0cYFOwpTVWy`, `custom_1600x1200_ed55363446.webp`
  (Original landscape, replaced) and `custom_1600x1600_ec121614f3.webp` (the 1:1, replaced).
- As before: the large photograph's original and its earlier derivatives; the stored preview's versions.

**Still open, hero presentation:** the editor's own Live Preview, a very wide picture, phone width, brand
overlays, carousels, listicles, unchanged legacy heroes.

### 26.82 The wizard's one save and the cropper that fits the window, built locally; the upload race investigated (2026-12-21)

Authorized by the author for LOCAL implementation only (corrections A and B of §26.81, option (b) for A;
C to be investigated and not built). Nothing here is deployed. The wizard persistence defect stays open
as a P5 acceptance blocker, and the cropper defect stays open, until each is accepted in the signed-in
DEV dashboard.

**Decisions recorded with it (author).** The desktop hero presentation of an Original landscape crop and
an Original portrait crop is visually accepted and reconciled (§26.81 holds the reconciliation).

**A. One save for a webinar that exists.**

| | A webinar still being created | A webinar that exists |
|---|---|---|
| Continue | checks the step, saves the draft (unchanged) | checks the step and moves. Saves nothing |
| Back | moves (unchanged) | moves. Saves nothing |
| Save & close | saves the draft and closes (unchanged) | nothing unsaved: closes, no write. Otherwise the full save, then closes |
| Back to overview | not offered (unchanged) | nothing unsaved: goes. Otherwise asks: Save and return / Discard changes / Keep editing |
| × and Close | closes without saving (unchanged) | on the steps with something unsaved, asks: Save and close / Discard changes / Keep editing |
| Review, Save changes | creates the webinar (unchanged) | the full save |

- "The full save" is one function, `saveEverything` (composables/webinarBuilder.js): every step's own
  rule, then the Review step's save as it already was (`applyChanges`: the published-page check before
  any write, then product, page, offers, event, under the run lease). Save & close, Save and return, the
  ×'s "Save and close", Review's Save changes and leaving for another screen all call it; the screen has
  no other way to save an existing webinar.
- Unsaved answers live in the open wizard across all six steps. What counts as unsaved is unchanged: the
  answers differ from what they were when the steps were entered or last saved.
- Discard puts back every step from what is stored and sends nothing. An uploaded picture is its own
  finished operation; discarding the answer that pointed at it deletes nothing (it becomes an unreferenced
  file, as a replaced cover already does).
- A refused or failed save closes nothing: the tenant stays on the step with what they typed and the
  reason, and trying again finishes it without making anything twice (the existing ledger and lease).
- The question's words are a composable's (`closeQuestion`), asked through the existing ConfirmDialog.
  No new dialog component.

*Changes of behaviour beyond the approved table, each small and reported rather than assumed:*

1. Review's "Save changes" now applies every step's rule first. Before, on an existing webinar, it saved
   whatever the steps held.
2. "Save & close" cannot be pressed while a picture is uploading, as Continue and Back to overview
   already could not.
3. Leaving for another screen from a step (a product's prices, the Landing Page editor) does the full
   save first, or stays if it is refused. It used to save the event alone.
4. The landing page step no longer writes a default "look" into the answers of an existing webinar when
   it is merely walked past (it would have read as an unsaved change).
5. A consequence worth knowing: on a PUBLISHED webinar, a change the published page refuses (title,
   description, cover, time zone) now refuses the whole save, including changes on other steps that would
   have been allowed alone. Nothing is half-written; the tenant discards that one change or unpublishes.
   Before, Continue quietly stored such a change on the event while the page kept the old one, which was
   a way round the published-page rule. That way is closed.

*Not changed:* unfinished creation (incremental drafts, resume later), the published-page rules, booked
session protections, the recording-length question, mode isolation, validation, the save order, the run
lease and the retry ledger.

**B. The shared cropper fits the window in both directions.**

- Two sizes are kept apart (new `composables/cropFrame.js`). The crop is worked out on a reference frame
  that is always 420 wide. What is on screen is that frame drawn at the size the window leaves room for,
  across and down, measured from the dialog itself (so wrapped shape buttons or a refusal's line shrink
  the picture, not hide the buttons), and measured again when the window is resized.
- Zoom, position and the stored rectangle never see the drawn size; one place turns the reference frame
  into screen pixels, and pointer distances are divided by the same factor.
- Unchanged where there was room before: a landscape or square shape in a desktop window is drawn
  420 wide exactly as it was, and produces the same rectangle.
- One component for every surface (ImageUploadField, MediaListField, ProductWizard; products, services,
  offers, the avatar's circle, the social composer, the landing hero, the webinar builder). Its props are
  unchanged and nothing in it knows who opened it.
- *Two things to know.* (1) On a narrow phone the crop used to be worked out on the phone's own smaller
  frame; it is now the same 420 reference everywhere, so the tightest crop a phone allows is the
  desktop's (420 source pixels wide) rather than tighter. (2) In a window too short for any usable frame
  (shorter side under 96 px) the dialog scrolls, as it always could. A very wide ribbon is as shallow as
  it always was.
- Verified by arithmetic and by reading the component, not yet in a browser: that is the acceptance.

**C. The 404 at 9:03:52 PM: an upload-processing race. Investigated read-only; nothing built.**

- *What happened, from the image service's access log.* Upload registered 9:03:45. Status asked at :46
  (the "pending" record), :48 (105 bytes: the processor's first "processing" record, with no files yet)
  and :49 (the first files listed). The dashboard treated the upload as ready at :49. The crop was asked
  for at :52 and refused in 0.1 s; the processor finished at :54; the retry at 9:04:04 succeeded.
- *Why.* The status polling was not bypassed. Its test of readiness is "one listed rendition loads",
  which is right for SHOWING the picture and is reached part-way through processing. The crop endpoint
  needs more: it reads the newest record for the image to find where the original is, and the record the
  processor writes while it works does not carry that location; only the record written at the end does.
  So from the processor's start to its finish a crop is answered "Original not found". The window is as
  long as processing takes (about nine seconds for this 3000 × 4000 photograph; shorter for small ones).
- *Who is affected.* Every surface that crops a picture just uploaded, since all go through the one
  `cropImage`: the shared image field, the landing hero list and the product wizard. Re-cropping a
  picture that has finished processing is not affected.
- *Proposed correction (not built, needs separate authorization).* Readiness-based and in one place: the
  dashboard's `cropImage` first waits until the image's status is `complete` (the service's own signal
  that the final record exists), remembering it per image so a later crop does not ask again; the cropper
  already shows "Applying…" for that wait. No fixed delay and no blind retry. A timeout or a failed
  status says so in the cropper, with the selection kept. Dashboard only, about one function and its
  tests.
- *The root cause is in the image service* (the in-progress record omits the location, or the crop
  endpoint should read the newest record that has one). That service is frozen for this work, so it is
  noted for whenever it is next opened, not proposed now.

**Verification (local).**

| | Result |
|---|---|
| Wizard tests | 22 new (45 cases) covering all six steps and the ten scenarios asked for; the existing tests that asserted "Continue saves the event" on an existing webinar rewritten to the new rule (zone-copy, back-to-overview and screen tests) |
| Cropper tests | 22 new: 10 shapes × 8 windows, resizing, reopening a stored crop, every catalogue shape, every caller |
| Mutation testing | 40 deliberate breaks, 40 caught (39 at first; the Review step's own rule had no test, and one was added) |
| Full suite | 12,606 passed, 3 skipped, 1 deselected (the known video-gallery route test) |
| Dashboard lint | 0 errors (73 warnings in files not touched; none in the changed files) |
| Dashboard build | succeeds |
| Infrastructure | no template, route, table, variable or backend source changed. Capacity report: 325 resources, NORMAL, +0 resources (+85 bytes is the standing local offset) |

Files: `dashboard/src/composables/webinarBuilder.js`, `components/events/WebinarBuilder.vue`,
`components/events/builder/StepPage.vue`, `components/shared/ImageCropper.vue`, new
`composables/cropFrame.js`; tests `test_webinar_builder_flow.py`, `webinar_builder_harness.mjs`,
`test_webinar_back_to_overview.py`, `test_webinar_manage.py`, new `test_cropper_viewport.py` and
`crop_frame_harness.mjs`, `test_image_crop.py`, `test_image_field_flow.py`.

**Deployment, when authorized:** the DEV dashboard bundle only. No stack, no record, no page render.

### 26.83 Replay closing checks 2 and 3 of 3: the 9:29:00 and 9:42:00 PM closes (2026-12-21)

(§26.82 is the local build of the wizard and cropper corrections of §26.81, written when its verification
is complete. These checks fell due first.)

Read-only, by the procedure of §26.43, each run once by a timer started at 9:14 PM so that it could not be
missed while other work was in hand. The scheduled prompts at 9:27 and 9:40 PM found the timers running
and started nothing of their own, so each close was asked about once.

**Check 2, session `occ_disp1797826980`, close 9:29:00 PM** (four registrations, three with the replay
already opened; asked with one of those).

| Asked | Server's clock against the close | Phase | Recording | Offer |
|---|---|---|---|---|
| One second before | −1 s | replay | given | given |
| At the close | 0 s | **closed** | withheld | withheld |
| Two seconds after | +2 s | closed | withheld | withheld |

**Check 3, session `occ_disp1797827760`, close 9:42:00 PM** (one registration, the replay already opened).

| Asked | Server's clock against the close | Phase | Recording | Offer |
|---|---|---|---|---|
| One second before | −1 s | replay | given | given |
| At the close | 0 s | **closed** | withheld | withheld |
| Two seconds after | +2 s | closed | withheld | withheld |

In both, a new checkout asked for after the close was refused: 409 `webinar_closed`, "This webinar is no
longer available.", no checkout address given, so nothing was created.

**All three checks (with §26.77) agree:** the room answers "replay" with the recording and the offer up to
the last second, and "closed" with neither from the close itself; a checkout cannot be started after it.

**What this does not show (D5, still deferred).** These checks are of the room's answer and of the
checkout. They do not show that the recording FILE is protected: its address is a public one, and someone
who kept it can still fetch the file after the close. Protected media delivery remains deferred to D5, and
nothing here changes that.

Nothing was deployed, written to a DEV record or re-rendered by these checks. The three sessions and their
registrations stay in the cleanup inventory.

### 26.84 Replay expiration accepted for DEV (author, 2026-12-21)

The author formally accepts all three closing checks (§26.77, §26.83) and closes the replay expiration
acceptance item **for DEV**. No further replay expiration checks are required for it.

What the acceptance establishes: the server closes the room and refuses the checkout at the replay's
expiry, to the second. What it does not: protected delivery of the recording file, which stays deferred
to D5.

P5 and P6 remain open. P7 is not authorized. Production is untouched.

### 26.85 The wizard's one save and the fitted cropper deployed to the DEV dashboard (2026-12-21)

**Decisions (author).** The five further changes of behaviour listed in §26.82 A are approved, with a
refinement to the third (links from a step to another editor): nothing unsaved means no write; something
unsaved means the tenant is told it will be saved first; a failed or refused save prevents the
navigation. The deployed bundle does the first and the last and saves WITHOUT telling the tenant; the
telling is a separate local correction (§26.86) and is not in this deployment. The phone crop-precision
difference and the scrolling fallback in a very short window are accepted. Browser acceptance stays
mandatory. Authorized: commit `5418b0bb` to the DEV dashboard only.

**Before.** 10:02 PM MST. Tree clean at `5418b0bb`. Sessions, written and computed, for all 19 events:
four computed recurring sessions were in their window (one from 9:20 PM, three from 10:00 PM), **none
with a registration**; no written session was in its window.

**Deployment.** `./deploy/deploy-dashboard.sh dev`, 05:03:54–05:04:19 UTC (10:03:54–10:04:19 PM MST).
Bundle `index-Cv--oZHj.js` replaced by `index-y0D6y4lB.js` (1,528,948 bytes); stylesheet
`index-BZPvk-KT.css`. Invalidation `I9IQM0N62ZYTENJMQUU5KILTOL`: Completed.

**Verified after.**

- The served script, stylesheet and index page are byte-identical to the deploy's build, and a second,
  independent build of the committed tree produced the same file. The previous script is no longer
  served. The served script carries the new question ("Save and close") once.
- App stack, data stack and image service stack: status and last-update times unchanged. All 81 backend
  functions: code fingerprint and latest modification time unchanged.
- Records: 19 events, 47 products, 36 offers, 39 pages, 129 registrations and the 172 items of the events
  table are identical before and after, by content.
- Stored page renders: none changed (38 readable, identical; the one that has never been readable still
  is not). Three could not be fetched in the "before" snapshot for a network error; their content after
  is what the 8:41 PM snapshot recorded. Nothing was re-rendered.
- Site allowance: 4. Unchanged.

**Open.** Corrections A and B stay open until accepted in the signed-in DEV dashboard.

### 26.86 Built locally, NOT deployed: a crop waits for the image to finish processing; a link to another editor asks before it saves (2026-12-21)

Authorized by the author for local implementation: correction C of §26.82 (the 9:03:52 PM race), and the
refinement to the external-editor change. Both are in the working tree after `5418b0bb`; **neither is in
the deployed DEV bundle** (§26.85). No backend, template or image service file is changed.

**1. A link from a step to another editor (a product's prices, the Landing Page editor).**

| The wizard holds | What the link does |
|---|---|
| Nothing unsaved | opens the other editor at once. No question, no write |
| Something unsaved | asks "Save your changes first?": they will be saved before the other editor opens. Save and open / Keep editing |
| ...and Save and open is chosen | the full save (§26.82), then the other editor. A step that needs something, a published page's refusal or a failed write keeps the tenant on the step with the reason; the other editor does not open |
| A webinar still being created | saves its draft first, as it always did |

There is no "discard and go": the other editor would open on documents the tenant believes they changed.
The words are a composable's (`editorQuestion`), asked through the existing ConfirmDialog.

**2. Correction C: readiness before a crop.**

- *The rule, in one place.* Every crop in the dashboard goes through `cropImage` (api/uploads.js). It now
  asks the image service whether the image has FINISHED processing (`status: complete`) and only then
  asks for the crop (new `composables/imageReadiness.js`).
- *Showing an upload is unchanged.* The upload is still shown as soon as one rendition loads.
- *Bounded, and not a delay.* The wait is a question to the service, repeated with pauses that grow from
  0.4 s to at most 3 s, for at most 60 s. An image already complete is cropped at once; one the upload's
  own polling saw complete, or that was cropped before, is not asked about at all.
- *Endings that are not "ready".* Processing failed ("error" or "failed"): said at once. The service
  holds no such image: said at once. Still not complete after 60 s: said, and the next press asks afresh.
  A status request that itself fails says nothing about the image and is asked again within the bound.
  Each message says the image was not changed and what to do; none shows a raw error.
- *Where it is said.* In the cropper, which is what the tenant is looking at, and as a toast. The hero
  list and the product wizard used to write a crop failure behind the open cropper; they now do the same
  as the shared field. The cropper stays open with its framing; the previous image and, for a new upload,
  the upload not yet confirmed are kept.
- *Cancel.* While the image is being waited for, nothing has been sent, so Cancel works (the button
  reads "Preparing image…"); the crop is then never asked for, even if the image finishes afterwards, and
  nothing is said. Once the crop has been asked for it cannot be called back, as before ("Applying…").
  Closing the screen while it waits does the same as Cancel.
- *One crop.* A second press while one is in hand is ignored, waiting or sending.
- *Right image, right environment.* What is known is kept per image and per API the dashboard is
  talking to, so an answer from one environment is not believed in another.
- *Applied alike* to the shared image field, the landing hero list and the product wizard. The cropper
  has one new optional property (`cancellable`); a surface that does not pass it behaves as before.

**The image service's defect, written down for when that service is next opened (not changed now).**
While its processor works, it writes the image's newest record without the location of the original
(`baseKey`) or the bucket; only the record written at the end has them. The crop endpoint reads the
newest record, so during processing it looks for the original at an empty location and answers 404
"Original not found". Either the in-progress record should carry the location, or the crop endpoint
should read the newest record that has one. Separately, the processor's status for a failure is "error"
while the dashboard's upload polling looks for "failed", so a failed upload is waited on until its own
three-minute limit rather than reported at once; the new crop wait recognises both. Also in
`plans/TODO.md`.

**Verification (local).**

| | Result |
|---|---|
| Readiness tests | 44 new: the actual race (the five status answers of 9:03:45–:54), immediate and delayed completion, the bound, processing failure, a missing image, a failing status request, cancel while waiting and while sending, a cancel followed by a late failure, duplicate presses, two fields on one image, image and environment scoping, re-cropping a completed image, the shared field's state through each, and the wiring of all three surfaces |
| Editor-link tests | 6 new |
| Existing tests changed | those that pinned "Cancel is always disabled while busy" and the callers' direct `cropImage(` call, rewritten to the new rule |
| Mutation testing | 52 deliberate breaks, 52 caught (51 at first; a cancel followed by a late timeout had no test, and one was added) |
| Full suite | 12,656 passed, 3 skipped, 1 deselected (the known video-gallery route test) |
| Dashboard lint | 0 errors (73 warnings, none in the changed files) |
| Dashboard build | succeeds |
| Infrastructure | none. Capacity report: NORMAL, +0 resources (+85 bytes is the standing local offset). Image service repository untouched |

**Not verified:** in a browser, or against the real image service. The race itself can only be seen there
with a large photograph cropped immediately after upload.

**Deployment, when authorized:** the DEV dashboard bundle only.

### 26.87 The final bundle deployed to the DEV dashboard: readiness before a crop, and the editor-link question (2026-12-21)

**Decisions (author).** §26.86 accepted as built. No "Discard and open" option. The image service's
record defect and the upload polling's "error"/"failed" mismatch stay as separate backlog items; no
further correction is authorized. Authorized: commit `08839fb1` to the DEV dashboard only. Signed-in
acceptance of A (the wizard's one save), B (the fitted cropper) and C (readiness before a crop) is made
against THIS bundle, not the superseded one of §26.85, and each stays open on its own until accepted.

**Before.** 10:24 PM MST. Tree clean at `08839fb1`; against `5418b0bb` it differs in the dashboard
sources of §26.86, their tests and the plans, and nothing else. Two computed recurring sessions were in
or near their window, **neither with a registration**; no written session was. Records, stacks and
backend code were as they were after the deployment of §26.85.

**Deployment.** `./deploy/deploy-dashboard.sh dev`, 05:25:17–05:25:35 UTC (10:25:17–10:25:35 PM MST).
Bundle `index-y0D6y4lB.js` replaced by `index-Bw1hLrTk.js` (1,532,676 bytes); stylesheet
`index-Dx7TYzYb.css`. Invalidation `I6IL6SO0WPLZ1KRZ4TXA0V8IIQ`: Completed.

**Verified after.**

- The served script, stylesheet and index page are byte-identical to a fresh build of the committed
  tree. The previous script is no longer served. The served script carries, once each, "Preparing
  image…", "Save your changes first?", "Save and open", the still-being-prepared message and "Save and
  close"; it has no "Discard and open".
- App stack, data stack and image service stack: unchanged. All 81 backend functions: code fingerprint
  and latest modification time unchanged.
- Records: events, products, offers, pages, the 129 registrations and the events table's items identical
  before and after, by content. Payments read-back identical. No stored page render changed.
- Site allowance: 4. Unchanged. Nothing re-rendered, repaired or cleaned.

**Open.** A, B and C, each until accepted in the signed-in DEV dashboard. For C the acceptance must tell
an ordinary successful crop from one that really waited for processing, from the image service's log.

### 26.88 Acceptance A1: Continue saves nothing and the X asks. Passed and reconciled (2026-12-21)

Signed-in, on Preview Refresh Check (DEV TEST P5), against the bundle of §26.87. The author's screenshots:
10:37:27 PM the X on step 2 showed "Save your changes?" with all three choices; 10:38:09 PM Keep editing
returned to step 2; 10:38:18 PM Back returned to step 1 with the changed title still in the field. The
times of Continue and of the X were not captured separately, so the window reconciled is the whole one:
from the read-back taken after the deployment (10:26 PM) to a read-back at 10:39–10:40 PM.

Read-only:

- The webinar's event, product, offer and page are identical, field for field, to the read-back of
  9:08 PM. Event revision 38, schedule revision 2, page revision 1; last updates 9:05:35–9:05:40 PM.
- The stored title is "Preview Refresh Check (DEV TEST P5)" on the event, the product and the offer, and
  with "Landing Page" on the page. The unsaved suffix is stored nowhere.
- No stored page render was written: no version of any stored preview has been written since 9:10 PM,
  and the content of all 39 is what it was after the deployment.
- Every other record is unchanged: 19 events, 47 products, 36 offers, 39 pages, 129 registrations and
  the events table's items, by content. Stacks and backend code unchanged.

The reconciliation is by the state of the records, which a write would have changed (revision and update
time); the app's API keeps no access log to count requests in.

**A1 accepted.** A (the remaining steps), B and C stay open.

### 26.89 Acceptance A2: Discard puts back every step. Backend reconciled; the clean close awaits the author's observation (2026-12-21)

Signed-in, same fixture and bundle. The author's screenshots: 10:43:19 PM late arrival changed from 15 to
5 minutes (step 2); 10:44:33 PM the registration button changed (step 3); 10:44:53 PM the X showed the
question; Discard changes chosen between 10:44:53 and 10:45:29 PM; on reopening, 10:45:29–10:45:53 PM, the
original title, the 15 minutes and "Reserve my free seat" were all back.

Read-only, at 10:46–10:47 PM, covering A1 and A2 together (nothing has been saved since 9:05 PM):

- Event, product, offer and page identical, field for field, to the read-backs of 9:08 PM and of A1.
  Event revision 38, schedule revision 2, page revision 1.
- Stored: the original title, late arrival 15 minutes, button "Reserve my free seat".
- No stored page render written since 9:10 PM; all 39 as they were.
- Images: the three uploads this fixture has used hold what they held (16, 16 and 28 files), no file
  written or replaced since 9:10 PM, no delete marker.
- Every other record unchanged, by content; stacks and backend code unchanged.

**Restoration by Discard: accepted on the browser evidence and this reconciliation.** One part of A2 is
not yet evidenced: that the X on the reopened, unchanged wizard closes at once with no question. The
backend shows no write, which is necessary but does not show whether a question appeared; that is the
author's to observe. A2 is recorded as accepted in full when it is.

### 26.90 A2 accepted in full; acceptance A3 (three steps, then Save & close) reconciled (2026-12-21)

**A2.** The author observed the X on the unchanged, reopened wizard close at once with no question. With
§26.89, **A2 is accepted for DEV.**

**A3.** The author's screenshots: 10:51:02 PM description changed to "Append Save and close
verification." (step 1); 10:51:17 PM late arrivals 15 to 5 minutes (step 2); 10:52:21 PM the button
changed to "Yes, I'll reserve my spot!" (step 3); Save & close pressed between 10:52:21 and 10:53:02 PM;
on reopening, 10:53:45–10:54:01 PM, all three were there.

Read-only, at 10:55 PM, against the read-back of A2:

| Change | Stored on |
|---|---|
| Description | event `description`; product `description`; offer `presentation.subheadline`; page `seo.description` |
| Late arrivals, 5 minutes | event `late_join_minutes` (it is held nowhere else) |
| Button | page's registration button `label`; offer `presentation.cta.label` and `cta_label` |

- **Nothing else changed in the four documents** beyond update times, the event's revision, the product's
  sync time and the time stamps on its one price (same price), and the page's re-render request time.
- **Revisions.** Event 38 to 43 (the save writes the event five times: its opening save under the run
  lease, a pointer after each document, and the closing save). Schedule revision 2 and page revision 1
  unchanged: neither the schedule nor the page's publication changed.
- **Order, by the documents' own update times:** product 10:52:59, page 10:53:02, offer 10:53:03, event
  10:53:04; the stored preview and its thank-you page were written at 10:53:08. One version of each, and
  no other stored preview was written.
- **The stored preview** carries the new description and the new button, and no longer the old button;
  title, date band and cover as before.
- **The cover is untouched:** the same portrait crop on the product, the offer, the page's hero and the
  page's shared image, and in the preview.
- **No duplicates.** The event's resource ids, the page's route and the page's sections are the same;
  the counts are the same (19 events, 47 products, 36 offers, 39 pages).
- **Unrelated:** every other event, product, offer and page identical by content; the 129 registrations
  identical; payments read-back identical; stacks and backend code unchanged; no backend error in the
  half hour.

The record keeps no history, so the order is from each document's final update time, not from a log of
requests. **Still pending for A3:** the author's look at the landing page preview in the browser.

### 26.91 Acceptance A3 accepted (author, 2026-12-21)

The author's screenshots of the landing page preview, 10:58:37 and 10:58:52 PM MST: the title unchanged;
the new description shown beneath it (it is the offer's subheadline, which the page displays, as well as
the page's search description); the button reading "Yes, I'll reserve my spot!"; the blueberry cover in
its portrait proportions; the profile image correctly placed; five upcoming sessions with five seats
each; the date band matching the selected session.

With the reconciliation of §26.90, **A3 (changes on several steps, then Save & close) is accepted for
DEV.** Accepted so far: A1, A2, A3. A's remaining steps, B and C stay open. The fixture is left in its
saved state.

### 26.92 Acceptance A4, part 1: Back to overview, Save and return. Reconciled (2026-12-21)

The author's screenshots: 11:03:01 PM late arrivals 5 to 10 minutes (step 2); 11:03:29 PM the button
changed to "Save my seat" (step 3); 11:04:33 PM Back to overview showed the question with its three
choices; Save and return chosen between 11:04:33 and 11:04:57 PM; 11:05:22 PM the overview, no error,
"Button: Save my seat", four readiness lines green, Draft, Test mode.

Read-only, at 11:06 PM, against the read-back of A3:

| Document | Changed | Updated |
|---|---|---|
| Product | nothing but its times (sent again, as every full save does) | 11:04:53 PM |
| Page | the registration button's label | 11:04:57 PM |
| Offer | `presentation.cta.label` and `cta_label` | 11:04:58 PM |
| Event | `late_join_minutes` 5 to 10; revision 43 to 48 | 11:04:59 PM |

- Schedule revision 2 and page revision 1 unchanged. Event and page still drafts. Resource ids and the
  page's route the same. Counts the same: no duplicate.
- **Stored preview:** written twice by this save. 11:04:56 PM, with the description and the cover and
  still the previous button: the render the save's opening event write asks for, before the page was
  written. 11:05:04–05 PM, with "Save my seat": the final one. (A3's save left one version; whether a
  save leaves one or two depends on timing. The final version is right in both. This is the intermediate
  preview already listed under the publishing-feedback item in `plans/TODO.md`, not a new defect.)
- Unrelated: every other event, product, offer and page identical; 129 registrations identical; payments
  identical; stacks and backend code unchanged; no backend error.

**Part 1 reconciled.** The state is kept as it is for comparison with part 2 (Review, Save changes).

### 26.93 Acceptance A4, part 2 (Review, Save changes), compared with part 1; A4 accepted (2026-12-21)

The author's screenshots: 11:08:55 PM late arrivals 10 to 15 minutes; 11:09:18 PM the button back to
"Reserve my free seat"; 11:09:53 PM the Review step showing it; Save changes pressed after 11:10:15 PM;
11:10:54 PM saving, controls disabled; 11:11:02 PM finished, four readiness lines green, no error.

Read-only, at 11:12 PM, against the read-back of part 1.

| | Part 1: Save and return (§26.92) | Part 2: Review, Save changes |
|---|---|---|
| Product | times only, 11:04:53 | times only, 11:10:52 |
| Page | button label, 11:04:57 | button label, 11:10:55 |
| Offer | `cta.label`, `cta_label`, 11:04:58 | `cta.label`, `cta_label`, 11:10:56 |
| Event | `late_join_minutes`, revision +5, 11:04:59 | `late_join_minutes`, revision +5 (48 to 53), 11:10:57 |
| Stored preview | twice: 11:04:56 (previous button), 11:05:04 (final) | twice: 11:10:55 (previous button), 11:11:04 (final) |

**Verified directly, from the stored documents and files:**

- The same fields changed in the same documents by both saves, and no other field in either.
- Event revision 48 to 53; schedule revision 2 and page revision 1 unchanged.
- Late arrivals stored as 15. The page's button, and the offer's two label fields, "Reserve my free
  seat".
- The description from A3 is still on the event, product, offer and page; the cover is the same portrait
  crop on all four. Against the state before A3, the four documents now differ ONLY in the description
  (and in revision and times): parts 1 and 2 have cancelled out exactly.
- The newest stored preview has "Reserve my free seat", the description and the cover.
- Resource ids and the page's route unchanged; counts unchanged (19, 47, 36, 39): no duplicate.
- Event and page are drafts, read from the TEST partition.
- Every other event, product, offer and page identical by content; 129 registrations identical; payments
  read-back identical; stacks and backend code unchanged; no backend error in the half hour.

**Inferred, from each document's final update time (no request log exists):**

- The order product, page, offer, event, the same in both parts. A document written more than once in a
  save shows only its last write.
- That the event was written five times in each: from the revision rising by five, which is what the
  save's five event writes would do; the writes themselves were not seen.
- That the first stored preview of each save comes from the save's opening event write: from its time
  (before the page's) and its content (the previous button).

**A4 is accepted for DEV:** Save and return and Review's Save changes store the same things in the same
way. Accepted so far: A1, A2, A3, A4. The fixture is left in its saved state.

### 26.94 Acceptance A5: the original failure repeated, and it holds. The Save & close cover defect closed for DEV (2026-12-21)

The sequence that lost the cover at 9:02 PM (§26.81), on the same fixture: a photograph uploaded and
loaded in the cropper 11:15:45 PM; 16:9 chosen 11:15:56; crop applied 11:16:05; Continue to step 2 at
11:16:23, nothing changed there; Save & close 11:16:39; reopened 11:17:03 with the new cover; landing
page preview 11:18:31 with the new hero in 16:9 and the avatar in place. No save after reopening.

Read-only, at 11:20 PM, against the read-back of A4 part 2.

**Verified directly, from the stored documents, the files and the image service's access log:**

- The new crop, `products/0cYtHDY3aU4/custom_1600x900_9eb37e02d7.webp`, is the product's image, the
  offer's hero image, the page's hero and the page's shared image. Those four fields are the only ones
  that changed (with revision and times).
- The file: 1600 × 900 by its name, WebP, 290,334 bytes, the only custom file on that upload (one
  format). Its original (3,231,699 bytes, a JPEG) is in place; the upload holds 16 files, none deleted.
- The blueberry upload (`0cYaRsYLAtE`) holds its 16 files, nothing written or deleted, and is no longer
  referenced by this fixture; nor are the two earlier uploads (16 and 28 files, untouched).
- The newest stored preview has the new crop, the A3 description and the button.
- The description, button ("Reserve my free seat"), late arrivals (15), schedule (revision 2), the page's
  sections and route, and the resource ids are as they were. Event revision 53 to 58; page revision 1.
- Counts unchanged (19, 47, 36, 39): no duplicate. Event and page are drafts, read from the TEST
  partition. Every other record identical; 129 registrations identical; payments identical; stacks and
  backend code unchanged; no backend error; every image service request in the window answered 200.

**Inferred from times (no request log for the app's API):**

- The order product 11:16:37, page 11:16:40, offer 11:16:41, event 11:16:42, as in A3 and A4.
- Two stored previews again: 11:16:40 without the new cover (the opening event write's render) and
  11:16:45 with it.
- That one save wrote all of it: nothing else was pressed, and the four documents' times fall within
  six seconds of the Save & close.

**Noted for C, which stays open.** The image service's log shows the upload's own status questions ending
at 11:15:39 PM, then one status question at 11:15:59 PM immediately followed by the crop at 11:16:00 PM
(answered 200 in 2.3 s). That one question is the new readiness check, and it was answered "complete" at
once, twenty seconds after the upload: an ORDINARY successful crop. It did not exercise the wait.

**A5 is accepted, and the defect "Save & close does not keep a newly uploaded cover" (§26.81 A) is closed
for DEV.** Accepted: A1 to A5.

**Cleanup inventory, updated. Nothing deleted.** Referenced by the fixture now: `products/0cYtHDY3aU4`
(original and `custom_1600x900_9eb37e02d7.webp`). Newly unreferenced: `products/0cYaRsYLAtE` (the
blueberry portrait, its original and crop). As before: `0cYaEKlnFtA`, `0cYFOwpTVWy` and their files; the
stored preview's versions, now including those of A3 to A5.

### 26.95 Acceptance A6, part 1: nothing written, but the link opens the Landing Pages LIST, not the page's editor. Partially passed (2026-12-21)

The author, signed in: steps 1 to 5 walked between 11:23:21 and 11:23:46 PM with nothing changed; "Open
the Landing Page editor" pressed by 11:24:48 PM. No question appeared (correct). The Landing Pages screen
opened on its list, and the page had to be found and opened by hand (not correct).

**Reconciled read-only at 11:27 PM against the read-back of A5.** Event, product, offer and page
identical, field for field; event revision 58, schedule 2, page 1; last updates still 11:16:37–11:16:42
PM. No stored preview written since A5. Every other record, the 129 registrations, payments, stacks and
backend code unchanged; no backend error. **The clean walk and the link wrote nothing.**

**Recorded:** A6 part 1 PARTIALLY PASSED. Passed: no question and no write when nothing is unsaved.
Failed: the link does not open the page's own editor. A6 stays open; parts 2 to 4 are not yet run.

**Investigation (read-only).**

- The dashboard has no address-based routing. One screen hands another a reason for opening it:
  `navigateTo(view, intent)` (App.vue), and the destination reads it once with `takeViewIntent()`.
  Products, Services, Collections and Leads read theirs (`{ edit: id }`, a registrants filter) and open
  the record asked for.
- **The Landing Pages screen never reads its intent.** `LandingPages.vue` does not call
  `takeViewIntent`. So `{ pageId }` is sent and dropped, and the list is what shows.
- Three places send it, all with the right page id: the builder's landing page step ("Open the Landing
  Page editor"), the webinar overview ("Open editor"), and the product screen after "Build with AI"
  makes a page (`openGeneratedPage`, written before the webinar work). All three have always landed on
  the list. This is not a consequence of §26.82 or §26.86; the builder's link has done this since P5.
- The mechanism to reuse exists on both sides: the sender's intent, and the Landing Pages screen's own
  `editPage(page)`, which is what its list's Edit does (it opens the builder for that page, with its
  numbers and its offer's objections).

**Proposed correction (not built; needs authorization).** One file, `LandingPages.vue`, following
Collections' pattern exactly:

1. Read the intent once when the screen mounts. With a `pageId`: wait for the screen's own page list,
   find the page in it, and call the existing `editPage(page)`.
2. The page is looked up in the list the screen already loads (`GET /pages` for the signed-in tenant in
   the active mode), so tenant and TEST/LIVE isolation are whatever they are for the list: an id from the
   other mode or another tenant is simply not there. In that case the list stays, with one line saying
   the page could not be found in this mode. Nothing is fetched by id and no new request is made.
3. No change to the three senders, to the wizard's save rules (§26.86: clean goes at once; unsaved asks
   Save and open / Keep editing; a failed save stays), or to the backend.

*Tests:* the intent is read once and only after the pages are loaded; a known id opens that page through
`editPage`; an unknown id opens nothing and says so; no intent leaves the screen as it is; the three
senders still pass `{ pageId }`. The lookup as a small pure function so it runs in Node, the wiring
pinned by source as Collections' is.

*Architecture:* none. No route, API, table or stack. The same change makes the overview's "Open editor"
and the product screen's AI page hand-off land on the page. Dashboard deployment only.

### 26.96 The Landing Pages screen opens the page it was sent for. Built locally, NOT deployed (2026-12-21)

Authorized by the author after §26.95: build locally with regression tests, stop before deployment.
Nothing was deployed; no DEV record, fixture or production resource was touched. A6 stays open.

**What was built.** The shell's existing hand-off (`navigateTo(view, intent)` / `takeViewIntent()`) and
the screen's existing `editPage(page)`; no URL routing, no endpoint, no new request.

- `dashboard/src/composables/pageHandoff.js` (new): `openRequestedPage`. It takes the intent, waits for
  the screen's own load, finds the page by its whole id in the loaded list, and opens it. Its two
  messages are its own.
- `dashboard/src/components/LandingPages.vue`: on mount, the list loads as before and the hand-off is
  started beside it. `loadPages()` now answers whether it worked, and keeps whether the catalogue came
  in. Nothing else on the screen changed; the three senders and the builder were not edited.

**The author's seven requirements.**

1. *Pagination, search, Site filter, partial loading.* None can hide the page. `GET /pages` returns every
   page of the tenant in the request's mode: the handler asks for no limit and the query follows
   DynamoDB's continuation to the end. The search box and the Site filter narrow `filteredPages`, which is
   what is shown; the hand-off looks in `pages`. Drafts and archived pages are in the list. The existing
   loading was sufficient **for the list**. It was not sufficient in one respect, found and handled inside
   the approved file: `editPage` fills the editor from the page *and its offer*, and the screen starts its
   offers request without waiting for it (the list's Edit is pressed later, so it never mattered). The
   hand-off waits for both.
2. *Tenant and TEST/LIVE isolation.* The page is found in the list or not at all, so isolation is the
   list's: the signed-in tenant, the active mode, on a screen mounted afresh for each mode and tenant.
3. *Exactly once.* The intent is taken when the screen mounts, before anything is waited for, and the
   shell clears it on reading. The menu, a return visit, and a remount for the other mode open the list.
4. *Failed list versus page not found.* Different outcomes and different words. A list (or catalogue)
   that did not load: "…could not be opened, because your landing pages and offers could not all be
   loaded. Press Load Pages to try again…". A loaded list without the page: "…could not be found in
   Test mode. It may have been deleted, or it may belong to the other mode." Both in the list's own
   banner; no dialog.
5. *Three senders.* The builder's page step, the webinar overview, and the product screen's hand-off
   after "Build with AI" all send `{ pageId }` and are pinned by test. All three now open the editor.
6. *The builder's rules.* `leaveFor` is unchanged and pinned line for line: nothing unsaved goes at once;
   unsaved asks Save and open / Keep editing; a refusal or failed save returns before the screen changes.
7. *Coverage.* Opening the page; unknown ids; failed loads (refused and thrown); no intent; stale intents.

One addition beyond the proposal: the hand-off stands down if, while the list was loading, the tenant
opened the builder or the create wizard, or left the screen.

**Verification.**

- `tests/test_landing_page_handoff.py`: 38 tests (10 sub-cases), run in Node against the shell's own two
  functions cut from App.vue, plus source pins of the wiring, isolation and senders.
- Mutation: 33 changes to the composable and the wiring, 33 caught.
- Full suite: 12,694 passed, 3 skipped, 1 deselected (the known video-gallery route test); 38 more than
  §26.86, all of them these.
- Lint: 0 errors (the 73 standing warnings; none in the changed files). Production build: succeeds.
- Capacity: NORMAL, +0 resources (+85 B is the standing offset). No template changed.

**Not verified, and why.** No browser has run this. In Node the screen's own `editPage`, its page load
and the real API are stood in for; that the editor opens *filled correctly* is for signed-in acceptance.
Two limits to know: `GET /pages` is an eventually consistent read, so a page written a moment before
(Save and open, or a page "Build with AI" has just made) could in principle be read a moment stale or,
for a brand-new page, not yet be listed; and if a destination with an intent never mounts, that intent
waits for the next screen that reads one. Neither was changed here.

**Files.** New: `dashboard/src/composables/pageHandoff.js`, `tests/page_handoff_harness.mjs`,
`tests/test_landing_page_handoff.py`. Changed: `dashboard/src/components/LandingPages.vue`.

**Deployment scope, when authorized.** DEV dashboard bundle only (S3 + one invalidation). No backend,
stack, table, route, image service or record change. The overview's "Open editor" and the product
screen's AI hand-off change with it.

### 26.97 The page hand-off (§26.96) deployed to the DEV dashboard; verified (2026-12-21)

Authorized by the author: commit `f052b3d0` to the DEV dashboard only. Working tree clean at `f052b3d0`
before and after. Production untouched. A6, P5 and P6 stay open.

**What changed, as observed.** `deploy/deploy-dashboard.sh dev`, 11:46:32 to 11:46:54 PM MST: a build, a
sync to the DEV dashboard bucket, one invalidation. Script `index-Bw1hLrTk.js` deleted and
`index-DXSlcOyX.js` (1,533,835 B) uploaded; stylesheet `index-Dx7TYzYb.css` the same name and bytes as
before. Invalidation `I1LZY7PZYW706SP894ZAARX693` (`/*`): Completed.

**Served bundle.** The served index, script and stylesheet are byte-identical to a fresh build of the
commit. The script holds both of the hand-off's messages once each, and still "Preparing image…",
"Save your changes first?" and "Save and open" once each; no "Discard and open".

**Unchanged, read before (11:45 PM) and after (11:47 PM).**

- Fixture `ev_P5u4tm3crm`: event, product, offer and page identical field for field; event revision 58,
  schedule 2, page 1; last updates still 11:16:37 to 11:16:42 PM (the A5 save).
- Every other event, product, offer and page; the 129 registrations; payments; counts 19 / 47 / 36 / 39
  / 129 / 172.
- The three stacks and the backend code. No function in the region modified since 8:17 PM, no stack
  since 8:17 PM. The image-processing repository and service were not touched by anything run here.
- No stored preview written since A5. No resource created. Site allowance 4. No backend error.
- No session with a registration is running or due: the two sessions computed for 12:00 AM
  (`ev_P3BrecurDev1`, `ev_sX4tdvEBs3n`) have none, and a dashboard deployment does not reach them.

### 26.98 Acceptance A6, part 1: ACCEPTED for DEV; the direct editor navigation defect closed (2026-12-21)

**The author, signed in, on the bundle of §26.97.** 11:51:30 PM step 1 opened; 11:51:55 step 5 reached
with nothing changed; 11:52:37 the link opened this webinar's Landing Page editor directly, with no
question (underwater cover, title and description seen); 11:54:21 the button read "Reserve my free seat"
in the Live Preview; 11:54:45 Back to List showed the list; 11:55:00 to Events; 11:55:09 back to Landing
Pages from the menu, which showed the list and did not reopen the editor. Nothing was changed or saved in
the page editor.

**Reconciled read-only at 11:56 PM against the read-back after the deployment (§26.97).** Event, product,
offer and page identical field for field (last updates still 11:16:37 to 11:16:42 PM); event revision 58,
schedule 2, page 1; resources and route the same. No stored preview written. Every other event, product,
offer and page, the 129 registrations, payments, counts, stacks and backend code unchanged; nothing
duplicated; no backend error.

**Recorded:** A6 part 1 ACCEPTED for DEV. The defect of §26.95 (the link opened the list) is CLOSED for
DEV. Parts 2 (Keep editing) and 3 (Save and open) are open; the failed-save case is covered by automated
tests only. Not released to production.

### 26.99 Acceptance A6, part 2 (Keep editing): ACCEPTED for DEV (2026-12-22)

**The author, signed in.** 11:59:30 PM late arrivals changed from 15 to 30 minutes on step 2 (the list
offers no 20; a substitution of test value, not a request); steps 3 to 5 by 12:00:06 AM; 12:00:18 the
link pressed and "Save your changes first?" shown with Keep editing and Save and open; Keep editing
chosen; 12:01:00 step 2 still showed 30. The wizard was left open.

**Reconciled read-only at 12:02 AM against the read-back of part 1 (§26.98).** The stored late-arrival
setting is still 15. Event, product, offer and page identical field for field (last updates still
11:16:37 to 11:16:42 PM); event revision 58, schedule 2, page 1. No stored preview written. Every other
record, the 129 registrations, payments, counts, stacks and backend code unchanged; no backend error.

**Recorded:** A6 part 2 ACCEPTED for DEV: the question is asked when something is unsaved, and Keep
editing stays in the wizard with the change intact and nothing written. Part 3 (Save and open) is open;
its saved value is to be 30 minutes.

### 26.100 Acceptance A6, part 3 (Save and open): ACCEPTED; A6 CLOSED for DEV (2026-12-22)

**The author, signed in.** 12:04:43 AM step 5 with late arrivals changed to 30; 12:04:56 "Save your
changes first?"; 12:05:26 Save and open working; 12:05:47 this webinar's Landing Page editor open
directly (cover, avatar, title, description, date band intact); 12:05:59 back to the list without saving;
12:06:10 Events; 12:06:44 the webinar reopened showing 30. The author's times agree with the stored
update times below, which are MST.

**Reconciled read-only at 12:08 AM against the read-back of part 2 (§26.99).**

*Read directly from the records:*

- Event: `late_join_minutes` 15 → 30, revision 58 → 63, updated 12:05:29 AM. Nothing else on it changed:
  title, description, schedule, recording, sales settings, status (draft).
- Schedule revision 2 → 2. Page revision 1 → 1.
- Product: updated 12:05:24 AM; only times changed (its own, its price's, its Stripe sync time). Name,
  description, images, price the same.
- Offer: updated 12:05:28 AM; only its update time changed. Headline, subheadline, hero, button the same.
- Page: content and update time (11:16:40 PM) unchanged. One time changed: `republish_requested_at`,
  now 12:05:29 AM. Cover, social image, title, description, button, sections, address the same.
- Stored previews: the page and its thank-you page each written twice, 12:05:27 and 12:05:36 AM; the
  page's carries the current button, description and cover. Nothing written after 12:05:36.
- Same resources, same route, both still draft. Counts 19 / 47 / 36 / 39 / 129 / 172: nothing duplicated,
  no second webinar, no unfinished builder run. Every other record, the 129 registrations and payments
  identical. Stacks and backend code identical. No backend error in 220 invocations.
- LIVE mode: no LIVE product, offer or page changed (newest are from October, November and 16 December).
  Events are one set shared by both modes by design; the only event changed is this one.

*Inferred from times and from the code, not observed:*

- The revision rose by 5 because a full save writes the event five times; the same +5 as A3, A4 and A5.
- The two preview writes are the known pair per save (the first from the opening event write, the second
  after the rest); expected, and the item is already on the TODO list.
- The save finished before the editor opened: the last write is 12:05:29 AM and the editor is on screen
  at 12:05:47; the builder changes screen only after its save returns. The moment of the change of screen
  itself is not logged anywhere.
- Opening and leaving the page editor and reopening the webinar wrote nothing: no record or preview
  carries a time after 12:05:36 AM, and the read-back was taken after the last screenshot.

**Recorded:** A6 part 3 ACCEPTED. **A6 is CLOSED for DEV**: nothing unsaved opens the page's editor at
once with no write; unsaved changes are asked about; Keep editing keeps them; Save and open saves all of
it and then opens the page's editor. **Qualification kept:** that a failed save stays in the wizard with
the changes and an error was verified by automated tests only, not in a browser. Late arrivals is left
at 30 as evidence. Not released to production.

**Where P5 and P6 stand.** Neither is closed; closure is the author's.

*Accepted for DEV (signed in):* A1 Keep editing on ×; A2 discard restores; A3 Save & close across steps;
A4 Save and return and Review's Save changes are equivalent; A5 a new cover through Save & close (the
original defect, closed); A6 the editor link, with the direct-navigation defect closed; replay expiration
(with the D5 limitation); large-image cropping (with its documented limits and production gate).

*Outstanding browser tests:*

- B, the cropper's fit: a portrait "Original" in a laptop window, resizing while open, phone width.
- C, a crop pressed while a large photograph is still processing, checked against the image service log
  (A5's crop was an ordinary one and did not exercise the wait).
- The refusal to save title, description, cover or timezone on a PUBLISHED page (needs the fixture
  published in TEST, which needs authorization).
- Hero pictures: the editor's Live Preview, a very wide picture, phone width, brand overlays, carousels,
  listicles, unchanged legacy heroes.
- Synchronization (§26.66), the rest: a page customized in the page editor, schedule timezone,
  close/reopen on the zone step, publish in TEST, the refusals.
- P5: draft restoration; the deletion dialog.
- P6: Publish from the panel; sessions in time order; the Locked indicator; test mode marking; the three
  readiness lines; an ordinary (non-webinar) event smoke test; the Masterclass "Earlier sessions"; the
  session-figures caveat note.

*Deferred (TODO, not blocking DEV acceptance):* protected media delivery (D5); the image service's
incomplete record during processing and the "error"/"failed" mismatch; the second preview write per
save; the phone-number defect; the one-off correction of `page_gg1e2JZJDAc` (approved in principle, not
authorized); an intent left by a destination that never mounts; the eventually consistent page list.

*Production-release gates (nothing authorized):* P7 itself, including the server-side Unpublish
protection, which is mandatory; P4's release requirements; the crop fix's release gate; an audited
changeset for the app stack; the dashboard corrections of 21 and 22 December reaching production
together; the Site allowance rollback and the cleanup inventory, each on explicit authorization.

### 26.101 Acceptance B (the cropper fits the window; the crop does not depend on its size): ACCEPTED and CLOSED for DEV (2026-12-22)

**The author, signed in.** A portrait photograph cropped as "Original": on the desktop and in a
reduced-height laptop window it fitted with every control visible; then at 400 × 725 (12:15:41 AM), an
iPhone 14 Pro Max at 430 × 932 (12:16:09), and 390 × 844 (12:17:10). At 12:19:28 the crop was applied from
the 390 × 844 window: HTTP 200 in 1.88 s, a WebP named for 1066 × 1600. At 12:20:24, back at desktop
size, the portrait thumbnail was in the open wizard. **The phone sizes were the browser's device
emulation, not a physical phone.** The wizard was not saved.

**Reconciled read-only at 12:21 AM against §26.100.**

*Read directly:*

- Image service log: one upload at 12:12:17 AM (image `0cZ1OfbxCSm`), three status questions to
  12:12:24, then at 12:19:21 one status question and at 12:19:23 one crop request for 1066x1600:
  200, 1,656 ms at the service (540.76 ms in the function, which started cold). No error on any line.
  The processor ran once, 7.6 s, no error.
- The output: `products/0cZ1OfbxCSm/custom_1066x1600_a8d05720de.webp`, WebP, measured 1066 × 1600
  (0.66625), 100,354 B, written 12:19:25.
- The original: `original.jpg`, JPEG, measured 1365 × 2048 (0.66650), 183,347 B, written 12:12:23, one
  version, no delete marker, not rewritten by the crop.
- Event, product, offer and page identical field for field to §26.100 (event revision 63, schedule 2,
  page 1; late arrivals 30); none refers to the new image. No stored preview written. Counts the same,
  nothing duplicated; every other record, the 129 registrations, payments, stacks and backend code
  unchanged. No backend error in 197 invocations.
- The current cover's files (`products/0cYtHDY3aU4`, original and 1600 × 900 crop) are as they were.

*Inferred:*

- Crop geometry. The service does not log it. Compared picture against picture, the output matches the
  WHOLE original scaled down (mean difference 3.9 of 255, against 41 to 49 when the comparison is moved
  8 px or zoomed 1.2×). So the crop was the full frame, as an untouched "Original" should be.
- Resolution. The request was for 1066 × 1600, the size "Original" gives for this shape on the 1600
  long side, from a 390-wide window; the same figure the 420-wide reference frame gives. Resizing did
  not lower it. That it is identical to what the desktop size would have sent rests on the arithmetic's
  tests; only one crop was sent, so there is no second request to compare.
- This was an ordinary crop: processing had finished seven minutes earlier. It does not bear on C.
- The notification interruption seen in the browser's network panel left nothing on the server: the app
  recorded no error, and the image service shows only the six requests above, all 200. The app's API
  keeps no access log, so the interrupted request itself cannot be read back.

**Recorded:** B ACCEPTED and CLOSED for DEV. Not released to production.

**Cleanup inventory, updated. Nothing deleted.** Added: `products/0cZ1OfbxCSm` (original, the standard
renditions, and the 1066 × 1600 crop); referenced by no saved record, only by the author's open wizard.

### 26.102 Acceptance C (a crop pressed while the photograph is still processing): the wait was exercised and held; ACCEPTED for DEV with its limits (2026-12-22)

**The author, signed in.** 12:27:40 AM the earlier unsaved portrait discarded, the underwater cover back.
The same photograph uploaded twice. First (`0cZ3yNk4D1k`): cropper open 12:30:30, 16:9 at 12:31:02,
applied 12:31:14 (200, 2.64 s, a 1600 × 900 WebP). Second (`0cZ4ETWNCqG`): at 12:32:25, 16:9 chosen and
the button reading "Applying…" with the crop request pending. The wizard was not saved.

**Read-only, 12:34 AM, against §26.101. Times below are the image service's own (MST).**

| | First `0cZ3yNk4D1k` | Second `0cZ4ETWNCqG` |
|---|---|---|
| Upload accepted | 12:30:18 | 12:32:08 |
| Processing | 12:30:23 to 12:30:38 (15.1 s) | 12:32:10.562 to 12:32:25.049 (14.5 s) |
| Upload's own status questions | five, 12:30:22 to 12:30:28 | five, 12:32:10 to 12:32:15 |
| Crop's readiness questions | one, 12:31:09 (finished) | 12:32:24.112 and 12:32:24.635 (both still processing), 12:32:25.269 (finished) |
| Crop request | 12:31:09, 200, 2,509 ms | 12:32:25.492, 200, 886 ms |
| Output | 1600 × 900 WebP, 185,152 B | 1600 × 900 WebP, 185,152 B, the same bytes |
| Original | 4032 × 3024 JPEG, 8,339,957 B, one version | the same bytes, one version |

**Was the wait exercised?** First upload: NO. The crop was pressed 31 s after processing ended; one
question, one crop; an ordinary crop. **Second upload: YES.** "Use this photo" was pressed at about
12:32:24.1, 0.9 s before processing ended. Two readiness questions were answered while the processor was
still running, the third came 0.22 s after it ended, and only then was the crop sent, 0.44 s after the
end. It returned 200. Before §26.86 a crop at that moment was the 404 "Original not found" of 9:03:52 PM
on 21 December. The wait lasted about 1.2 s, which is why the screenshot at 12:32:25 shows "Applying…"
(the crop on its way) and none shows "Preparing image…".

**The failed rendition requests in DevTools.** Expected, and not from the crop. While an upload is
processing, the dashboard asks for its status and then tries to LOAD the small, medium and large WebP and
JPEG in turn; one that has not been made yet fails, and the first that loads is shown. That is the
"shown early" behaviour the author asked to keep. They stop once one loads (12:30:28 and 12:32:15).

**Requests.** Two crop requests in all, one per upload; none failed, none duplicated. 18 image service
requests in the window, all 200; processor and resize functions without error.

**Nothing else changed.** Event, product, offer and page identical field for field to §26.101 (event
revision 63, schedule 2, page 1); no stored preview written; counts the same; every other record, the
129 registrations, payments, stacks and backend code unchanged; no backend error in 196 invocations.

**How each thing is known.**

- *Seen in the browser by the author:* both crops applied; "Applying…" with a pending request; the failed
  rendition requests; the first crop's 200 and 2.64 s.
- *Confirmed from the server:* every time in the table; that the second crop was pressed during
  processing, waited, and was sent only after it finished; 200 on both; sizes, formats, originals intact;
  no duplicate; no record changed.
- *Automated tests only:* the "Preparing image…" wording and Cancel being available during the wait; a
  second press doing nothing; cancelling or leaving during the wait; a processing failure; the 60 s
  time-out; the messages for each.

**Recorded:** C ACCEPTED for DEV on the server's evidence: the mechanism it exists for was exercised
once, in the real race, and held. Limits kept: the wait was about a second, the waiting label was not
captured on screen, and the failure, time-out and cancel paths are automated-test-only. The image
service's own defect (§26.82 C) stays on the backlog. Not released to production.

**Cleanup inventory, updated. Nothing deleted.** Added: `products/0cZ3yNk4D1k` and
`products/0cZ4ETWNCqG`, each with its original, standard renditions and `custom_1600x900_75f9eb4319.webp`.
Neither is referenced by a saved record. `products/0cZ1OfbxCSm` (§26.101) is no longer in the wizard.

### 26.103 A page customized in the page editor keeps its hero and subheadline through a webinar save: visual acceptance recorded. The Landing Pages card shows the wrong picture: cause found, correction PROPOSED, not built (2026-12-22)

**The author, signed in, about 12:43 to 12:54 AM, on `ev_P5u4tm3crm`.** In the Landing Page editor: the
explicit underwater hero removed (the editor fell back to the product's image); a blueberry portrait
uploaded as the hero and cropped "Original"; the hero subheadline changed to "Custom landing page
description — synchronization test."; Done, Save Page; the standalone preview showed both. The Landing
Pages list still showed the underwater photograph. In the webinar wizard: the cover replaced by a
business consultation photograph, the description changed to "Updated webinar description — custom
landing page protection test."; Save & close. The standalone preview still showed the blueberry portrait
and the custom subheadline.

**A. Reconciled read-only at 12:55 AM against §26.102.**

*Read directly:*

- Event: description changed; revision 63 → 68; updated 12:53:48. Schedule (revision 2), late arrivals
  30, timezone, recording, sales settings, draft: unchanged.
- Product (12:53:43): description changed; image now `products/0cZ7C83VKfA/custom_1600x900_762727b3d3.webp`
  (WebP, measured 1600 × 900, 151,890 B; original PNG 1672 × 941, 2,154,159 B, intact).
- Offer (12:53:47): subheadline and hero follow the product. Nothing else.
- Page (12:53:46): hero_media is the blueberry override,
  `offers/0cZ66mSiOFU/custom_1066x1600_a8d05720de.webp` (WebP, measured 1066 × 1600, 100,354 B; original
  JPEG 1365 × 2048, intact); the hero section's subheadline is the custom sentence. **Both survived the
  webinar save.** The page's social image (`seo.image`) DID follow the webinar and is now the
  consultation photograph. Page revision 1, draft, same id, address and short code.
- Stored preview: written 12:46:34 (the page editor's save) and **12:53:55, nine seconds after the
  wizard's page write**. The 12:53:55 file is what is served now: hero is the blueberry at 1066 × 1600,
  the custom subheadline is there once, the new webinar description is there, the old one is gone, the
  underwater photograph is gone, og:image is the consultation photograph, the button and date band are
  as before, noindex. So the final preview is a render made after the save, not an earlier copy.
- Same resources and route; counts the same; every other record, the 129 registrations, payments,
  stacks and backend code unchanged; no LIVE-mode write; no backend error in 236 invocations.

*Three things the page editor's save changed that were not asked for (observed; not corrected):*

1. `seo.title` and `seo.description` are gone from the page. The editor stores them only when the tenant
   typed them, and derives them otherwise. The derived description is the product formula: the preview's
   meta description now reads "Shop Preview Refresh Check (DEV TEST P5). Updated webinar description …
   In stock now." A webinar is not "in stock".
2. `site_id` is gone from the page. It is the page's link back to its Site, written when a page joins a
   Site; the editor's save sends the page without it and the save path does not carry it over. The
   preview still names the Site, through the Site's own list of pages.
3. Defaults written out (avatar placement "overlay", brand overlay off, an empty composition), and
   `image_dims` recorded for the blueberry as 533 × 800 (the right shape, half the file's size).

Each is the Landing Page editor's ordinary behaviour on any page, older than the webinar work. 1 and 2
deserve their own look; neither is part of this proposal.

**Recorded:** the visual acceptance of "a page customized in the page editor is protected" (§26.66) is
consistent with the stored records: PASSES on the author's evidence and this read-back. Whether the
social image should follow the webinar or the page's own hero is a decision, noted under C.

**B. The thumbnail. Root cause.**

The Landing Pages card's picture is `pageImage(page)` in `LandingPages.vue`:
`page.seo?.image || offerImage(offer)`. It is the page's SOCIAL image, and failing that the offer's
image. **It never looks at the page's hero.** It has been written that way since the page builder's
first version (commit `dd25c834`); §24.11 already recorded "the Landing Pages card uses the page's social
image and otherwise the same function".

So, of the five possibilities:

- Stale dashboard state or caching: NO. The card read the stored page correctly.
- Stale denormalized thumbnail: NO. There is no stored thumbnail.
- **Wrong image-source precedence: YES.** Social image first, hero never.
- A missing update in the page save: partly. The editor keeps an existing social image
  (`builder.seo_image || previewHeroImage`), so a new hero never moves it. That is defensible for a social
  image and wrong only because the card borrows it.
- A broader, older defect unrelated to the webinar changes: YES. Any page whose hero is changed in the
  editor keeps its old card picture.

At step 7 the social image was still the underwater photograph, hence that card. Since the webinar save
it is the consultation photograph, so the card now shows a third picture that is neither the hero nor
the old one. The mistake of §24.11 not to repeat: there the card was right and the fixture was wrong, and
the fix was to the data. Here the data is right and the card reads the wrong field; nothing stored
should be changed.

**The underwater picture under the Hero Media controls** is not stale state. That row is the field's
"suggestions": the images of the offer's products, offered to be added with one press
(`:suggestions="builderProductImages"`). At that moment the product's image was the underwater
photograph. It would show the consultation photograph now.

**C. Proposed correction (not built).**

One rule, read-side only, in the dashboard: **the card shows the page's effective hero.**

1. The first IMAGE in the page's own `hero_media.images`. A video there is passed over in favour of its
   stored poster (`video_posters`) if it has one, otherwise the next image.
2. Otherwise the automatic hero, as the editor already resolves it for its preview
   (`previewHeroImage`: the offer's image, from its first product). Removing an override therefore
   returns the card to the automatic picture with no write.
3. Otherwise the social image, so a page with neither (no offer loaded, an embedded-media-only page)
   keeps what it shows today. Otherwise the placeholder, as now.

- Storefront pages keep their logo rule, untouched. Listicle pages store no hero and fall to step 2.
- Reuse: one small pure function for "first picture of a hero list", used by BOTH the card and the
  editor's `previewHeroImage`, which today takes the first entry even when it is a video. The
  video test is the one `MediaListField` already has, moved to where both can import it.
- No document is written. No product, offer or page image is changed. Events, Products and Offers cards
  are not touched; they already show their own entity's picture.

*Regression tests:* explicit hero beats social and offer images; override removed → automatic; several
images → the first; video first with a poster → the poster; video first without → the next image;
video only → automatic; no images anywhere → placeholder; storefront unchanged; listicle; a page whose
offer is not loaded; the editor's preview hero agrees with the card for the same page; source pins that
the card calls the shared function. Mutation-tested as the others were.

*Scope:* dashboard only (`LandingPages.vue`, one composable, `MediaListField.vue` for the moved test).
No backend, no route, no table. **CloudFormation: +0 bytes, +0 resources.** DEV dashboard bundle and one
invalidation when authorized.

*A decision for the author, separate from the card:* a page's social image does not follow its own
explicit hero (the editor keeps the old one; the webinar wizard overwrites it with the webinar cover).
This page's shared link would show the consultation photograph above a page whose hero is the blueberry.
Left as it is unless decided otherwise.

**Cleanup inventory, updated. Nothing deleted.** Referenced now: `offers/0cZ66mSiOFU` (page hero),
`products/0cZ7C83VKfA` (product, offer, social image). No longer referenced: `products/0cYtHDY3aU4`
(the underwater cover). Stored-preview versions of 12:46:34 and 12:53:55 added.

### 26.104 Customized-page protection CLOSED; the Landing Pages card shows the page's hero (built locally, NOT deployed); social image and editor side effects investigated, nothing built (2026-12-22)

**A. Decisions of the author, recorded.**

- The customized landing page protection test (§26.103 A) is ACCEPTED and CLOSED for DEV: webinar cover and
  description changes persist without overwriting a hero or subheadline set in the Landing Page editor.
- The Landing Pages card picture is a PRE-EXISTING PLATFORM DEFECT, not a regression of the webinar work.
- Only the thumbnail correction was authorized to be built. Nothing was deployed, repaired, migrated,
  re-rendered, published or deleted. The fixture is as §26.103 left it.

**B. The thumbnail correction. Built locally.**

*The rule.* A page's card shows its effective hero: the first picture of the page's own hero; otherwise
the automatic hero from its offer; otherwise the social image; otherwise the placeholder.

*What was built.*

- `dashboard/src/composables/heroMedia.js` (new). The media field's existing answers to "is this a video,
  a YouTube/Vimeo link, and what still picture stands for it" moved here unchanged, so there is one
  definition; plus `heroPicture(page)` and `pageCardImage(page, automatic)`.
- `MediaListField.vue`: imports those instead of defining them. Its thumbnails are the same.
- `LandingPages.vue`: `pageImage` uses the rule, with the existing `offerImage(offer)` as the automatic
  hero (the same function the editor's preview hero falls back to). Storefront cards keep their logo.

*Video and linked media.* A video file first: its stored poster if it has one, else the next picture. A
YouTube link: YouTube's own thumbnail, as the media field already shows. A Vimeo link: its poster or the
next picture. Videos only: the automatic hero. A listicle stores no hero: the automatic hero.

*Something found while building, and kept as it was.* The card's function was also borrowed in two places
that decide what is STORED: when the editor opens a page it took it as the fallback for the page's social
image, and as the seed for a page with no hero list at all. Left alone, the corrected card rule would have
started writing a page's hero (or a video's thumbnail) into those on the next save. Both now call
`inheritedSocialImage`, which is the old rule word for word (storefront logo, else the offer's image).
So nothing that is written has changed. A third borrower only displays (the "choose a page to promote"
picker) and now shows the hero too.

*Not changed.* No stored product, offer, event or page image. No backend. The editor's `previewHeroImage`
still takes the first hero entry even when it is a video; it is used only to write the social image, which
is question C.

*Verification.*

- `tests/test_landing_page_card_image.py`: 31 tests (14 sub-cases). The rule in Node; the preserved
  write-side fallbacks, the storefront rule and the shared definitions pinned by source.
- Mutation: 30 changes, 30 caught.
- Full suite: 12,725 passed, 3 skipped, 1 deselected (the known video-gallery route test); 31 more than §26.96, all of them these.
- Lint: 0 errors (73 standing warnings, none in the changed files). Production build: succeeds.
- Capacity: NORMAL, +0 resources (+85 B standing offset). No template changed. No migration.

*Not verified:* no browser has run it. Expected on the fixture: its card shows the blueberry portrait.

*Files.* New: `dashboard/src/composables/heroMedia.js`, `tests/hero_image_harness.mjs`,
`tests/test_landing_page_card_image.py`. Changed: `dashboard/src/components/LandingPages.vue`,
`dashboard/src/components/shared/MediaListField.vue`.

*Deployment scope, when authorized:* DEV dashboard bundle and one invalidation. Nothing else.

**C. Who owns the social image. Investigated; nothing built.**

*What is true today (read in the code).*

1. **The public page never uses `page.seo.image`.** `og:image` is always the first image of the offer's
   first product (`render_head_seo_tags`, `runtime/html.py`). No server code reads the stored field. The
   page schema validates `seo.title`, `seo.description` and `seo.favicon_url`, and does not mention it.
2. **The Landing Page editor has no control for a social image.** `builder.seo_image` is filled from the
   stored value or the offer's image and written back; no input edits it.
3. So every stored `seo.image` is inherited, none is a tenant's choice, and none reaches a visitor. Its
   only readers were the dashboard card (until B) and the two writers that keep it going: the editor's
   round trip and the webinar wizard, which sets it to the cover while it still equals a cover the wizard
   held.
4. That is why the fixture's shared link shows the consultation photograph: it is the product's image,
   not because `seo.image` says so.

*Can the schema tell an explicit social image from an inherited one?* No, and for existing pages it does
not need to: there are no explicit ones. But it means `seo.image` cannot be reused as "the tenant's
choice", because every value already in it is inherited and many are stale (this fixture's was the
underwater photograph for an hour after the hero changed).

*Proposed, in two parts.*

- **Part 1, no schema change: the public social image follows the effective hero.** In the renderer,
  `og:image` becomes: the first picture of the page's hero (a video's poster; the renderer already
  resolves the hero list with `hero_media_images`), otherwise the product image as now, otherwise none
  as now. That is the author's rules 2 to 4. Product structured data keeps the product's images. Stored
  `seo.image` values are left where they are and stay unread. Effect on existing pages: only a page whose
  own hero differs from its product image changes, and only when it is next rendered; nothing is
  rewritten.
- **Part 2, needs approval: an explicit social image.** Rule 1 needs somewhere to keep the tenant's
  choice and a control to set it. The honest way is one new optional field (for example
  `seo.social_image`), absent on every existing page, so no migration and nothing misread. Reusing
  `seo.image` for it would turn every stale inherited value into an "explicit" one on the first render.
  With part 2, neither the wizard nor the editor would write the explicit field except through that
  control; the wizard's `seo.image` upkeep could then be retired.

*Scope if approved:* part 1 is backend (the renderer) with render tests, no CloudFormation change; part 2
adds a schema field, an editor control and validation.

**D. What an ordinary Landing Page save changes. Investigated; nothing built.**

From a read-through of the editor, the save path and the renderer; the central claim of each item was
checked a second time. No stored data was read for this, so "how many pages" is not known.

**They do not share one cause.** Only the Site link is lost to document reconstruction.

1. *SEO title and description dropped.* Deliberate, and too broad. On opening a page the editor blanks
   both when the title "looks generated": empty, ending "Landing Page", or equal to the page's name
   (`isAutoBakedSeoTitle`). The description is discarded on the TITLE's test, not its own. Every page made
   through the shared page builder (the webinar wizard included) is created with exactly such a title,
   so each loses both on its first editor save. Nothing in the document says who wrote a value.
   - The fallback description is built in `document_description`: explicit text; else the offer-less
     wording; else the product's description if 100 characters or more; else "Shop {name}. {text}.
     {returns} {closing phrase}". The closing phrase rotates by product id ("In stock now." is one of
     them). Nothing in it looks at what kind of offer it is, so webinars, lead capture, services and tip
     jars all get "Shop …". The title and og:type already check the offer's intent; this function does
     not.
   - *Proposed:* one branch there for a non-transaction offer: the description itself, with no "Shop", no
     returns line and no closing phrase; transaction pages byte-identical. And in the editor, judge the
     description on its own. Whether creation should keep writing `seo.title = name` is a decision for
     the author; it touches the wizard's synchronization (§26.63).
2. *Site link dropped.* Reconstruction, yes. `Site.pages` is the authority; `page.site_id` is a copy of it
   that only the Site save path writes. The editor builds the saved page from a fixed list of fields that
   does not include it, and the server replaces the whole document, carrying over only the short code.
   Nothing puts it back: a Site save writes only pages that joined or left.
   - *Who reads it:* per-Site shipping at checkout and at publish (falls back to the account's shipping
     settings, so a Site's own override is silently not applied); sender identity and label sender (fall
     back to searching every Site, same answer); Ads place and seller in the dashboard (blank). For this
     webinar page the effect is nil. For a shipped product on a Site with its own shipping settings it is
     real.
   - *Lost the same way:* `republish_requested_at` (at most one extra re-render request for a recurring
     event), and a few fields with no dashboard writer.
   - *Proposed (systemic, backend):* on a page save the server keeps server-owned fields from the stored
     page (`site_id`, `republish_requested_at`), whatever the browser sent, beside the short code it
     already keeps. This protects every writer, not only the editor. A dashboard-side carry-over would
     not work: the editor's copy of the page predates the attach that stamps the field.
3. *Dimensions 533 × 800.* They describe the SMALL rendition of the original upload, not the source and
   not the crop. An upload returns as soon as any rendition loads, usually while processing; the true
   source size is only in the final status, so the size of the picture that loaded (small, fitted in
   800) is recorded instead. The crop records nothing and the old entry is not removed.
   - *Does it matter?* Not on this page: a crop's size is read from its file name (hence the correct
     1066 × 1600 in the HTML). In general, yes: for an UNCROPPED image the recorded long edge caps the
     sizes offered to browsers, so one recorded as 800 is never served larger; and `og:image:width/height`
     can understate. The shape is always right. It is in the shared upload, so it reaches product, offer,
     service and webinar cover images too.
   - *Proposed:* never record a rendition's size as the source (record nothing when the true size is not
     known yet; the renderer then offers every size, as before the record existed); drop entries a page
     no longer refers to. Existing under-recorded entries would need a data repair, which is not
     authorized and not proposed here.
4. *Defaults written out.* Seven of eight are read exactly as their absence is. One is not neutral: the
   registration button's `show_destination:false`. Absent means "the default for this kind of button";
   written, it freezes today's answer if the button's kind changes later. *Proposed:* store it only when
   it differs from the default, as the editor already does for other settings.

*Primitives affected:* every page saved from the Landing Page editor (2, 4); every page created by the
shared page builder (1); every image upload (3). None is specific to webinars.

*Regression coverage proposed:* server-owned fields survive a save that omits or forges them; a first
save stores none; a published page can still be unpublished; no "Shop", returns line or closing phrase
for lead, event, service and tip-jar pages, transaction output unchanged, explicit text still wins; the
editor keeps a stored description; no size is recorded from a rendition; `show_destination` absent at
its default. Mutation-tested.

*Deployment impact if approved:* dashboard bundle and backend code (the page save handler and the
renderer). **CloudFormation: none**: no route, table, environment variable or resource. No migration.
Non-commerce pages' descriptions change when they are next rendered.

**Outstanding.** For signed-in acceptance: the card (B), once deployed. Awaiting the author's decisions:
C part 1 and part 2; D 1 to 4. P5 and P6 open. Production untouched.

### 26.105 The card correction deployed to the DEV dashboard; a read-only audit of Site links; the plan for the five approved corrections, NOT built (2026-12-22)

**1. Deployed: commit `8b380da6`, DEV dashboard only (authorized by the author).**

- `deploy/deploy-dashboard.sh dev`, 1:32:34 to 1:33:02 AM MST. Script now `index-Bm0kiprI.js`
  (1,534,325 B), stylesheet `index-CwHGiKH1.css`. Invalidation `IERK5BCN66BHJW4W1ITB34K1V7`: Completed.
- Served index, script and stylesheet byte-identical to a fresh build of the commit. The script holds the
  YouTube thumbnail address (the moved media rule) and, as before, the hand-off messages, "Save and open"
  and "Preparing image…" once each; no "Discard and open".
- Read before (1:31 AM) and after (1:34 AM): the fixture's four documents identical (event revision 68,
  schedule 2, page 1); every other record, the 129 registrations, payments, counts, stacks and backend
  code unchanged; no function or stack in the region modified since 8:17 PM on 21 December; no stored
  preview written; no session running or due; Site allowance 4; no backend error. Production untouched.
- **Open for signed-in acceptance:** the Landing Pages card and the "choose a page to promote" picker.

**2. Read-only audit: each Site's page list (the authority) against each page's stored Site link.**
Run at 1:36 AM on DEV and on production, from the tables, counts only. Nothing was written or repaired.

| | DEV test | DEV live | Prod test | Prod live |
|---|---|---|---|---|
| Tenants / Sites / pages | 2 / 5 / 40 | 1 / 2 / 6 | 2 / 2 / 2 | 3 / 3 / 8 |
| Pages a Site lists | 15 | 6 | 2 | 8 |
| Link correct | 11 | 6 | 0 | 2 |
| **Link missing** | **4** (3 published) | 0 | **1** (published) | **6** (5 published) |
| **Link names a different Site** | 0 | 0 | **1** (published) | 0 |
| Link kept by a page no Site lists | 4 (to Sites that no longer exist) | 0 | 0 | 0 |
| A page listed by more than one Site | 0 | 0 | 0 | 0 |
| Site list entries naming a page that is not there | 7 | 4 | 2 | 7 |
| Sites with their own shipping settings | 0 | 0 | 0 | 0 |

- **In production, 8 of the 10 pages a Site lists have a missing or wrong link** (6 of 8 in LIVE).
- **Shipping exposure today: none.** No Site in either environment has its own shipping settings, so no
  checkout or publication is choosing the wrong one. The exposure opens the day a Site is given its own.
- *Ambiguous, for the author to look at, not repaired:* the one production TEST page whose link names a
  Site other than the one that lists it; on DEV, 4 pages listed by no Site still link to Sites that are
  gone, and the account's shipping settings hold 4 per-Site entries for Sites that are gone (those pages
  would be given those settings at checkout); and in every column, Site list entries that name a page not
  in that mode's pages (not interpreted here: deleted pages, or entries that are not pages).

**3. The plan for the approved corrections. Presented for approval; nothing below is built.**

Five corrections, each its own commit, reviewable and revertible alone. D first.

**D. Server-owned page fields (HIGH PRIORITY). Backend.**

- *Rule.* A page has fields only the server may write: `short_code`, `site_id`,
  `republish_requested_at`. One named inventory in the page save handler. On every `POST /pages` each is
  taken from the STORED page: copied if it is there, removed from the incoming document if it is not.
  What the browser sent for them is ignored. Every other field stays the browser's to set or remove;
  nothing else is merged.
- *The Site workflow is untouched.* Sites associate, move and detach pages through their own save path,
  which writes the link directly; it does not go through the page save. A copy or a duplicate is a new
  page with no stored document, so it starts with no link, which is what "a copy belongs to no Site"
  already says.
- *Files.* `src/handlers/pages.py` (inventory and carry-over, applied before the published-page check).
  `short_code` keeps its own assignment rule and joins the inventory by name.
- *Tests.* A save that omits the link keeps it; a save that sends another Site's id is overridden; a
  first save stores none; the republish time survives; a published page can still be unpublished from a
  copy that lacks the link; Site attach, reassign and detach still change it; an editable field can still
  be removed. **Shipping, end to end with in-memory repositories:** a Site with its own shipping
  settings, its page saved by the editor's document, then the checkout's and the publisher's shipping
  resolution still choose the Site's settings. Sender identity and the Ads fields read the link after a
  save. Mutation-tested.
- *Left as a limit:* the handler reads then writes; a Site save landing between the two could be
  overwritten. Far narrower than today, and noted rather than solved.
- *Not in this change:* the existing discrepancies of the audit. Repair is a separate decision; the
  existing idempotent backfill exists for the missing links and was not run.

**F. The registration button's "show destination". Dashboard.**

- *Rule.* Stored only when it differs from the default for the button's kind; absent means "the default
  for this kind", now and after the kind changes. Opening a page shows the stored value, else the default.
- *Consequence to accept:* a stored value equal to the current default cannot be told from a choice; on
  the page's next editor save it becomes absent. No migration.
- *Files.* `LandingPages.vue` (the one write). *Tests:* absent at the default for each button kind; stored
  when it differs; a kind change with nothing stored follows the new default; with a stored deviation it
  is kept. The seven neutral defaults are left alone.

**C. SEO title and description. Dashboard and renderer, two commits.**

- *Ownership rule.* A stored title or description is the tenant's and is kept as stored through opening
  and saving. Nothing is inferred from its wording. Empty means generated. Clearing a field restores
  generation. New pages are created with neither.
- *Dashboard commit.* The editor loads both fields exactly as stored (`isAutoBakedSeoTitle` goes). The
  shared page builder (`composables/pageDocument.js`) stops writing `seo.title` and `seo.description` at
  creation, for the page wizard and the webinar wizard alike. The webinar wizard's upkeep of a page's
  browser title and description (§26.63) keeps working on values that are stored and never adds one that
  is absent.
- *Consequence to accept:* pages that already store "<name> Landing Page" as their title keep it, and now
  show it in the editor's field until the tenant clears it. That is "do not infer", applied. No migration.
- *Renderer commit.* The generated description stops assuming a shop. By the offer's purpose:
  transaction with a product: as today, byte for byte; lead capture, webinar or event registration,
  service or booking, tip jar, link-in-bio: the offer's own description, trimmed, with no "Shop", no
  returns line and no closing phrase, and a plain sentence from the headline when there is no
  description. Offer-less pages keep their wording. The same text feeds the meta description,
  `og:description` and the Twitter card; the title, `og:type` and structured data are checked for each
  kind and changed only if a test shows them wrong.
- *Files.* `LandingPages.vue`, `pageDocument.js`, `webinarBuilder.js`; `src/stripe_link/runtime/html.py`.
- *Tests.* Load-then-save keeps a stored title and description of any wording; cleared fields are absent
  after save; new pages have neither; the wizard does not add one; the editor's placeholder equals what
  the renderer generates. Renderer: one case per kind (physical, digital, webinar, lead capture, service,
  tip jar, link-in-bio, storefront), explicit text always first, transaction output unchanged.

**B (part 1). The generated social image follows the page's effective hero. Renderer.**

- *Rule.* `og:image` (and the Twitter image): the first picture of the page's own hero; for a video, its
  stored poster, and for a YouTube link YouTube's thumbnail; otherwise the next picture; otherwise the
  offer's first product image as today; otherwise none as today. Stored `seo.image` values are not read
  and not touched. Product structured data keeps the product's images.
- *One rule in two languages.* A shared file of cases (entries, posters, expected picture) run against
  both the dashboard's `heroPicture` and the renderer's function, the way the composition and image-ratio
  rules are already shared. The card's last step (the stored social image) has no server counterpart, on
  purpose.
- *Sizes.* A crop's width and height come from its file name; a rendition's from the record. The backlog
  item "a cropped image is shared without its size tags" is closed by this if the tests show it.
- *Files.* `src/stripe_link/runtime/html.py`; a shared cases file; both test suites.
- *Effect:* only a page whose own hero differs from its product image changes, when next rendered.

**E. Image sizes at the upload boundary. Dashboard.**

- *Four different things, named apart.* The ORIGINAL's size (known only when processing has finished);
  a RENDITION's size (what the browser happened to load); a CROP's size (in its file name); and how a
  picture is DRAWN (the page's business). Only the first is recorded as an image's size.
- *Rule.* An upload still returns as soon as a picture can be shown. It reports a size only when the
  status already carries the original's. When it does not, the upload also hands back a promise of the
  true size, which resolves when processing finishes (the existing readiness wait, no new request kind);
  each form records the size when it arrives and records nothing if it is saved first. A rendition's size
  is never recorded as the original's. A crop removes the record of the picture it replaced.
- *Compatibility.* Absent is already handled by the renderer (every size offered, no fixed width and
  height). Existing entries are left; no bulk migration. Whether to repair entries whose long edge is
  exactly 800 is a later decision.
- *Files.* `api/uploads.js`, `utils/imageDims.js`, and the callers that record sizes (Products, Offers,
  Services and their wizards, Landing Pages, the webinar cover steps).
- *Tests.* No size from a rendition; the true size recorded when it arrives; nothing recorded when saved
  early; cropped and uncropped, for each of those screens; renderer: the sizes offered and the social
  image's dimensions for a correct record, a missing record, and a crop.

**Sequence and deployment.**

1. D: build, test, report. Deploy to DEV needs the app stack (code only).
2. F, then the dashboard half of C, then E: three dashboard commits.
3. The renderer half of C, then B part 1: two backend commits.

Each deployment is asked for separately. **CloudFormation for all five: no route, table, environment
variable or resource; +0 resources.** No migration, no data repair, no bulk re-render. Rendered pages
change only when they are next rendered for their own reasons.

**Deferred to `plans/TODO.md`:** the explicit social sharing image (B part 2). No schema field added.

P5 and P6 open. Production untouched except for the read-only audit.

### 26.106 The "Choose a page to promote" picker squeezes its cards: cause reproduced, correction PROPOSED, not built. The house icon on a listicle's card: found, a decision needed (2026-12-22)

**Reported by the author, signed in on DEV, during acceptance of §26.105.** With the effective-hero
pictures in place, the picker's cards are squeezed to fit the dialog: pictures become strips, titles are
cut off. Also recorded, to be preserved: the improved cropping has made the Page Ribbon element itself
look markedly better, portrait photographs especially. No change to the Page Ribbon is asked for.

**Cause. Reproduced, not inferred.** The real stylesheet and the picker's markup, measured in headless
Chrome outside the repository:

| Cards | Window | Card height now |
|---|---|---|
| 3 | 1440 × 900 | 339 px |
| 35 | 1440 × 900 | **48 px** |
| 35 | 390 × 844 | **4 px** |

- The grid has a fixed ceiling (`max-height: 54rem`). Its rows have no stated height, and each card is a
  button that hides its overflow, which lets a grid row shrink it to nothing. In the picker's "overlay"
  variant the card's own row is `1fr`, so it has no height of its own either. Past a few rows the grid
  divides its 540 px among all of them instead of scrolling.
- DEV has 36 published pages, so 35 cards. It is the COUNT that triggers it.
- **Pre-existing**, in the shared card's styles since the two pickers were merged into one component
  (commit `d81e9e1d`). Not caused by `8b380da6`, which changed which picture a card shows and nothing
  about its size. The Offers item picker uses the same grid with a fixed 16rem picture row and was not
  measured or changed here.

**Proposed correction (not built). Dashboard only: the picker's markup in `LandingPages.vue` and rules in
`styles.css` scoped to this picker.** The shared card component, the Offers picker, the Page Ribbon's
rendering, the backend and every stored record are untouched.

- The dialog becomes a column: header, search field and footer fixed; the card grid is the only part
  that scrolls.
- Grid: three columns; two at 900 px and below; one at 560 px and below. Rows are as tall as their
  content and never shrink.
- Card: the picture in a fixed 16:9 box, shown whole (`contain`, as the shared card already does, on its
  neutral ground), never stretched. Title and slug BENEATH the picture: the picker stops using the
  overlay variant. Title wraps to two lines, then is cut with an ellipsis; slug on one line.
- A visible focus ring on a card. Cards are already buttons: Tab moves through them in order, Enter or
  Space chooses, and the grid scrolls a focused card into view.
- Unchanged: the search, the choice and what it stores, published pages only, never the page itself, the
  page list it reads (the tenant's own, in the active mode), `pageImage` (the effective hero of
  `8b380da6`, a storefront's logo), and the tinted initial when a page has no picture.
- The overlay variant of the shared card would then have no user. Proposed: remove its prop and rules in
  the same change rather than leave dead code; say if it should stay.

**The same rules, measured as a prototype outside the repository** (1, 3, 35 and 200 cards; portrait,
landscape and missing pictures; long titles; 1440 × 900, 1280 × 600, 800 × 700, 390 × 844, 320 × 568):
every card 249 to 302 px tall whatever the count; every picture box 1.78; columns 3 / 2 / 1; the grid
scrolls and the dialog does not; header and footer always in view; titles at most two lines. One limit:
at 320 × 568 a single card is taller than the visible grid, so it is scrolled, not seen whole.

**Regression tests proposed.**

- Always run, by source: the picker's structure (fixed header, search, footer; one scrolling grid); no
  overlay; title and slug beneath; the 16:9 box; `contain`; rows that cannot shrink; the three column
  rules; the filter (published, not itself, search by name); the choice; `pageImage` still the source.
- A layout test against the REAL stylesheet in headless Chrome, skipped where Chrome is absent, as the
  Node tests are where Node is: the table above as assertions, for small and large result sets, long
  titles, portrait, landscape and missing pictures, and five window sizes; plus keyboard: focus order and
  a focused card in view.
- Scope: `LandingPages.vue`, `styles.css`, `SelectorCard.vue` only if the overlay variant goes, tests.
  CloudFormation +0. DEV dashboard bundle and one invalidation when authorized.

**The house icon on "Amazing Gifts Ideas Landing Page".** Read-only; nothing stored was touched.

- The page is published, HAS an offer (a single-product offer with its own picture), has one hero
  picture and a stored social image, and carries a `catalog_grid` section.
- The Landing Pages card asks `isStorefrontPage(page)`, which is true for a page with no offer OR with a
  `catalog_grid`, `seller_profile` or `brand_hero` section, whatever else it has. A storefront card shows
  the store's logo from `brand_hero`, and with none, the house. This page has no `brand_hero`, so: house.
  In the picker the same page gets the tinted initial.
- **Pre-existing** (the storefront logo card, commit `fe3eb76f`), not a fallback of `8b380da6`: the
  storefront branch comes first and was left exactly as it was, by request.
- Intentional for a true storefront. **For a page with an offer and a hero of its own it is the wrong
  card**: the editor itself says "the offer wins" when it decides what such a page is.
- *Proposed, separately, for the author to decide:* on the card and in the picker only, a page with an
  offer shows its effective hero, and the store mark is kept for pages with no offer. `isStorefrontPage`
  itself is used across the editor and would not be changed. Not included in the picker correction
  unless asked.

**Status.** The thumbnail correction (§26.105) is on DEV; its acceptance is not yet recorded as given.
Nothing above is built. No backend, record, Page Ribbon or production change.

### 26.107 The card correction ACCEPTED on DEV; the page picker rebuilt and the store's mark corrected, built locally, NOT deployed (2026-12-22)

**1. Acceptance of the Landing Pages card (§26.105, commit `8b380da6`). ACCEPTED for DEV by the author.**

- *Seen by the author, signed in:* the card of "Preview Refresh Check (DEV TEST P5) Landing Page" shows
  the blueberry portrait, its customized hero; the card of the ordinary "Nail Laser Cleaning Device" page
  shows the picture of its published page.
- *Not seen, by the author's decision:* a TRUE storefront. None could be found on DEV and no fixture is to
  be made. Storefront behaviour is verified by automated tests only.
- *Read-only reconciliation, 3:16 PM, against the read-back after the deployment (§26.105):*
  - Event, product and offer identical; event revision 68, schedule 2; counts 19 / 47 / 36 / 39 / 129;
    registrations, payments, stacks and backend code unchanged; no backend error.
  - **The fixture's PAGE changed, and not through the deployment.** See 2.
  - The comparison of "every other page" did not match. **No other stored record carries a change time
    after the deployment snapshot**: of all pages, offers, products and events, the fixture's page is the
    only one updated, created, published or asked to re-render since 1:34 AM. The comparison hashes the
    page list as the API returns it, and that list has view and conversion figures attached at read
    time, which move when pages are viewed. So the mismatch is taken to be those figures; this is
    inferred, because no earlier copy of the other pages was kept to compare field by field. My earlier
    remark that "at least one other page also changed" went beyond the evidence and is withdrawn.

**2. The author's own changes to the fixture page. Intentional; to be preserved; not restored.**

Signed-in saves from the Landing Page editor between 2:28 and 2:33 PM on 22 December (nine stored
previews, 2:28:11 to 2:33:09 PM), confirmed by the author as Page Ribbon testing:

- A `page_ribbon` section added before the footer (eyebrow, headline, body, button, picture and its crop).
- A new picture, `offers/0cayLTiaCy8`, with its alt text and its asset record on the page. Its recorded
  size is 493 × 800, the small rendition's, as §26.104 D 3 describes.
- Hero, hero subheadline, social image, status (draft), revision (1), address and short code unchanged.
- `republish_requested_at` is now absent from the page: the editor's save dropped it, as §26.104 D 2
  describes for server-owned fields. Not corrected.

These are separate from the deployment of §26.105, which changed no record. **Cleanup inventory,
updated, nothing deleted:** `offers/0cayLTiaCy8` (referenced by the page's ribbon) and the nine stored
preview versions.

**3. The picker and the store's mark. Built locally.** Authorized by the author: the layout in full; the
overlay variant removed once it had no user; the house icon corrected with the existing authoritative
rule.

*The picker ("Choose a page to promote").*

- The dialog is a column: heading, search field and footer stay put; the card grid alone scrolls.
- Three columns; two at 900 px and below; one at 560 px and below.
- Rows are as tall as their cards and cannot shrink. The picture is a 16:9 box with the picture whole
  inside it (`contain`): a portrait hero is letterboxed, never stretched, never a strip.
- Title and address under the picture; the title takes two lines, then an ellipsis.
- A visible focus ring. Cards were already buttons.
- Unchanged: the search, what a choice stores, published pages only, never the page itself, the page list
  it reads, `pageImage`, the tinted initial for a page with no picture.
- The overlay variant of the shared card had one user, this picker. Confirmed, then removed: the prop,
  the class and its style rules.
- One thing the prototype did not show: an older rule turns every `.selector-grid` into ONE column at
  900 px, so the picker's column rules are written with both classes to outrank it.

*The store's mark (the house on "Amazing Gifts Ideas Landing Page").*

- **Is there an authoritative page-type field? No stored one.** What exists is a rule, the same on the
  server and in the dashboard: THE OFFER ALWAYS WINS. A page is an offer-less shape (storefront, store
  profile) only when it has no offer (`page_composition_key` in `domain/composition.py`,
  `pageCompositionKey` / `offerlessComposition` in `pageComposer.js`). The editor already decides this
  way when it opens a page. The card did not: it asked `isStorefrontPage`, which is true for any page
  carrying a product grid, a profile or a brand block.
- The card and the picker now ask the composer's question: the store's mark (logo, else the house) only
  for a page with NO offer that is one of the offer-less shapes. Every other page shows its effective
  hero. No schema field; no stored classification changed.
- `isStorefrontPage` itself is unchanged, and still decides the "Products & layout" action, the storefront
  wizard, and the inherited social image.
- A page with no offer and none of the offer-less sections is not a storefront, and now shows a picture
  or the ordinary placeholder instead of the house.
- Expected on DEV: "Amazing Gifts Ideas Landing Page" shows its hero photograph.

*Files.* Changed: `dashboard/src/components/LandingPages.vue` (the picker's markup; `isStoreMarkPage`),
`dashboard/src/components/SelectorCard.vue` (overlay removed), `dashboard/src/styles.css` (the picker's
rules; overlay rules removed), `dashboard/src/composables/heroMedia.js` (`showsStoreMark`),
`tests/test_landing_page_card_image.py` (two assertions follow the new names). New:
`tests/page_picker_layout.html`, `tests/test_page_picker_layout.py`.

*Verification.*

- `tests/test_page_picker_layout.py`: 29 tests, 109 subtests. Source tests that always run, and **layout tests in
  headless Chrome against the dashboard's real stylesheet**: 1, 3, 35 and 200 cards; portrait, landscape
  and missing pictures; long titles; windows of 1440 × 900, 1280 × 600, 800 × 700, 390 × 844 and
  320 × 568. Measured: a card is 249 to 302 px tall whatever the count (48 px before, with 35); every
  picture box 16:9; a portrait drawn at its own shape; columns 3 / 2 / 1; the grid scrolls and neither
  the dialog nor the page does; heading, search and footer always in view; titles at most two lines;
  focus order close, search, cards, Cancel; the last of 200 cards reachable by focus.
- At 320 × 568 one card is taller than the room for it and is scrolled, as accepted by the author.
- Mutation: 27 changes to the new code, 14 of them judged by the browser tests alone. 24 caught. The first run found a real gap (nothing checked that a long list uses a tall window's height; the shared grid's 54rem cap could have come back) and a test was added. Three survive and change nothing a browser draws: `min-height: 0` on a scrolling flex child, which is zero already; `overflow: hidden` on the dialog, whose grid takes all the shrinking; and `overflow-y: visible` on the grid, which computes to `auto` beside the shared rule's `overflow: auto`. The first run also stopped at change 10 on a fault in the mutation script, an ambiguous match; it was repaired and all 27 run again. Source files compared equal to their copies after each run.
- Full suite: 12,754 passed, 3 skipped, 1 deselected (the standing video-link route test).
- Lint: 0 errors, the 73 standing warnings. Production build: succeeded (`index-Drhhriiu.js`, `index-JBOHGTqW.css`; a fresh build at deployment may be named differently).
- Capacity: NORMAL, 645,705 bytes and 325 resources, +0 resources. The report shows +85 bytes against the deployed stack; no template is changed here, so that difference is not this correction's and was not investigated. No backend file, template or record touched.

*Not verified.* The layout tests draw the picker's markup from a test page, not the running dashboard:
real pictures, the real page list and a real keyboard are for signed-in acceptance. Chrome's device
sizes, not a physical phone. The Offers picker shares the old grid rule and was neither measured nor
changed. The Page Ribbon's own rendering was not touched.

*Deployment scope, when authorized:* DEV dashboard bundle and one invalidation.

**Still separate and not built:** the five corrections of §26.105 (B to F). P5 and P6 open. Production
untouched.

### 26.108 Link Card: one card takes a third of the row. Cause and proposal, NOT built (2026-12-22)

Reported by the author from signed-in testing. A shared landing page element, not a webinar feature.
Separate from the picker correction (§26.107) and from the corrections of §26.105. Read-only investigation.

**Cause. It is the designed layout, not a fault.** `runtime/html.py`, the `.sl-link-cards` rules:

- The grid is three FIXED columns. A lone card, or the one left over in a last row, is put in the centre
  column; two are put in the outer columns with the middle empty. The comment there says why: the earlier
  auto-fill grid stranded one card against the left edge. `tests/test_social_media_composition.py` pins
  all four rules.
- At 700 px and below: two columns, and an odd last card spans the row.
- The picture is a square, cropped to fill it (`.sl-catalog-card > img`, shared with the catalog grid). A
  portrait picture loses its top and bottom today, at every size.
- The layout was made for link-in-bio pages, where the cards are the page. Beside a registration form or
  a Page Ribbon one centred third looks small.

**Layout settings. There are none.** A stored `link_cards` section is `id`, `type`, `heading`, `items`
(`url`, `label`, `description`, `image`). The editor offers no column or layout choice and the save
(`LandingPages.vue`, ~7942) writes none. So no tenant-selected configuration exists to preserve, and none
would be added.

**Preview and public page.** The Live Preview is the server's own HTML in a frame (`previewHtml`), and
published pages come from the same `render_link_cards`. One change serves both; they cannot disagree.

**Proposal. Renderer only (`runtime/html.py`): style rules and one class on the section.**

- A row of ONE (a lone card, or the last of 4, 7...): the card spans the row and lies flat: picture on
  the left, title and description on the right, centred against it.
- A row of TWO (two cards, or the last two of 5, 8...): two equal halves, upright cards as now.
- A row of THREE: unchanged.
- Done by a six-track grid: a card spans 2 tracks, the last-row remainder spans 3 each or all 6. The
  existing `nth-child(3n+1)` selectors already find the remainder; no card count in Python.
- 700 px and below: two columns stay, and the odd last card (already full width) lies flat. Narrower
  still (about 420 px): one column, upright cards, nothing wider than the screen.
- The picture in a flat card is shown WHOLE at its own shape inside a bounded box (`contain`), so a
  portrait stays a portrait. Upright cards keep today's square crop unless decided otherwise (below).
- A card with no picture lying flat is title and description across the row.
- Unchanged: the anchor and everything on it (`href`, `rel`, `target`, `data-sl-link`, `data-sl-adult`),
  so destinations, click counting and the adult-host warning; the unlinked tile on a shared address; the
  whole card as the link; theme colours; the two and three line clamps; the stored section.
- Not touched: Page Ribbon, catalog grid, info cards, the editor's form.

**Compatibility.**

- Every published page with a lone or left-over card changes appearance when it is next rendered. Nothing
  is re-rendered by the change itself, and no stored document changes.
- Link-in-bio pages change too: a single link becomes a wide row instead of a centred tile. That is the
  layout the earlier decision chose against being stranded; it is replaced, not broken.
- The `sizes` hint for the picture stays as it is. A flat card's picture is no larger than today's.
- No schema, no API, no dashboard code.

**For the author to decide.**

1. Upright cards (rows of two and three): keep the square crop, or show the picture whole there too. Whole
   pictures make cards in one row different heights unless the box is fixed and letterboxed.
2. Whether the change applies to link-in-bio pages as well, or only where the element sits among other
   sections. One rule everywhere is simpler and is what is proposed.

**Regression coverage proposed.** The four pinned rules replaced by the new ones; rendered markup for 1 to
7 cards unchanged apart from the section's class; anchors byte-identical to today's (destination, `rel`,
tracking id, adult flag, unlinked tile); real-browser layout tests in the manner of §26.107 against the
renderer's own stylesheet: 1 to 7 cards, portrait, landscape and missing pictures, long titles, widths
from 320 to 1440 px, measuring spans, no horizontal overflow, the picture's drawn shape, and that the
whole card is the link; Page Ribbon and catalog grid output unchanged; mutation of the new rules.

**Scope when authorized.** Backend code deploy of the app stack (the renderer lives in the Lambda), so
unlike the picker this is not a dashboard-only change. CloudFormation: no resource, route, variable or
table; expected +0 resources and +0 template bytes, to be measured.

**Status.** Investigated and proposed. Nothing built, deployed, re-rendered or changed.

### 26.109 The picker correction DEPLOYED to DEV; its phone tests corrected (2026-12-22)

**Authorized by the author:** commit `3da3ab31` to the DEV dashboard only. The three surviving mutations of
§26.107 accepted with their explanations. True storefront behaviour remains automated-test verified only.

**Before.** No session with a registration was running (four sessions in the window, 0 registrations
each). Read-back against the 3:16 PM snapshot showed one change, the author's own; see below.

**Deployment, 4:15:23 to 4:15:40 PM.**

- Built from the committed tree. Uploaded `index.html`, `index-Drhhriiu.js` (1,534,409 B),
  `index-JBOHGTqW.css` (222,138 B) and the unchanged assets; removed `index-Bm0kiprI.js` and
  `index-CwHGiKH1.css`.
- Invalidation `I9RMXFTGMCRNDDVXA9RZI6Z147`, Completed.
- Served `index.html`, script and stylesheet byte-identical to the build. The served bundle holds the
  picker's rules and no overlay variant. The old script's address now answers with the page shell.

**After.** Event, product, offer and page of the fixture identical to the read-back before; event revision
68, schedule 2, page 1; counts 19 / 47 / 36 / 39 / 129; every other record, registrations, payments,
stacks and backend code unchanged; no backend error. Site allowance still 4. Production untouched.

**The author's signed-in changes, separate from the deployment. Preserved.** Between the 3:16 PM
snapshot and the deployment the fixture page was saved once more from the editor (3:31:16 PM, stored
preview 3:31:20 PM): a `link_cards` section with ONE card (title, destination, description, picture) added
before the page ribbon; a new picture `offers/0cb8h1g6CFU` with its asset record, its recorded size
800 × 736. Hero, social image, the page ribbon, status (draft) and revision unchanged. **Cleanup inventory,
nothing deleted:** `offers/0cb8h1g6CFU` (referenced by the page's link card) and that preview version.

**A fault in my own testing of the picker, found afterwards and corrected (`c8893021`, tests only).**

- §26.107 says the picker was measured at 390 × 844 and 320 × 568. It was not. Headless Chrome will not
  open a window narrower than 500 px and gave no error; those two cases were drawn about 500 px wide.
  Found while building the link card tests (§26.110).
- The tests now draw the page in a frame of the stated size inside a larger window, and fail if the size
  drawn is not the size asked for.
- Re-measured at the true sizes, the deployed picker passes everything it was claimed to: one column,
  nothing wider than the screen, only the grid scrolling, heading, search and footer in view, the last
  card reachable. One expectation was wrong: I had required a card to be 200 px tall. At a true 320 px a
  card is 182 px (a 16:9 picture as wide as the phone allows), the same with 3 pages or 200. The floor is
  now 170 px. No product code changed and nothing needs redeploying.

**Open:** the author's signed-in acceptance of the picker and of the store's mark.

### 26.110 Link Card: a row fills the page. BUILT locally, NOT deployed (2026-12-22)

**Authorized by the author:** the proposal of §26.108, with both recommendations (square pictures in
upright cards; one rule on every page type, link-in-bio included), built locally as its own commit.

**What changed: style rules in `runtime/html.py`, and nothing else.** The markup `render_link_cards`
writes is byte-identical to before (compared against the renderer as it was), so destinations, `rel`,
`target`, the click-counting id, the adult-host flag, the unlinked tile and the heading are untouched. No
class says how many cards there are; the stylesheet works out the row.

- A grid of six tracks. A card is a third; the last row's two are halves; a last row's one is the row.
- **A card alone in its row lies flat:** picture left, title and note right, the words centred against
  the picture. The picture is shown whole at its own shape, at most 20rem wide and 20rem tall, so a very
  tall or very wide one stops at the box.
- **No picture:** no box and no indent; the words start at the card's edge.
- **700 px and below:** two columns as before; the odd last card, already full width, lies flat with a
  smaller picture (at most 11rem by 16rem).
- **Below 360 px:** one column, every card upright.
- Upright cards keep the square, cropped picture.

**Two things that differ from §26.108, for the author to know.**

1. One column begins below 360 px, not "about 420 px". At 420 nearly every phone would have lost the two
   columns, which the element's existing design and tests call the case that matters most.
2. The content column of a page is 52rem (520 px), so a "full-width" flat card is 520 px wide on a
   desktop, the same width as the page ribbon and the form. That is the page's width, not a limit of the
   card.

**Existing pages.** Read-only count, no identifiers: DEV has ONE stored page with link cards (the
fixture, draft, one card); production has none. There is no existing link-in-bio page with link cards in
either environment. The compatibility tests therefore use a page built in the link-in-bio shape and
compare old and new renderer output: identical outside the stylesheet.

**Verification.**

- `tests/test_link_card_layout.py`, new: 26 tests. A real page from `render_page` with its own stylesheet,
  drawn in headless Chrome at 1440, 1024, 800, 701, 700, 600, 390, 360, 359 and 320 px (true widths, in a
  frame): 1 to 7 cards; portrait, landscape, square, very tall and very wide pictures; no picture; no
  note; long titles. Measured: rows of three then what is left; every row reaches both edges with equal
  cards; nothing wider than the screen; only a card alone lies flat; picture left, words right and
  centred; the flat picture's drawn shape is its own and within the box; no hole without a picture;
  titles at most two lines; upright pictures square; the page ribbon the same width as a row; the picture,
  the words and the card's corner all belong to the one anchor.
- `tests/test_social_media_composition.py`: the four tests that pinned the old grid now pin the new one.
- Mutation: 34 changes, 30 judged by the browser tests alone. 33 caught. The survivor showed part of the
  one-column rule to be redundant (the 700 px rule had already done it); that part was removed.
- Full suite: 12,780 passed, 3 skipped, 1 deselected (the standing video-link route test). An existing
  guard caught one thing on the first run: the card's picture selector must be written `> img`.
- Capacity: NORMAL, 645,705 bytes, 325 resources, +0 resources; the standing +85 bytes against the
  deployed stack is unchanged by this. No template, route, variable or table.
- Looked at: screenshots at desktop and phone width.

**Not verified, and limits.**

- Chrome only; no Safari or Firefox, no physical phone. Test pictures are drawn shapes, not photographs.
- A flat picture with no recorded size has no height until it loads, so the card grows when it arrives.
- Not seen in the editor's Live Preview or on a published page: both use this renderer, but neither has
  been looked at, because nothing is deployed.
- Noticed, not changed: the card's note is set at 0.95rem, which on these pages is 9.5 px.

**Scope when authorized.** A backend code deploy of the DEV app stack. Stored pages do not change. A
draft's preview shows the new layout when it is next rendered; a published page when it is next rendered.
No re-render is part of the change.

**Status.** Built and committed locally. Not deployed. Page Ribbon, catalog grid and the editor untouched.
B to F of §26.105 not built. P5 and P6 open. Production untouched.

### 26.111 The link card correction DEPLOYED to the DEV app stack and verified (2026-12-22)

**Authorized by the author:** commit `30c0a967`, `./deploy/deploy.sh dev`, DEV application stack only. The
360 px breakpoint, the picture limits and one rule on every page type accepted. The frame method for
phone widths (`c8893021`) accepted, to be kept for later responsive tests.

**Before (5:06 PM MST).** The only backend change since the last app deployment (`688383a7`, 8:17 PM on
21 December) is this commit's, one file, `stripe_link/runtime/html.py`. No session with a registration
was running: four computed sessions in the window, none written, none with a registration. Records equal
to the read-back after the picker deployment (§26.109). Capacity NORMAL.

**Deployment (5:07:49 to 5:12:23 PM MST).**

| | |
|---|---|
| Data stack | no changes; 48,810 bytes, +0, +0 |
| Processed template, app stack | 645,620 bytes, 325 resources, NORMAL; +0 bytes, +0 resources |
| Observed resource operations | 81 function code updates; nothing else. No failure, no rollback |

**After.**

- The renderer in the deployed page-render, page-publish and events functions is byte-identical to the
  commit and holds the new rules. All 81 functions carry the deployment's time.
- Data stack (8 December) and image service stack (20 December) unchanged; the image service's three
  functions unmodified. Dashboard bundle unchanged (`index-Drhhriiu.js`, `index-JBOHGTqW.css`, 4:15 PM).
- Records identical: 19 events, 47 products, 36 offers, 39 pages, 129 registrations, 172 events-table
  items. The fixture as in §26.109, with the author's link card and page ribbon. Payments identical. Site
  allowance 4. Production untouched.
- No Lambda error or throttle since the deployment.
- **Deploying re-rendered nothing.** All 39 stored renders (38 readable, as before) are the same as before
  the deployment. The fixture's stored preview is still the one written at 3:31:20 PM with the old rules.

**Not yet verified.** How it looks, in the editor's Live Preview or on a stored render. Nothing has been
re-rendered and no bulk re-render is authorized. The editor's Live Preview asks the server for a fresh
render, so it should show the new layout without any stored record changing; this is from the code, not
yet seen.

**Unpushed.** `3da3ab31` (picker; deployed to the DEV dashboard), `c8893021` (tests), `30c0a967` (link
cards; deployed to the DEV app stack) and this record are on the local `main` only. DEV is therefore
running code that exists on one machine.

### 26.112 Link Card: type sizes and the picture's layout shift. Investigated, NOT built (2026-12-22)

Two separate findings, asked for by the author. Nothing implemented.

**A. The description is 9.5 px.**

- *Cause.* `.sl-link-card-note{margin:.25rem 0 0;font-size:.95rem}`, from the element's first commit
  (`4517eb5d`, 9 September). These pages set `html{font-size:62.5%}`, so 1rem is 10 px; the rule was
  written as if 1rem were 16 px. It is the ONLY size under 1rem in the renderer's stylesheet. The margin
  has the same mistake (2.5 px).
- *What sits beside it today:* card title 1.6rem (16 px), weight 800, line height 1.3; page body 1.6rem,
  line height 1.5; tip jar note 1.3rem; page ribbon body 1.6rem; info card body 1.5rem; content block
  1.5rem.
- *Proposal.*
  - Note: 1.4rem (14 px), line height 1.45, margin-top 0.2rem. The three-line clamp stays.
  - Title: 1.6rem in upright cards, as now, which is already within the target; 1.8rem in the flat card,
    which has the room. The two-line clamp stays.
  - Colour unchanged (`--sl-legal-link`, chosen on 13 September because the earlier inherited colour was
    nearly invisible on a dark card). It is guaranteed against the PAGE ground, and a card has its own
    ground, so contrast is to be measured against the card ground across the theme presets when built.
  - Sizes in rem like the rest, so they follow the theme's fonts.
- *Effect.* A third-width card holds about 22 characters a line at 14 px, so three lines is about 60
  characters of description; longer ones end in an ellipsis sooner than now, with the full text still in
  the `title`. Upright cards with a note grow by about 15 px a line. No overflow is expected: the clamp
  and `overflow-wrap:anywhere` are unchanged.
- *Coverage proposed.* Computed sizes in the browser at every tested width for flat, half and third
  cards; note never under 13 px; lines within the clamps; nothing wider than the card; contrast of note
  and title against the card ground for every preset; other elements' sizes unchanged.
- *Scope.* Style rules in `runtime/html.py`; app stack code deploy; +0 CloudFormation.

**B. The flat card grows when its picture arrives.**

- *Cause, and it is wider than §26.110 said.* The flat picture is `width:auto;height:auto;aspect-ratio:auto`,
  which is what lets it keep its own shape inside the box. Those three also cancel the size a browser
  would reserve from the `width` and `height` attributes. So the box is empty until the file loads, for
  a picture WITH a recorded size as well as for one without. From the CSS rules; not measured.
- *An upright card does not shift:* its square is reserved by the stylesheet.
- *Proposal, no artificial shape.* Where the size is known, `render_link_cards` writes the picture's own
  proportion on it as a style variable, and the flat rule sizes the box from it before the file loads:
  width = the smaller of the box's width and the box's height times the proportion; height follows. The
  box reserved is exactly the box the loaded picture takes. A recorded size from a small rendition is
  good enough here, since only the proportion is used.
- *Where the size is not known* (a pasted address, or an upload whose size was never recorded): nothing
  can be reserved without inventing a shape, and none would be. The shift stays for those. Correction E
  of §26.105 (sizes recorded at upload) would shrink that group; it is separate and not built.
- *Cost.* One attribute on the link card's picture, so the markup is no longer byte-identical for cards
  whose picture has a recorded size. Nothing else on the anchor changes.
- *Coverage proposed.* The reserved box before load equals the drawn box after load, for portrait,
  landscape, very tall and very wide pictures at desktop and phone widths; upright cards unchanged; a
  picture with no size behaves exactly as today; the anchor's attributes unchanged.
- *Scope.* `runtime/html.py` only; app stack code deploy; +0 CloudFormation.

**Status.** Both investigated and proposed. Neither built.

### 26.113 Pushed; the fixture re-rendered; link card type and picture room BUILT locally, NOT deployed (2026-12-22)

**1. Push. Authorized by the author.** `3da3ab31`, `c8893021`, `30c0a967` and `b416cbb5` are on
`origin/main`. A push to `main` runs one workflow, the capacity check, which holds no AWS credentials; it
passed. The production stacks were last updated on 20 December (app) and 8 December (data). Nothing was
deployed to production.

**2. One re-render. Authorized by the author: the fixture page only.**

- Asked for through the product's own narrow request at 5:17:43 PM: one attribute,
  `republish_requested_at`, on the draft page "Preview Refresh Check (DEV TEST P5) Landing Page".
- Page otherwise identical: draft, revision 1, the same eight sections with the author's link card and
  page ribbon. Event, product, offer, every other record, registrations and payments identical.
- Stored preview written 5:17:48 PM, with its thank-you page. It carries the new link card rules and the
  one card, whose picture has a recorded size. The other 38 stored renders are unchanged.
- Not seen by me in a browser. Acceptance of the layout of §26.110 is the author's.

**3. Type and the picture's room. Authorized by the author for local implementation.** Both in
`runtime/html.py`.

*Type.*

- Note: 1.4rem (14 px), line height 1.45, three lines at most. It was `.95rem`, 9.5 px.
- Title: 1.6rem (16 px) in an upright card, unchanged; 1.8rem (18 px) in a card lying flat. Two lines.
- The note's ink is now `--sl-price-description`, the card family's own second-line ink, instead of
  `--sl-legal-link`, the page's link ink. No colour is written in the rule. In 15 of the 16 presets the two
  tokens are the same colour, so nothing moves; in royal-velvet (a white card on a dark page) the old one
  measured 1.85:1 on the card and the new one 7.76:1.

*Contrast, measured against each preset's card ground (`price_card_bg`), WCAG AA 4.5:1.*

- Title: every preset passes, 14.27:1 to 21:1.
- Note: 15 presets pass, 4.52:1 (coral-sunrise) to 12.02:1.
- **instagram-gradient fails: 3.28:1.** Not this element's doing: see 4. No link card override was added,
  by the author's instruction; the test names the exception so it is seen.
- A tenant's own colours are the tenant's and are not measured.

*The picture's room.*

- Where a size is recorded, `render_link_cards` writes the picture's own proportion and recorded width on
  it (`style="--sl-ar:W/H;--sl-nw:Wpx"`), read from the `width` and `height` just written, so there is
  one lookup. No request, no image processing, no schema field.
- The flat rule sizes the box from it before the file loads: as wide as the limits allow for that shape,
  never wider than the recorded width, the height following. Limits unchanged (20rem by 20rem; 11rem by
  16rem on a phone).
- No recorded size: no variable, the rule does not match, and the tag is byte-identical to before. The
  card grows when the picture arrives. Accepted by the author; no shape is invented.
- Upright cards did not move and are untouched.
- **A change in what is drawn, found by the tests:** I had assumed one of our renditions always fills the
  box once loaded. It does not for a small original; a browser draws it smaller. Reserving the full box
  would have stretched it. So every picture with a recorded size is capped at that width, rendition or
  not. A small original is now drawn at its recorded width, which can differ by a few pixels from what
  `30c0a967` draws.
- The one thing added to the markup is that attribute. Destination, `rel`, `target`, the counting id,
  the adult flag and the unlinked tile are as they were.

*Movement, measured in headless Chrome with every picture held back 0.7 s by a local server; the page
measured before any had arrived and after all had.*

| Flat card, portrait picture | Before load | After load |
|---|---|---|
| 1440 px, as deployed (`30c0a967`) | 78 px | 226 px |
| 1440 px, now, size recorded | 226 px | 226 px |
| 390 px, as deployed | 98 px | 186 px |
| 390 px, now, size recorded | 186 px | 186 px |
| either width, now, size NOT recorded | 78 / 98 px | 226 / 186 px |

"As deployed" is reproduced by taking the proportion off the picture, which is the deployed markup.

*Verification.*

- `tests/test_link_card_type.py`, new: 30 tests. Pictures really late; the kept box equal to the box
  taken for portrait, landscape, square, very tall, very wide and small pictures, at 1440, 800, 600, 390
  and 360 px; one to seven cards not moving at any of six widths including 320; upright cards not moving;
  unknown sizes growing and, once loaded, drawn like known ones; sizes and line heights as computed by the
  browser; long titles and notes cut at two and three lines inside the card; the ink painted equal to the
  preset's tokens; contrast for all 16 presets; what is written on the picture; nothing else on the card
  changed; the proportion written and read by the link card alone.
- `tests/test_link_card_layout.py` (26 tests): passes unchanged in substance. Both files' test pages no
  longer ask for the web fonts: a font arriving between two measurements re-wraps the words, and a test
  should not leave the machine.
- `tests/test_tip_jar.py`: the one test that pinned the note's old token now pins the new one.
- Mutation: 26 changes, 23 judged by the browser tests alone. 25 caught. The survivor changes nothing
  drawn: a wider preferred width on a phone is still stopped by the unchanged `max-width`.
- Full suite: 12,810 passed, 3 skipped, 1 deselected (the standing video-link route test).
- Capacity: NORMAL, 645,705 bytes, 325 resources, +0 resources; the standing +85 bytes against the
  deployed stack unchanged. No template, route, variable or table.

*Not verified.* Chrome only. Drawn test pictures, not photographs; the fallback typeface, not the web
fonts. Not seen on a real page: nothing is deployed. The fixture's own card would need a new render to
carry the proportion.

*Scope when authorized.* App stack code deploy. Page Ribbon and catalog grid rules untouched.

**4. instagram-gradient: its muted ink. Investigated, NOT built.** Asked for by the author: no link card
override; a correction to the preset.

- *Cause.* The preset's `muted` is `#8e8e8e`: 3.28:1 on its white cards and 3.14:1 on its page ground
  (`#fafafa`). It is the lightest muted ink of the 16 presets relative to its grounds.
- *What reads it.* Ten more tokens default to `muted` and this preset overrides none: brand label,
  subheadline, content text, FAQ text, refund text, legal text, legal link, price description, regular
  (struck) price, and muted text on a card. Through them about 115 rules in the stylesheet: hero
  subheadline and captions, content blocks, info cards, reviews and testimonials, FAQ answers, the refund
  policy, the footer and breadcrumb, price descriptions and struck prices, lead and booking forms,
  shipping notes, the tip jar, the checkout extras step, the webinar room, link card notes. In short,
  every secondary line of text on a page with this preset.
- *Proposal.* `muted`: `#8e8e8e` to `#737373`. One value in the preset; every token above follows. 4.74:1
  on the cards, 4.54:1 on the page ground. A neutral grey, as now, a step darker: the preset's identity is
  its pink and purple accents, gradient button and near-black text, none of which change.
- *Also to change with it:* the dashboard's preset swatch (`--preview-muted` in `styles.css`), so the
  picker shows the colour pages get. That makes it a renderer change and a dashboard change.
- *Effect.* Every page on this preset shows darker secondary text when next rendered. No stored document
  changes; a tenant's own colour for any of these tokens still wins.
- *Coverage proposed.* Every muted-derived token of this preset at 4.5:1 or better on the page ground and
  on each card ground; the same measurement for all 16 presets, so the next one is caught; other presets'
  tokens unchanged; the swatch equal to the preset.
- *Seen while measuring, not asked for, not changed:* professional-gray's muted ink is 4.45:1 on its page
  ground (4.69:1 on its cards); royal-velvet's `muted`, where a rule uses it directly on a white card
  instead of the card's own muted ink, is 2.24:1.

**Status.** 1 and 2 done. 3 built and committed locally, not deployed. 4 proposed, not built. Corrections
B to F of §26.105 not built. P5 and P6 open. Production untouched.

### 26.114 Link card type and picture room DEPLOYED to the DEV app stack; the fixture re-rendered; theme contrast swept (2026-12-22)

**Authorized by the author:** commit `3899322b`, `./deploy/deploy.sh dev`, DEV application stack only;
then one re-render of the fixture page; then a push. Type, picture sizing, stability and the surviving
mutation accepted at the implementation level. Signed-in visual acceptance outstanding.

**Before (6:07 PM MST).** The only backend change since the last deployment (`30c0a967`) is this commit's,
one file. No session with a registration was running: three computed sessions in the window, none
written, none with a registration. Records and all 39 stored renders equal to the read-back after the
first re-render (§26.113). Capacity NORMAL.

**Deployment (6:08:09 to 6:12:45 PM MST).**

| | |
|---|---|
| Data stack | no changes; 48,810 bytes, +0, +0 |
| Processed template, app stack | 645,620 bytes, 325 resources, NORMAL; +0 bytes, +0 resources |
| Observed resource operations | 81 function code updates; nothing else. No failure, no rollback |

**After.** The renderer in the deployed page-render, page-publish and events functions is byte-identical
to the commit. Data stack, image service stack and its three functions, and both production stacks
unchanged. Dashboard bundle unchanged (4:15 PM). Records identical: 19 / 47 / 36 / 39 / 129, 172
events-table items; payments identical; Site allowance 4. No Lambda error or throttle. Deploying
re-rendered nothing: all 39 stored renders unchanged.

**One re-render, 6:14:09 PM.** The fixture page only, through the narrow request. The page differs in
`republish_requested_at` alone: draft, revision 1, the same eight sections with the author's link card and
page ribbon. Stored preview written 6:14:15 PM; it carries the 1.4rem note rule, and the card's picture
carries its proportion. The other 38 stored renders unchanged. Not seen by me in a browser.

**Theme contrast.** All 16 presets measured, each text token against the ground it is painted on,
inherited tokens included. Findings and proposals are the Theme Accessibility item in `plans/TODO.md`.
instagram-gradient's change to `#737373` is approved by the author and NOT built; professional-gray and
royal-velvet are proposed; the rest is reported. Nothing implemented, by the author's instruction: the
picker and link card acceptance and correction D come first.

**Open, the author's:** signed-in acceptance of the page picker and the store's mark (§26.109), of the
link card layout (§26.110) and of its type and stability (§26.113). Then correction D of §26.105.

**Status.** Deployed to DEV and verified. B to F of §26.105 not built. P5 and P6 open. Production
untouched.

### 26.115 The Offers item picker squeezes its cards too; one shared picker dialog proposed. NOT built (2026-12-22)

Reported by the author from signed-in use: with about 46 items the Offers picker's cards are squeezed
until the names are hidden. A dashboard-wide matter, not a webinar feature. Investigation and plan only.

**Cause. The same one as §26.106, left in place there by the scope of that correction.** The Offers
picker still uses the shared `.selector-grid` as it was: `max-height: 54rem`, rows with no stated height,
and cards that are buttons with `overflow: hidden`, so their rows may shrink to nothing. §26.107 recorded
that this picker "shares the old grid rule and was neither measured nor changed". Not reproduced by me in
a browser this time; the author's observation and the identical rule are the evidence.

**Inventory: every dialog in the dashboard that asks the tenant to choose from a set.**

| Dialog | File | Cards | Search | Selection | Squeezes | Candidate |
|---|---|---|---|---|---|---|
| Choose a page to promote | `LandingPages.vue` | `SelectorCard`, picture | yes | one, immediate | corrected | the baseline |
| Select Items for Offer | `Offers.vue` | `SelectorCard`, picture, type badge, price | yes | many, Apply | YES | yes, now |
| Select Coupon for Offer | `Offers.vue` | own text card, no picture | yes | one, immediate | not seen to: its cards have a minimum height and its grid stops at 48rem; unmeasured | the dialog frame later; not its card |
| Choose a lead capture action | `ProductWizard.vue` | own icon card, a fixed short list | no | one, Apply | no | no |
| Create New Event | `EventTypeChooser.vue` | `WizardChoiceCard`, three fixed choices | no | one, Continue | no | no |
| Generate an image | `AiImagePicker.vue` | a generator with results, its own styles | no | one | not a list picker | no |

Everything else named "picker" in the dashboard is a field on a screen (a `<select>`, a row of buttons or
an upload), not a dialog: the Site homepage choices, the storefront page choice, the Media Poster's Site,
the A/B winner, the badge icons, the colour field, the download file.

**What is already shared, and what is not.** The CARD is shared (`SelectorCard.vue`, used by exactly these
two pickers): picture or tinted placeholder with an optional icon, check mark, badge, title, and a slot
for the owner's line. The DIALOG is not: each screen writes its own backdrop, header, search field, grid
and footer, and the corrected layout exists only as `.page-picker-*` rules that one of them opts into.

**Proposal: one presentation component for the dialog, and the existing card inside it.**

- `components/shared/PickerDialog.vue`. It draws the backdrop, the dialog, the heading and close button,
  the search field, the one scrolling grid and the footer. It owns NOTHING else.
  - Props: the title, the search placeholder, the text for "nothing to show".
  - `v-model:search`: the owner's own search string; the component filters nothing.
  - Default slot: the owner's cards (`SelectorCard`, with whatever badge, price or address it passes).
  - `status` slot: the owner's loading line and error banners, above the grid, not scrolling.
  - `footer` slot: the owner's buttons. Cancel alone is immediate choice; Cancel and "Apply Selection" is
    the explicit kind. One or many is how many cards the owner marks `selected`.
  - Emits `close`.
- The layout rules are MOVED, not copied: `.page-picker-*` in `styles.css` becomes `.picker-dialog-*`,
  one block, used by the component alone. The old `max-height` grid rule loses its last user.
- `SelectorCard` gains `aria-pressed` from `selected`, so a screen reader hears what the check mark shows.
- Both screens keep every rule they have: which items are listed, which are disabled and why, the draft
  set, the limit, what Apply does, what a choice stores, the stores they read (tenant and mode).

**Why slots and not modes.** A `multiple` prop and an `apply` event would move the draft set, the
incompatibility rule and the count on the button into the shared component, which is the business logic
the author wants left with each workflow. With slots the component has no idea what is being chosen.

**For the author to decide.**

1. *The picture's shape for products.* The baseline box is 16:9 with the picture whole inside it. Product
   photographs are mostly square and would sit letterboxed in it, smaller than today's square. Either one
   shape everywhere (recommended: one layout, nothing to diverge), or the component takes the shape as a
   setting (16:9 for pages, 1:1 for items).
2. *Keyboard.* Today neither picker closes on Escape, moves focus into the dialog when it opens, keeps
   Tab inside it, or returns focus to the button that opened it. Adding these in the shared component is
   small and is the point of having one; it is also new behaviour on both screens. Recommended: include.
3. *The coupon picker.* It could take the dialog frame with its own text cards. Recommended: not in this
   change; it is not seen to squeeze, and its card is a different thing.

**Affected files.** New: `dashboard/src/components/shared/PickerDialog.vue`. Changed:
`dashboard/src/components/LandingPages.vue` and `Offers.vue` (each dialog's markup becomes the component
with its slots; no script logic), `SelectorCard.vue` (`aria-pressed`), `styles.css` (the block renamed;
the unused rules removed), `tests/page_picker_layout.html` and `tests/test_page_picker_layout.py` (drawn
from the component's markup), `tests/test_selector_card_parity.py` if its source pins move.

**Regression coverage proposed.**

- The real-browser layout tests of §26.107, at true widths in a frame (§26.109), run for BOTH uses: 1, 3,
  46 and 200 cards; badges and a price line; disabled cards; long names; portrait, landscape, square and
  missing pictures; loading, error and empty states. Cards never shrink; only the grid scrolls; heading,
  search and footer stay in view; nothing wider than the screen.
- Keyboard: order close, search, cards, footer buttons; the last card reachable; Escape, focus in and
  focus back, if decision 2 is yes.
- Source tests that the component holds no filtering, no selection state and no store; that each screen's
  filter, disabled rule, draft set, Apply and stored choice are textually unchanged; that there is one
  layout block and no second grid rule; that the coupon picker is untouched.
- Mutation of the moved rules and of the component's slots.

**Migration risks.**

- The Offers dialog shows banners and a loading line inside its body; they must not end up inside the
  scrolling grid or push the footer out. Covered by the `status` slot and its tests.
- Offers cards carry a badge and a price line the page cards do not; the row height must come from the
  tallest card. The baseline already sizes rows from their content.
- A rename of the layout block touches the tests that pin `.page-picker-*`.
- The page picker was deployed today and is awaiting the author's acceptance; this change redraws it from
  a component, so its acceptance should either come first or be repeated after.
- `LandingPages.vue` and `Offers.vue` are large files with other work in flight (corrections B to F).

**Deployment scope.** DEV dashboard bundle and one invalidation. No backend, no stored record, no
CloudFormation change.

**Acceptance criteria.**

- Offers, with about 46 items: every card full height with its picture, type badge, name and price
  readable; the grid scrolls and the heading, search and both footer buttons stay put.
- Choosing several items, the count on the button, the incompatible items greyed with their reason,
  Cancel discarding and Apply saving: all as before.
- "Choose a page to promote": as accepted, unchanged to the eye.
- Phone width: one column, nothing cut off sideways.
- Keyboard, per decision 2.

**Status.** Investigated and planned. Nothing built. Correction D of §26.105 remains the next functional
priority. P5 and P6 open. Production untouched.

### 26.116 The shared picker dialog BUILT locally; both pickers use it. NOT deployed (2026-12-22)

Built under the author's approval of §26.115 with five decisions: picture boxes 16:9 for pages and 1:1 for
items, by a simple setting; keyboard behaviour for both; the coupon picker left alone; every rule left
with its screen; behaviour exercised on real screens, not read from source. Dashboard only. No backend,
no stored record, no CloudFormation change. A dashboard-wide matter, not a webinar feature.

**What was built.**

- `dashboard/src/components/shared/PickerDialog.vue`: backdrop, heading, close button, search field, a
  `status` slot that does not scroll, one scrolling grid (default slot), an `empty` slot, a `footer` slot.
  Props: the title and its id, labels, the owner's search string (`v-model:search`), `empty`,
  `media-ratio` (default `16 / 9`) and `columns` (3 or 4, default 3). It emits `close`. It imports
  nothing but Vue: no store, no API call, no selection, no filter.
- Keyboard, in the component, so for both screens: focus moves to the search field on opening; Tab from
  the last control goes to the first and Shift+Tab back, and in between is the browser's own; Escape
  closes the picker only (not the form under it) and applies nothing; on closing, focus returns to the
  button that opened it.
- `SelectorCard.vue`: says `aria-pressed`; a card that cannot be chosen is `aria-disabled` instead of
  natively disabled, so Tab reaches it, and it carries its reason as hidden text and as its tooltip. The
  click is refused in the card. Offers passes the reason: "Cannot be combined with the items already
  selected".
- `styles.css`: one block, `.picker-dialog-*`. The `.page-picker-*` rules, the old `.selector-grid` rule
  with its 54rem ceiling, and `.offer-product-selector-modal` are gone. The same column steps for both
  (three, two at 900px, one at 560px); items ask for a fourth column above 1100px.
- `LandingPages.vue` and `Offers.vue`: each dialog's markup is the component with its slots. In each
  `<script>` exactly one line changed, the import. The coupon picker is untouched.

**How it was tested: the real screens.** `dashboard/test-harness/` mounts `Offers.vue` and
`LandingPages.vue` as they ship, with Pinia, against a local stand-in for the API
(`tests/picker_harness.py`), and headless Chrome walks through them by clicking what is on the screen, in
a frame of the stated size (§26.109). It has its own Vite configuration and is not part of `npm run
build`; a test checks that nothing in `dashboard/src` refers to it.

**Before and after, on the same walks.** The committed screens (old dialogs) and the refactored ones were
each built and walked identically.

| Walk | Facts compared | Same | Different |
|---|---|---|---|
| Offers: choose, deselect, incompatible, search, apply, reopen, cancel, close, empty | 50 | 41 | 9, all of them the approved additions: where focus is (6), reachable unavailable card (1), its reason (2) |
| Offers: the mixing rule under a search | 13 | 13 | none |
| Page picker: list, search, cancel, choose, reopen | 16 | 13 | 3, all focus |

Page picker geometry, old against new, at 1440x900, 1280x600, 800x700, 390x844 and 320x568 with 46
pages: the dialog, heading, search field, footer and the first twelve cards (card, picture box, picture,
title, address) are identical to the pixel at all five.

**Results, both pickers, 1, 3, 46 and 200 cards, at 1440x900, 1024x700, 800x700, 390x844 and 320x568**
(and 46 cards at 1280x600 and 1440x1200): 44 drawings.

| | Items | Pages |
|---|---|---|
| Card height, 46 or 200 cards, large desktop | 288 to 306px | 230 to 249px |
| Card height, 320px phone | 283 to 301px | 182 to 201px |
| Columns | 4, 3, 2, 1, 1 | 3, 3, 2, 1, 1 |
| Picture box | 1:1 | 16:9 |

A card is never shorter with 200 than with one. Portrait, landscape and square pictures are whole and
unstretched in every drawing; an item without a picture shows its placeholder in the same box. Titles
take two lines at most. Price lines and type badges (items) and addresses (pages) are whole. Only the grid
scrolls; the heading, search and footer are in view in every drawing; nothing is wider than the screen.
A long list uses the window's height (dialog 1152px in a 1200px window); a short list is only as tall as
it needs.

Selection, on the real Offers screen, desktop and phone: several items chosen and counted on the button;
a card toggles; 7 of 46 lead-generation items shown unavailable with their reason and refused; searching
narrows what is shown and never what is chosen (two chosen, both hidden by the search, button still "2
selected", Apply keeps both); Escape, Cancel and the close button each discard the draft and reopening
does not remember it; an offer can be emptied on purpose; nothing is written by choosing; every request
carries the tenant and the mode. Loading (also with services already arrived), a failed load and an
empty catalogue each say so. Page picker: 46 published pages listed of 49 returned (two drafts and the
page being edited left out); one click chooses and closes; the chosen page carries the check.

**The accepted page picker checks, repeated.** Desktop layout and scrolling: identical to the pixel, as
above. Amazing Gifts Ideas (an offer page with its own hero that also lists products) shows its hero in
the picker, and a true storefront shows its logo; drawn on the real screen. Signed-in repetition is the
author's, after deployment.

**Mutation.** 63 mutations of the component, the card, the style block and both screens' markup: 58
killed on the first pass. The five survivors:

- *The search reaches the screen untrimmed*: a real gap. The fixture hid it (a trailing space happened to
  match). The test now types a leading space; killed.
- *Loading draws the grid when only the products are missing*: a real gap. The fixtures had no services.
  The slow fixture now has one, which arrives first; killed.
- *The field bound with `.trim`*: equivalent. Vue does not rewrite a focused field whose trimmed value
  matches.
- *The default picture box square in the stylesheet*: equivalent. The dialog always sets the ratio.
- *A failed load drawing cards*: equivalent through the screen. A failed first load leaves nothing
  loaded, and the Offers screen never reloads products once loaded.

Twenty of the 58 had been caught first by a source check, so they were run again with the source checks
off, with the two strengthened tests and one that had ended in an error: 23 run, 21 killed by the browser
tests. The two left are caught only by source, because nothing drawn differs: `overflow: hidden` on the
dialog (the grid is sized so the dialog never overflows) and `min-height: 0` on the grid (a scrolling
flex item already has it).

**Checks.** Picker tests 58 passed. Full suite 12,844 passed, 3 skipped, 1 deselected. Dashboard lint 0
errors, 73 standing warnings. Dashboard build succeeds. Capacity NORMAL: 325 resources, 64.57% of bytes;
no template changed (the standing +85 bytes against deployed is unrelated).

**FOUND, NOT CHANGED: the Offers mixing rule reads only what a search is showing.** Older than this work
and identical before and after it (13 of 13 facts). `draftSelectedIntent` and
`draftSelectionIsCompatible` in `Offers.vue` are computed from the search-filtered list. Reproduced on the
real screen: choose a transaction item, search for a lead-generation item so the first is hidden; the
lead-generation card is no longer unavailable, can be chosen, and Apply puts both on the offer with no
error. Without a search the rule holds. It is the Offers screen's business rule, so it was left exactly
as it is; a test records today's behaviour and is the one to turn round. Proposed correction, NOT built:
compute both from the whole item list instead of the filtered one (two lines). What the server does with
such an offer on save was not examined.

**Also noted.** The page being edited cannot be published in the walk (a published page is locked in the
editor), so "never the page being edited" is shown with a draft, which the published filter would leave
out anyway; that half of the filter is pinned by source only. A browser that prints nothing is asked
once more (several start side by side); a walk that reports a failure is never repeated. The picker tests add about two and a half minutes to the suite.

**Files.** New: `dashboard/src/components/shared/PickerDialog.vue`, `dashboard/test-harness/` (4 files),
`tests/picker_harness.py`, `tests/test_picker_dialog.py`. Changed: `LandingPages.vue`, `Offers.vue`,
`SelectorCard.vue`, `styles.css`, `tests/test_page_picker_layout.py` (now only the store's-mark rule; its
layout tests are superseded by the real-screen ones), `plans/TODO.md` (the coupon picker's possible
adoption, not committed to). Removed: `tests/page_picker_layout.html`.

**Status.** Built and committed locally. NOT deployed; the DEV dashboard still serves the bundle of
§26.108. Deployment scope when authorized: DEV dashboard bundle and one invalidation. Corrections B to F
not built; correction D remains the next functional priority. P5 and P6 open. Production untouched.

### 26.117 The shared picker dialog DEPLOYED to the DEV dashboard; the Offers mixing rule investigated end to end and corrected LOCALLY in the dashboard; server enforcement proposed, NOT built (2026-12-22)

**Deployment of `87707713` (§26.116). DEV dashboard only.**

- Before: no stored record, stack or backend code had changed since the last re-render (§26.114). One
  session was inside its window, a computed session of the Masterclass at 8:30 PM with no registration;
  no session with a registration was running.
- Deployed 8:28:45 to 8:29:00 PM MST. Bundle `index-BAwiTzky.js` (1,536,246 B) and `index-Cm6EfjNO.css`
  (221,979 B). Invalidation `ICZ0ODA5KL029ZADC0VP7BKSDZ` Completed. Served files identical to the build
  by hash; the served script holds the dialog and nothing of the test harness.
- After: record counts and contents, registrations, the three paid test checkouts, all 39 stored
  renders, the three DEV stacks and the backend code unchanged; 0 backend errors; the Site allowance 4.
- Pushed to origin/main. The only workflow that ran was the capacity check (success). The production
  stacks' last updates are unchanged (app 2026-12-21, data 2026-12-08).
- Signed-in acceptance of both pickers is the author's.

**The mixing rule: the complete validation path.**

*1. The intended rule.* An offer's items are of one kind, all transaction or all lead generation.
Services are transaction items. ONE exception, introduced by Webinar Sales P1 (2026-12-15): a
registration (lead generation) offer may also hold paid products that carry an "After registering"
price; they are not landing items and are stored only as a `post_registration` opportunity. A
transaction offer has no counterpart.

*2. Where it is checked.*

| Place | What it reads | State before this correction |
|---|---|---|
| Picker: is a card unavailable | the searched list | lost under a search; and narrower than Apply (below) |
| Picker: a click | the searched list | the same |
| Picker: Apply | the searched list | lost under a search |
| Offer form: Save | every selected product, no search involved | correct; refuses "mixed" |
| Server: `validate_offer_document` | the document alone | kind is one of two values; a lead-generation offer has no checkout and no discount; a service needs a transaction offer. It never looks at a product. |
| Server: `validate_offer_product_compatibility` | the legacy `items[]` only | every product there must exist and have the offer's kind |

So a mixture let through by the picker was stopped at Save in the dashboard: the defect reached the
offer FORM, not the stored offer. The picker was still wrong: it showed and accepted a selection that
could not be saved.

*3. A second defect found on the way: the allowed mixture could not be chosen.* P1 taught Apply and Save
the exception but not the cards or the click, which went on asking "is it the same kind as what is
chosen?". With a registration chosen, its After registering product was unavailable; with that product
chosen, the registration was. Measured on the committed screen. The only way to build what Apply accepts
was the search that hid the rule. The seven DEV offers that hold the pair came from the Webinar Builder.

*4. Does the server enforce the rule on its own? Partly.* Probed with the handler and in-memory
repositories (no AWS, nothing written anywhere):

| Document sent to `POST /offers` | Result |
|---|---|
| Transaction offer; a lead-generation product in `items[]` | refused |
| Lead-generation offer; a plain paid product in `items[]` | refused |
| Transaction offer; no `items[]`; a lead-generation landing product in `purchase_opportunities[]` | SAVED |
| Transaction offer; clean `items[]`; `purchase_opportunities[]` also holding a lead-generation landing product | SAVED |
| Transaction offer; a lead-generation product as an order bump (`funnel`) | SAVED |
| Lead-generation offer; clean `items[]`; a plain paid landing product in `purchase_opportunities[]` | SAVED |
| Lead-generation offer; a paid product with NO After registering price at `post_registration` | SAVED |
| Lead-generation offer; the product WITH that price at `post_registration` (the allowed mixture) | saved, correctly |
| Transaction offer carrying a `post_registration` opportunity | SAVED |
| `purchase_opportunities[]` naming a product that does not exist | SAVED |

The check reads `items[]`; everything that reads an offer afterwards prefers `purchase_opportunities[]`
(`domain/opportunities.opportunities_from_offer`). The two are written together by the dashboard and
nothing makes them agree on the server.

*5. Can an incompatible offer be stored by a direct request?* Yes, by any signed-in tenant for its own
tenant, through `purchase_opportunities[]` or `funnel`, as the table shows. Not through the dashboard.
Shown locally only; no request was sent to DEV or production. Other writers of offers were listed, not
examined: the Webinar Builder and the cross-mode copy use `POST /offers` and so pass the same checks;
AI generation writes offers directly from products it has just created (`handlers/ai_generate.py`).

*6. Inventory, read-only, counts only.* Every stored offer read the way the server reads it, each
referenced product looked up in the same tenant and mode.

| | Offers | Consistent | The allowed mixture | Violations | Could not be judged |
|---|---|---|---|---|---|
| DEV | 43 (37 test, 6 live-mode) | 36 | 7 (test mode) | 0 | 0 |
| Production | 10 (8 live, 2 test) | 10 | 0 | 0 | 0 |

Ten DEV offers are stored with `items[]` only (older documents); all others carry both. The scan can see
a cross-kind product: the seven allowed mixtures are exactly that.

*7. Legitimate exceptions.* One: the After registering product on a registration offer. Nothing else in
the code, the plans or the stored offers mixes kinds. A server rule must allow that one and nothing more.

**The dashboard correction. Built locally; NOT deployed.** In `Offers.vue` only; `PickerDialog.vue` is
untouched and a test checks it holds none of these words.

- `allSelectorItems`: every item the picker can offer. `selectorItems` is that list after the search and
  is used for drawing only; the script no longer reads it anywhere.
- `selectionIsCompatible(items)`: the rule, once. A card is unavailable when adding it to EVERYTHING
  chosen would break the rule; a click is refused on the same test; Apply runs it over everything chosen.
- So the cards now ask Apply's question, which makes the allowed mixture choosable: with a registration
  chosen its After registering product is available and ordinary paid items and services are not; that
  product alone is an ordinary paid item; beside another paid item it is a paid offer and a registration
  cannot join. **This is a change to what the picker allows, beyond the search**: it was not in the
  instruction as written. Reading the complete list without it would have left the allowed mixture with
  no way in at all once the search loophole closed.
- A chosen card is never unavailable, so it can always be taken back out.
- The refusal message is withdrawn when what is left may share an offer, and not before.
- An offer that already holds a mixture opens with every other card unavailable; Apply refuses it, with
  the search hiding the items or not, until an item is taken out.

**Tests.** The test that recorded the defect is replaced by `WhatMayShareAnOfferTests` (20 tests, on the
real Offers screen, desktop and phone): a paid item then a search for a registration; a registration
then a search for a paid item; several chosen items all hidden; clearing the search; taking the
registration out and paid items becoming available again; Apply, Cancel and Escape under a search; paid
items with a service, several registrations, and the allowed mixture in both orders; a stored mixture
refused by Apply, hidden or not, and repaired. Run against the committed screen the walks show the
defects: "Item 1" and a registration applied together; a registration and a plain paid item applied
together; the After registering product unavailable beside its registration.

Mutation of the corrected rule, browser tests only: 17 mutations, 14 killed. One survivor was a gap (the
refusal withdrawn by any deselection, even with a mixture left): the stored offer now holds three items
and a test holds the message in place; killed. Two are unreachable through the screen: the click's own
refusal (the card refuses first) and the click looking its item up in the searched list (a clicked card
is always a shown one); the second is pinned by source.

**Checks.** Picker tests 77 passed. Full suite 12,863 passed, 3 skipped, 1 deselected. Dashboard lint 0
errors, 73 standing warnings; build succeeds. Capacity NORMAL, 325 resources, 64.57% of bytes; no
template changed.

**Proposed, NOT built: the server enforces the rule it already half-enforces.**

- Move the rule into the domain (`src/stripe_link/domain/`, by capability: offers), as one function over
  an offer's normalized opportunities and its products: every product an offer references exists; on a
  transaction offer none is lead generation, at any stage; on a lead-generation offer a paid product is
  allowed only at `post_registration` and only with a price in that context; a transaction offer carries
  no `post_registration` opportunity. Services as today.
- `create_offer` calls it in place of `validate_offer_product_compatibility`, reading the SAME list every
  reader uses (`opportunities_from_offer`), so `items[]` and `purchase_opportunities[]` cannot disagree
  about it. Products through the repository it already receives.
- Existing offers: none would be refused (inventory above), in DEV or production. No migration.
- To decide before building: whether a lead-generation product may sit in a funnel stage of a
  transaction offer at all (it has no price to charge, so the proposal refuses it); whether the
  dashboard's rule should then be generated from, or tested against, the server's cases so the two cannot
  drift; and whether the AI path should pass the same check.
- Scope: one domain function, one handler call, tests with in-memory fakes. No table, route, environment
  variable or template change expected; capacity to be measured.

**Also seen, not changed.** A service with no price can be chosen and applied and then does not appear
on the offer form (it needs a price to be a row). Only the first After registering product of a
registration offer is written; a second can be chosen and is ignored on save.

**Status.** `87707713` deployed to the DEV dashboard and pushed. The mixing-rule correction is committed
locally and NOT deployed. Server enforcement proposed, not built. Corrections B to F not built;
correction D remains the next priority after the picker acceptance checks. P5 and P6 open. Production
untouched.

### 26.118 The mixing-rule correction DEPLOYED to the DEV dashboard; one server-side offer validator built LOCALLY and called by every offer writer; every stored offer revalidated read-only; NOT deployed (2026-12-23)

**Deployed: `58870e20` to the DEV dashboard only**, 7:46:43 to 7:47:03 AM MST, 23 December.

- Session check, evaluated BEFORE deploying: three computed 8:00 AM sessions fell inside the window, each
  with 0 registrations. No session with a registration was running.
- Served bundle `index-iuNjnqx2.js` (1,536,325 bytes) and `index-Cm6EfjNO.css` (221,979 bytes); the
  CloudFront invalidation completed; served files equal the built files by hash, and the served script
  contains the corrected rule.
- Before and after: events, products, offers, pages and registrations identical (19, 47, 36, 39, 129);
  payments identical; no stored render changed; the three DEV stacks and the backend code unchanged; 0
  backend errors; the Site allowance still 4. Production stacks unchanged.
- Not pushed. `58870e20` and this section's commit are local.
- A measurement note. The page-list fingerprint taken before this deployment differed from the previous
  snapshot although no page's revision or render had moved. The page rows carry live analytics counters
  (views, conversions, revenue), which move on their own. The cause was not proven field by field (the
  earlier snapshot kept no per-field baseline), so a counter-free page fingerprint is now taken as well;
  across this deployment both the documents and the counters were identical.

**Built locally: `src/stripe_link/domain/offer_compatibility.py`.** One pure function over an offer and two
lookups. It imports no SDK and no repository; the handler supplies lookups from the request's own
mode-scoped repositories.

| Requirement | How it is met |
|---|---|
| Normalized opportunities, not `items[]` alone | reads `opportunities_from_offer`, the list every reader uses; legacy `items[]` and `funnel` are judged as the stages they mean |
| Conflicting representations | when both shapes are present, the landing references must be the same set, and `funnel` must name the same products as the checkout and post-purchase opportunities; a document whose halves disagree is refused |
| Existence, ownership, mode | every referenced product and service must be found for the offer's tenant in the mode being written; a document that comes back claiming another tenant or the other mode is treated as not found |
| Offer type against stage | paid offer: no lead-generation product at any stage, nothing at `post_registration`; registration: lead-generation products at landing only, nothing at checkout or post-purchase; a service is a landing item of a paid offer |
| The approved exception | a registration may hold a paid product at `post_registration` when that product has a price in that context. Nothing else |
| Refused before persistence | called after the shape validator and immediately before the first write in each writer |

**Every offer writer on the server, and what each now does.**

| Writer | Used by | Now |
|---|---|---|
| `POST /offers` (`handlers/offers.create_offer`) | the Offers form, the Webinar Builder, copy-to-mode | calls the validator in place of the old `items[]`-only check, which is removed |
| AI generation, storing (`ai_generate._persist`) | Build with AI | calls it before the product, offer or page is written; a product the same generation is about to create counts as existing |
| AI generation, the request | Build with AI from an existing product | asks the same rule of the offer it would write, BEFORE a generation is spent, the model is called or the tenant's answers are saved onto the product |
| Tip jar (`tip_jar_provision`) | one-click tip jar | calls it before the offer is written |
| AI enrichment (`ai_generate._enrich_offer`) | adds a semantic summary to a stored offer | NOT applicable: it re-saves a stored offer with one added field and cannot change what the offer references |

There is no separate duplication route on the server; duplication and webinar creation arrive as
`POST /offers`.

**Found while wiring it: AI generation from a registration product.** Starting Build with AI from a
lead-generation product wrote a paid offer around it, which is the mixture this rule exists to refuse, and
no stored offer shows it has ever happened. Refusing it only where the offer is stored would have been too
late: by then a generation had been spent and the tenant's answers saved onto the product. It is refused
at the request, and again at the store in case the product changes while the job waits.

**One list of cases for both sides.** `tests/fixtures/offer_compatibility_cases.json`, 23 selections.
It is run against the Python rule, against the dashboard's rule in node, and, stored the way the Offers
screen stores a selection, against the full validator.

- For the dashboard's rule to be importable by a test it moved, unchanged, from `Offers.vue` into
  `dashboard/src/composables/offerCompatibility.js`, which `Offers.vue` imports. This departs from the
  letter of "keep this business logic in Offers.vue": the screen still owns the picker (the item list, the
  draft, the search, Apply), `PickerDialog.vue` still knows nothing of it, and a test pins both. It means
  the dashboard bundle changed again and needs its own deployment. To be confirmed or reversed.

**Consequence to decide before backend deployment: copy-to-mode and services.** Copy-to-mode copies an
offer's products and does not copy its services; today the copied offer is stored pointing at services
that do not exist in the target mode, with a note asking the tenant to set them up. With the validator
that `POST /offers` is refused, after the products have been copied. Production has three such service
references, on live paid offers. Not changed here. The choices: copy the services too; refuse the copy up
front with a clear message before anything is written; or leave it as a refusal part-way. The second is
recommended as the smallest honest behaviour, the first as the complete one.

**Investigated, NOT corrected.**

- *A service with no price.* The picker lists every active service; one with no price can be chosen and
  applied. The offer form builds its rows from services that have a price chosen, so the service appears
  nowhere and is left out of what is saved, with nothing said. The server would refuse such an item
  explicitly ("must use either price_id or selectable_prices"); the dashboard never sends it. No stored
  offer in DEV or production has a service reference without a price. The correction belongs on the
  screen: refuse the selection, or keep the row and say what it lacks.
- *More than one After registering product.* The picker accepts several. The form names the first
  ("Shown once, to people who have just registered"), writes only the first, and the reader
  (`funnels.post_registration_offer`) returns only the first; the design is one, deliberately. The server
  currently stores however many it is sent. No stored offer has more than one. The correction is two
  halves: the screen refuses a second, and the validator refuses more than one. A test pins today's
  server behaviour so that changing it is a decision.

**Every stored offer, revalidated read-only against the finished validator.** Each offer judged against
the products and services of its own tenant and mode. Counts only.

| | Offers | Accepted | Refused | The allowed exception | Service references |
|---|---|---|---|---|---|
| DEV | 43 (37 test, 6 live) | 43 | 0 | 7 | 0 |
| Production | 10 (8 live, 2 test) | 10 | 0 | 0 | 3, all existing in their own mode |

- A correction to §26.117's survey. That script matched references by tenant alone; the mode is in the
  sort key, and copy-to-mode keeps a product's id, so the same id exists in both modes (6 ids in DEV, 5
  in production). Its "every reference exists" was therefore not mode-exact. This run is, and the result
  holds.

**Checks.**

- Validator tests: 53, with 84 sub-cases, in-memory fakes only.
- Mutation: 46 mutations of the validator, its three callers and the dashboard rule, on a scratch copy.
  The first run was void: the unmutated tests did not pass in the copy (a file was missing), so every
  mutation appeared killed. With a passing baseline required first, 45 were killed and 1 survived: nothing
  tested that a registration product carrying a stray After registering price is not an After registering
  product. A case and a test were added on both sides; it is killed.
- Full suite 12,916 passed, 3 skipped, 1 deselected (12,863 before, plus these 53).
- Dashboard lint 0 errors, 73 standing warnings; build succeeds (`index-C8NbTKAt.js`).
- Capacity NORMAL, 325 resources, 64.57% of bytes, the standing +85 bytes; no template, route, table or
  environment variable changed.

**Status.** `58870e20` deployed to the DEV dashboard, not pushed. The validator is committed locally and
NOT deployed: the DEV backend still runs the old check, and the DEV dashboard does not yet carry the
composable. No stored offer was modified. Unpriced services and multiple After registering products
investigated, not corrected. Corrections B to F not built; correction D remains next after the picker
acceptance checks. P5 and P6 open. Production untouched.

### 26.119 Three corrections on top of the validator, built LOCALLY: copy-to-mode refuses an offer with services before it writes anything; a service with no price cannot be put on an offer; a registration has one After registering product. `58870e20` and `c7bf78a5` pushed. NOT deployed (2026-12-23)

**Accepted and pushed.** The DEV dashboard deployment of `58870e20` and, in principle, `c7bf78a5` (§26.118):
the composable, the shared Python and JavaScript cases, the early refusal of AI generation from a
lead-generation product and the mode-exact revalidation. Both commits were pushed to origin/main. The
repository has one workflow, the capacity check, which deploys nothing; no deployment was triggered. The
backend and the dashboard still run what they ran before `c7bf78a5`.

**1. Copy-to-mode: an offer with services is refused before anything is written.**

- The copy carries products and cannot carry services. It used to go ahead and say so in a note, leaving
  the target mode an offer that named services it did not have; with the validator, that write would have
  been refused after the products were already copied.
- Now `copyRefusal` (`dashboard/src/composables/environmentCopy.js`) is asked first, of everything the
  copy would carry. One offer with a service and nothing is copied: not the products, not the other
  offers, not the page, not the Site. The check comes before the copy is even offered for confirmation.
  On the Landing Pages screen that is before the target mode is read at all; on the Sites screen the
  target is read (never written) first, because each page is looked up there as its catalogue is gathered.
- `copyCatalogToEnv` refuses too, before its first request, so "nothing was copied" is true of the function
  and not only of the screens that call it.
- What the tenant reads, in the existing dialog with one button (Close): "Unable to copy this offer. This
  offer contains services that cannot currently be copied between Test and Live modes. No products,
  services or offers have been copied." For a whole Site: "Unable to copy this Site", how many of its
  offers have services, their names, and "No products, services, offers, pages or Sites have been copied."
- The dialog is the existing `ConfirmDialog.vue`, given an optional `acknowledge` form: the same card with
  one button and nothing to confirm. No new dialog component, no native dialog.
- Product-only copies are unchanged, in both directions: products, then offers, then the page (then the
  Site), each addressed to the target mode.
- Services are NOT copied. Recorded in `plans/TODO.md` as a separate future enhancement, with what it would
  have to decide.

**2. A service with no price.**

- *Missing pricing and free are different things.* A service whose price is zero has a price: free is the
  tenant's decision, it is chosen and sold like any other service, and its card reads "$0.00". A service
  with no price entry at all has nothing to charge by. No stored service in DEV or production is either
  (0 unpriced, 0 free); every saved service is given a price by the server, so an unpriced one is a
  malformed or hand-written row.
- *In the picker* it cannot be chosen. Its card reads "No price set" where the price would be, says why to
  a screen reader and in its tooltip, and a click on it says why in the dialog: "This service has no
  price, so it cannot be sold. Add a price to it in Services first. A free service needs a price of zero."
- *On Apply and on Save* the whole selection is asked again. An offer that already holds such a service
  (only a stored one could) is not saved without it and not saved with it: Save names the service and what
  to do. It is shown on the form with the same explanation; it used to be on the offer and nowhere on the
  form, and was left out of what was saved with nothing said.
- *The server.* An offer item for a service must name a price, and the server has always refused one that
  does not. No new server rule was needed, and none was added.

**3. One After registering product per registration offer.**

- A second cannot be chosen, whichever order things are chosen in and whatever a search is hiding. Its
  card says "A registration offer can have only one After registering product"; a click says the same in
  the dialog and that one has to be taken out first.
- Apply and Save refuse a selection with two. Nothing is cut down to the first: the tenant chooses which
  one stays. The form used to write the first and ignore the rest.
- The server's validator refuses an offer naming more than one, on every path that writes an offer
  (`POST /offers`, AI generation, the tip jar). The same product named twice is one.
- Two such products with no registration are two ordinary paid products, as before. The webinar sales
  model is unchanged: one product, shown once, to people who have just registered.

**A click on a card that cannot be chosen now says why.** It used to do nothing: the reason was a tooltip.
The card reports the click (`refused`) and the Offers screen writes the reason in the dialog's status
line. This also applies to the mixing rule's cards, which now give the mixing message when clicked.

**The shared cases** (`tests/fixtures/offer_compatibility_cases.json`): 35 selections, each with the
reason it is refused or none, run against the Python rule, the dashboard's rule in node and the full
validator; and 10 copy-to-mode cases, run against the dashboard's copy and against the server's validator
in a target mode that has the products and none of the services. Wherever the copy goes ahead the server
stores it; wherever the server would refuse, the copy has already refused.

**On the real screens, in a browser** (`tests/test_offer_rules_on_the_screens.py`), desktop and phone for
the picker:

- Services: unpriced unavailable and explained, free and priced selectable, a search changes nothing.
- A second After registering product: unavailable, explained, refused while hidden by a search, released
  when the first is taken out, and the registration unavailable when two are chosen first.
- Stored offers: a legitimate registration with one such product saves as it did (one write, one
  product); one stored with two is refused on Save and on Apply and saves once the tenant removes one;
  one holding an unpriced service is shown, refused, and saves once the tenant takes it off.
- Copy, from Test and from Live, on the Landing Pages screen and the Sites screen: an offer with a
  service (alone, or beside a product) writes nothing; a product-only page or Site is copied whole to the
  other mode.

**Seen, not changed.** The Sites screen reports two errors when it starts, with or without this change:
a watcher that runs at once and a loader each use a variable declared further down the file
(`providerDetected`, `managedRestoreTo`). They were found because the Sites screen was mounted alone in a
browser for the first time. The tests name these two and fail on any other.

**Every stored offer, revalidated read-only against the final validator**, each against its own tenant
and mode. Counts only.

| | Offers | Accepted | Refused | Registrations with one After registering product | With more than one | Service references |
|---|---|---|---|---|---|---|
| DEV | 43 | 43 | 0 | 7 | 0 | 0 |
| Production | 10 | 10 | 0 | 0 | 0 | 3, all priced and existing in their own mode |

The three production offers with a service can no longer be copied to the other mode until services can
be. They are otherwise untouched.

**Checks.**

- Focused tests: the validator and both rules 61 tests; copy-to-mode 19; the real screens 24 tests in a browser; the existing picker tests 77, of which seven were updated because a click
  on an unavailable card now says why and the rule moved file.
- Mutation, on a scratch copy, with the unmutated tests REQUIRED to pass there first (the first attempt
  stopped itself: one file was missing from the copy). 94 mutations: 75 of the server's rule, its three
  callers, the dashboard's rule and the copy, all killed; 19 of the screens, run in a browser, 18 killed.
  The one survivor lets an unavailable card report a normal click; the Offers screen refuses that click
  itself, so the screen behaves the same, and the existing picker test that pins the card kills it.
- The browser harness now retries once a page whose own script or stylesheet never arrived (the screen was
  never mounted, so no walk was made). Seen in about one run in four under six browsers at once. A walk
  that reports a result is never run again.
- Full suite 12,954 passed, 3 skipped, 1 deselected. A first run failed one test: a second test pins the
  dialog's third button, which had been changed needlessly; that line was put back as it was.
- Dashboard lint 0 errors, 73 standing warnings; build succeeds (`index-7N4yZV_y.js`).
- Capacity NORMAL, 325 resources, 64.57% of bytes, the standing +85 bytes; no template, route, table or
  environment variable changed.

**Status.** `58870e20` and `c7bf78a5` pushed; no deployment triggered. These corrections are committed
locally and NOT deployed, to the backend or to the dashboard. No stored offer was modified. Service copy
support recorded in TODO, not built. Corrections B to F not built; correction D remains the next
functional priority. P5 and P6 open. Production untouched.

### 26.120 The server's offer validator and the three corrections DEPLOYED to the DEV app stack and the DEV dashboard (`c7bf78a5`, `0a6d4750`); verified; nothing stored changed; awaiting the author's signed-in acceptance (2026-12-23)

The author accepted all three corrections of §26.119 and the explanation on an unavailable card, and
approved the deployment of `c7bf78a5` and `0a6d4750` to DEV: app stack first, dashboard immediately after.

**Before deploying (9:36 to 9:38 AM MST).** The session check was evaluated first, over a 60-minute
window, written and computed sessions both: six sessions in the window, all computed, none with a
registration. No session with a registration was running or would overlap. Snapshots were equal to the
state after the last deployment (§26.118).

**The app stack (9:37:51 to 9:42:27 AM MST, `DEPLOY OK`).**

- Change set: 81 functions modified, nothing added, nothing removed. The stack's own events show 81
  function updates and no failure or rollback. The data stack had no changes.
- Capacity, measured from the change set: 645,620 bytes, 325 resources, +0 bytes and +0 resources against
  what was deployed, NORMAL on both. Data stack 48,810 bytes, 48 resources, NORMAL.
- Deployed code: the packages of the three offer-writing functions (offers, AI generation, tip jar
  provisioning) were downloaded and compared byte for byte with the commit: the handlers and
  `domain/offer_compatibility.py` are identical. All 81 functions Active, last update Successful, code
  replaced between 9:40:52 and 9:41:37 AM.

**The dashboard (9:43:52 to 9:44:17 AM MST).** `index.html`, `index-7N4yZV_y.js` and
`index-CBGjzBJm.css` as served are equal by hash to what was built; the invalidation of `/*` was created
at 9:44:17 and was Completed when read at 9:44:42.

**The compatibility interval.** From 9:40:52 AM (first function replaced) to 9:44:17 AM (new dashboard
uploaded and invalidated), about three and a half minutes, the new backend was answering the previous
dashboard (`58870e20`). A dashboard tab left open from before stays in that state until it is reloaded.
In that state:

| The previous dashboard | The new backend | Result |
|---|---|---|
| Lets a registration take a second After registering product | Refuses the save | The save fails with the server's message; nothing is written. Safe, less well explained |
| Leaves a service with no price off the offer in silence | Sees an offer without that service | The offer saves without it, as before. Not made worse; DEV has no services |
| Copies an offer with services after copying its products | Refuses the offer, because the service is not in the target mode | Products copied, offer not: a partial copy. Only possible with a service; DEV has none |
| Everything else | The same rule the dashboard already asked | No difference |

The whole-table fingerprint of the offers table is the same before and after, so no offer was written,
by either dashboard, in the interval. The order chosen (backend first) means the stricter side arrives
first: the other order would have had a dashboard that explains refusals a backend does not yet make.

**Stored records, reconciled read-only after both deployments.**

- Events 19, products 47, offers 36, pages 39, registrations 129, events table 172: counts and contents
  identical. Payments identical. 39 stored renders, none changed. Page documents and counters identical.
- Whole tables: offers 43, products 58, services 0; fingerprints identical to before.
- Every stored offer against the final validator, each in its own tenant and mode: DEV 43 (37 test, 6
  live), production 10 (8 live, 2 test); all 53 accepted. The 7 DEV registrations each keep their one
  After registering product. Production's 3 service references are priced and exist.
- Backend from 9:37 AM to the reading: 129 invocations, 0 errors, 0 throttles.
- The temporary Site allowance is 4.
- Production: app stack last updated 2026-12-21, data stack 2026-12-08, both as before. Untouched.

**Recorded in TODO, not corrected.** The two start-up errors of the Sites screen (`providerDetected`,
`managedRestoreTo`), and the browser harness failing to load a screen under parallel execution, as test
infrastructure debt. The author's rule is recorded with it: a walk is run again only when the screen
never mounted; a failed behavioural assertion is never retried.

**What existing TEST records can show, and what they cannot.** The Offers picker's rules can be walked
on a New Offer form that is never saved, with products that exist: registration products, ordinary
products, and three products with an After registering price (Webinar Workbook, Pictured Workbook,
Digital Marketing Starter Kit). DEV holds no service in either mode, so the unpriced-service refusal and
the copy refusal cannot be shown without creating a fixture; none was created. Those two rest on the
browser tests of §26.119 until a service exists.

**Status.** `c7bf78a5` and `0a6d4750` are on the DEV app stack and the DEV dashboard, verified.
`0a6d4750` pushed after verification. Awaiting the author's signed-in acceptance of the Page Picker and
the Offers Picker. No stored record was modified. Automatic service copying deferred. Corrections B to F
not built; correction D remains the next functional priority. P5 and P6 open. Production untouched.

### 26.121 Acceptance Test 10E OPEN: a Link Card to an unlisted external address is a tile, not a link, on a platform address. Investigated read-only; a rule working as written, not a regression; NOTHING changed (2026-12-23)

**What the author saw** on the standalone DEV preview of Preview Refresh Check (DEV TEST P5), signed in.
The visual tests of the Link Card passed (adaptive layouts, truncation, image-free cards, desktop and
phone previews, beside a Page Ribbon). Test 10E did not: three cards to external addresses could not be
clicked, while cards to Junior Bay pages could.

**What is stored and what is rendered** (read-only; the fixture was not changed).

| Card | Destination host | Stored | Rendered in the preview |
|---|---|---|---|
| Digital Marketing 101 | the DEV preview host (ours) | url kept | `<a>`, tracked |
| Tail Wags Deserve a Treat | a `jbay.be` Site (ours) | url kept | `<a>`, tracked |
| Best Rated Fast Food Restaurants of 2026 | tastingtable.com | url kept | `<div>`, no link |
| Online Pharma | google.com | url kept | `<div>`, no link |
| Smart Stock Picks (no image) | yahoo.com | url kept | `<div>`, no link |

**The path.** The builder keeps what is typed (`LandingPages.vue`, the `link_cards` element: any card with
an address and a title is saved; nothing is stripped or refused). The server stores it as sent. The
renderer decides: `render_link_cards` (`runtime/html.py`) writes an anchor when the Site has its own
VERIFIED custom domain, or when `linkable_on_platform_host(url)` (`domain/social_links.py`) says the host
is on the hand-kept list `PLATFORM_LINKABLE_HOSTS` or is one of our own. Otherwise it writes the same
card as a `<div>`. No script intercepts the click: there is nothing to click.

**Root cause: the creator link policy, as written** (`plans/CREATOR_LINK_POLICY.md` §3, §4;
`plans/SOCIAL_MEDIA_PAGES.md` §7). On an address shared by every tenant, only reviewed destinations
become links, so that one tenant's bad link cannot cost every tenant the domain. The three hosts are not
on the list. The fixture's Site has no custom domain, so the rule applies. It is not a preview-only
effect: the same Site published on its platform address renders the same tiles; on a verified custom
domain every card is a link.

**Not a regression.** The rule arrived with the element (`4517eb5d`, 2026-09-09), was corrected to hold
on platform addresses (`c95a2bc3`, 2026-09-11) and its list widened the same day. The Link Card commits
of this month (`3da3ab31`, `30c0a967`, `3899322b`) changed layout, type and pictures, and none touched
the anchor-or-tile decision. Tests pin the tile (`test_social_media_composition.py`,
`test_link_card_type.py`, `test_link_card_layout.py`).

**What the tenant is told.** One paragraph under the element's editor ("On your free ... address only
well-known destinations become tappable links ..."). Nothing beside the card that will not be a link,
and nothing in the preview: an unlinked tile looks exactly like a linked one. That is why it read as a
defect.

**Other elements, the same question.**

| Element | Tenant-typed external link | On a platform address |
|---|---|---|
| Link Card | yes | listed hosts and our own only |
| Social links | yes | the same rule |
| Tip jar (link form) | yes | the same rule |
| Page Ribbon, redirect | yes | ANY http or https address is a link (`safe_href` checks the scheme only) |

So the policy is held by three elements and not by the fourth. The Page Ribbon was not changed.

**Whole card, pictures, tracking.** Where a card is a link, the anchor wraps the picture, title and
description, so the whole card is clickable, with or without a picture; it is focusable, opens in a new
tab, carries `rel="nofollow ugc noopener"` and the click id. A tile has none of these.

**What is open is a decision, not a repair.** The author's intended behaviour (any legitimate http or
https destination) is the opposite of §4 on a platform address. The alternatives are in the reply of this
date. Any of them is renderer and dashboard only: +0 CloudFormation bytes, +0 resources; pages change
when next rendered; no bulk re-render. Hardening observations on address handling were reported to the
author and are not written here.

**Status.** Test 10E OPEN. Nothing implemented, deployed or published; the fixture and every other
record untouched; production untouched. P5 and P6 open.
