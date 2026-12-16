# Webinars that sell: the timed offer, its clock, and recurring sessions

Status: **PROPOSED 2026-12-15 — for review, nothing here is built.** Decisions in §1 are the author's,
given in conversation on 2026-12-15. §6 lists what is still open.

Builds on [AUTO_WEBINAR.md](AUTO_WEBINAR.md) (P1–P5: the recording, the room, the replay — on DEV, not in
production) and [POST_REGISTRATION_OFFER.md](POST_REGISTRATION_OFFER.md) (the paid offer shown right after
a free registration — built). Read both first; most of what this needs is already running.

## 0. What this is

Most auto-webinars exist to sell one thing. Today the room plays the recording and says thank you. It
has nowhere to put the offer the recording spends an hour building up to, and a tenant who wants the
session to run every evening has to add each evening by hand, 24 at most.

Three additions:

1. **The offer appears in the room at the moment the pitch begins.**
2. **It carries a real clock**: a flash price that reverts to the regular price when the clock runs out.
3. **A session can repeat on a schedule**, so a tenant sets it once.

## 1. Decisions (author, 2026-12-15)

- **The button appears at a POSITION in the recording**, not after an amount of time watched. Everyone in
  a sitting is at the same position at the same moment, so "30:00" means "when the pitch starts". A late
  joiner past that point sees it straight away.
- **One offer per event** to start.
- **The clock is real, and is the Flash Sale primitive.** The tenant sets a flash price on the product
  first; the room sells at that price until the clock ends, then at the regular price. Default **10
  minutes**, configurable where the offer is attached to the event.
- **After the clock, the regular price** — for late joiners and for replay viewers. Being there is what
  earns the discount.
- **Fixed schedules first**: "chosen times on chosen days" (covers *daily at 7 PM*) and "every N hours".
  Just-in-time sessions ("starts in 12 minutes") are wanted and come later (§5).
- **The page offers the next N sessions**: configurable 1–5, default 3.
- **The pre-webinar paid offer is the existing post-registration offer.** No new build; verify it with
  the room (§4 P4).

A clock on an offer that does not really expire was considered and **rejected**: it is a deceptive
practice, and it stops working the first time a buyer refreshes. With a flash price the clock is true.

## 2. The timed offer and its clock

**On the event** (owned by the events domain, validated in `validate_event`):

```
room_offer: {
  offer_id,                 # one of the tenant's Offers
  appears_at_seconds,       # position in the recording
  button_label,             # optional; default "Get the offer"
  flash_minutes             # 0 = no clock; default 10
}
```

**The window is derived, never stored.** For one sitting:

```
appears_at = starts_at + appears_at_seconds
flash_ends = appears_at + flash_minutes * 60
```

A pure function in `domain/events.py`, used by the renderer (to bake the two moments per sitting) and by
checkout (to decide the price). One rule, two readers.

**In the room** (`runtime/webinar_room.py`): a card under the player, hidden until `appears_at`.

| When | What the card shows |
|---|---|
| before `appears_at` | nothing |
| `appears_at` → `flash_ends` | flash price, regular price struck through, the clock, the button |
| after `flash_ends`, session still on | regular price, the button, no clock |
| ended screen | same card, priced by the same rule |
| replay | regular price from the start |

The button opens the offer's checkout in a new tab, so the session keeps playing. It carries the
registrant's `lead_id`, `event_id` and `occurrence_id` — the attribution path the post-registration offer
already uses (`identifier_slug`, Checkout metadata).

**The server decides the price.** The page only displays. When the checkout session is created with an
`occurrence_id` and a request for the flash price, the server recomputes that sitting's window on its own
clock and grants the flash price only inside it, plus a short grace (proposed: 2 minutes) for the buyer
who clicks at 0:01. Outside it, the regular price, silently. A page is a static file anyone can edit; a
price is not something it gets to assert.

*To verify before building:* checkout allows the `flash_sale` context today on the strength of the PAGE's
`flash_sale` dates (`handlers/checkout.py`, `allowed_contexts`). This adds a second, independent source —
"this sitting's window" — and must not loosen the first.

**If the product has no flash price**, there is no clock and the card sells at the regular price. The
Events editor says so next to the setting, because that is something the tenant can act on.

## 3. Recurring sessions

**On the event:**

```
schedule: {
  kind: "weekly_times" | "every_n_hours",
  days: [0..6], times: ["19:00", ...],     # weekly_times
  hours: N,                                 # every_n_hours, counted from midnight in the zone
  timezone,
  starts_on?, ends_on?,                     # optional bounds
  skip: [epoch, ...]                        # single sittings called off
}
sessions_shown: 1..5 (default 3)
```

Hand-added sessions stay exactly as they are. A schedule is an addition, not a replacement.

**Sittings are COMPUTED from the rule, not stored as rows.** A pure function returns the sittings in a
time range. Each has a deterministic id that encodes its start (`occ_s<epoch>`), so the server can check
an id against the rule without having stored anything.

This is the part that changes the model, and why it is the larger half of the work:

| Today | With a schedule |
|---|---|
| Up to 24 rows inside the event document | Unlimited; the rule is the source |
| Seat count and reminder marks live on the row | They need a home that is not the event document |
| The page lists the rows at publish | The page cannot list what does not exist yet |

**Per-sitting state gets its own item**, in the events table, keyed under the event
(`EVENT#<id>#SITTING#<epoch>`): the registered count and which reminders have gone out. Written with
atomic updates, created on first use. Not inside the event document: that document is re-saved whole by
the editor, and a count kept there is lost whenever a registration and a save overlap. No new table.

**The page carries a horizon of start times, and a sweep keeps it topped up.** At publish the server bakes
the next few weeks of start times (epochs only; the browser formats them in the event's zone). The
island shows the next `sessions_shown` and drops each as it starts. The existing 15-minute event sweep
re-renders the page when the baked horizon is running short, using the republish built in P5.

Baking the *rule* and computing sittings in the browser was considered and rejected: turning "7 PM in New
York" into a moment, across daylight-saving changes, in every browser, is a second implementation of the
schedule that would have to agree with the server's forever.

**Everything downstream already works on (id, start, end)** and needs no change in kind: registration
(the server validates the id against the rule and refuses a past or full sitting), the confirmation and
its calendar file, the reminder sweep (which asks the rule what is due instead of reading rows), the
room, the replay.

## 4. Phases

Each ends with the full suite green, a DEV deploy, and a browser check of the real page.

1. **P1 — the offer in the room.** `room_offer` on the event, the editor fields, the card, the reveal at
   `appears_at`, attribution on the checkout link. Regular price only. *Smallest thing that sells.*
2. **P2 — the clock.** The derived window, the flash price and countdown on the card, and the server-side
   price decision with its grace period. Tests for the boundary on both sides.
3. **P3 — schedules.** The rule and its pure function; the sitting item; registration and reminders
   reading the rule; the page horizon and the sweep; the schedule builder in the Events editor;
   `sessions_shown`.
4. **P4 — the pre-webinar offer, with the room.** No build expected. Exercise the existing
   post-registration offer end to end on DEV, including a registrant who arrives by the email link and so
   never sees the sales page again. Fix what that turns up.
5. **P5 — what the tenant sees.** Per event: registered → attended → reached the pitch → bought. The data
   exists after P1 (attendance beacons, order attribution); this is the screen.

**Infrastructure.** Expected: no new Lambda, route or table. The sweep in P3 needs the reminders function
to write pages (it reads them today), and the events function already can. Each phase states its
measured capacity impact before deploy.

**Production.** Nothing above goes to production without explicit authorization. AUTO_WEBINAR P5 (the
room) is itself still DEV-only and would go first.

## 5. Later, deliberately not in this plan

- **Just-in-time sessions.** Expressible as a schedule the visitor is offered relative to their arrival.
  Wants its own decisions (how soon, how honest the "starting soon" is) once fixed schedules are proven.
- **Different offers per sitting.**
- **A room for live-delivery (Zoom/Meet) events**, and attendance for replays.

## 6. Open questions

1. **A recurring session that is always running.** With an hourly schedule and an hour-long recording, a
   sitting is always on, and today's public page replaces the sign-up form with the player whenever one
   is. For a scheduled event the form should probably stay, offering the next sessions, with "one is on
   now" as a second choice. *Recommended; needs a yes.*
2. **Seat limits on scheduled sittings.** Proposed: one limit for the schedule, applied to each sitting,
   default unlimited.
3. **Should the room show the pre-webinar offer again** to a registrant who declined it? Proposed: no.
