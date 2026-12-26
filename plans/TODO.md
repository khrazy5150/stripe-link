# TODO

Deferred, non-blocking follow-ups. Each item notes what, why it was deferred, and where to fix it.

## 🟠 FOUND 2026-12-15 (webinar P0, `plans/WEBINAR_SALES.md` §14) — four defects outside that plan's scope

Read from the code during the webinar plan's verification; none reproduced on a deployed stack, none fixed.

- **A refund that arrives before its order is dropped for good.** `reconcile_charge_refunded` returns
  `order_not_found`, the webhook answers 200 and records the event as processed, so Stripe never retries
  (`handlers/stripe_webhook.py`). Fix: answer with a failure so Stripe redelivers.
- **Unpublishing leaves artifacts behind.** `delete_page_artifacts` removes the preview and the main
  published page only. A page's `/sale`, `/flash-sale`, funnel and thank-you artifacts stay in the bucket
  and stay reachable, on unpublish, archive, removal and tenant suspension alike. Those paths are also
  never invalidated at the CDN (up to 5 minutes stale in production).
- **The collection cascade re-publishes what a tenant unpublished.** `cascade_publish_collection_drafts`
  flips draft member pages to published on every render of the page that embeds them, including a draft
  the tenant made on purpose.
- **Restoring a suspended tenant can overwrite a concurrent edit**: it re-puts pages read from an
  eventually consistent listing, with a fresh `updated_at`.

## 🔴 OPEN (webinar, `plans/WEBINAR_SALES.md`) — carried out of P2, closed 2026-12-16

P2 (the clock and four pricing corrections) is CLOSED. These stay open and are not weakened by the closure:

- **Mandatory production release blocker:** test/live published-page isolation (§20.6).
- **P4 (the whole journey) formally ACCEPTED and CLOSED by the author 2026-12-19
  (`plans/WEBINAR_SALES.md` §24.13).** No technical acceptance item is left. **Its P7 release
  requirements are NOT closed by this and stay open:** the room's exit from full screen checked on a
  physical phone; every published page with a registration form re-rendered at release and its script
  verified against the deployed replies (§24.9); **mandatory registration abuse protection** (enumeration,
  seat exhaustion, repeated confirmation emails, request volume), proposed to the author before it is
  built (§24.10). The reminder fixture `ev_P4mailDev1` is still not to be touched.
- **D1–D11 decided by the author 2026-12-19 (§25.21):** all accepted except D7, which needed a
  correction. **D7, Unpublish protection, is BUILT LOCALLY, not deployed:** a refused Unpublish now leaves
  the page and the webinar as they were (the server is asked before the page is touched; a failure
  half-way puts the page back). Dashboard only, accepted by the author as an INTERIM solution for DEV.
- **MANDATORY P7 PRODUCTION RELEASE REQUIREMENT (author, 2026-12-19): server-side Unpublish protection.**
  Not optional, not built, not to be started before P7. It must protect against: (1) unpublishing through
  the Landing Pages editor; (2) direct API calls; (3) browser closure or network failure during the
  operation; (4) concurrent registrations between validation and the state changes; (5) inconsistent page
  and event states. Known going in: the pages function has no access to registrations (an environment
  variable and a policy statement), a shared screen gains a refusal, and (3)–(5) need the page and the
  event to change together or not at all. Bring the design to the author first.
- **The combined DEV deployment was authorized and DEPLOYED 2026-12-19 (§26.13):** the §25.14
  refinements, the pulsing dot, the Unpublish correction and P6. Measured +0 B / +0 resources (645,168 B,
  325 resources, NORMAL). Unpublish verified on a disposable fixture (deleted after); P6's figures match
  a recount on all three analytics sessions; readiness blocks nothing that worked. **P5 and P6 are NOT
  closed: the author's signed-in acceptance tests are outstanding.** Left on DEV: one cancelled
  mail-simulator registration from the deleted disposable fixture.
- **P6 refinement DEPLOYED to DEV 2026-12-20 (§26.15), +0 B / +0 resources, verified through the API;
  awaits the author's signed-in check of both screens, then Test 6 resumes.** Built as (§26.14): the same analytics in
  the Advanced Events editor (one shared panel above the sessions), a Total row with buyers counted as
  people, a "Net collected" tooltip, readable secondary text, and **earlier sessions**: a finished
  session's figures used to vanish from both screens about two days after it ended. No template change.
  A buyer is a REGISTRATION that bought: deduplicated within a registration, not across registrations.
- **✅ DONE for automated webinars 2026-12-20 (§26.25: author's browser Tests 9A-9D passed, DEV reconciled). Was 🔴 FOUND 2026-12-20 (§26.20): a cancelled session's registration link shows the NEXT session as
  "reserved". Page-script fallback; the server is right (no seat, access or record for the other session).
  Correction BUILT LOCALLY 2026-12-20 (§26.21: link bound to its session, cancelled panel, 60 s check,
  cancelled sessions not watched or left), NOT deployed. Six targeted corrections on top (§26.22: the next
  session and "unavailable" are the server's answers, no guessing from silence, a "Connecting…" screen
  instead of an empty room at the start, behavioural reminder test), also local. **DEPLOYED to DEV, app only,
  2026-12-20 (§26.23); the Disposable Webinar's page (only) re-rendered
  2026-12-20 (§26.24). Accepted and reconciled (§26.25). No longer blocks P6; the Masterclass's page keeps
  the old script until the P7 re-render step.** Needs an app deploy to DEV and then the
  author's separate go-ahead to re-render fixture pages. Blocks P6 acceptance.**
- **P6 walkthrough finding 2026-12-20 (§26.31): no "Back to overview" on steps 1–5.** Corrected and
  deployed to DEV (dashboard only): on every step of a created webinar; unsaved changes ask Save and
  return / Discard changes / Keep editing. **ACCEPTED by the author, signed in (§26.32).**
- **🔴 P5 BLOCKER 2026-12-20 (§26.29): "+ New Site" in the wizard is refused by the 3-Sites-per-mode
  limit on DEV (TEST 3 of 3, every Site holds fixtures).** Refusal verified; SUCCESSFUL inline creation
  and automatic association still unverified. **APPLIED 2026-12-20 (§26.30): `sites: 4` on the DEV
  tenant profile. ⚠️ ROLLBACK OWED, only on the author's explicit authorization: delete the disposable
  webinar, archive or delete the disposable Site, remove `sites` only if still 4, verify 3 restored.**
- **🔴 REPORTED TO THE AUTHOR 2026-12-20, not corrected: a review of how the media service identifies its
  callers.** Detail deliberately not recorded here. Production-serving; independent of video; needs its own
  authorized correction ahead of the video primitive (`plans/VIDEO_TRANSCODE.md` §3.7, requirement O1).
- **🟡 DEPLOYED TO DEV DASHBOARD 2026-12-20 (§26.33, §26.34, §26.36; commit `876eee01`): webinar cover image
  re-crop**, corrected in the shared `ImageUploadField`. Awaits the author's signed-in check. Follow-ups,
  separate: the product wizard / `MediaListField` open the cropper themselves and still use their own gate;
  15 s proxy timeout vs 12-15 s crops; small originals are enlarged to 1600.
- **🟡 ON DEV 2026-12-20 (§26.35 to §26.37; commit `59400fbd`): automated webinar playback kept in step with
  the session after buffering.** App deployed to DEV (+0 B, +0 resources), Disposable Webinar page
  re-rendered, two Chrome sessions run: recovery, bounded corrections, hidden tab, late join and session
  end observed. NOT observed: offer alignment and replay (the fixture has neither), and a stall while the
  tab is hidden. Six simulator registrations left on the Disposable Webinar for the cleanup accounting.
  - 2026-12-20 evening (§26.38): offer alignment, late join, expiry, price lock, session end and replay
    verified in Chrome on a separate disposable fixture (`ev_DISPofferDev1`); no payment made, so purchase
    attribution and fulfillment are NOT verified. Open for the author: a viewer who reloads after the
    late-join limit gets the ended panel and the replay button while the session is still running.
  - ✅ ACCEPTED ON DEV 2026-12-20 by the author (§26.39 built, §26.40 verified in Chrome, §26.41 accepted; NOT production): admission recorded on the registration; an admitted
    viewer reloads for as long as the session runs; one never admitted gets ENTRY CLOSED with no recording,
    offer or early replay. Waits for: DEV deploy authorization, re-render of the two disposable fixtures only,
    and before production an inventory of published webinar pages with a controlled re-render (backend
    first, outside any running session).
  - FOUND 2026-12-20 (§26.40), older than admission, not fixed: a tab left open past the session's end is
    counted as replay opened and replay watched. Belongs with the attendance analytics proposal.
  - KNOWN LIMITATION, deferred by the author 2026-12-20 (§26.41): a waiting-room tab that slept through the
    cut-off finds entry closed. The waiting-room record was investigated and NOT adopted; revisit only on
    customer feedback.
  - TO VERIFY: a completed purchase from the webinar offer (the author's test payment), and the replay
    closing (first at 8:14:00 PM MST, 21 Dec 2026). Fixtures are kept until then.
- **🟠 FOUND 2026-12-20 (§26.37), not corrected: `watched_seconds` is time in the room, not time played.**
  It includes buffering (1,121 recorded where 781 s played). The room already sends seconds actually
  played; the server keeps it only for the attended threshold. An analytics decision (§26.27).
- **📋 PLANNED 2026-12-20, separate project after P5/P6: the shared video primitive**
  (`plans/VIDEO_TRANSCODE.md`): ownership as its foundation (§3.7), its six decisions MADE by the author 2026-12-20 (§8: DEV media instance first, source-aware profiles with a 1080 High detail profile, video originals to infrequent access after 30 days, adopt on demand, protected playback before any paid recording or course, uploads above 5 GiB deferred), a one-time copy of the 111 assets DEV references in place of a permanent production fallback (§9.3; planning only, nothing created), and
  an independent DEV instance of the media service investigated and found feasible (§9). Nothing created.
- **🟠 FOUND 2026-12-20 (§26.29), not corrected: the Site address check always says "use Copy to Live"**,
  whatever the mode and even when the address is another Site's in the same mode (`check_subdomain`).
- **🔨 BUILT LOCALLY, NOT DEPLOYED (2026-12-20; §26.42): webinar engagement analytics correction.** Playback
  measured per visit, the replay counted only when entered, two after-session stages, legacy/mixed/current
  labels. Needs the author's authorization for a DEV deploy and for each page re-render. The purchase
  engagement-context field is assessed, not built.
- **📐 APPROVED IN PRINCIPLE, NOT TO BE BUILT YET (author, 2026-12-20; §26.27): webinar analytics.**
  (1) Registration rate = registrations ÷ page visits, only with compatible event, mode, page and period
  scope; page visits clearly distinguished from unique visitors; no new tracking infrastructure.
  (2) Tax as its own figure: review the existing sales, refund, tax and net-revenue semantics first,
  then propose the presentation; reuse existing accounting data. Each needs a proposal before any build.
- **P7 SECURITY REVIEW, added by the author 2026-12-20 (§26.28): explicit SSRF verification of the
  recording check** (R9 was accepted for P5 on DEV records + tests; that does NOT replace this review):
  server-side CDN restrictions, URL parsing and canonicalization, redirect prevention, bounded request
  behaviour, independence from frontend validation. Judge whether the existing regression coverage
  addresses bypass scenarios BEFORE deciding on an additional controlled integration test.
- **P5/P6 REMAINING ACCEPTANCE (§26.27, §26.28; R9 and the h:m:s entry accepted):** fixed rail; Sunday-first weekdays; cover image crop;
  "+ New Site"; draft restoration; the deletion dialog; five management-screen actions; the three readiness lines; an ordinary-event smoke
  test; Masterclass under "Earlier sessions" from 21 Dec. Accepted already: pulsing dot, cancellation
  dialogs, the Masterclass journey.
- **🔎 OBSERVABILITY, for separate consideration (author, 2026-12-20; §26.25-7, §26.26): the DEV API has no
  access logging.** 10 client-error (4xx) responses in 430 requests could be counted but not attributed
  to a route or caller. Not an acceptance blocker. **Do not enable logging or change infrastructure
  without the author's decision** (it is a stage setting plus a log group: to be measured against the
  capacity budget if taken up).
- **RELEASE REQUIREMENT (author, 2026-12-20; §26.26): preserve the Masterclass (`ev_F624wNbmb1h`) and
  Disposable Webinar (`ev_sX4tdvEBs3n`) fixtures as acceptance evidence.**
- **🟠 DECISION for the author (§26.22-5): a LIVE-DELIVERY webinar can show the same wrong screen** (a
  cancelled session's link shows the next session). Not corrected: it needs the server to answer for
  live-delivery registrations, which is new scope. No seat, record or access is affected.
  **Author, 2026-12-20: to be corrected BEFORE production release, as a separate explicitly authorized
  correction after the automated-webinar acceptance tests, reusing the same cancellation panel and
  session-status contract. Do not start it without that authorization.**
- **P7 RELEASE STEP (from §26.21): every published webinar page must be RE-RENDERED after the app is
  deployed**, or its registrants keep the old room script (a cancelled session's link shows the next
  session). Part of the published-page update item above.
- **Test 7 ACCEPTED by the author 2026-12-20 (§26.19), signed in on DEV. Not separately captured: the
  inline error outlasting the toast; session-cancel and recount failure feedback are tests-only.**
- **Test 7 finding 2026-12-20 (§26.17): a refused Unpublish was said at the foot of the management screen,
  out of sight. Corrected (toast + the reason under the buttons; a failed session cancellation, which
  said nothing at all, fixed with it) and DEPLOYED to DEV, dashboard only (§26.18). The functional part of
  Test 7 passed signed in; the corrected on-screen feedback is the one thing left for the author to see.**
- **Test 6 ACCEPTED 2026-12-20 (§25.24): the author's signed-in result plus a clean read-only
  reconciliation (length 3,422 s; 26 Dec ends 10:17:02 PM MST; one calendar update, sequence 16, none on
  Cancel; no errors). Remaining P5 and P6 requirements are listed there.** Earlier: the correction was
  deployed to DEV, dashboard only (§25.23). Fixture `ev_P5rq8j8msy` is at 59:00 with 1 booked session and 1 registrant;
  nothing was changed by the first attempt. Built as (§25.22): every browser
  `confirm()` in the webinar screens replaced by the existing `ConfirmDialog` (recording length, cancel a
  session, delete an event or webinar); the length dialog shows both lengths and the server's counts; the
  wizard no longer moves to the next step until the save has succeeded. Dashboard only, no template
  change. Convention recorded in `CLAUDE.md` ("Dashboard dialogs") and enforced by
  `tests/test_dashboard_dialogs.py`.
- **P6 analytics refinement ACCEPTED by the author, signed in, 2026-12-20 (§26.16).** That is the
  refinement only: P6's remaining acceptance requirements are listed in §26.16 and P6 is not closed.
- **Native browser dialogs left outside the webinar work** (not in scope, listed in that test so they
  cannot multiply): the shipping-label confirmation in `Orders.vue`, the AI image picker's, and the public
  appointment page's (`runtime/manage_page.py`). Replace each when its screen is next changed.
- **For P7, a decision (D1):** the readiness policy for automated webinars newly configured by hand in
  the Events editor. Existing hand-made events stay exempt for backward compatibility.
- **Destructive acceptance tests (cancel, delete, unpublish with bookings) use separate disposable
  fixtures.** The three analytics fixtures are preserved whole.
- **P6 (management and analytics) AUTHORIZED 2026-12-17 for parallel LOCAL development; built and tested
  locally; NOT deployed (report `plans/WEBINAR_SALES.md` §26).** Waits for the author's authorization to
  deploy to DEV, a signed-in verification, and the author's choice for a room product with no file
  (§26.11). The three decisions of §26.8 were taken 2026-12-18 and built locally (§26.11): provisionally approved. No new infrastructure. P5 stays open; P4 is closed (§24.13).
- **P5 scheduled webinar acceptance test PASSED 2026-12-18 (4:00 PM MST session); read-only reconciliation
  clean (`plans/WEBINAR_SALES.md` §25.19): 2 registered, 2 attended, 1 room buyer, 1 room purchase, $2.00
  at the limited-time price; Stripe, orders, counters and a recount agree.** **Room digital fulfilment
  PASSED 2026-12-19 (§25.20: a room purchase delivered its PDF; entitlement reconciled) and ACCEPTED by the author.** Not closed.
  Remaining: the pulsing "In progress" dot (built locally 2026-12-19, needs an app deploy), the held §25.14 dashboard deploy and its checks, the author's closure. The 10 AM and
  4 PM sessions of 18 Dec and the 10:30 PM session of 19 Dec are P6 analytics fixtures: never alter them.
- **P5 (the Webinar Builder) AUTHORIZED by the author 2026-12-17, in parallel with P4's final gate; built
  and verified on DEV the same day; STOPPED at its acceptance gate (report `plans/WEBINAR_SALES.md` §25).**
  +2,689 B / +0 resources, NORMAL. Four defects found by the DEV run and corrected (§25.4). **The author's
  signed-in walkthrough found a blocking defect at step 1** (Continue refused for step 2's days of the
  week): corrected and deployed to DEV 2026-12-17, +0 B / +0 resources (§25.12). **Its second defect, on step 2** (the uploaded recording would not play; its length was not read): the shared recording card, `duration_seconds` behind one domain function and the recording readiness check built and deployed to DEV 2026-12-17, +0 B / +0 resources (§25.13, deviations R1–R10). Author's review 2026-12-17: R1/R2/R6/R7/R8/R10 accepted; recording attached to the author's draft; R4 (length-change confirmation in the builder) and R9 (reminder sweep fetched tenant-typed URLs: restricted to the CDN allowlist) corrected on DEV, +0 B / +0 resources (§25.13.1); **Step 2 PASSED authenticated DEV acceptance 2026-12-17.** R3 (h/m/s entry), R5 (neutral wording), Sunday-first weekdays and the fixed wizard header/footer are built and committed, **NOT deployed: the DEV deploy waits for the author's word** (§25.14). The deploy of `30fb8d5b` is HELD until the author finishes the walkthrough. Length-confirmation fixture `ev_P5rq8j8msy` "Recording Duration Confirmation (DEV TEST P5)" created and RETAINED: server enforcement, Builder decline/accept and the frozen-session safeguard verified on DEV (§25.15). **Before P5 closure: the author's signed-in check of the dashboard DIALOG on that fixture** (steps in §25.15 D). The walkthrough continues at step 3. **Awaiting the
  author:** a signed-in walkthrough on the DEV dashboard (§25.10) and decisions on deviations D1–D11
  (§25.5), of which D1 (hand-made events are not asked for readiness), D3 (publishing lives on the Review
  step until P6) and D7 (a published webinar's button text needs an unpublish) change what a tenant
  experiences. P6 is NOT authorized. Carried out of P5, not built:
  - **Extract the Offers editor's `buildOfferDocument`** into a shared composable, so the builder and the
    editor build offers with one function (§25.5-1). Today the builder's own function is held to the
    editor's schema only by the server's validator.
  - **A room Offer left behind** when the in-webinar offer is switched off after creation (§25.5, known
    limitations): delete it, or list it for the tenant.
  - **The three extraction non-identities** (§25.5): recording error not cleared by "Reload this event";
    schedule preview runs once on opening; refund override seeded on every product edit.
  - **`tests/fakes.py` keeps Python's own numbers; DynamoDB returns `Decimal`.** Defect §25.4-1 is the
    fifth of its kind. A fake that returns numbers as the table does would have caught it.
- **P3A (mode isolation foundation) CLOSED by the author 2026-12-16 (§22.14).** **P3B CLOSED by the author
  2026-12-17 (§23.26); P3 is CLOSED.** No further P3B development, refactoring or cleanup is authorized.
  **P4 (the whole journey) AUTHORIZED 2026-12-17; built and verified on DEV the same day (report §24):
  eight hand-over defects corrected, four scripted journeys run on desktop and phone, +0 B / +0 resources.
  The author's four test payments are read back (every order carries the right source) and the three
  decisions are taken (§24.8). Final corrections on DEV 2026-12-17: checkout prefilled with the
  registrant's address; full screen left once when the room offer appears; a duplicate registration is
  answered "Check your inbox" with no id or credential; the confirmation after paying follows the
  session's state. +0 B / +0 resources. Final decisions and acceptance checks 2026-12-17 (§24.9): the
  page-script parse test covers every generated page script; the recording follows the registrant's own
  session when hand-added sessions overlap (a genuine defect, corrected); receipts and the webinar mails
  confirmed in the author's inbox; 11,599 passed, +0 B / +0 resources. Enumeration decided 2026-12-17 (§24.10): Option A, the distinguishable replies are a documented privacy
  limitation. **P4 product code is FROZEN.** The author's image walkthrough (9 of 10 steps) reported two
  defects; both traced and reported in §24.11 with no product-code change: the card thumbnails went because
  the test fixture's landing product had been created without its image (restored from the source
  documents), and the stale custom image was a page loaded about four seconds before its new render
  existed (publishing is asynchronous). Six mode transitions pass on DEV with fresh registrations; 17 new
  tests; 11,616 passed; +0 B / +0 resources. The author accepted that work, three signed-in visual checks
  passed (both card thumbnails restored; the public offer shows the product image), and **the
  after-registration offer image feature is formally ACCEPTED and complete (§24.12, 2026-12-17). Still
  open: nothing of mine. The 24-hour reminder arrived Fri 18 Dec 11:09 AM PST and was checked (§24.10).** P4 is conditionally accepted and awaits the
  author's explicit closure.** P5 needs explicit
  authorization.
  Added during P4 at the author's request (§24.7): an optional image on the after-registration offer
  (`offer.presentation.post_registration`: none / product / custom), verified on DEV, +0 B / +0 resources;
  specified for the P5 builder's step 4.
- **Backlog from P4 (§24.8): consistent registration experiences across event types.** A live
  (meeting-link) event keeps the old message after registering ("Thanks! We'll be in touch shortly.") and
  the old decline path, while a recorded webinar goes on to its room. The author accepted the existing
  behaviour for P4 (2026-12-17); no implementation is authorized. Also for a release: published pages
  need a re-render to pick up the P4 page script (§24.8-6).
- **Mandatory production release step (§24.9):** re-render every published page with a registration form,
  and verify each page's script against the deployed replies (new registration, duplicate, purchase
  return).
- **Carried into P7 (§24.9):** full-screen exit on a physical phone when the room offer appears.
- **P7 security review, added 2026-12-17 (§25.14): media ownership.** The image service records no owner
  with an upload and an event accepts any address as its recording: review media ownership and cross-tenant
  media association, replacement and deletion. Not to be redesigned within P5.
- **Mandatory P7 requirement (§24.10): registration abuse protection.** Investigate, propose to the author
  for approval during P7, then implement before production release: enumeration, artificial seat
  exhaustion, repeated confirmation emails, excessive request volume. Reuse existing primitives where
  practical (honeypot and payload limits on the route; the API throttle used for abuse reports). Rate
  limiting does not eliminate enumeration and must not be described as doing so.
- **Backlog from P4 (§24.10), nothing authorized:**
  - **Publishing completion feedback (platform-wide; deferred by the author 2026-12-17, §24.12; not
    part of P4).** Today publishing gives no signal that the new page is live: a page opened within a
    few seconds of publishing is the previous render (§24.11; measured 1.8 to 5.1 s on DEV). Required:
    - actual completion feedback: "published" is reported when the new file is being served, not when
      the request was accepted;
    - revision-aware success confirmation: success is confirmed for the revision that was asked for,
      never for an earlier render still being served;
    - visible failure handling: a render that fails or never finishes is shown to the tenant;
    - a "View published page" action after, and only after, confirmed completion.
    - *Also seen 2026-12-21 (§26.79, §26.80):* a multi-step save re-renders the stored preview more than
      once, and for a few seconds it is a step behind (the previous cover, five seconds before the final
      render). Nothing tells the tenant a render is still in progress. Same gap, same improvement.
    The fixed ten-second wait in the P4 walkthrough is a test procedure, not the solution.
  - The Offers editor re-derives an offer's hero image from its first landing item on every save, so a
    stored hero with no product image behind it is removed (§24.11). The author RETAINED this rule
    (§24.12); recorded as known behaviour, no change wanted.
  - P4 DEV fixture sets none/post/room/both/mail/mailb carry a hero with no product image behind it
    (§24.12): saving one in the Offers editor removes its thumbnail. Left unchanged as evidence; do not
    use them to check thumbnails or images.
  - Sessions added by hand are not checked for overlapping another session of the same event (recurring
    schedules are).
  - The cancellation email suggests the event's next session even when the person is already registered
    for it.
  - The next-session announcement email has no link to the landing page.
- **Operator notification when checkout-expiry retries are exhausted: Option A approved, built and
  verified on DEV 2026-12-17 (§23.20); delivered to the author's inbox (§23.23).**
- **P7 (production readiness), added 2026-12-17:** verify on a real account a payment completing during
  a cancellation; investigate recovering a checkout Stripe created that the platform never recorded,
  using existing Stripe idempotency keys, session metadata and the reconciliation primitives.
- **Backlog, minor (P3B §23.8-7 to -10), kept:** a duplicate registration's reply carries an id and token
  that open nothing (by design); a dense schedule makes a large page (about 70 KB for hourly sessions);
  the reconciliation does not search for stale markers; a manual event's overlap is not re-checked when
  the recording length changes.
- **SNS delivery VERIFIED 2026-12-17:** both emails arrived (§23.22, §23.23).
- **Walkthrough PERFORMED by the author 2026-12-17 (§23.24); final acceptance report §23.25. ** Step 7, missed in the first pass, was done the same day: all nine steps matched.
- **Production-readiness, added by P3B (§23.17):** re-rendering every event page is an explicit release
  step, verified by each page stating its mode and existing registration links still opening their room;
  live-mode reminder delivery observed; the sweep's Stripe grants deploy with the release; a payment
  completing during a cancellation observed once on a real account; the production reconciliation needs
  its own authorization and its dry-run report first. Seat counts on the page may lag one sweep: ACCEPTED.
- **Mandatory in P3B (author, 2026-12-16):** the thirteen items of §22.14, including per-mode reminder
  delivery observed on DEV, mode-specific seat counts on the public page and the dashboard, the
  next-session fallback, and proof that the two historical live-recorded DEV registrations (§22.11) cannot
  authorize anything across modes.
- **Production-readiness, added at P3A closure:** a valid live-mode registration verified end to end.
- **INVESTIGATE, not a confirmed regression (found 2026-12-16):** on DEV the Site home addresses
  `quill-test-test-test.jbay.be/` and `quill.jbay.be/` answer 404 (a third, `delight-finds.jbay.be/`,
  answers 200). No before-state exists; P3A writes no Site. No repair is authorized yet.
- **Production-readiness:** an actual Stripe refund verified on a real account; every P1 condition (§18.13).
- **DEV test resources** of P1 and P2 (§19.6, §20.8) are kept; removing them needs authorization.

## 🔎 BACKLOG — update a published page without taking it offline, platform-wide (author, 2026-12-19; NOT to build now)

From `plans/WEBINAR_SALES.md` §25.21 (D7). Today a published page cannot be modified: the tenant
unpublishes, edits and publishes again, and while it is a draft its address serves nothing. For a webinar
that is every registrant's room link; for any page it is customers arriving at a dead address. With
people booked a webinar cannot be unpublished at all, so its button text cannot be changed until the
sessions are over.

- **Wanted:** a tenant makes supported content changes to a published page without interrupting existing
  customer access. The published artifact stays served until the new render replaces it.
- **To design, not assumed:** which changes are "supported" (copy and images are different from an
  offer's price, a session's terms or a page's address); whether edits are staged as a draft revision
  beside the published one; what a booked session's frozen terms forbid; test/live isolation of the two
  revisions.
- Platform-level, not a webinar feature: every page type has the same need. Not authorized.

## 🟠 OPEN — Leads screen: the count and the session filter, as reached from "View registrants" (author, 2026-12-20)

Raised by the author in the signed-in P6 walkthrough. **Its own item: not part of P6's acceptance and not
the Leads redesign below.** Nothing investigated on screen and nothing built; **the author's exact
observation is still to be written down here** (which count, on which session, against what).

What the code does today, as a starting point and not a diagnosis:

- "View registrants" opens the Leads screen with its session filter set to that event and session.
- The filter's choices are built from the leads the screen has loaded, and the list is filtered in the
  browser by event and session id only.
- It does not look at a registration's state, so a registration that no longer holds a seat (cancelled
  session, unregistered) can be listed where the session's "registered" figure does not count it.
- The session's figure is the server's seat count; the Leads list is a list of lead documents. They are
  two different things and nothing reconciles them on that screen.

Preserve the analytics fixtures when this is looked at.

## 💭 FUTURE — Leads screen redesign (author, 2026-12-20; see also "modify the Leads screen", 2026-09-04)

The author wants the Leads UI redesigned. It is a platform item, wider than webinars, and is kept apart
from the count/filter issue above so that fixing one does not wait on the other. The 2026-09-04 entry
further down this file lists what was already visible then (no source shown on a lead, the card title,
no search, status filter only). To be specified by the author. Not authorized.

## 🟠 FOUND 2026-12-20 — Events list: a failed DELETE is said at the head of the list, possibly off-screen

From `plans/WEBINAR_SALES.md` §26.17, the review that followed the Unpublish feedback defect. Not changed.

- **Events list, Delete (a webinar or any event).** The error ("Could not delete the webinar.", or the
  partial "deleted, but … could not be removed") is written at the head of the Events list
  (`Events.vue`, `store.error`). Pressed from a row far down a long list, the head is off-screen and the
  button appears to do nothing: the same defect as the refused Unpublish. The list is shared with every
  non-webinar event, which is why it was left. The fix is the one used there: the existing toast, and
  the reason on the row.
- **Advanced Events editor, Save.** Its error is beside the Save button, so it is seen; but it sits
  beneath the sessions list and the performance panel, and the form is longer since §26.14. Worth
  looking at together with the above.

Not built, not authorized.

## 🟠 FOUND 2026-12-20 — a finished session's END TIME is shown from the event's current length

From `plans/WEBINAR_SALES.md` §25.24. The sessions list (both screens, and "Earlier sessions") computes
each session's end as its start plus the event's length **now**. After a recording-length change, a
session that already ran is listed with the new end time, although it ran and is frozen at the old one
(DEV: the 17 December session of `ev_P5rq8j8msy` reads 10:17:02 PM; it ended 10:19:00 PM). Display only:
bookings, reminders, calendar entries and the frozen terms are right. The fix is to read a frozen
session's length from its own terms. Not built, not authorized.

## 🔎 BACKLOG — paging and date-range filtering for a webinar's earlier sessions (author, 2026-12-20; NOT to build now)

From `plans/WEBINAR_SALES.md` §26.14. The sessions answer lists the 100 most recent earlier sessions and
says how many older ones are left out. **The limit is on that list only:** nothing is deleted, and the
webinar's performance, sales totals and buyers are computed from every session record, listed or not. A
webinar running several sessions a day passes 100 in weeks. Wanted: pages through the earlier sessions,
and/or a date range, on both the management screen and the Advanced editor. Not authorized.

## 🟠 PRODUCTION-RELEASE GATE — cropping an ordinary photograph failed with "Failed to fetch": CLOSED FOR DEV 2026-12-21, not yet in production (platform-wide, NOT a webinar criterion)

**Status (author, 2026-12-21, plans/WEBINAR_SALES.md §26.80).** Closed for DEV: corrected in the upload
proxy (commit `602d44cc`), and the 4000 × 3000 photograph cropped at 4:3, 16:9 and 1:1 in 1.2 to 1.5 s
where it took 15 to 21 s. **The production-release gate stays** until a production deployment and its
verification are separately authorized and completed. What follows is the defect as found.

Recorded on the author's decision (plans/WEBINAR_SALES.md §26.69, §26.70). A 4000 × 3000, 3.2 MB JPEG is a
normal customer photograph. Large-image cropping reliability is NOT accepted and gates the production
release. The image service's Step 1 signing gate stays closed and this afternoon's crops stay valid within
what they tested. Correction proposed in §26.70; nothing built.

- **What happens.** The upload proxy (`handlers/upload.py`) waits 15 seconds for the image service. A crop
  of a detailed photograph takes 15 to 21 seconds, almost all of it one of three output formats. The proxy
  gives up, does not catch the timeout, and the browser is shown "Failed to fetch". The crop is made anyway
  and nothing tells the tenant.
- **Who it reaches.** Every screen that crops: products, services, offers, landing page heroes, the store
  avatar, the social composer and the webinar builder.
- **Left behind.** Each failed attempt leaves a derivative set nobody references.

## 🔎 BACKLOG — image service: a crop during processing is 404 "Original not found" (found 2026-12-21)

`plans/WEBINAR_SALES.md` §26.82 C and §26.86. The processor's in-progress record omits `baseKey` and the
bucket, and the crop endpoint reads the newest record. Correct it in the image service when that is next
opened: carry the location on the in-progress record, or read the newest record that has one. The
dashboard works round it by asking for `complete` before a crop (built locally 2026-12-21, not deployed).
Also there: a failed image's status is "error", while the dashboard's upload polling looks for "failed".
Not to be built now; the image service is frozen.

## 🔎 BACKLOG — the gateway's own 5xx answers carry no CORS headers (author, 2026-12-21; platform-wide)

Recorded on the author's decision (plans/WEBINAR_SALES.md §26.70 B, §26.71). Separate from the crop
correction. Not to be built now.

- **Today.** When a function crashes or runs out of time, API Gateway answers 502 or 504 itself, and that
  answer has no `Access-Control-Allow-Origin`. The browser refuses to show it to the dashboard, which can
  only report "Failed to fetch": no status, no message, nothing to tell a crash from a lost connection.
  The gateway's 401 and 403 answers already carry the headers (`template.yaml`, `GatewayResponses`).
- **The improvement.** The same headers on `DEFAULT_5XX`. Every route would then show the dashboard a real
  status. A template change of a few hundred bytes and no resources; measure with
  `scripts/capacity_report.py --local` before building.
- **Not a substitute** for a handler catching what it can answer better itself.

## 🔎 BACKLOG — the date band should follow the CHOSEN session's time zone (author, 2026-12-21; shared renderer, NOT P5)

Recorded on the author's decision (plans/WEBINAR_SALES.md §26.66, §26.67). Accepted as non-blocking because
the moment shown is always right. Not to be built now.

- **Today.** A date band that announces the event's session prints every session in ONE zone: its own
  stored zone if the tenant chose one, otherwise the zone of the session it opened on
  (`runtime/html.py`, `render_event_date` and `_event_date_follow_attrs`). When a visitor chooses another
  session whose zone is different, the band shows that session's moment in the first session's zone, while
  the registration form's own line for it is in the session's zone. Same moment, two zone names.
- **When it shows.** Only while sessions in two zones are open together: after a schedule's zone is
  changed while earlier sessions are still booked in the old one.
- **The improvement.** With no explicit tenant zone on the band, each session is announced in its own
  zone, in the words the form uses. A zone the tenant chose stays an override for every session.

## 🔎 BACKLOG — edit and republish published content without unpublishing it (author, 2026-12-21; platform-wide, NOT P5)

Recorded on the author's decision (plans/WEBINAR_SALES.md §26.64, §26.65). Related: "update a published page
without taking it offline" below, which this extends.

- **Today.** A published page takes a change of status and nothing else (`handlers/pages.py`). The Webinar
  Builder therefore refuses, before writing anything, a save that must reach a published page: the button
  label, the after-registration element, and since §26.64 the cover, title, description and (while the page
  still stores its own copy) the time zone. The way on is Unpublish, save, Publish.
- **Why that is not enough.** Unpublish is refused while people are booked on a session that has not
  finished, and a recurring webinar can have booked sessions continuously. For such a webinar unpublishing
  is impractical or impossible without cancelling registrations, so a typo in its description cannot be
  corrected.
- **What the improvement must distinguish.** Presentation-only changes (wording, pictures, page
  description, styling) from changes that affect what a registrant was promised: registration commitments,
  schedules, recordings, pricing and a session's frozen terms. The first kind should be editable and
  republished in place. The second kind keeps its protections.
- **Constraints.** Do not weaken the existing Unpublish protections. Not to be built under P5.

## 🟠 RISK — the page endpoint has no revision check: two editors can overwrite each other (found 2026-12-21; platform-wide)

Recorded on the author's decision (plans/WEBINAR_SALES.md §26.64). P5 is not to be expanded to correct it.

- **What happens.** `POST /pages` writes the document it is given. Nothing compares a revision or a
  modified time, so the last save wins whole. The Landing Pages editor, the Webinar Builder and any other
  writer of a page can each overwrite what another saved after they read it. Events have this protection
  (a save is conditional on the revision the tab holds); pages do not.
- **How exposed the Webinar Builder is.** It reads the page and writes it inside one step, so its window
  is one request wide, and it merges onto what it just read. The page editor holds a page open for as long
  as the tenant edits it, which is the wide window.
- **To consider.** The conditional save events already use, and what the editor shows a tenant whose page
  changed underneath them.

## 🔎 BACKLOG — a cropped image is shared without its size tags (found 2026-12-21; platform-wide, NOT P5)

Recorded on the author's decision (plans/WEBINAR_SALES.md §26.62). Not a webinar matter and not to be built
under P5.

- **What happens.** The dashboard records an upload's dimensions under the upload's own address, and on save
  keeps only the entries that match an image the document still holds (`utils/imageDims.js`,
  `imageDimsForUrls`). A cropped image has an address of its own (`custom_<w>x<h>_<hash>`), which matches no
  entry, so a product whose picture is a crop is saved with no `image_dims` for it.
- **What still works.** The renderer reads a crop's size from its address (`crop_url_dims`), so the `<img>`
  on the page carries `width` and `height`.
- **The gap.** The social image's size tags (`og:image:width` / `og:image:height`) are read from the stored
  entry only, so a cropped image is shared without them.
- **To consider.** Let the social tags fall back to the crop's address as the `<img>` does, or record the
  crop's dimensions when a crop is applied. Either way, one answer for every document type that carries
  `image_dims` (product, offer, page, service).

## 🟠 FOUND 2026-12-21 — the two phone-collection settings are saved and ignored at Checkout

A functional defect of its own, found while reading back three test payments. NOT a webinar acceptance
criterion, and not to be built yet (author, 2026-12-21).

- **What happens.** The tenant's Configuration checkbox (`checkout.phone_number_collection.enabled`) and the
  Offer's inherit / enabled / disabled select (`checkout.phone_number_collection`) are validated
  (`domain/documents.py`) and stored, and nothing reads either when a Checkout Session is built. The one
  line that turns collection on (`handlers/checkout.py`, inside the shipping-address block) depends only on
  whether a parcel ships. A tenant who ticks the box gets no phone field; one who unticks it still gets one
  on a physical order.
- **Observed.** Three paid digital test checkouts on DEV all show `enabled: false` in Stripe and returned no
  phone. On DEV, every stored order with a phone also has a shipping address.
- **What already works and should be reused:** the webhook's extraction of `customer_details.phone`, the
  order's `customer.phone`, the phone lookup key, and the customer record's merge (a later non-empty number
  replaces the earlier one, an empty one leaves it).

**The correction should consider:**

- resolving the tenant default and the Offer-level override into one answer;
- preserving today's shipping-related collection (a carrier may need the number, whatever the setting says);
- reusing the webhook extraction, order storage, phone lookup and customer merge above, not rebuilding them;
- compatibility across ordinary purchases, digital products, bookings, subscriptions, webinar purchases and
  funnel checkouts (the booking checkout and the registrant checkout build their own payloads; an upsell
  makes no Checkout and copies the original session's phone);
- keeping phone collection separate from transactional and marketing SMS consent: collecting a number is
  not consent to text it;
- verifying customer-record persistence against actual stored data. The merge rule was read in code only;
  the customers table was not read.

Related: Stripe's hosted Checkout has no optional mode for this field, so "enabled" means required. A phone
entered for Stripe Link did not reach `customer_details.phone` on the three payments observed.

## 🔎 BACKLOG — theme accessibility: text contrast across the 16 presets (author, 2026-12-22; platform-wide, NOT to build now)

`plans/WEBINAR_SALES.md` §26.113 and §26.114. Found while measuring the link card's note against its card.
Nothing here is built. WCAG AA: 4.5:1 for ordinary text, 3:1 for large text (24px, or 18.66px bold).
Measured from the resolved tokens of every preset (`theme_tokens`), each text token against the ground
it is painted on, inherited tokens included. A tenant's own colours are the tenant's and stay untouched.

**1. instagram-gradient: `muted` `#8e8e8e` to `#737373`. APPROVED by the author, not yet built.**

- Now 3.28:1 on its white cards and 3.14:1 on its page ground (`#fafafa`). After: 4.74:1 and 4.54:1.
- Ten tokens default to `muted` and this preset overrides none (brand label, subheadline, content text,
  FAQ text, refund text, legal text, legal link, price description, struck price, muted text on a card),
  so one value corrects all of them: about 115 style rules, every secondary line of text on the page.
- The dashboard's swatch changes with it (`--preview-muted` in `dashboard/src/styles.css`).
- A neutral grey, one step darker. The preset's pink and purple accents, gradient button and near-black
  text do not change.

**2. professional-gray: `muted` `#6c757d` is 4.45:1 on its page ground (`#f8f9fa`); 4.69:1 on its cards.**

- Smallest change that passes: `#6a737b` (4.58:1 on the page, 4.83:1 on cards), two steps darker in each
  channel. `#69727a` (4.65:1) leaves a little more margin. Proposed: `#6a737b`.
- Six tokens follow it on the page ground: subheadline, brand label, content text, legal text, legal link.
- Its swatch in the dashboard changes with it, if it has one.

**3. royal-velvet: `muted` `#b3a8cc` is right for its dark page (9:1) and 2.24:1 on its white cards.**

- Do NOT change `muted`: it is correct where the page is the ground. The preset already has the right
  ink for cards, `card_muted` `#574e6b` (7.76:1), and in every other preset `card_muted` is the same
  colour as `muted`. So the correction is in the CONSUMERS: a rule that paints muted text on a card
  ground should ask for `--sl-card-muted`. No other preset moves.
- Certain, by name (the rule's own block is painted with a card ground): `.sl-testimonial figcaption`,
  `.sl-extras-selected-label`, `.sl-tip-jar-btn.is-unlinked`, `.sl-minicart-line-qty`,
  `.sl-minicart-remove`.
- To be settled in a browser, not by name: 46 more rules use `--sl-muted` for text and may sit inside a
  card drawn by another block (price labels, the extras step, the webinar room, shipping notes, reviews).
  The build should measure each one's actual ground in a rendered page and move only those on a card.
- The link card's note had the same fault through `--sl-legal-link` and was corrected on its own
  (§26.113).

**4. Other pairs under 4.5:1, from the same sweep. Reported, no correction proposed yet.**

- Brand-coloured HEADLINES, which are large text and pass 3:1: rose-minimalist 3.29:1, coral-sunrise
  3.35:1 to 3.46:1, clean-slate 3.91:1 to 4.1:1.
- Brand-coloured PRICE AMOUNTS (18px, weight 900, just under "large"): coral-sunrise 2.64:1 and
  clean-slate 2.77:1 fail 3:1 as well; rose-minimalist 3.32:1, cyber-pulse 3.58:1, fire-sale 3.96:1,
  youtube-red 4.0:1, trust-blue 4.31:1, instagram-gradient 4.34:1.
- These are the presets' identity colours, so each needs the author's eye rather than a formula.

**5. Not measured.** Text over gradients and translucent grounds (chips, badges, the CTA), text over
pictures, section-level theme overrides, and any colour a tenant has set.

**When built:** one test that measures every preset's text tokens against their grounds, so the next
preset is caught; the swatches equal to the presets; other presets byte-identical. Renderer and dashboard;
+0 CloudFormation. Pages change when next rendered; no stored document changes; no bulk re-render.

## 🔎 BACKLOG — copy-to-mode could carry services (author, 2026-12-23; FUTURE ENHANCEMENT, not built, not scheduled)

Recorded as a separate enhancement. Nothing here is approved to build.

- **What exists.** Copy to Test / Copy to Live (`dashboard/src/composables/environmentCopy.js`) carries a
  page, its offers and their products. It does not carry services. An offer that references a service is
  now REFUSED before anything is written, with "Unable to copy this offer" and "No products, services or
  offers have been copied" (`copyRefusal`; `plans/WEBINAR_SALES.md` §26.118, §26.119). Before that it was
  copied pointing at services the target mode did not have.
- **Why services were left out.** A service is not only a price: it carries availability, booking rules,
  fulfillers and a calendar connection, which the target mode must own. Those are per mode.
- **What supporting it would have to decide.** Which of those travel (prices and description, probably)
  and which must be set up in the target (calendar connection, fulfillers, availability); what a copied
  service does when the target mode has no calendar connected; whether an existing service of the same id
  in the target is overwritten; whether bookings can be taken before the target's setup is finished.
- **When built.** `copyRefusal` then refuses only what still cannot be carried, the server's validator
  needs no change (it already requires the service to exist in the mode being written), and the shared
  cases in `tests/fixtures/offer_compatibility_cases.json` (`copy_to_mode`) change with it.

## 🐞 KNOWN, NOT CORRECTED — the Sites screen reports two errors when it starts (found 2026-12-23; author: keep documented, do not correct in the offer-rules deployment)

Found when `Sites.vue` was mounted alone in a browser for the first time (`plans/WEBINAR_SALES.md`
§26.119, §26.120). Present before and after the offer-rules change; nothing here is approved to build.

- **`providerDetected`.** The watcher on the edited Site's custom domain runs at once
  (`{ immediate: true }`, `Sites.vue` about line 1730) and sets `providerDetected.value`, which is
  declared about 25 lines further down (about line 1755). Used before its declaration.
- **`managedRestoreTo`.** `loadManagedDns` (about line 1467) clears `managedRestoreTo.value`, which is
  declared at about line 1656. When the loader runs during start-up, the variable does not exist yet.
- **What the tenant sees.** Not established. The screen mounts and the walks made on it pass; whether the
  provider picker's first detection or the first managed-DNS load is lost has not been tested on DEV.
- **The likely correction.** Move the two declarations above their first use. Small, but it is the
  custom-domain and managed-DNS path, so it needs its own test and its own approval.
- **How it is held meanwhile.** `tests/test_offer_rules_on_the_screens.py` names these two errors and
  fails on any other, so a third cannot arrive unnoticed.

## ✅ Offers: the unused-product warning follows the product's role — ACCEPTED ON DEV 2026-12-25 (Test 1E); NOT in production

`plans/WEBINAR_SALES.md` §26.133 (cause and correction), §26.134 (DEV dashboard), §26.135 (closure).

- **Done on DEV.** The Offers item picker and its mixing rule (Tests 1D, 1E) and the corrected warning are
  accepted by the author signed in. Dashboard only; no backend change.
- **Still required: production deployment** of the dashboard, by the author's authorization, under the
  same production conditions as everything else here, the browser harness entry among them.
- **Not accepted by hand:** Save's refusals, the server's offer validator and checkout of an After
  registering product rest on automated tests. The unpriced-service and copy-to-mode refusals cannot be
  shown on DEV until a service fixture exists; creating one needs the author's authorization.

## ✅ Correction D: a page's server-owned fields — ACCEPTED ON DEV 2026-12-25; NOT in production

`plans/WEBINAR_SALES.md` §26.127 (built), §26.130 (gate), §26.131 (DEV deployment and DynamoDB
verification), §26.132 (acceptance).

- **Done on DEV.** An ordinary page save takes `short_code`, `site_id` and `republish_requested_at` from
  the stored page and writes conditionally on them. Two consecutive clean full-suite runs; 16 of 16 through
  the deployed pages function; 19 of 19 against DEV DynamoDB.
- **Still required: production deployment**, by the author's authorization, with an audited changeset. It
  rests on the harness entry below being resolved or reviewed (a standing condition of production).
- **Rests on automated tests only:** the handler's three readings and its 409 answer under a real
  concurrent collision.
- **For the eventual authorized fixture cleanup (do not remove before then):** pages `page_CDverify01`
  (draft, TEST, Site link on the page alone: the Site does not list it) and `page_CDverifyTmp1` (draft,
  TEST); route record `ROUTE#0cl81VulmaW`; three stored previews under
  `preview/test/<tenant>/page_CDverify01` (the page, `__extras`, `__thank_you`). Evidence is kept
  privately with the DEV tooling.
- **Not part of it:** historical Site links are not repaired; Corrections B, C, E and F are not started.

## 🧱 DATA INTEGRITY — eight other writers put a whole page document back after reading it (author, 2026-12-23; recorded and assessed, NOT to build yet)

Correction D (`plans/WEBINAR_SALES.md` §26.127) made the ordinary page save take the server's fields from
the stored page and write conditionally. These writers were outside it. Each reads a page and puts the
whole document back, so a Site's `set_site_id` or a `request_republish` landing between its read and its
write is put back to the old value, silently. None of them takes a server-owned field from a browser.

| Writer | When it runs | Read-to-write window | Risk in production |
|---|---|---|---|
| `handlers/sites.py` `_republish_page` | a Site attaches or detaches a page | milliseconds, in the same request that just wrote the link | LOW for the link (it reads after the link is written); can write over an editor's save landing in the window |
| `handlers/collections.py` re-publish | a collection is edited; every page embedding it | milliseconds per page | LOW to MEDIUM: fans out over several pages at once |
| `handlers/experiments.py` `_rerender_variants` | an A/B test starts | milliseconds per variant | LOW: rare |
| `runtime/publishing.py` cascade | a parent page publishes; its draft members are published | milliseconds per member | LOW to MEDIUM: also changes status, on pages the tenant may have open |
| `handlers/page_publish.py` restore | a suspension is lifted; pages re-put to re-render | the length of the loop over the tenant's pages | MEDIUM: longest window, but an operator action |
| `handlers/ai_generate.py` `_rewrite` | AI rewrites an existing draft | milliseconds (read after generation) | LOW |
| `handlers/ai_generate.py` create, `handlers/tip_jar_provision.py` (2) | a NEW page | none: nothing is stored to lose | none for the race |
| `runtime/publishing.py` grid-to-collection migration | a one-off maintenance run | read of all pages, then writes | not a request path |

- **Likelihood today.** Site link changes are rare and manual, so a collision needs a Site save within
  milliseconds of one of the above on the same page. No instance is known. The cost when it happens is
  the one D closed: a page silently on the wrong Site, or on none, and from then the wrong shipping
  settings and sender identity.
- **Found beside it, a cause of missing links, not a race.** The tip jar provisioner attaches its page by
  writing the Site's route map directly and never writes the page's `site_id`. Every provisioned tip jar
  page therefore has no link from the day it is made. Consistent with the audit of §26.105; not repaired.
  Part of this workstream (author, 2026-12-24): the provisioner should set the link through the same
  operation a Site save uses. Existing tip jar pages are historical records and are not to be repaired
  without a reconciliation proposal.
- **Could the repository enforce it centrally? Yes, and it is the better shape.** A page-specific
  repository (today pages use the generic document repository) whose whole-document write ALWAYS carries
  the server-owned fields from the stored page and is conditional on them, with named operations for the
  legitimate server changes: `set_site_id` and `request_republish` (exist), and a new
  `request_render`-style touch to replace the five "re-put the page to make the stream fire" writers,
  which do not need to write the document at all. That would remove most of the table above rather than
  guard it. It touches every page writer and the publish stream's trigger, so it wants its own plan,
  tests and DEV verification. **Not started; needs the author's approval.**

## 🔐 SECURITY BACKLOG — the adult-content warning does not hold where the page's script does not run (author, 2026-12-23; recorded, NOT to build now)

- **What it is.** A link to an adult platform is an ordinary link that the page's script interrupts with
  the warning. Where the script does not run (JavaScript off, blocked, or failed) the link opens without
  the warning having been shown. This is how the warning was built (`plans/CREATOR_LINK_POLICY.md` §5d),
  not a regression.
- **Why it is recorded now.** The leaving-site confirmation was made to fail closed in the same condition
  (`plans/WEBINAR_SALES.md` §26.123, `CREATOR_LINK_POLICY.md` §4c). The adult warning was deliberately
  left out of that change, so the two questions now behave differently without a script.
- **What holds meanwhile.** `tests/test_outbound_links_in_a_browser.py` pins the present behaviour by
  name, so it cannot be mistaken for covered and cannot change unnoticed.
- **What a correction would have to decide.** Whether an adult link fails closed the same way (no address
  of its own, opened only by the script after Continue, with the same explanation), and what that does to
  the trusted adult hosts that today open directly once the warning is answered. Its own decision; do not
  fold it into another change.

## 🧰 TECH DEBT — the browser test harness sometimes fails to load a screen when several browsers run at once (found 2026-12-23; test infrastructure, not product)

- **What happens.** Under parallel execution (about one run in four with six browsers at once) a walk
  ends with "Failed to fetch dynamically imported module" or "Unable to preload CSS": the screen's own
  script or stylesheet never arrived, the screen never mounted, and no assertion was made. Not seen when
  the walks run one at a time. The cause is not established (the local dev server under load is the
  suspicion, not a finding).
- **What is done about it now.** `tests/picker_harness.py` runs such a walk once more (`NEVER_STARTED`).
- **The rule, decided by the author 2026-12-23.** The retry is accepted ONLY for a failure that prevents
  the screen from mounting. A walk that mounted and reported a result is never run again, and a failed
  behavioural assertion is never retried to obtain a pass. Do not widen `NEVER_STARTED` to anything a
  mounted screen can report.
- **What would retire the retry.** Serve the harness from a built bundle instead of the dev server, or
  cap the number of browsers started at once; then delete `NEVER_STARTED`.
- **Seen again 2026-12-23, in a second form the retry does not and must not cover**
  (`plans/WEBINAR_SALES.md` §26.122). In two of three consecutive full-suite runs,
  `tests/test_picker_dialog.py` failed in its parallel prewarm: once a walk timed out waiting for the
  page list, once a screen mounted WITHOUT its stylesheet and reported nothing wrong, so its cards were
  measured 22px tall and thirty layout assertions failed on the cached result. The same file passed
  alone (77 of 77), together with the new browser tests (114 of 114), in a 95-file slice, and in the
  third full run. Nothing was retried and the retry was not widened. Not established: why the stylesheet
  goes missing, and whether the two browser tests added that day, which run before it, make it likelier.
  A harness that checked its own stylesheet had applied before measuring would turn this from thirty
  false layout failures into one honest "never drawn"; that is a change to the retry's scope and needs
  the author's decision.
- **Investigated 2026-12-23 at the author's instruction: the new browser tests do not contribute**
  (`plans/WEBINAR_SALES.md` §26.123). `tests/test_picker_dialog.py` run ALONE, three times in a row, with
  no other test in the process and no browser left over from anything else (none was found running before
  or after): passed, passed, then 10 errors, "timed out waiting for the page in the list", in its own
  six-at-once prewarm. So the first form reproduces with none of the outbound-link tests present. Those
  tests start one browser at a time, wait for it and end it before the next test; they are never running
  beside the picker's. What was measured on the machine at the time: 8 cores, a load average near 100
  while six browsers ran, and other applications of the author's in use. Established: the failure belongs
  to the picker file's own parallel start. Still not established: why a walk starves, or why a stylesheet
  goes missing.
- **Three browsers at once instead of six (author's approval, 2026-12-23).** On a scratch copy, the picker
  file with three at once passed 5 of 5 runs and each took about 115 s against 132 to 143 s with six. Then
  three full-suite runs with six: failed, clean, failed, each failure the picker file's own prewarm.
  `prewarm` now starts three. No timeout, assertion, coverage, retry or failure report was changed, and
  `NEVER_STARTED` is as it was. This lowers how often a walk starves; it does not explain the starvation
  or the missing stylesheet, so the entry stays open.
- **A third form, with three at once: the browser itself hangs (2026-12-23, `plans/WEBINAR_SALES.md`
  §26.124).** Two full-suite runs on the tree with three at once: the first clean, the second with 10
  errors, all one class's shared setup in `tests/test_picker_dialog.py`. One headless Chrome (the Page
  picker's layout with one card at 390 x 844) never exited and was ended by the harness's existing
  240-second limit. Not a page reporting a timeout from inside a running browser, as before: the browser
  said nothing. The machine was not loaded at the time (load average about 4 to 7, against about 100 in
  the earlier failures), so this one is not explained by starvation.
- **The harness can leave a browser behind.** After that run one harness Chrome was found still running,
  idle, orphaned, about 75 minutes old: started during the scratch-copy experiment whose five runs all
  reported passing. It was stopped by hand. Whether a left-over browser bears on a later hang is not
  known. An earlier note in this entry that no browser is left over was true of the moments it was
  checked and is not true in general.
- **The hang's mechanism, established 2026-12-23 and corrected 2026-12-24 (`plans/WEBINAR_SALES.md`
  §26.128; commit `8d6409af`).** The harness waited on the browser's output pipes, not on the browser.
  Chrome starts its updater twenty seconds after it starts; the updater inherits the pipes and outlives
  the browser. A walk slowed past twenty seconds: the browser left at 21.5 s, the harness had its output
  at 46 s; with the output in files and the wait on the process, 21.5 s and the same report. The harness
  now does the second. The 240-second limit is unchanged, and a browser still running at it fails with
  what it had printed and said. Not shown: that the updater was behind every earlier 240-second failure.
  The updater was never observed inside a failing suite run.
- **A browser given its own profile folder prints its report and never leaves (found 2026-12-24).** Three
  of three, idle in its event loop with the report already written. The harness does not give it one.
  This is the only way a never-leaving browser has been reproduced; whether anything makes the ordinary
  walk do the same is not known.
- **"Timed out waiting" and "never mounted" are ONE cause, established 2026-12-24: the local server
  resets connections.** Captured with the browser's own network log: in every failed walk one request to
  the harness's server ended in `ERR_CONNECTION_RESET` at TCP connect, within 2 to 100 ms. Which request
  it is decides the form: a script, and the screen never mounts; a stylesheet, and it mounts unstyled
  (the 22px cards); the page list, and the walk "times out"; the frame itself, and there is no report.
  The server is Python's `ThreadingHTTPServer` with its default queue of 5 waiting connections, speaking
  HTTP/1.0 (a new connection per request), while each browser opens up to six at once. Six browsers,
  same machine, same walks: a queue of 1, 35 of 176 walks failed; the default 5, 3 of 484; a queue of
  128, 0 of 352 (at 3 in 484, none in 352 would happen by chance about one time in nine, so the 128 run
  supports the cause and does not prove the cure on its own). An earlier finding that the queue was
  "ruled out" was wrong: it read a kernel counter that reads zero for everything on this machine.
- **The 8-second wait is not 8 seconds.** `until()` counts the page's clock, which the harness runs as
  Chrome's virtual clock. Measured in the captured walk: the page list request was reset 7 ms after it
  was sent, and the 8,019 ms wait that followed took about 30 ms of real time. The clock did not outrun
  loading, as first supposed: nothing was loading. The wait cannot be a cause, and it gives a starved
  walk no real time either. A prototype on the scratch copy that drops the virtual clock (the harness
  talks to Chrome over its debugging pipe and waits in real time for the page's report, collecting
  console errors and failed requests) ran all 44 layout walks correctly, median 6.5 s under a load of 71.
  Not built in the repository; the behaviour walks were not tried on it.
- **The orphaned browser: not reproduced.** No walk in about 2,000 on the scratch copy left one. Ending a
  never-leaving browser, by signal or outright, left no process behind. Ending it outright does leave its
  profile folders in the temporary directory (asking it to leave does not), which the harness now does
  in that order. The one route found to an orphan is a test run that is itself stopped while a browser
  is running: nothing then ends the browser. Unproven that this is what happened.
- **The server's queue is now 128 (author's approval, commit `fc7bf36a`, 2026-12-24).** 0 of 704 walks
  failed in two six-browser stress runs; two consecutive clean full-suite runs followed
  (`plans/WEBINAR_SALES.md` §26.129, §26.130). The proposal below is therefore made.
- **An orphan examined at last (2026-12-25, §26.133).** After a run with 8 errors in one class's shared
  setup, a harness browser was found with no parent. One thread, stopped inside `fork`'s child handler
  waiting for a lock: a child Chrome's main process forked, which never became a helper. It keeps the
  parent's command line and the parent's output files; with the old harness those were the pipes it
  waited on. So the earlier orphans, and plausibly the 240-second waits, were this; and the browser can
  still stall. Not explained: why the fork deadlocks, or how often (seen once in several thousand walks
  since the corrections). Nothing in the harness was changed for it.
- **PROPOSED, not built (needs the author's approval):** give the harness's server a queue of 128
  (`request_queue_size`, one line in `tests/picker_harness.py`), in its own commit. It is not a timeout,
  a retry or a weaker assertion. If it holds, `NEVER_STARTED` has nothing left to catch and its retry can
  be retired, which is a separate decision. Replacing the virtual clock with the real-time wait is a
  larger change and a separate proposal.
- **Still a condition of production (author, 2026-12-23).** The hang's correction is in; the server
  queue is proposed, not made, so the suite can still fail as before. The author waived the two-clean-runs gate for one DEV deployment only (§26.124); the
  gate was not satisfied. No test was disabled, skipped, retried or weakened. This entry must be resolved,
  or explicitly reviewed by the author, before production approval. Not to be investigated further in
  the outbound-link workstream.

## 🔎 BACKLOG — the coupon picker could take the shared picker dialog's frame (author, 2026-12-22; POSSIBLE, not committed to)

Recorded so it is not lost, not because it is decided. Nothing here is approved to build.

- **What exists.** `dashboard/src/components/shared/PickerDialog.vue` is the one dialog for "choose from a
  grid of cards": backdrop, heading, search, one scrolling grid, footer, Escape, focus in and back, Tab
  kept inside. The page picker and the Offers item picker use it (`plans/WEBINAR_SALES.md` §26.115, §26.116).
- **What was left out, on purpose.** "Select Coupon for Offer" in `Offers.vue` still writes its own dialog
  (`.coupon-selector-*`, `.offer-product-selector-body`). It is not seen to squeeze its cards: they have a
  minimum height and the grid stops at 48rem. It was not measured in a browser.
- **What adopting it would mean.** The FRAME only. Its card is a different thing (text, a code pill, no
  picture) and would stay its own, passed in the default slot. It would gain the keyboard behaviour the
  other two now have, which it lacks today (no Escape, no focus handling).
- **What would have to be checked first.** Whether a text card reads well in the grid's column steps (3,
  then 2, then 1), or needs a column setting of its own; that its filter, its single immediate choice and
  what it stores stay in `Offers.vue`; the same real-screen walks as `tests/test_picker_dialog.py`.
- **Also seen there and not changed:** the lead-capture action chooser, the event type chooser and the AI
  image picker are short fixed lists or generators, not list pickers. Not candidates.

## 🔎 BACKLOG — an explicit social sharing image for a page (author, 2026-12-22; platform-wide, NOT to build now)

`plans/WEBINAR_SALES.md` §26.104 C and §26.105. Today no page has a social image of its own: the public
page's `og:image` is derived, the Landing Page editor has no control for one, and the stored `seo.image`
is read by nothing on the server. The derived image is being corrected to follow the page's effective
hero (§26.105 B). What is deferred is the tenant's own choice:

- One new optional page field (for example `seo.social_image`) and an editor control to set and clear it.
  When set it comes first; cleared, the derived image returns.
- NOT `seo.image`: every value already stored there was inherited, many are stale, and reading it as a
  choice would turn each into one on the next render.
- Neither the Landing Page editor nor the webinar wizard may write the field except through that control.
- Needs the author's approval of the schema field before anything is built. No migration: absent on every
  existing page.

## 🔎 BACKLOG — optional phone number on lead capture (author, 2026-12-19)

From `plans/WEBINAR_SALES.md` §25.21 (D10). Webinar registration collects name and email, both required.
Collecting a phone number, optionally, is a lead-capture enhancement for every form that registers or
captures a lead, not a field added to the Webinar Builder alone. Not authorized.

## 🧹 TECH DEBT — 73 `vue/no-mutating-props` warnings in the dashboard (ceiling accepted by the author 2026-12-19)

From `plans/WEBINAR_SALES.md` §25.21 (D11). Form-field components write to an object their parent owns
(`:form`, `:offer`, `:address`). It is one idiom, not 73 mistakes, and its history is in
`tests/test_dashboard_lint.py`. **The ceiling is 73 and is enforced by that test: a change that adds a
warning fails the build.** Raising it is the author's decision, asked for with the reason. Paying it down
means adopting `defineModel` across the product, offer, landing and event field components: a refactor
of the most complex screens, to be done when one of them is being changed for a business reason, and the
ceiling lowered with it.

## 🔎 BACKLOG — accurate funnel conversion analytics, platform-wide (author, 2026-12-18)

From `plans/WEBINAR_SALES.md` §26.11, decision 2. A page's analytics count views, all-time; a funnel
counts people, per session or per offer. Dividing one by the other gives a rate nobody defined, so the
webinar screen shows visits as a count and computes no registration rate. Wanted, for every page type and
not as a webinar feature: unique visitors on the same population and period as the conversions they are
divided into (registrations, leads, purchases), separate in test and live. Not designed, not scheduled.

## 🔎 BACKLOG — shared financial reporting: tax and fees as their own figures (author, 2026-12-18)

From `plans/WEBINAR_SALES.md` §26.11, decision 3. The webinar screen shows "Total paid" (charged to
customers, tax included) and "Net collected" (less refunds), and says neither is earnings. Tax collected,
processing fees and platform fees as separate figures belong to one shared reporting capability over the
ledger, not to each screen. Not designed, not scheduled.

## 🔎 EVALUATE — dynamic session availability instead of re-rendering the landing page (author, 2026-12-17)

Follow-up to `plans/WEBINAR_SALES.md` §25.18. "N left" on a registration page is the count at the page's
last render and can be up to one sweep (15 minutes) behind. Enforcement is exact; only the display lags.
The author chose to leave it for now and asked for an evaluation, **not a build**, before any change.

- **Compare three approaches:**
  1. **Existing scheduled rendering** (`event_reminders.refresh_seat_counts`, every 15 minutes).
  2. **Event-driven rendering after registration** (the same narrow re-render request, made from the
     registration path; one whole-page render per registration).
  3. **Lightweight dynamic availability retrieval** by the page script, preferably reusing an existing
     endpoint rather than adding one.
- **Evaluate for each:** scalability (a busy session; a page with 300 baked sessions), AWS cost, caching,
  tenant and mode isolation (a test page must never read live seats), CloudFormation impact on both
  limits (`scripts/capacity_report.py --local`), and failure handling (what the visitor sees when the
  refresh or the lookup fails).
- **Then recommend one** to the author. Nothing is to be implemented before that.
- Related: a draft page's preview may also go stale when its offer or product changes (§25.17, not
  investigated).

## 💭 FUTURE — server-synchronized countdown on public Flash Sale pages (author, 2026-12-16)

A public `/flash-sale` page counts down on the visitor's device clock. A device that runs slow shows time
left after the sale has ended; one that runs fast hides a sale that is still open. The server is not
fooled: a late click is refused and offered the regular price (`plans/WEBINAR_SALES.md` §20.3, §20.8).

- **Accepted temporarily** at P2 acceptance (`plans/WEBINAR_SALES.md` §20.9, decision 6).
- **The improvement:** run the public countdown on server time. Prefer reusing the webinar room's clock
  (the measured difference `roomSkew` in `runtime/webinar_room.py`, §19.4) over a second implementation.
  A static page has no server answer of its own to measure against, so it needs one small timed request;
  choosing that endpoint is the design question.

## 💭 FUTURE (platform) — private media delivery with signed, expiring access (approved as a separate enhancement 2026-12-15)

Uploaded recordings are public files on the media CDN (`../sam/image-processing`). Anyone who holds a
recording's address can play it, with or without a registration.

- **Accepted limitation** for the webinar deliverable (`plans/WEBINAR_SALES.md` §10.5, decision §12.2-A).
  That plan stops publishing the address in the page and discloses it only to a validated registrant, but
  a registrant who passes the address on passes on the video.
- **The enhancement:** media that is not public, served through signed, expiring URLs issued per viewer.
  It is platform-level, not webinar-specific: paid course video and digital delivery have the same need.
- **Where it lives:** the media service, not this repository. Read `docs/EXTERNAL_SERVICES.md` first.
- **Not started. Needs its own plan**, including what happens to files already uploaded as public.

## 🚨 HIGH (pre-launch) — order bumps: the platform fee is never collected, and the ledger records it anyway (found 2026-12-09)

**What.** Checkout sets `payment_intent_data[application_fee_amount]` once, at session creation, from the base
subtotal (`handlers/checkout.py`). Order bumps are Stripe `optional_items` the buyer ticks afterwards, so Stripe
takes **no platform fee on bump lines**. The webhook then recomputes the fee from `amount_total − shipping`, bumps
included (`fee_breakdown_from_session`), and `true_up_fees` keeps that figure on the stated assumption that
"checkout chose the number and Stripe applied it". For a bump order that assumption is false: the order and the
ledger record a platform fee Stripe never collected, the tenant's `net_payout` is understated by the same amount,
and `fees_source: balance_transaction` claims both figures came from Stripe.

**Evidence (read-only, prod TEST, tenant 586173f0…, 2026-12-09).** The deployed audit re-run over 7 days: 17
charges matched, 6 disagree, and all 6 are first checkouts with bumps (card, Link, Klarna). Each gap is 5% of
the bump lines: 159¢ on $31.90 of bumps (4 orders), 78¢ and 77¢ on $15.54. Every charge without bumps agrees,
including the one-click purchases and today's $23.81 checkout. Reconciliation logic is correct; it found this.
Dev TEST has 5 more bump orders (2 tenants).

**Exposure.** No live order has ever included a bump (prod has 1 live order in total). But tenant `b8018310…` has
an active live offer with 2 order bumps, so the first live bump sale would under-collect the platform fee and
misstate that tenant's payout.

**The alert.** The fee-reconciliation sweep logs the same findings every 5 minutes while the charges sit in its
6-hour window, then goes silent. It is log-only, with no notification and no durable record, so an aged-out
disagreement is forgotten, not resolved.

**Plan:** `plans/ORDER_BUMP_PLATFORM_FEE.md`.
- ✅ A (record the collected fee): **shipped prod 2026-12-10**, verified with a prod TEST bump checkout.
- B1 (on-page bump selection): approved; dev work starts on the author's go.
- C (TEST cleanup of 11 historical orders): inventory refreshed; dry run awaits approval.

Still open: the fee itself is not collected on bumps until B1.

## 🚨 HIGH (security, blocks the order-bump prod release) — checkout trusts the request's return URLs (found 2026-12-10)

**What.** Four public endpoints hand a request-supplied `success_url`/`cancel_url` to Stripe without checking where they point:
- `/checkout` and `/cart/checkout` check only that both are present;
- booking checkout checks the same;
- the post-purchase Checkout fallback (`upsell._return_url`) checks only the scheme.

So anyone can mint a link that sends a buyer through a real Junior Bay checkout for a real merchant and then on to a site of their choosing, after payment or on cancel. That is a phishing aid, borrowing the merchant's name and Stripe's page.

**Found** while reviewing the B1.15 Extras step (safeguard 2). The step forwards these parameters unchanged, so it neither widens nor narrows the gap.

**Fix (narrow; no new redirect architecture).** Accept a return URL only when it is `https` and its host is one this tenant's pages are legitimately served from:
- the tenant's Sites: a verified custom domain, and the platform hostname;
- the platform's own serving hosts: the pages CDN, the preview CDN, the creator apex and the test-page viewer;
- the API host the request arrived on, which is where `post-checkout/next` funnel navigation lives.

Anything else is refused with `invalid_redirect_url`, and the refusal is logged with the host so a legitimate one we missed shows up in the logs instead of looking like ordinary traffic. The rule lives in `domain/return_urls.py` and is reused by all four endpoints.

**Status:** must ship before the order-bump prod release (author, 2026-12-10).
- **Built and DEPLOYED DEV 2026-12-10.**
  - `domain/return_urls.py` and `return_url_policy.py`, wired into all four endpoints.
  - New env var `TEST_SERVE_DOMAIN`. +1,120 bytes, +0 resources.
  - Tests: `tests/test_return_urls.py`, plus a fallback test.
- **Live dev probes:**
  - a foreign success or cancel host, and an `http` URL: 400 `invalid_redirect_url`;
  - the Site's platform host with the API funnel URL, and the CDN artifact host: accepted. Those probe sessions were expired.
  - Another tenant's Site host is refused too.
- **Shared hosts isolated per tenant (DEPLOYED DEV 2026-12-09).** The first build accepted any path on a shared host, so one tenant's checkout could return a buyer to another tenant's page on the pages CDN or the API host.
  - Tenant-owned hosts (a Site's platform hostname, its retired hostnames, a verified custom domain) accept any path.
  - Shared hosts (pages CDN, preview CDN, creator apex, test-page viewer, API host) accept only a path that names something this tenant owns: its page, its preview folder, its creator name, its published route. A lookup that fails is a refusal (`path_not_owned`).
  - Encoded characters, backslashes and dot segments in a shared-host path are refused outright.
  - The API host is read from API Gateway's `requestContext.domainName` only. No request header is consulted.
  - Cost: `ROUTES_TABLE` and `CREATOR_SERVING_ENABLED` on four functions plus a read policy on the routes table. +3,245 bytes, +0 resources, 321 resources, NORMAL.
  - Tests: `tests/test_return_urls.py` (`SharedHostsDoNotCrossTenants`, `TheApiHostIsNotTheClients`).
  - Live dev probes: own CDN page and own API page route accepted (sessions expired). Refused with 400: another tenant's page or funnel step, dot-segment and encoded paths, the CDN root, a bare `/checkout` path, and a foreign return URL sent with forged `X-Forwarded-Host`, `Forwarded` and `Origin`. A forged `Host` gets 403 from API Gateway before any Lambda runs.
- **Prod audit, read-only (2026-12-09, authorized).** 226 Checkout Sessions across 3 connected accounts, test and live, run through the real policy. Nothing was written.
  - Every host in current use passes: the two API hosts, both pages CDNs, the dev preview CDN, Site hosts on `*.jbay.be` / `*.jbay.uk`, one custom domain, and the test-page viewer.
  - Refused, each explained: `example.com` / `example.test` / `x` (engineering probes made directly against Stripe; every live one expired unpaid); `test.juniorbay.com` (retired, newest 2026-07); five Site hosts whose Site no longer exists (newest 2026-10); and paths on shared hosts for pages since deleted (11 live sessions, all expired unpaid, July–September; the one paid live session passes).
  - No current merchant flow would be refused.
- **Still to do:** ship to prod with the order-bump release. Prod has none of these env vars until then.

## 🔎 BACKLOG — reconciliation findings should persist until resolved (found 2026-12-09)

The fee-reconciliation sweep's ledger audit (`handlers/fee_reconciliation._audit_ledger`) only logs
"LEDGER DISAGREES WITH STRIPE", every 5 minutes, while a charge sits in its 6-hour window. After that the finding
disappears without having been resolved. Wanted: a durable finding per (tenant, mode, charge, component) that
stays visible (operator view or notification) until a later audit agrees or someone records a resolution. Never
auto-correct, and never suppress the log. Not started; approved as a separate item, not part of the order-bump
fee fix.

## 🚨 HIGH (pre-launch) — carrier-calculated shipping is charged as ZERO when the buyer skips the postcode (found 2026-12-09)

**What.** With a `live` (carrier-rate) shipping zone, a buyer who clicks Pay without entering a postcode in the
page's shipping element gets **no shipping charge at all**. The session is built without a quote, so
`checkout_shipping` (`domain/shipping_charges.py`) finds the zone still `needs` a postcode and returns empty
options; `handlers/checkout.py` then opens Checkout with no shipping rate. The element shows a prompt
(`runtime/html.py`, `data.needs`) but does not block Pay.

**Fix.** Require the postcode AND a valid, unexpired shipping quote before checkout, in both places:
- **Frontend:** Pay is disabled for a live zone until the element has a quote ("Enter your zip code to see shipping").
- **Backend:** `handlers/checkout.py` refuses to open a session for a live zone without a usable quote (named
  error, not an empty rate list). Never silently substitute zero when a required carrier quote is missing.
- **Preserve:** flat-rate zones (price doesn't depend on postcode) and legitimate free shipping stay as they are.

**Scheduled with B1** (`plans/ORDER_BUMP_PLATFORM_FEE.md` §B1.5, phase 1): the quote must cover the final
items including chosen bumps.

**Exposure today.** 0 prod tenants have a live zone (2026-12-09). Found when the author skipped the zip on a
flat-rate ($6.99) tenant; that charge was correct.

## 🚨 HIGH — a return label can be bought twice after a lost carrier reply (recorded 2026-12-10)

**What.** The return-label purchase was not rebuilt in Shipping Stage 4. A timeout or lost reply marks the
row failed, the merchant retries, and Shippo sells a second label: it has no idempotency key, and buying the
same rate twice on Shippo TEST sold two labels (`plans/SHIPPING_MANAGEMENT.md` §9.14). **Return labels are
not protected by Stage 4.**

**Fix.** Reuse the outbound safeguards where practical: a conditional claim before the carrier call, the
four-outcome lookup (`bought` / `pending` / `failed` / unresolved), and manual reconciliation when no
definitive outcome exists. Not part of Stage 5 (author, 2026-12-10).

## ✅ FIXED ON DEV 2026-12-10 (not in production) — one Site's shipping quote could be served to another Site

The quote cache id had no Site or shipping rules in it, so the same offer on two Sites with different rules
shared one quote for 30 minutes and checkout would charge it. Present in production code since per-Site
rules shipped (2026-11-04). Corrected on DEV: the fingerprint covers the effective Site and config, the
offer's shipping settings and the platform/external split, and is versioned so old rows are never reused
(`plans/SHIPPING_MANAGEMENT.md` §9.15). **Released to production 2026-12-15 with Shipping Management (§9.20); no production tenant had per-Site
shipping overrides.**

## 🟠 REQUIREMENT (approved 2026-12-10, NOT to build yet) — one Shipping charge, and "shipping" not "postage"

**Plan: `plans/SHIPPING_MANAGEMENT.md`. DONE: shipped to production 2026-12-15 01:10 UTC (release commit `7d2519d2`, §9.19–9.20); 24-hour observation pending until 2026-12-16 01:10 UTC (§9.21). No further development authorized. Backlog: return-label purchase protection (HIGH), rating at the actual delivery address, free-shipping threshold cache limitation, subscription shipping limitations; a real multi-line renewal remains unverified end to end (§9.15); a page-editor warning for destination-dependent rates with the shipping element off is recorded, unbuilt (§9.9)** (§6 answers the checklist below; the postcode item above is its Stage 1).

Belongs to the upcoming **Shipping Management** (`shipping_management: external | platform`) and
**postcode / carrier-quote protection** investigation. Recorded here so that investigation starts from it.
B1 is frozen and shipped; nothing below is a B1 change.

**Seen** on the author's prod TEST checkout: Stripe listed "Postage $3.00" (the add-on's own) and "Shipping
$6.99" (the flat rate) as two unrelated charges, and the Extras step said "Order total before shipping & tax"
over a total that already held the $3.00.

**Requirements (author).**
- **One-time checkout:** the buyer sees a single Shipping charge, the base rate plus the add-ons' additional shipping.
- **Subscription checkout:** keep the separate one-time shipping line. Stripe offers no shipping methods there.
- **Words, everywhere a buyer or merchant reads them:** "Shipping" or "Additional shipping", never "Postage".
  - Dashboard: "Extra postage for this bump" becomes "Additional shipping charge for this bump".
- **Extras step:** show merchandise subtotal, additional shipping and current subtotal as separate rows, and say that final shipping and applicable taxes are calculated at checkout.
- **Internally:** keep base shipping and additional shipping as separate figures for accounting and reconciliation.
- **Schema:** do not rename existing fields unnecessarily (`shipping_surcharge`, `bump_shipping_amount`, `bump_postage*` metadata).

**To verify in the investigation** (with what is known today):
- **Flat rate.** The base rate is a Stripe shipping option, so the add-ons' amount can be added to it. The Extras step cannot show the base rate before the destination is known.
- **Free shipping.** Decide whether "free" stays free when an add-on carries a charge, or becomes "Shipping $3.00". Not decided.
- **Several shipping methods.** Each option would rise by the same amount. Check the order still records which method was chosen and what its base was.
- **Carrier-rated.** A held quote already prices the add-on in the parcel (`postage_rule` `unless_quoted`), so nothing is added. Without a quote, the postcode protection above applies first.
- **Subscriptions.** The separate line stays, and Stripe's percent fee applies to it on the first invoice (the proposed exception in `ORDER_BUMP_PLATFORM_FEE.md` B1.10).
- **Taxes.** The add-on line uses the shipping tax code today (`txcd_92010001`). Confirm the combined shipping option is taxed the same way, per jurisdiction.
- **Externally managed products.** Whether an add-on's additional shipping means anything when the merchant ships outside the platform. Depends on the Shipping Management design.
- **Platform fee.** Both amounts are already outside the fee base. Confirm the expected fee still excludes the whole combined charge, including quantities.
- **Receipts.** The receipt already shows one figure (base + additional). Confirm the wording.
- **Ledger.** `shipping_revenue` already sums both. Confirm base and additional stay separately recoverable from the order.

## 🟠 MEDIUM — order drawer misstates shipping and doesn't add up (found 2026-12-10, after the fee fix)

Author: "the orders screen needs work", scheduled **after** the order-bump fee fix. Seen on prod TEST orders
`a0Ph2K8e` and `a0eA8itG`:
1. **Wrong banner.** `OrderDetailDrawer.vue` shows "Not a shippable product" for every order **without a
   shipment**, including physical orders awaiting a label.
   - `a0Ph2K8e` is physical, and the list rightly says "Needs info" (Puppy Dog Bowl has no measurements).
   - `a0eA8itG` is physical with $6.99 shipping but no fulfilment reasons, so it falls back to "This order has
     nothing to post — a download, a subscription or a service", which is false.
   - Fix: "Awaiting a label" + reason for shippable orders; keep "Not a shippable product" for digital,
     service and subscription orders. Use the same gate the list row uses, so they can't disagree.
2. **Items don't sum to the total.** Shipping isn't itemized ($61.21 of lines vs a $68.20 total; $16.82 vs
   $23.81). Add a "Shipping" line from `shipping_amount`.
3. **Merchant-facing fee wording.** Platform shows the COLLECTED fee (correct since Part A). Revisit only if
   the author wants context; the platform's shortfall is not shown to tenants.

## 🟠 MEDIUM — fee sweep counts credential-less orders as `failed` every pass, silently (found 2026-12-09)

**What.** Two old DEV `test` orders, tenant(s) with no usable Stripe key, are still `fees_source: estimate`
inside the 7-day window. Every `fee_reconciliation` pass counts them in `failed` (`order sweep: … 'failed': 2`),
but the `if not api_key` branch in `handlers/fee_reconciliation._reconcile_mode` writes **no per-order line**, so
the log says something failed without saying what (`feedback_one_guess_hides_the_cause`).

**Not investigated or corrected during the order-bump fee release** (author, 2026-12-09). When picked up:
identify the two orders and why their tenant has no usable key, log the order id + reason on that branch, and
decide whether such orders should stop being retried before the 7-day window ends.

## 🔎 INVESTIGATE — a page published in TEST and LIVE has ONE route record (found 2026-12-09)

**What.** `page_Eg2rPtBzmEh` (prod, tenant 586173f0…) exists as `PAGE#live#…` (draft) and `PAGE#test#…`
(published), but `jb-routes-prod` holds one route, short code `0Z5hzaa6DIW`, with `stripe_mode: live`.
`handlers/test_page_serve.py` builds the artifact path from the route's mode, so the test link
`prod-test.juniorbay.com/published/0Z5hzaa6DIW` 404s while `test/page_Eg2rPtBzmEh/index.html` is in the bucket.

**Investigate.** Why one route per page rather than per (page, mode); whether publishing in one mode can overwrite
the other mode's route (or its `stripe_mode`); and which existing pages are affected. Routes are keyed by short
code alone (`PK=TENANT#…`, `SK=ROUTE#<code>`), with no mode in the key.

## 💭 FUTURE (architecture) — published pages carry their own copy of the commerce runtime (found 2026-12-09)

**What.** A published page keeps the checkout/offer script it was rendered with. The post-purchase checkout
fallback (2026-12-08) reached a Dec 6 page only after a republish: the old script showed "This can't be added
with one click" for the server's `checkout_required` answer. Every shared checkout improvement therefore needs
pages republished.

**Investigate later, do not build now:** ways to reduce that (a versioned shared runtime the page loads, a
compatibility contract between server answers and page scripts, a republish-on-release sweep). Only one prod page
had offer stages on 2026-12-09.

## 🧹 CLEANUP — dev platform-billing webhook configuration (found 2026-12-09)

`scripts/stripe_webhook_check.py` reports two dev-only problems; prod is clean:
- **Stale endpoint:** `we_1TRUh2EcxlWjis9iUow3Lc7P` → `https://api-dev.juniorbay.com/webhooks/platform-billing`
  (test mode, no description) is unregistered: a signer nobody holds the secret for, or a dead host. Confirm and
  delete it in Stripe.
- **Missing secret:** `whsec_platform_billing_test` is empty in `/jb/platform-stripe/dev`, so every delivery to
  `https://dev.juniorbay.com/webhook/platform-billing` answers 500. Set it from that endpoint's signing secret
  (`deploy/platform-stripe-secret.sh dev`).

## ✅ FIXED 2026-10-07 — one Stripe mode, three storage mechanisms and two field names

**Plan: `plans/STRIPE_MODE_STORAGE.md`** (written 2026-10-07). Sibling to `STRIPE_MODE_DECOUPLING.md`,
which settled where mode comes FROM; this settles how it is stored and read.

One concept is expressed three ways across 46 tables: mode in the **sort key** for the 14 document tables
(products, pages, offers), a server-side **FilterExpression on `stripe_mode`** for orders/customers/refunds,
and a **client-side Python filter on `mode`** for the ledger.

**The sort key is strictly better and the cost scales with the rows you discard.** `begins_with` is a key
condition — DynamoDB seeks to the range. A FilterExpression is applied after the read, so capacity is
charged for every row examined; the client-side variant also ships them all to the Lambda. A tenant with
100k orders, 95% test, pays to read ~95k rows on every live report, and `_query_all_pages` pages through
all of them so latency tracks the waste too.

Worth naming the inversion: **the family that already does it right (products) is the one that needed it
least.** Catalogues plateau. Orders and the ledger grow per transaction, forever.

**It was already hiding a live bug** (fixed 2026-10-07, `_order_mode` in `domain/ledger.py`):
`sale_entry_from_order` read `order["mode"]`, which the webhook's checkout path writes and nothing else
does. An upsell's order_record has 28 keys and none is `mode` — its mode reaches storage only as
`stripe_mode`, stamped by the repository *after* the dict is handed to the ledger. So a **live upsell
wrote a ledger entry stamped `test`**, and the fail-safe default made it silent: live upsell revenue
absent from live reports, with nothing saying so. Invisible today only because every order in both
deployments is test-mode. Fixed at the source — the upsell order record now declares its own `stripe_mode` — and in the reader, with
a guard asserting every order-record builder that feeds the ledger declares one. Two names for one fact
remains the cause.

### Why URGENT rather than a cleanup

**The tables are being wiped, so this is a schema decision and not a migration.** No dual-read window, no
backfill, no rewrite. The same change once tenants have volume means rewriting every order and ledger
row's sort key — which cannot be done in place, because the sort key is part of the primary key.

This is the last cheap moment.

---

## 🚨 URGENT — every product's refund policy is a string literal in the dashboard's JavaScript (found 2026-09-30)

**Plan: `plans/REFUND_POLICY.md`** (written 2026-09-30). Port stripe-cart's `src/refund_policy.py` — its
vocabulary tables and `resolve_effective_refund_policy` — but change the storage shape: ONE nested
`refund_policies.{physical,digital,subscription}` map on the TENANT profile, not three flat fields and not
`UserPreferences.authoring_defaults`, which is retired as the wrong home. Two levels, not three.

**The platform is committing tenants to a refund term they never chose, and it is already on live pages.**

Traced end to end on real data. `dashboard/src/stores/products.js:550` `refundPolicy(productType, form)`
returns a HARDCODED constant at product-creation time, which is stored on `Product.refund_policy` and is what
`html.py:4933` renders (`offer.refund_policy or product.refund_policy`; the offer's is null in practice):

    physical -> 30 days / unused / customer keeps / "30-day money-back"
    digital  -> non-refundable / "Non-refundable"

Verified on `local_1IJdBqpYdnm`: `source: "user_preference_default"`, `full_policy: "Refunds are available
within 30 days of delivery in unused condition..."`. Nobody typed that sentence. **It is a literal in a
browser file.**

**It claims a provenance it does not have.** The record says `source: "user_preference_default"` and NOTHING
reads `UserPreferences.authoring_defaults.refund_policies` — not the dashboard, not any handler. The document
asserts it came from a tenant preference that was never consulted and that no UI can write.

**The author's words, 2026-09-30:** *"The reason I didn't notice it before is because the pages show a refund
policy that I assumed was the tenant default policy."* That is exactly the failure mode — it looks configured.

### Why this is URGENT rather than a gap

- **It is a legal commitment.** A refund window on a public storefront is an offer to the buyer. The tenant
  did not write it, cannot see where it came from, and cannot change it.
- **It grounds the AI.** `guarantee` is a numeric claim class in the field floor
  (`plans/AI_AND_COMMERCE_ARCHITECTURE.md` §A.7), so "30 days" is *licensed* by this literal. The AI is being
  authorised to make a promise by a constant.
- **It labels the money-back trust badge.** `ai_provision.chosen_badges` reads `refund_policy.short_label`,
  so a tenant opting into that badge asserts a policy they never set. Same fault as the defaulted trust
  badges, one layer down and legally meaningful rather than decorative.
- **Digital products are silently NON-REFUNDABLE.** The harsher default is the one nobody was asked about.

### What exists, and what does not

| piece | state |
| --- | --- |
| `Product.refund_policy` (schema + validator) | ✅ exists |
| `UserPreferences.authoring_defaults.refund_policies.{physical,digital,subscription}` | ✅ schema exists, **nothing reads or writes it** |
| Product wizard "Policy Source" picker (3 options) | ⚠️ renders, but changes nothing |
| Product override inputs (window/condition/return_method/label/full_policy) | ❌ form STATE only, no inputs rendered |
| User-preference defaults UI | ❌ none — `Preferences.vue` only *preserves* `authoring_defaults` on save |
| "Tenant default" | ❌ not a concept in any schema; the third picker option is fiction |

### Open questions before building (raised with the author 2026-09-30)

1. **Is "tenant default" a real level?** Today the schema has two (user preference -> product). For a solo
   tenant a third is indistinguishable from the first. Drop it from the picker unless multi-user tenants
   need it.
2. **Port stripe-cart's UI or design fresh?** `CLAUDE.md` makes stripe-cart the behavioural spec and the
   author confirms this was part of its UI, so there is likely a form to match rather than invent —
   particularly the refund-window options and return-method wording, which are policy vocabulary rather than
   arbitrary strings.

### Interim honesty (decide when picking this up)

Until a tenant can actually set this, the least-dishonest options are: stop stamping `source:
"user_preference_default"` on a value no preference produced; or surface the current default in the wizard as
an editable field so the tenant at least SEES what their storefront is promising before it goes live.

## ✅ FIXED 2026-09-26 — upsell orders and their parents landed in DIFFERENT TABLES

Found 2026-09-25 while fixing the missing upsell shipping address, and it is the more serious half.

A parent checkout order is written by the **webhook**; its upsell is written by **whichever backend the
funnel page called**. On a test-mode sale those are not the same place:

| | where it landed |
|---|---|
| `order_cs_test_a17LZK…` (checkout, Denver CO) | `jb-orders-prod` |
| `order_cs_test_a17LZK…_upsell_1` (the upsell of it) | `jb-orders-dev` |

All three test upsells measured that day were orphans in dev whose parents were all in prod. The
consequences are not cosmetic: **neither Orders screen shows a complete sale**, the sandbox one showing
upsells with no purchase and the production one purchases with no upsells; per-order revenue and fee totals
are wrong in both; and anything that reasons from the parent (refunds, fulfilment, the returns gate) cannot
see it. It is also why the shipping-address fix reads Stripe rather than the parent order row -- the row is
not reliably in the same table.

**Fixed 2026-09-26** (`plans/SILO_MODEL.md`, S4/S5). One Stripe registration caused it: the only
test-mode Connect endpoint pointed at prod. Every silo now has its own endpoint in both modes, every
endpoint receives everything, and each deployment keeps only events that resolve to its own silo —
verified live across all six mode/stamp combinations. Routing is by SILO, not mode: a sandbox tenant's
LIVE sale belongs in `jb-orders-dev` under `ORDER#live#`. The 22 rows already in `jb-orders-prod` stay
put pending a table wipe (author, 2026-09-26).

Original diagnosis, kept because it names the confusion that caused it:
Root cause is the known mode/environment conflation in `plans/STRIPE_MODE_DECOUPLING.md` (the prod webhook
handles test events by design since P3; test funnel pages are served from the dev bucket and call the dev
API). **Fix it there, not with a patch here** -- the two writers have to agree which table a sale belongs
in, and that is exactly the decision that plan exists to make.

## ✅ FIXED 2026-09-25 — the CloudFormation template was at its resource ceiling

Hit on 2026-09-25: a deploy failed with *"Number of resources, 501, is greater than maximum allowed, 500"*.

The immediate cause was seven redundant `Method: OPTIONS` events. **They were never needed** — the API
already carries a global `Cors:` block, so SAM generates the preflight method itself (verified against the
live dev API: every new route answers OPTIONS 200 with `allow-origin: *`). **62 explicit OPTIONS events
remain in the template**, and each one is a resource bought for nothing. Removing them is the cheapest
~62 resources available and should be done before the next feature needs room.

Until then the ceiling is real and close: each new endpoint costs roughly two resources, so there is
headroom for a couple of routes, not a phase. The structural fix if it recurs is splitting the API into a
nested stack, which is a bigger change than deleting dead OPTIONS.

**Done, 2026-09-25.** All 62 removed; **264 Api events down to 202**, and the stack deploys again with
real headroom.

Verified rather than assumed, because the failure mode is a broken dashboard rather than a failed deploy:
ten paths were sampled and their preflights recorded BEFORE the removal, then checked again after
deploying — 200 with `Access-Control-Allow-Origin: *` and the full header list, both times, with zero
explicit OPTIONS methods anywhere in the template.

`tests/test_cors_preflight.py` now asserts the global `Cors:` block exists, allows every header the
dashboard actually sends, and that no route declares its own OPTIONS again — adding one back is how the
next deploy fails. The handlers keep their `if method == "OPTIONS"` branch: SAM's generated preflight is a
MOCK integration that never reaches a Lambda, so the branch is unused, but it costs nothing and is the
difference between a 500 and an empty 200 if a route is ever invoked that way.

## ⭐ NEW — AI Image Generator: plan written 2026-10-20, nothing built

Plan: **plans/AI_IMAGE_GENERATOR.md**. A tenant types a prompt, gets 1-4 images on the CDN.

Two findings that reshaped the ask, both worth knowing before anyone picks this up:

- **DALL·E is gone.** `dall-e-2`/`dall-e-3` were removed from the OpenAI API on 2026-05-12. The GPT
  Image family replaces them; `n` accepts 1-10, so 1-4 images is one request. ~$0.17 per four medium
  images, which is what drives the BYOK-vs-platform-paid decision.
- **We already own the storage half.** `image-processing` has the buckets, the CDN, the variant pipeline
  and `POST /upload/from-url` — which takes a URL, stores it and processes it. A generator's output IS a
  URL. No new bucket, no new CDN (docs/EXTERNAL_SERVICES.md exists because this nearly happened with
  video).

**DECIDED 2026-10-20: its own repo, `../sam/ai-image-generator`.** I argued for building it in
stripe-link and was wrong. The transform budget is the reason: **902,362 / 1,000,000 bytes, 219 Api
events, guard trips at 240** — about 21 routes left for the Site object, collections, business profile,
reviews elements, ads, GBP and ViralSpy (now Higgsfield, and no longer competing for these routes --
it lives in the image-generator service), on a stack that has already failed a deploy at this ceiling. A
nice-to-have does not get to spend them.

My objection was that a separate service would re-implement auth, plans and metering. It does not,
because those are POLICY and they stay in stripe-link: it decides who may generate and how many are
left, then calls with a UUID. The service never learns what a tenant or a plan is — which is also what
makes it portable to whatever gets built next.

**DECIDED 2026-10-20: platform-paid on Bedrock, metered by tier — not BYOK.** An OpenAI API key is not
covered by a ChatGPT subscription; the key needs its own prepaid credit balance, so BYOK means a tenant
opens an account, attaches a card, pre-buys credits, mints a key and pastes it before generating one
image. Double friction on a nice-to-have. Platform-paid also gives the $19 plan its SECOND reason to
exist alongside the lower transaction fee.

The rails already exist for page generation and want reusing wholesale: the three gates in
`ai_generate.py` (plan entitlement → `consume_if_available` atomic allowance → `within_platform_budget`,
which is the only one that sees serial-trial-signup abuse), and `_configured_allowances()` reading from a
CONFIG row the Admin Site edits without a deploy. Images want an `ai_images` beside
`ai_generations: 20` in docs/PLATFORM_PLANS.md.

**One number to confirm before setting allowances:** Nova Canvas reached END OF LIFE 2026-09-30. Titan
Image lists ~$0.01/image at 1024×1024; SDXL $0.036–$0.08. At $0.01 five free images cost $0.05 per tenant
per month; at $0.08 they cost $0.40. Check the live console rate — published examples are examples, and a
model in this space has already been retired this quarter.

## ✅ DECIDED 2026-10-19 — stay on `2026-05-27.preview`; do NOT migrate to GA

**The decision, and the reasoning, so this is not re-opened from scratch.** Raised because "preview"
reads as "beta, soon obsolete". It is not that.

- **A pinned version does not drift.** Once a destination is pinned to `2026-05-27.preview`, Stripe
  serves that payload shape. The risk was never silent change; it is only an eventual forced migration,
  and **no retirement date is published for preview API versions**.
- **Preview is a SUPERSET of GA, not an older branch.** `2026-10-07.preview` is newer than
  `2026-09-30.endive`. There is no capability in GA that preview lacks, so an upgrade buys stability of
  channel, not function.
- **It would not have fixed the accounting**, which is what prompted the question. The one-cent ledger
  gap was our own arithmetic (we ceil, Stripe rounds) plus a true-up that could not reach the charge.
  Both fixed 2026-10-19, independent of any version.
- **The cost is real and badly timed.** Endive carries its own breaking changes, so migrating means
  adapting to a THIRD payload shape and re-verifying ~10 event types on the live money path, with
  failure that is silent by construction — during launch.

**The four adaptations the handler already makes for this version** (so a future migration knows its
scope): `charge.refunds` absent from the payload; `subscription_details` moved under `parent`;
`invoice.subscription` gone; `line.price` replaced by `line.pricing.price_details`. All are written as
"check the current place, then the legacy ones", so they tolerate more than one shape.

**Revisit when**: Stripe announces a retirement for `2026-05-27.preview`, OR a GA-only guarantee is
needed, OR the first quiet period after launch. **Thin events** (now GA — version-independent payloads)
are the permanent answer and should be evaluated before any version migration, since they end the
problem rather than deferring it.

**Already built for it**: `/webhook/stripe` (the stable route) exists on the same function with its own
`whsec_stable_{mode}` secret slot and nothing pointing at it — see plans/SILO_MODEL.md. A migration is a
parallel run on dev plus a parity test, not a rewrite.

**Unrelated but adjacent, verified the same day**: the ACCOUNT default version is `2020-03-02`, which is
inert — every outbound call pins its own version (`stripe_client.STRIPE_API_VERSION`, plus five
hand-built requests). The fee read's pin is load-bearing and guarded by
`tests/test_fee_read_api_version.py`: Basil (2025-03-31) removed `invoice.charge`, which that read needs.

## ✅ DONE — sandbox's custom-domain fallback origin pointed at the LEGACY stripe-cart app (2026-10-23 → 2026-10-25)

**Both halves are finished.** The DNS record was repointed on 2026-10-23, and the stale CloudFront alias
was dropped on 2026-10-25. Verified after:

```
domains.jbay.be  ->  drjfn283z66uz  "jb stripe-link published pages dev"   correct
domains.jbay.uk  ->  dlxn0y34f7dbz  "jb stripe-link published pages prod"  correct
```

Both now answer alike when hit directly — 403 from their own pages distribution, which is the intended
inert response for a hostname that distribution carries no alias for. `E13P90HYFBFMQH` (stripe-cart)
keeps `go.jbay.be` alone; that host is still live (`go.jbay.be/0Q8uS8GfNvU` → 200) and is not ours to
retire. The certificate is a `*.jbay.be` wildcard, so removing one alias could not affect it, and the
distribution is not CloudFormation-managed, so no stack will put the alias back.

**The original finding, kept because the shape recurs:**

**One DNS record. Deleting stripe-cart would have taken sandbox custom domains with it, and nothing would
have warned anyone** — which was the whole danger: it "just worked".

```
domains.jbay.uk  ->  dlxn0y34f7dbz   "jb stripe-link published pages prod"    correct
domains.jbay.be  ->  d3v471h7qgmfcl  "Short URL routing (go.jbay.be) - prod"  the LEGACY app
```

`d3v471h7qgmfcl` is stripe-cart's distribution, origin `landing-pages-prod-…s3`, and it carries BOTH
`go.jbay.be` and `domains.jbay.be` as aliases. `domains.jbay.be` is stripe-link sandbox's Cloudflare-for-
SaaS **fallback origin** — where Cloudflare sends custom-hostname traffic that no Worker handles.

**Why nobody noticed:** the Worker always handles it first and reverse-proxies to the resolved origin, so
the fallback is never reached on the happy path. Verified 2026-10-23: `shop.coderbay.net` served 200 from
`drjfn283z66uz` (stripe-link dev pages) while the fallback pointed at the legacy app the whole time.

**What it costs when it IS reached** — a Worker error, a route misconfiguration, a hostname added outside
the normal flow: the request falls through to the OLD APPLICATION'S bucket under a tenant's own domain.
Best case a 404; worse, another tenant's legacy page served from a live storefront hostname.

**Fix (done): repoint `domains.jbay.be` -> `drjfn283z66uz.cloudfront.net`, proxied.** Mirrors prod's
shape. Before: `domains.jbay.uk` returned 403 while `domains.jbay.be` returned 404 from the legacy app.
After: both 403, from their own pages distribution.

**Do NOT delete `go.jbay.be`.** Still live: `go.jbay.be/0Q8uS8GfNvU` returned 200 on 2026-10-23, served by
stripe-cart's Lambda@Edge from `tenants/{client_id}/{code}/index.html`. It is DNS-only (grey cloud)
deliberately, to bypass stripe-link's Worker. That record belongs to the legacy app, not to this one.
`go.jbay.uk` IS stripe-link's and IS dead (404 for a valid code) — remove it with the short-URL code.

**Follow-up (done 2026-10-25):** dropped `domains.jbay.be` from `d3v471h7qgmfcl`'s alias list. With DNS
already repointed the alias attracted no traffic, so this was hygiene rather than a live fault — but a
legacy distribution claiming a live sandbox hostname is exactly the thing that reads as load-bearing to
whoever finds it next, and CloudFront refuses the same alternate domain name on two distributions, so it
also blocked the pages distribution from ever claiming it.

## ⭐⭐ HIGH — a tenant's custom domain can stop working and nothing tells anyone (found 2026-10-23)

**SHIPPED dev + prod 2026-10-23.** `domain/domain_health.py` + `handlers/domain_health_sweep.py`,
dispatched from `SitesFunction` on a `rate(1 day)` schedule, recorded through `update_domain_health`,
covered by `tests/test_domain_health_sweep.py`. The `www.` sibling is deliberately out of scope — see the
plan's §4. First pass: dev reported `shop.coderbay.net` healthy and said nothing; prod has no custom
domain to check yet.

**The apex addresses it was built to unblock turned out not to work** — Cloudflare will not activate an
apex that is merely pointed at its shared anycast IPs (*"the DNS target needs to point to the SaaS
zone"*), and doing so also disqualifies token validation. Reverted to empty the same day; see
`SITE_OBJECT.md` Phase 2.6b. Apex works via the tenant's own CNAME flattening/ALIAS, or via Cloudflare's
paid Apex Proxying add-on. **Decided 2026-10-25 — offer both routes, recommend managed DNS.**
`plans/MANAGED_DNS.md` (PROPOSED, not built): we create the tenant's zone on our own Cloudflare account
via API and they change two nameservers at their registrar, never logging in to Cloudflare. That removes
the apex limit entirely — no SaaS custom hostname, no DCV, no apex proxying — and lets us repair a broken
record instead of only reporting it. Its risk is that we then own their whole DNS, email included; §4 is
the part to read. Shipped meanwhile: provider detection from the domain's nameservers, and a warning
BEFORE connecting that offers `www.<domain>` to Route 53 and GoDaddy tenants.

**Still open:** every apex connect makes `www` a 301 to the apex, which for a tenant whose registrar
cannot do apex points the only working hostname at the one that cannot serve. `www.coderbay.net` is live
proof — active certificate, redirecting into a 409.

**Plan: `plans/DOMAIN_HEALTH_SWEEP.md`** (written 2026-10-23). Precondition for apex domains — the last
open item on `SITE_OBJECT.md` Phase 2.6b.

**Verification is one-shot.** `check_domain` runs when the tenant clicks Verify and never again. There is
no scheduled re-check anywhere in the stack. So a store goes dark and the dashboard still says *Connected
& verified*, because that is a stored boolean from the day it passed. Silent today: a tenant editing their
own DNS, a registrar lapsing, a provider migration dropping a CNAME, a removed `_acme-challenge`
delegation stopping certificate renewal. The first to notice is the tenant, via traffic that stopped.

Same shape as several bugs found this week: **the stored state and the served reality drift, and nothing
compares them.**

**Why HIGH, and why now.** Apex domains need A records — Route 53 and most registrars cannot point a bare
apex at an external hostname. The IPs to publish already exist (both Cloudflare zones resolve to an
anycast pair) and `_apex_routing_records` emits them the moment `CloudflareApexIpv4` is set. But they are
SHARED anycast IPs on a Free-plan zone, not addresses we own. If Cloudflare reassigns one, every tenant
apex breaks at once — and, today, invisibly. This sweep turns that from catastrophic-and-undetected into
annoying-and-reported, which is what makes shared IPs a reasonable starting point rather than a gamble.

**It is assembly, not invention.** `domain_provisioning.dns_records` already stores exactly what each
tenant was told to create; `diagnose_dns_records` already does live per-record DNS-over-HTTPS checks with
an apex branch; Cloudflare's hostname status is already readable; the notifications repository and the
`rate(...)` sweep shape both exist. Missing: the schedule, the comparison, and a little state so it
reports once rather than nagging daily.

**Two rules the plan is strict about.** Ask Cloudflare FIRST and use DNS only to explain a failure —
re-deriving the expected records and comparing would flag every tenant still pointing at
superseded-but-working apex IPs as broken. And never auto-disconnect or de-index on a failed check: a
transient blip must not cost a store its indexing, which is far more expensive to recover than the outage.

## Stripe API version drift — HIGH

**The account is on `2026-05-27.preview`, and the code is written against remembered field names.** Three
fields had moved, and every reader of them was silently hollow rather than broken — the record was written,
just empty:

| read as | actually at | cost |
|---|---|---|
| `invoice.subscription` | `invoice.parent.subscription_details.subscription` | renewals unlinked; booking credits never topped up |
| `invoice.subscription_details.metadata` | `invoice.parent.subscription_details.metadata` | the silo stamp never seen on a renewal |
| `line.price.{id,product}` | `line.pricing.price_details.{price,product}` | no product id, so no way to name a receipt line |

All three are fixed (2026-09-24) and pinned against a payload transcribed from `jb-webhook-events-prod`.
**What remains is the systemic part**, and it is why this is HIGH rather than done:

1. **No test could have caught any of it**, because every fixture was written from older docs. The fixtures
   are the vulnerability, not the handlers. Audit the remaining Stripe-shaped fixtures against stored
   payloads — `jb-webhook-events-*` holds real ones for free.
2. **Nothing pins the API version.** `stripe_client.py` sends `STRIPE_API_VERSION` and several call sites
   hardcode `2024-06-20`, while webhook payloads arrive as `2026-05-27.preview` — the account default. So
   requests we make and events we receive can disagree about the shape of the same object, and a dashboard
   change to the account default silently reshapes every payload. Decide whether to pin the webhook version
   explicitly and upgrade deliberately.
3. **A `.preview` version is not a stable contract.** Being on one by default means fields can move again
   before GA.
4. **Other handlers have not been audited** for the same pattern. `checkout.session.*` readers are fine
   (sessions still carry `subscription`), but nothing has checked the rest.

## Shipping

### Orders screen + label buying — BUILT 2026-09-24 (dev), not in prod

`plans/ORDER_FULFILMENT.md`. The Orders screen renders cards and carries none of the facts needed to ship
anything; it becomes a conventional fulfilment table with per-order readiness gates, a saved rate policy,
and bulk label purchase. Four phases (F1 table → F2 gates + **the whole manual path** → F3 rates → F4
buying, then R1 refund gate → R2 return labels → R3 return tracking) — **all seven shipped to dev**.
Three things to verify before prod, listed under "Verify before production" in the plan: the per-payment-
method refund window (BNPL is shorter than a card's and may have to refund on approval regardless), whether
return labels are pay-on-scan per carrier (the three-day window is safe if they are), and the seeded USPS
service names — especially which carry no tracking. F2
deliberately gives a tenant who never connects a provider a complete fulfilment flow — Mark as shipped, carrier, tracking number, and the buyer's email — because the tracking
number is optional (USPS First-Class Mail has none) and the email must never promise a link that will not
arrive. R1 adds the author's rule that a product requiring physical return releases no Stripe refund until
it is received — inserted between the existing `approved` and `refunded` states rather than rebuilding the
refund machinery, which already exists. **Verify the per-payment-method refund window before R1**: BNPL is
live on prod and its window is shorter than a card's, so some methods may have to refund on approval
regardless. Supersedes the P2 sketch in `plans/SHIPPING_PROVIDERS.md`.

### Wire the shipping providers (Shippo first)

> **✅ 2026-09-24 — the item/box inversion is BUILT** (schema, packer, both product surfaces, the box
> catalog editor, and product readiness on the Shipping screen). Deployed dev + prod 2026-09-24. See
> `plans/SHIPPING_PROVIDERS.md`, "The item/box inversion". The product stored a BOX where it should store
> the ITEM; the consequence was measured at **0 of 4 prod and 1 of 11 dev shippable products carrying item
> dimensions**, so `pack()`'s multi-item branch had never run and *every bundle quoted one parcel per item*.
> Nothing announced that, which is why `product_readiness` now does. A second bug found with it: one weight
> field meant "packed, box included", and the shared-box path summed it per item then added the shared box
> — **~15% over on three items**, growing with count.
>
> Old products are untouched and keep their declared box (pinned by test); tenants adopt item dimensions by
> measuring, at their own pace. The provider surface below — rates, labels, tracking — is unchanged by it.
>
> Agreed model: item dimensions + weight are the facts and they compose; the box is derived by the packer
> from the tenant's catalog; a declared box survives only as an exception for what dimensions cannot
> predict. Dimensions stay **optional to create a product** — a tenant who walks to the post office stays
> first-class — gated by `label_readiness`, never by validation. The wizard asks for item dimensions
> (measurable at creation); the edit form holds box sizing (learned from real orders).
>
> **Envelopes are part of the same work.** The catalog has a `Padded mailer (9x6x1)` and it is close to
> unusable: `fits_inside` is strict and axis-aligned, so an 8x5x2 pouch fails on `2 > 1` and the packer
> climbs to a carton. And `_shippo_parcel` declares no packaging TYPE, so soft packs are priced as rigid
> boxes and carrier flat-rate envelope templates are never quoted. Needs `kind` (box/soft_pack) on a
> catalog entry, an optional carrier template, and a compressible flag on the item. The cost runs both
> ways — a rigid item under-sized into a mailer is refused at the counter, a pouch over-sized into a
> carton overcharges every order.
- **What:** the module supports four providers in its schema and its `<select>` -- shippo, easypost,
  shipstation, easyship. Design: **`plans/SHIPPING_PROVIDERS.md`** (written 2026-09-20).
- **Status re-verified against the code 2026-09-23.** Much of what this entry originally listed as missing
  has since shipped, and several bullets below were stale and actively misleading.

**BUILT (do not rewrite):**

- `ShippingConfig.schema.json`; `handlers/shipping.py` with KMS key encryption, preserve-on-unchanged,
  drop-on-provider-change, redact-on-read; `Shipping.vue` settings form.
- **A real Shippo adapter** (`domain/shipping_providers.py`): `test_connection()` and `rates()` making
  actual HTTP calls, plus a `MockProvider`. The original "none of them is wired, not one HTTP call"
  is no longer true.
- **`GET /shipping/test`**, so `connection_status` CAN say `connected` -- also no longer true as written.
- **The destination address**, which was the blocking gap: `destination_address_from_session` reads it off
  the Stripe session and `shipping_address` lands on the order record.
- **Box catalog + packer** (`starter_boxes`, `tenant_boxes`, `domain/shipping_packing.py`), the
  ship-from/return address, and `label_readiness()` -- which IS surfaced, on every `/shipping` response.
- **Shipment document builders**: `shipment_id_for` (derived, so a double-click cannot buy two labels),
  `build_shipment`, `mark_purchased`, `mark_failed`.

**STILL MISSING -- and the first one is what a QA session will notice:**

1. **Shipping is FREE on every order.** There is no `shipping_options`, `shipping_rate_data` or
   `shipping_cost` anywhere in `src/` outside the ledger's vocabulary. A buyer is never charged for
   postage, whatever the tenant has configured.
2. **No label can be bought.** `ShippingProvider` exposes `test_connection` and `rates` only -- there is
   no buy-label method on any provider, so the shipment builders have nothing to fulfil them.
3. **No ShipmentsTable**, so a shipment document has nowhere to be stored.
4. **No rates / labels / tracking routes.** The API has `/shipping` and `/shipping/test`, nothing else.
5. **The packer is called by no handler** -- built in P1 as planned, not yet wired.
6. No tracking webhooks, no milestone dedupe, no tracking emails.

**So the beginner path stops at "configured and connection tested."** Everything downstream of that --
rate, label, charge the buyer, track -- does not exist yet.
- **Legacy:** `../stripe-cart` has real Shippo REST call shapes worth reading
  (`layers/shipping/python/shipping_providers.py`) but the code cannot be copied -- it is built on
  `requests` in a Lambda layer, and `src/requirements.txt` here is deliberately empty. Its own plan's
  "Known gaps" says it was never finished, and it stores API keys unencrypted.
- **Also planned: "Calculate Price"** -- estimated shipping folded into the price at pricing time, feeding
  the EXISTING `calculate_price()` gross-up in `domain/fees.py` as one more component of
  `tenant_keyed_amount`. Same mechanism as Net-Guaranteed, not an analogy to it. Needs the packer, and
  needs zone sampling because there is no destination at pricing time -- an estimate is a distribution, not
  a number. Treated as a HYPOTHESIS: record estimate vs actual from the first label onward (it cannot be
  backfilled) and expect to replace the strategy after measuring.
- **Smart notifications** (`plans/SMART_NOTIFICATIONS.md`): a carrier fires a dozen tracking scans per
  parcel and eleven of them mean "still coming". The event-id dedupe we already have cannot suppress them
  -- they are a dozen legitimately distinct events -- so dedupe has to move onto the MEANING: map events to
  a small set of milestones (shipped / out_for_delivery / delivered / exception / returned), record which
  milestones a shipment has already reported, never regress rank when webhooks arrive out of order, always
  notify on exception, and cap the total per shipment. Prove it on shipping before generalising it to the
  Stripe branches that are inline `if event_type` today.
- **Tracking emails reuse the existing mail path**, not a new one: a pure content builder in
  `domain/receipts.py` beside `receipt_content`/`tip_renewal_content`, branded from
  `load_tenant_email_context` so it comes from the TENANT's business, sent via `mailer.send_email`
  (injectable), and wrapped so it can never fail the label purchase that triggered it. The in-app bell
  (`docs/NOTIFICATION_EMITTERS.md`) is a separate channel and optional.
- **A wrong box is billed LATE, not refused** (plan PA): an over-weight parcel is usually accepted and
  ADJUSTED -- the carrier re-weighs it and bills the difference weeks later -- so there is nothing to
  refund, the tenant simply owes more than the label said. Only an UNUSED label is refundable, and that is
  asynchronous, deadlined and not guaranteed. Consequences: the shipment document needs
  refund/adjustment/settled_cost (it has only `voided` today), estimate-vs-actual must compare against the
  SETTLED cost, and an adjustment on a platform-owned carrier account would land on us weeks later with no
  way to attribute it to whoever shipped the parcel.
- **Three callers, one rate primitive**: labels for an order (P2), the price estimator (PE), and a
  standalone carrier calculator (PC) all make the same rates() call. Build it carefully in P1 rather than
  inside whichever feature reaches it first. The calculator compares carrier AND transit time -- no carrier
  wins everywhere, and "cheapest" is the wrong default for a seller promising two-day delivery -- and its
  output is what finally fills `rate_options.allowed_carriers` / `default_service_level`, which exist in
  ShippingConfig today and are written by nothing.
- **Two tenants, opposite needs.** The beginner has no carrier account and today drives to the post
  office -- a plain buy-and-print-a-label screen is transformative for them, and it does not matter that it
  is less capable than ShipStation because they were never going to use ShipStation. The experienced
  merchant already runs ShipStation daily and wants their orders to arrive in the tooling they have.
  Beginner first (they arrive first); integration is the LAST phase (PI), because it serves the later
  tenant, depends on the providers we cannot test for free, and reuses everything the beginner path builds.
- **Bundles are a packing problem, not a shipping one.** Weight is additive, dimensions are not. Decided:
  volume-fit into a box catalog, falling back to one parcel per item. The packer is shared by label buying
  and estimation, so it is built once in P1.
- **Eight decisions before any code** (plan ??Decisions needed??): post-purchase labels only for P1; one
  shipment doc per order vs a list; tenant picks a rate vs auto-pick; whether `test_mode` is independent of
  the platform env (mirrors `plans/STRIPE_MODE_DECOUPLING.md`); default percentile for Calculate Price;
  the `free_shipping_threshold` double-count rule; who owns the box catalog; whether the buyer ever sees a
  shipping line.

## Services / Booking

### Tomorrow (2026-09-21): first booking ever made in stripe-link, + the plan link
- **Status:** planned in full, **tabled until 2026-09-21**. Design: **`plans/BOOKING_WITH_STAFF_AND_PLAN_LINK.md`**.
- **The fact that shaped it:** dev AND prod both hold zero fulfillers, zero appointments, zero availability
  and zero calendar connections. **No booking has ever been made in stripe-link on either environment** —
  the working booking remembered from before was stripe-cart. Part A is a first run, not a regression check.
- **Part A — first booking with staff (QA walk, no new code).** Create a fulfiller + availability, buy the
  ONE-TIME service (not the plan; see Part B), book it. Try it BEFORE connecting Google Calendar: "does
  booking survive a tenant who never connected a calendar" is a real tenant state, cheapest to answer now.
- **Part B — the customer's plan link (build).** A recurring service grants credits and NO appointment, and
  spending one needs an `entitlement_id` that nothing ever hands the customer — `grep entitlement
  runtime/html.py` is empty, so the booking widget cannot send one. They paid, they hold credits, and the
  page offers no way to use them. It is also why the plan → booking → staff path cannot be tested by
  anyone, us included. Copy `handlers/tip_manage.py` (opaque token minted in the webhook, emailed, no buyer
  account) rather than inventing a second mechanism.
- **Four decisions needed before Part B is built** (listed in the plan §B5): token on the entitlement vs a
  separate doc; whether the link also cancels the plan; refill email every cycle or only on change (a
  daily-interval plan would otherwise email daily); what the page shows once credits run out.
- **Also pending tomorrow:** the day-two renewal on dev — the **refill path has still never executed
  anywhere**, prod included. It fires only on a second `invoice.paid`. Watch the product subscription renew
  at the 5.01% application fee, and `jb-booking-credits-dev` RESET rather than accumulate (no rollover).

### Booking credits and staff routing have never met
- **What:** `test_booking_credits.py` mentions a fulfiller **zero times**; the spend tests call
  `_spend_plan_credit` directly with a fake repo and never go through `reserve_route`, which is where
  fulfiller resolution, availability and calendar delegation actually happen. `test_delegation.py` (31
  fulfiller references), `test_scheduling.py` and `test_booking.py` cover staff routing — separately.
- **Why it matters:** both halves are well covered and their COMBINATION is not, which is the same shape as
  the subscription bug found 2026-09-20 (every layer tested with fakes, and Stripe rejected the result).
- **Where to fix:** a test that reserves through `reserve_route` with both a plan credit and a fulfiller.
  Blocked on Part B only for the end-to-end version; the unit-level one can be written now.


### Decouple Booking from Service (Booking = its own primitive)
- **What:** `Appointment` is 1:1 with a service today. Make a **Booking** its own primitive — a scheduled
  visit covering **one or more** service line items — and let a Service declare `fulfillment_mode`
  (`scheduled` | `no_booking`). The **Offer** coordinates delivery (`service_booking_mode`:
  `single_visit` | `separate_visits`). Full design in **`plans/BOOKING_AS_PRIMITIVE.md`**.
- **Deferred sub-phases that must not fall through:**
  - **Multi-fulfiller single visit (multi-resource scheduling)** — different delegates performing
    different services in the *same* visit (find a slot where all required fulfillers are free). v1
    restricts a combined booking to **one fulfiller / unassigned**; this is its own non-trivial phase.
  - **Per-item `booking_group` on offers** — mixed offers where some services share a visit and others
    are separate (beyond the offer-wide `single_visit`/`separate_visits` switch).
  - **Service tax categories** — `no_booking` services stay *services* for fiscal/tax reasons (differ
    from products); per-service tax classification pairs with the commerce tax/fee work.
- **Why deferred:** design locked 2026-07-08, no code yet; awaiting greenlight to start Phase 1
  (Booking.services[] + read adapter + Service.fulfillment_mode, no behavior change).

### ⭐ HIGH — a service a tenant defines in Services cannot produce a rankable offer page

- **What:** the renderer builds `Product` JSON-LD from a **product** document, so the only route to a
  markup-bearing, independently rankable offer page runs through a *Product of type `service`*. The Services
  screen implies a different route, and a tenant who follows it ends up with work that can never rank.
  Design: **`plans/SERVICES_IN_OFFERS.md` §9b** (added 2026-10-15).
- **Decision:** the **Services module owns the workflow** and shares the commercial model with Products. A
  tenant must never be told to create a duplicate Product to sell work they have already defined — that
  exposes an implementation workaround as a business workflow.
- **The renderer keys on what the page IS**, not which record produced it: genuinely purchasable online,
  fixed stated scope, own public URL. All three → `Product`/`Offer` markup is honest. Otherwise it is a
  service overview and must be marked up as one — **do not bolt a `Product` node onto it**;
  misrepresentation is what carries manual-action risk, not self-serving reviews.
- **Why HIGH:** this is the single thing standing between a local service business and any organic search
  presence at all, and the ambiguity actively misleads tenants today. It is also not only an SEO play — a
  priced, fixed-scope entry offer converts far better than "call for a quote" and puts the fulfiller on the
  property where the large job gets quoted.

### Consider adding a wizard for the services page
- Idea only — not planned yet. The Create Service flow is dense; a guided wizard (Basics → Pricing
  → "fulfill yourself or delegate?" → conditional staff/calendar/check-in steps) could simplify it
  for tenants. Monitoring whether it's worth building; revisit later.

### Re-snapshot compensation on admin reassign
- **What:** When an admin reassigns an appointment to a different fulfiller via the lifecycle
  `assign` action, the appointment's `rule_snapshot` (frozen compensation) is **not** recomputed, so
  payout reporting could use the *previous* fulfiller's comp.
- **Current behavior (correct for the common path):** the **customer booking** flow snapshots comp at
  reserve time — `reserve_route` in `src/handlers/booking.py` calls
  `compensation_snapshot(service, fulfiller)` (`src/stripe_link/domain/booking.py`) and stores it on
  `appointment.rule_snapshot`. Only the *manual admin reassign* path is missing the re-snapshot.
- **Where to fix:** the `assign` action in `appointment_action_route`
  (`src/handlers/services.py`). It currently only sets `assigned_fulfiller_id` via
  `transition_appointment(..., "assign", ...)`. To re-freeze comp it must load the service and the new
  fulfiller and recompute `rule_snapshot = compensation_snapshot(service, fulfiller)` — which means
  giving that handler access to the services + fulfillers repos (it currently only has the appointments
  repo). Keep the domain `transition_appointment` pure; compute the snapshot in the handler and merge
  it into the saved document.
- **Why deferred:** manual reassignment is an edge case; the primary booking path is correct. Introduced
  in Phase B.5.

## A/B testing

### Move the experiment onto the PAGE, not a short URL (plan plans/AB_TESTING.md, 2026-09-21)
- **More built than expected:** CRUD, lifecycle, weighted assignment, sticky cookie, atomic view counts
  (a DynamoDB `ADD`, not read-modify-write) and conversion attribution through
  `order.attribution.page_id`, which checkout already carries. **Zero experiments have ever been created
  in either environment** -- complete on paper, never run, same shape as booking.
- **The model is wrong for this codebase.** Entry is a short code, which was right in stripe-cart where the
  short URL WAS the page. Here the page lives on the tenant's own domain, so a short-code experiment BIASES
  the sample: organic traffic to the real URL never enters the test.
- **Fix:** attach the experiment to the page and let the Worker serve a variant at the SAME URL -- it
  already reverse-proxies published pages, so no redirect and no URL change.
- **The Worker caches resolve for 60s**, so assignment must NOT live in the resolve response or every
  visitor in a window gets the same variant. Server says WHAT the experiment is (cacheable); the edge says
  WHO gets which (per-request, from the cookie), and pings the view via waitUntil.
- **Short-code path: disabled, not dismantled.** Two live assignment paths would roll separately and set
  separate cookies.
- **⚠ The indexing requirement has a trap.** `robots` is baked into the ARTIFACT at publish, so a variant
  whose artifact says noindex, served at the control's URL, tells Googlebot to DEINDEX THE PAGE BEING
  TESTED. Republishing the pages as noindex for the duration fails the same way: the tested URL IS the
  tenant's live page. Instead a variant inherits the TESTED page's identity at publish -- canonical to the
  tested url, robots as the tested page is entitled to -- and variants get NO public route, so there is
  nothing to index and no edge robots logic at all. Republish in place; never unpublish (that deletes the
  artifact and 404s the live URL). Drafts are not an option: checkout.py:118 refuses a non-published page.
- **Significance: interpret, do not gate.** The tenant decides who won (stripe-cart had no significance
  test, no minimum sample and no auto-pause -- verified). The defect is not their judgement but the
  DISPLAY: a bare "B 12% vs A 8%" reads as an outcome when on 25 visits it is noise. So the screen says
  what the data supports -- how far apart relative to the noise, and how much longer at the current rate --
  and the Declare a winner button stays.
- **Promotion re-points the slug at the winner**, not a content copy: `Site.pages` is a slug-keyed route
  map, so the ROUTE is the durable identity and the page behind it is swappable -- the same architecture
  stripe-cart had, where the durable address was a short code. Attribution splitting across page_ids is the
  TRUTH (the page changed), and a variant's canonical already points at the tested url, so promotion needs
  no republish at all.
- **Highest blast radius yet:** the Worker serves every published page for every tenant and does NOT deploy
  with deploy.sh.

## Platform

### ⭐ HIGH — swap the Junior Bay platform Stripe account while it is still free (recorded 2026-09-23)

Runbook: **`plans/ADMIN_SITE.md` §4**. Supporting design: **`plans/PLATFORM_ACCOUNT_CONFIG.md`**.
Tool: `./deploy/verify-platform-account.sh` (built).

The platform account is moving regardless — the entity is changing from a corporation to an LLC and a
Stripe account cannot change entity. The administrative dissolution and the unrecoverable bank account
change the timing, not the decision. No money is stranded.

**Why HIGH is about timing, not severity.** Nothing is broken today. But the cost of this migration is
measured in tenants who must re-authorise Connect, and right now that number is **1** — the author's own
account. Production has **zero** tenants on a paid plan. Connected accounts do not transfer between
platforms, so post-launch this becomes a coordinated re-onboarding of every merchant with payments failing
for anyone slow to act.

**It is deliberately NOT an admin feature.** Every step can be done by hand faster than a button could be
built and reviewed, and the expensive step — "now ask every merchant to reconnect" — is not automatable.

**Two things ARE worth building, and outlive the swap:**

- **Platform identity as configuration.** Keys live in Secrets Manager (a write); the Connect `client_id`
  lives in CloudFormation parameters (**a deploy**). The half needing a deploy is the half that decides
  which platform a tenant's OAuth authorises against — and a stale client id sends tenants to reconnect to
  the account you are leaving while every screen reports success.
- **A dual-secret window.** `get_platform_webhook_secret` resolves exactly ONE signing secret per
  (kind, mode), so a swap has an unavoidable verification gap. Free today; an outage on the money path
  once the platform carries live traffic.

Baseline recorded 2026-09-23: both silos → `acct_1GdJkFEcxlWjis9i` «Junior Bay Corporation», one shared
Connect client-id pair.

## Data isolation

### ⭐⭐ the money is cut in half by the silo boundary; a staging silo would make it worse — plan 2026-10-10 (P0 SHIPPED)

Plan: **`plans/MONEY_ACROSS_SILOS.md`**. Four parts from one premise: **Stripe is the only store both
silos genuinely share.** Raised by the author after a live sandbox sale proved invisible in production.

**P0 — DONE 2026-10-10, and it was not latent.** The plan predicted a false positive "the day production
takes its first order"; the logs showed it already firing in BOTH silos every five minutes over a
**$197.92** charge that dev held as `order_in_1UOsq5...`, `status: paid`. Nothing was lost. **Three**
defects, only one predicted:

1. **No subscription charge could ever be matched.** Subscription orders are keyed `order_{invoice_id}`
   and carry no `payment_intent_id`; the sweep's only lookup was the PaymentIntent index. Every renewal
   since subscriptions shipped 2026-09-15 read as unrecorded money.
2. **Both silos list the same connected account.** The `stripe-keys` tables are per-environment but hold
   credentials for the same `acct_`. Fixed by mirroring the WRITE-side rule
   (`event_belongs_here`: stamp, else `LEGACY_SILO_FOR_MODE`) — *not* the read-side "unstamped means
   sandbox", which the first draft of the plan wrongly specified and which would have disagreed with the
   writer on every unstamped live charge.
3. **The alarm was never wired.** `_report_orphan_charges` never built a notifications repository, so
   `_notify_orphans` returned early on every run since it shipped: both tables held zero
   `orphan_charge_*` rows while the log screamed. The detection built to end the silence was itself
   silent — the `refundError`-set-but-never-rendered shape again.

The stamp is reachable for free via `expand[]=data.invoice`: a renewal's charge has empty metadata
(`payment_intent_data` is payment-mode only) but its invoice carries
`parent.subscription_details.metadata.silo`.

**P2 — COGS at checkout: BUILT 2026-10-11.** `cogs` has been a declared ledger component with no supplier
since ledger.py was written, so `profit` equalled `net` and **`Reports.vue` showed that under the word
"Profit"**. The plan said COGS "is a product field" — it was not, so P2 included a schema decision
(`Product.unit_cost`, cents, optional; agreed with the author). Absent is not zero at every layer, and
Reports now renders a dash plus the count of uncosted sales rather than an inflated figure. Services count
as unpriceable, not free. 

**P3 — shipping cost: LEDGER HALF BUILT 2026-10-11.** The plan did not know the outbound half already
existed (`shipping.py:1397`, since labels shipped). What was missing was **returns**: `buy_return_label`
bought labels and appended **no ledger entry at all**, so a tenant accepting returns had postage
understated and profit overstated by their whole return-label spend. Recorded as `cost_adjustment`
against the `shipping_cost` component so `profit` counts it and `shipping_margin` (an outbound-only
question) does not; Reports splits the two rows. **The metadata half is DEFERRED with a measurement**:
it serves only P4, and giving `ShippingFunction` the Stripe grants costs ~1,151 bytes of the 6,047 left
under the transform ceiling — a fifth of everything remaining, for a hypothetical report.

**P1 — `tenant.beta`: BUILT 2026-10-11, dev + prod.** The staging question answered as a flag rather
than a deployment. Two corrections to the plan: `tenant_entitlement_set` has FOUR return paths, and two
of them grant `set(CAPABILITIES)` — so declaring an unreleased capability would have shipped it to every
comped account and live trial immediately. `GENERAL_CAPABILITIES` closes that; `BETA_CAPABILITIES` is
empty until a feature is deliberately made beta-only. Suspension still holds.

Remaining on this plan: only P3's metadata half, whenever P4 is actually wanted.

The rest, in order: a **`tenant.beta` grant field** unioned into `tenant_entitlement_set`, which is what
"staging" actually wants — `ai_builder` is *already* a declared capability, and
`platform_subscription_sync.py:114` would silently wipe a flag stored in `entitlements`; then **COGS
stamped at checkout** and **shipping cost written at label purchase**, which is what finally populates
the two ledger components that have never had a source and makes `profit` a real number.

A staging *deployment* is rejected with reasons: its tables start empty, so a tenant's staging work is
stranded at graduation — the exact failure the author just hit, reproduced on purpose.


### ✅ FIXED 2026-09-26 — the webhook checked which silo an event belongs to, then bypassed the check (found 2026-09-23)

Plan: **`plans/SILO_MODEL.md`**. S0–S5 shipped dev + prod 2026-09-26. The webhook now resolves the silo (stamp, then "do I hold this order?", then the legacy correspondence) and keeps only events that resolve to itself. Every silo registers its own Connect endpoint in both modes; verified live across all six mode/stamp combinations, exactly one silo keeping each. S2 was SKIPPED with evidence — see the plan.

`stripe_webhook.py:221` resolves the tenant by looking the connected account up in THIS deployment's
`stripe_keys` — which IS the silo-membership check — and then throws it away:

```python
tenant_id = str((tenant_document or {}).get("tenant_id") or "").strip() or _metadata_tenant_id(stripe_event)
```

When the account is not a tenant here, it falls back to the `tenant_id` in the **event's own metadata**,
which our checkout stamps on every session. So a production tenant's LIVE payment arriving at a sandbox
endpoint would be processed: a real order in sandbox's tables, a real receipt to a real customer, real
money in sandbox's ledger.

**Latent only because sandbox has no endpoint today** (0 Stripe invocations in 24h vs production's ~77).
It activates the moment a second silo gets one — which is the direction the platform is going.

**Same root cause as [[project_webhook_mode_guard]]**, which was patched with a `livemode`-vs-`ENVIRONMENT`
guard that worked by accident of the old conflation. Decoupling P3 removed that guard when the conflation
went away. The symptom was treated; the hole was not.

**Two proposals were made and BOTH were wrong; the corrections are the useful part.**

1. *"Non-production refuses live money"* — wrong. A silo is a complete independent SaaS differentiated
   only by its audience, so sandbox must process live transactions or it verifies nothing before release,
   and staging's tenants are real.
2. *"Process an event only if the account is a tenant of this silo"* — **also wrong, and for the reason
   that is the whole point**: the SAME connected account is registered in dev AND prod
   (`acct_1TA08M21lLbLd4Y5`, verified). Both silos answer "yes, mine." Membership is necessary and not
   sufficient, because the account is not what distinguishes silos.

**PROVEN, 2026-09-23 — one purchase is already split across two silos.** S0+S1 shipped to both silos, and
three organic transactions immediately produced the clearest statement of the problem:

```
jb-orders-prod   order_cs_test_a1gXWA…            $24.20   the checkout session
jb-orders-dev    order_cs_test_a1gXWA…_upsell_1   $18.34   its downsell
```

Same order id, different silos. The session's order went to production because only production receives
Stripe webhooks; the downsell went to sandbox because the sandbox-published page called sandbox's
`/upsell/charge` **directly**. **Neither silo can render that order completely.** It also shows the S3
resolver cannot be webhook-only — a direct API call from a published page is the other way data enters a
silo, routed by whatever backend the page was baked against.

**DESIGN DECIDED 2026-09-23 — see `plans/SILO_MODEL.md`, phases S0–S6.** One shared Stripe platform
account (deliberately: a tenant's Stripe relationship must not fracture when they switch silos), the
Stripe **Customer as the silo anchor** (buyer-scoped, deduped by email), and `metadata[silo]` stamped on
everything we create as corroborating evidence rather than the sole routing mechanism.

**Smaller than the diagnosis suggests — two of the four event classes are already correct.**
`reconcile_charge_refunded` resolves the order via `find_by_payment_intent` and returns `order_not_found`
when this silo does not hold it, which IS the discriminator. `account.updated` is not silo-specific at all
— the connected account is the tenant's globally — and is already gated on `tenant_document`. What is
missing is the stamp and the Customer mapping, not a routing engine.

**The cost being accepted:** every checkout must create a Stripe Customer (today 4 of 5 production
checkout-session orders have none), so a merchant's Stripe dashboard gains a Customer per buyer.
`find_or_create_customer(email)` keeps a repeat guest buyer as one Customer rather than one per purchase.

**Not wiped.** No real tenants and every production order is test, so a clean slate remains available and
would remove the backfill — but only as a STEP of the plan, between S1 and S3.

**Resolved while planning:** a tenant CAN exist with no `stripe_keys` (non-transactional pages, lead
capture, a link hub) — but such a tenant produces no Stripe events, because a transaction needs a
connected account and that is what writes the row. So the guard is strict: reject, not retry. The one
ordering race, `account.updated` during onboarding, is already gated on `tenant_document`.

**But membership must be per ACCOUNT, not per (account, Stripe-mode).** `find_by_connect_account_id`
filters on both, and OAuth writes one row per connected mode — so a tenant who connects LIVE only (the
planned live-first onboarding) and then makes a test transaction in Stripe's own dashboard would be
rejected as foreign by a naive guard. Ask membership on the account; use the mode only to pick credentials.

**Also record the vocabulary collision**, which derailed a whole session: the author's "mode" is the
code's `ENVIRONMENT` (sandbox/production/staging); the author's "environment" is the code's `stripe_mode`
(test/live). `plans/SILO_MODEL.md` opens with the table.

### ✅ FIXED dev + prod 2026-09-23 — test-mode activity was reading as real, in two places

Reported as *"a dev subscription is showing up as a real transaction in prod."* It was, twice, and the
second one was sending email.

One prod endpoint serves both Stripe modes by design, so a tenant's TEST activity writes to the PROD
tables and **every reader of every shared table** has to enforce the isolation. Two did not:

- **Notifications** — 9 unstamped rows in `jb-notifications-prod`, all from test orders, all showing as
  "New sale" in the production bell. Fixed by stamping `mode` at the repository (five call sites build
  these; asking each to remember is how it happened) and filtering the attribute on read, with an
  unstamped row reading as **test**. Live view: 9 → 0.
- **Review invites** — 4 invites in `jb-reviews-prod`, every one minted from a `cs_test_` session, 3 still
  active, read by a `rate(15 minutes)` sweep that **emails a real customer**. One had already gone out —
  it is the "How was your Electric Scooter?" message that started the email work. Fixed by
  mode-partitioning the key and making the sweep `mode="live"` only, exactly like the abandoned-cart sweep
  which had settled the same question first. Sweep visibility: 4 → 0, nothing deleted.

**The two mechanisms are opposite on purpose** — notifications needed their existing rows to stay readable
as test, invites needed theirs to become invisible. The rule is: decide what should happen to the rows
that already exist, then pick the mechanism that produces it.

**Also established:** prod has never processed a real transaction — every order, ledger entry, invoice,
session and customer there is test. Cleaning that data up was DECLINED: it is the only evidence the fixes
work, and deleting it that morning would have left nothing to audit and the review-invite leak still
running.

**A misdiagnosis worth remembering:** orders stamp `stripe_mode`; ledger and notifications stamp `mode`.
Scanning for `stripe_mode` reported every ledger row as unstamped and the ledger was briefly blamed. It
was correct all along. Audit both spellings; prefer `mode` for anything new.

**The root cause, in the author's words (and it is the right one):** *the old architecture was ported to
the new one instead of being rewritten for it.* Under the old model `environment == mode`, so isolation
was FREE — a structural property nobody had to uphold. The decoupling removed that invariant; code
written before it kept compiling, kept passing, and silently stopped being correct. Both leaking
repositories predate 2026-08-02, and the retrofit has now taken THREE passes (2026-08-02, 2026-09-20,
2026-09-23), each by inspection, each finding more.

**Still open — ⭐ and this is the real item:** the fix has been instance-by-instance every time, including
today. `refund_requests_repository` writes to the SAME notifications table just fixed, takes no mode, and
handles money — missed within an hour of diagnosing the pattern. Two more are latent: `refunds_repository`
(table empty today) and `reviews_repository` (a test purchase could publish a review on a live
storefront). The work is to ENUMERATE the class — which tables both modes write to, and a check that every
reader of one passes a mode — not to fix a fourth instance. Full audit and the reasoning in
`plans/STRIPE_MODE_DECOUPLING.md` **P7**.

### ✅ FIXED 2026-09-26 — webhook data landed in the wrong deployment; stamp origin on the session (found 2026-09-20)

> **2026-09-23: this and the entry above are ONE problem, and `plans/SILO_MODEL.md` now holds the design.**
> Root cause named by the author: *the silo is not a modeled concept.* The decoupling split Stripe mode
> from environment in the data but never made the SILO a first-class thing — no silo on a record, no silo
> on an event, `ENVIRONMENT` absent from the webhook. "Stamp origin on the session", proposed here three
> days earlier, is exactly the missing model. Everything since has been patching around its absence.

**Confirmed again in A/B QA, 2026-09-22 — and it now blocks a feature, not just reporting.** A test-mode
purchase made from a DEV-published page (its baked CTA points at `dev.juniorbay.com/checkout`, so dev
created the session) was delivered by Stripe to the PROD webhook and written to `jb-orders-prod`:
`order_cs_test_a1LBHt…`, `status: paid`, `stripe_mode: test`,
`attribution: {page_id: page_pJO5EZjc33m, …}`. Dev's webhook logged nothing at all in the surrounding two
hours, and `jb-orders-dev` holds zero orders for the tenant.

The A/B attribution chain itself is CORRECT — the order names the control page it was bought from. But A/B
results read orders from their own deployment's table, so conversions and revenue read zero forever on dev
however much real purchasing happens. A4 ("prove the chain with a real conversion") cannot be completed
until this is fixed or a dev-side endpoint exists.

**What happens today.** Stripe delivers connected-account events to the endpoints registered on the
PLATFORM account, and dev + prod share one platform account (`sk_test`/`sk_live` are byte-identical in
`stripe-cart/dev/platform/stripe` and `.../prod/...`). The same connected account is registered in both
deployments (`acct_1TA08M21lLbLd4Y5` in `jb-stripe-keys-v2-dev` AND `-prod`), so an arriving event cannot
be attributed from the account -- both deployments legitimately know it.

With no discriminator, both once processed everything and produced duplicate orders. The fix at the time
(`plans/STRIPE_MODE_DECOUPLING.md` P3, commit 244328c) was route-by-livemode with only ONE endpoint
registered, which stopped the duplicates by starving dev of traffic entirely. Consequence: **every order,
customer, invoice and ledger entry lands in the PROD tables regardless of which dashboard created it.**
`jb-orders-dev` has never held a row; `jb-ledger-prod` holds test money.

**Likely origin:** stripe-cart had ONE server with two Stripe environments, so "environment" and "Stripe
mode" were the same axis there. Porting that webhook shape into stripe-link -- which has several
deployments -- crossed the wires. Predates the plan-document habit, so nothing recorded the decision.

**The fix (agreed 2026-09-20): stamp the origin on the session, do not split the Stripe account.**

- `metadata[mode]` = sandbox | staging | production (the DEPLOYMENT)
- `metadata[environment]` = test | live (STRIPE's)
- Both onto `subscription_data[metadata]` too, so renewal invoices carry them (the mechanism already works
  -- tips use it).
- Register the webhook endpoint on every deployment; each DROPS events that are not its own before any
  write. Unmarked events (legacy sessions, `account.updated`) default to production so nothing is lost.
- A transaction then states its own origin -- "Sandbox Live", "Production Test" -- which says both where
  the data should live in DynamoDB and where to find it in Stripe.

**⚠ The two words are currently used the OPPOSITE way round in code.** `ENVIRONMENT` is the deployment
(dev/prod) and `stripe_mode` is test/live -- the inverse of the vocabulary above. Pick one vocabulary and
write it down BEFORE implementing, or the guard gets written backwards and silently drops the traffic it
was meant to keep.

**Sequencing.** Both databases get wiped so the webhooks can be watched cleanly -- but NOT until the
subscription renewal test has been confirmed (see the HIGH QA item). Do not wipe before that data has
served its purpose.

**Do the TABLE census in the same pass (author, 2026-09-29).** There are **90 `jb-` tables** holding **0.89 MiB
between them**, and some are inherited from the old app and no longer read by anything. Deleting a dead table
is not just tidiness: every table carries CloudFormation resources and IAM, and the stack is at **441 of 500**
on dev — a ceiling this repo has already hit once (see the FIXED entry at the top of this file). Freeing
resources here is what makes room for the ones real features need, and it is far cheaper to establish which
tables are dead now, while every row is debris, than after real data lands in some of them.

**Not required:** a separate Stripe platform account per deployment. That buys perfect silos -- separate
tenants, separate connected accounts -- which is not what is wanted: real tenants live in production and
their test mode belongs in the production silo. What is wanted is DATA isolation, and that needs a
discriminator on the event, not a second account.

**Already fixed separately (2026-09-20):** the ledger and customers reads now filter by mode, so sandbox
money is no longer summed into real revenue. That closed the money leak; this item closes the routing.

**Also outstanding:** `stripe-cart/dev/platform/stripe` holds the LIVE platform key, identical to prod's.
`get_platform_secret_key("live")` returns it, so a single live event reaching dev would be processed
against the real platform account. Latent only because dev receives no traffic -- a thin thing to rely on.
Dev has no business holding a live key under any topology. Small, independent, do it sooner.

## Security

### 🔓 tenant CRUD writes trust the `tenant_id` IN THE REQUEST BODY (found 2026-10-14)

Noticed while fixing a missing tenant stamp on the Events store. The authorizer proves **who is calling**;
it does not constrain **whose partition they write to**. On every document CRUD route the handler takes the
tenant from the PAYLOAD:

* `document_route.save_document` validates the body and calls `repository.put(document)`;
* `DynamoDocumentRepository.put` builds the key from `document["tenant_id"]`.

So an authenticated tenant can POST a document naming someone else's `tenant_id` and write into their
partition. Reads are safer by construction — `get`/`list_for_tenant`/`delete` take the tenant from
`tenant_id_from_event(event)`, i.e. from the request context — which is exactly what makes the write path
the odd one out.

**Why it is here and not fixed:** this is the established pattern for every entity (products, offers,
services, collections, sites, events…), so changing it is one cross-cutting change, not a patch, and it
wants doing deliberately rather than inside an unrelated bug fix (author, 2026-10-14: "make a note of the
security risk so we can visit it later").

**The fix when we take it:** stamp the tenant server-side in `save_document` from
`tenant_id_from_event(event)` and **overwrite** whatever the body said — the same resolution the read paths
already use. Then the client's copy becomes a hint rather than an authority, and the dashboard stores that
stamp it (`services.js`, `events.js`) keep working unchanged.

**Worth measuring first:** whether any handler legitimately writes on behalf of another tenant (a platform
admin path, a stream processor reusing the same helper). `handlers/admin_*` is the place to look. If one
does, the overwrite needs an explicit opt-out rather than a surprise.

Scope: every `document_route` caller. Guard afterwards with a test asserting the body's `tenant_id` cannot
change the key written.


### ⭐ subscription renewals are recorded as orders — SHIPPED 2026-09-22

Found from a real renewal: two daily subscriptions charged successfully in Stripe (invoices `-0002`) and the
app recorded nothing — no order, no ledger entry, no notification, no email. Webhooks were fine and the
events WERE processed; `persist_invoice_event` tracks only invoices we created (`metadata.invoice_id`),
which is correct for standalone invoicing, and a Stripe cycle invoice has no such id.

Recurring revenue was therefore invisible: the money moved and the application fee was taken, but nothing in
the app knew. The ledger gap is the serious half — revenue reporting understated by exactly the recurring
portion, growing every cycle.

Renewals are now ORDERS, on the author's framing: "A subscription for Creatine means a new order of creatine
that must be fulfilled." Same table, same notification, same receipt, so the fulfilment screens show them.
Scoped to `billing_reason == "subscription_cycle"` (the first invoice is `subscription_create`, already an
order via checkout), tips excluded (a donation with its own renewal email, nothing to fulfil), and the
`order_id` derives from the invoice id so a redelivery claims the same row and cannot double-email.

Built from the INVOICE's own lines rather than subscription metadata, so it works for subscriptions created
before this existed. Checkout now also mirrors the session's metadata onto `subscription_data[metadata]` —
without it a cycle invoice arrives anonymous and can be recorded but not attributed to the offer or page
that sold it. That half is forward-looking only.

**Not yet verified against a live renewal.** The next daily cycle is the test.

### ⭐⭐ the Coupons module never created anything in Stripe — FIXED, dev + prod 2026-09-22

Plan: `plans/COUPONS_COMPLETION.md`. Started long ago, parked while the pricing rework landed, and never
recorded here — which is why it stayed invisible until the coupon element tried to use it.

**Verified:** nothing in `src/` calls `POST /v1/coupons` or `POST /v1/promotion_codes`. The ids are
synthesised in the browser (`stripe_coupon_id: ... || couponId`, `stripe_promo_code_id: ... || promo_<id>`)
and `sync.status` is the literal string `"synced"`, written by the client — while the schema says
*"Coupons are persisted only after Stripe sync succeeds."* The module was built to the shape of a
Stripe-backed feature with the Stripe half left out; `allow_promotion_codes` has always been the only
redemption path that works, and only because a code exists in Stripe that someone made by hand.

**Done (C1-C4), live on prod:** creation calls Stripe first and persists only on success, with an
Idempotency-Key per object; value/code/duration edits are refused with 409 (Stripe freezes them too);
disabling deactivates the promotion code at Stripe before the record changes; checkout applies the real id
and REFUSES with a 410 rather than silently charging full price; and `applies_to_offer_ids` is enforced
instead of stored and ignored. `plans/COUPON_ELEMENT.md` shipped with it.

**Done (C5), shipped dev + prod 2026-09-23:** targeted coupons — one personal code per named customer, each locked to
that customer at Stripe so a forwarded code is worthless. It was NOT blocked on campaign tooling after all:
the tenant already owns email software, so the platform mints the codes and exports a CSV they merge into
Mailchimp or whatever they use. A personal code travels in the recipient's link (`?coupon=…`) because one
published artifact serves everybody; the page accepts it only when it carries the campaign's own prefix.
Redemptions are counted back onto the grant from `checkout.session.completed`, so a tenant can see who used
theirs — the point of a win-back campaign.

**Still open, in priority order:**

1. ✅ **`redemption_count` read by the cap and written by nothing — FIXED + SHIPPED dev + prod 2026-09-23.**
   Fixed as **Option B slice 1** rather than as a patch: a durable `coupon_redemption` ledger row per
   successful order, keyed on the checkout session so a replayed webhook collides instead of counting
   twice, with atomic counter bumps after it. A redemption is now a successful ORDER, not an attempted
   checkout — a distinction Stripe's own counter cannot express. The cap fires and the branded 410 works.
   The evaluation half of Option B is still unbuilt and undecided.
2. **`applies_to_offer_ids` is enforced at checkout but has no editor.** C4 made offer scoping real; the
   Coupons form never had an offer picker, so the field is read and written by nothing — the mirror of the
   bug C4 fixed. Harmless today (every stored coupon carries `[]` = any offer, verified in dev), but the
   first tenant who needs a single-offer coupon cannot express it. Option B subsumes this.
3. ✅ **Revoking one recipient's code — SHIPPED 2026-09-23, not yet deployed.** `PUT .../grants` plus a
   Revoke / Restore control per recipient. Stripe first, store second, so the record can never say
   "revoked" while the code still works. A grant's status is operational, not a promise, which is why this
   is allowed where editing a coupon is refused.
4. ✅ **Product scoping — Options A AND B SHIPPED dev + prod 2026-09-23.** A's recorded blocker
   was a misread probe: `applies_to.products` DOES scope a discount, Stripe simply never echoes it back.
   A = `applies_to_product_ids` (Stripe evaluates). B = `discount.type: "tiered"` spend ladders, which we
   evaluate and hand Stripe as a one-checkout Coupon bounded by `max_redemptions: 1` + `redeem_by`.
   Verified live to the cent. Carts can also take a coupon now — `cart_checkout.py` never passed one, so
   every cart paid full price however the buyer arrived. Lesson recorded: never verify a Stripe field from
   its echo.
5. **Reclaim the disposable coupons.** They are deliberately not deleted, because delete-then-pay was
   never tested. Test it, then delete on creation and drop the `redeem_by` crutch.

**Cheapest it will ever be:** `jb-coupons-dev` and `jb-coupons-prod` both hold ZERO records, so there is no
migration — every coupon ever created can be created under the finished design.

**Two decisions already taken** (2026-09-22): a coupon is immutable until it expires, which is also Stripe's
own constraint (`percent_off`/`amount_off`/`duration` cannot be changed after creation) — so value edits get
refused rather than invented around; and when a page promised a discount that checkout cannot apply, checkout
REFUSES with a clear message rather than silently charging full price.

### ⭐⭐ HIGH — the raw CloudFront artifact URL is a public page; it should be an origin (agreed 2026-09-21)

Plan: `plans/ARTIFACT_ACCESS_BOUNDARY.md`. Sibling of the commerce item below; agreed architecture, not built.

**The invariant:** an artifact being published does not make its raw CloudFront URL a publicly accessible
page. That URL exists so CloudFront has somewhere to fetch from, not so a visitor can navigate there. SEO
identity belongs to Sites, not artifacts — which makes the SEO rule boring, and boring is the goal.

**Not fixable with noindex.** noindex asks a well-behaved crawler not to list a URL; it does not stop anyone
retrieving the page. For illicit content that is no control at all. This supersedes the earlier idea of
stamping `X-Robots-Tag` across the artifact namespace with the Worker stripping the inherited header — if
the route denies, none of that is needed.

**This does NOT close the commerce hole** (item below). The checkout href is absolute and self-contained and
checkout has no Origin/Referer check, so an abuser can host the HTML anywhere and point it at the Junior Bay
checkout endpoint; they can also attach to a free platform host, which is an authorized, self-service route.
Routing hygiene removes a channel, it creates no enforcement. Build this for correctness, not as the abuse
fix.

**Blocked on the P0 below.** Highest blast radius in the system — this distribution fronts every published
page for every tenant — so P1 logs-and-allows before it denies, and the Worker's secret header must deploy
BEFORE the CloudFront Function enforces it. Reversed, every published page 404s.

### ✅ DONE 2026-09-28 (P0 prerequisite) — post-checkout redirected a paying buyer to the raw artifact URL

Took two commits: 142e9f0 fixed the no-base case, 99d0dcb the has-base-but-no-slug case, which is reachable for
anyone because funnel attachment is deliberately best-effort. A served Site with no route for the page now gets
the Site root. The ONE remaining producer — a page on no served Site — is logged as `artifact_fallback` and is
the gate on closing the route: P1 may only deny once that line is observed never to fire.

Original entry follows.

### ⭐⭐ (superseded by the line above) — post-checkout redirects a paying buyer to the raw artifact URL

`post_checkout._next_page_url` (`src/handlers/post_checkout.py:81`) falls through to
`public_url(pages_domain, …)` in two cases: no legitimate redirect base (no verified custom domain, no
allowed origin), and — less obviously — a base exists but the funnel's next page has no slug, which happens
because funnel attachment is best-effort by design ("a failure here must never block publishing the artifact
itself"). `routes_resolve.py:52` is the other producer, but that one is vestigial; this one is live and
buyer-facing.

Close the artifact route before re-pointing this and post-purchase upsell/downsell/thank-you breaks **after
payment**, for exactly the newest tenants who have not set up a domain yet. Recorded as its own line so it
cannot be lost inside the boundary work: it is a prerequisite, and on its own it is invisible — no behaviour
change for anyone.

### ⭐⭐ HIGH — a detached page still takes money; reachable is conflated with authorized — PHASE 1 BUILT 2026-09-28, not deployed (found 2026-09-21)

Plan: `plans/COMMERCE_ELIGIBILITY.md`. Found while tracing A/B indexing, not introduced by it.

**P1 (observe, refuse nothing) is built:** `domain/commerce_eligibility.py`, wired into `checkout.py` and
`cart_checkout.py`, switched by `ELIGIBILITY_ENFORCEMENT` (`observe` default / `enforce` / `off`). It emits one
JSON line per interesting verdict in the same shape as the api_auth phase-1 measurement below. Both checkout
functions gained the `SitesTable` + `ExperimentsTable` IAM reads they were missing — without those the whole
measurement is silently `undecided`, which is the failure that looks like success.

**Three things the build settled.** Legacy Site-less pages need no migration: every page in both silos is
debris and goes in the table wipe, so P2 can refuse "no Site at all" outright. `upsell.py` is deliberately
NOT wired — it receives no `page_id` and writes `attribution.page_id = ""`, so it has no identity to measure
until the funnel screen posts one or an order lookup by `session_id` exists. And synthetic funnel page ids
(`{source}__upsell_N`) are never in a Site's `pages` map, so P2 needs a third identity case — a synthetic id
stands for its source page — or enforcement refuses every post-purchase upsell.

**Next:** deploy, watch `undecided` vs `not_attached`, and only then decide the rule is right.

**Verified:** the published artifact is publicly readable at the pages-distribution URL (200, full HTML) and
carries an absolute, self-contained checkout href — `clientID`, `offer`, `page_id`, `price_id`, `mode` all
baked in, nothing depending on the host it loaded from. `checkout.py:118` and `cart_checkout.py:89` gate on
`status == "published"` and nothing else: no Site, Host, Origin or Referer check anywhere in either handler.
`upsell.py` has no page gate at all — the word `published` does not appear in it.

**So:** a tenant can detach a page from their Site, which removes it from every hostname the platform
governs, and keep running a fully transacting storefront on platform infrastructure. Every takedown lever
today operates on hostnames; none of them reach the artifact URL.

**What still holds:** `assert_billing_in_good_standing` runs BEFORE the page check on every transacting path,
so a suspended tenant cannot take money on any surface — that is a real kill switch for the money, though not
for the serving. A detached page also bakes `noindex`, so this is a direct-link vector, not a search-
discoverable one. And `delete_page_artifacts` does remove the object on archive, so removal is possible; it
just has to act on the page rather than a hostname. Threat model is a malicious TENANT, not an outside
attacker — ids and the distribution host are not guessable, but the tenant knows their own.

**Do NOT fix it by making detached pages 404.** Preview, staging, platform administration and A/B variants
all legitimately live outside a tenant Site. In particular an A/B variant MUST transact while detached: the
CTA a visitor clicks comes from the variant's artifact and carries the variant's own `page_id`, which is what
`order.attribution.page_id` reads for conversion attribution.

The rule instead reuses A2's `identity_page_id` — a page is eligible when the identity it carries (itself, or
the control it is a variant of) is attached to a Site. Phase 1 is observe-only: log where a checkout WOULD be
refused without refusing it. Refusing a legitimate checkout is worse than the hole, and nobody has measured
what real traffic on these paths looks like.

**Separate, do not conflate:** the same URL is also an unguarded SEO surface. That fix is an origin
`X-Robots-Tag` over the whole artifact namespace plus the Worker stripping the inherited header and setting
its own from `route.noindex`. It does nothing about commerce, and this item does nothing about indexing.

### ⭐⭐ HIGH — the API never verifies who is calling — PHASE 2 (enforcement) STILL OPEN; phase 1 measured it 2026-09-25 (found 2026-09-15)

Noticed while smoke-testing a newly deployed endpoint on prod, NOT introduced by it. This is repo-wide and
pre-existing.

**What was verified, concretely:**

- `template.yaml` defines no `Auth:`, no `Authorizer`, no `DefaultAuthorizer`. The RestApi has none.
- `tenant_id_from_event` (`stripe_link/common.py:128`) reads the tenant from, in order: the JSON body, `?
  tenant_id=`, `?tenantID=`, `X-Tenant-Id`, `X-Client-Id`. All client-supplied.
- The `Authorization: Bearer` header the dashboard sends on every request (`api/client.js`) is named in the
  CORS allow-list and **read nowhere else in `src/`**. There is no JWKS fetch, no token decode, no signature
  check anywhere in the repo.
- `POST /pages`, `POST /offers` and `POST /tip-jar` with no credentials all return **400** ("tenant_id is
  required") rather than 401/403 — the Lambda ran. Supplying a tenant_id is what the handler is waiting for.

**So, on the face of it:** anyone who knows or guesses a tenant_id can call the tenant-scoped write endpoints
as that tenant. `require_capability` does not help — it reads the tenant's plan, it does not establish who is
asking.

**The open question is now CLOSED (2026-09-23).** That "something outside this repo might be checking the
token" was the one thing that could have made this a false alarm. It is not:

- The dev API stage has **no WAF** — `get-stage` returns `webAclArn: null`, and `template.yaml` names no
  `WebACL` anywhere.
- `dev.juniorbay.com` is a **REGIONAL** API Gateway domain (`distributionDomainName: null`), so there is no
  CloudFront distribution in front of it and therefore no CloudFront function to run a check in.
- The same unauthenticated request answers identically on the execute-api URL and on `dev.juniorbay.com`,
  which is the base the dashboard itself uses. Nothing sits between the browser and the Lambda.

Also re-confirmed in code on 2026-09-23: the five `Authorization` hits in `src/handlers/` are all *outbound*
(`Basic <key>` to Stripe) or CORS allow-lists. Nothing reads an inbound token. A cross-tenant WRITE still has
not been attempted, and still should not be against prod — but the reason to doubt the finding is gone.

**Two things that sharpen the blast radius:**

- **Payment redirection is the worst case, not data exposure.** `/stripe/keys` accepts POST/PUT and
  `save_keys` writes to whatever tenant_id the payload names (`handlers/stripe_keys.py:19`). Overwriting a
  tenant's Stripe keys points their checkout at somebody else's Stripe account. That outranks the read paths.
- **Customer PII is now on more endpoints.** `GET /coupons/{id}/grants` (shipped dev 2026-09-23) returns
  recipient **email addresses** alongside their codes. `/customers` and `/leads` already did, so this is new
  in extent rather than in kind — but each addition raises what one guessed tenant_id is worth. Verified
  live: `GET /coupons/probe/grants?tenant_id=…` answers 200 with no credentials.

**Deliberately not patched per-endpoint.** Locking down the grants route while 257 others stay open would
look like a fix and not be one. The boundary has to be drawn once, at the API.

**Why it matters more now than last week:** provisioning endpoints create real, externally-visible things. A
tip jar provision writes four documents and claims a GLOBALLY UNIQUE platform subdomain that is never
recycled by design. Squatting those under another tenant's id is the kind of damage that cannot be fully
undone by deleting rows.

**RE-MEASURED 2026-09-28, and the answer changed.** Three days of traffic, both silos, every log group:
**1,546 samples** (the 2026-09-25 read had 20). `tenant_mismatch = 0` and `unreadable_token = 0` — the
precondition this plan set for enforcing is MET. But the 21 `no_token` records are not misclassified public
routes, which is what the measurement existed to rule out: **nine of prod's ten land inside 3.7 seconds across
eight different dashboard screens**, which is one dashboard page load, not a probe.

**The blocker is now specific and small: the dashboard treats the token as optional.**
`dashboard/src/api/client.js:221` sends `Authorization` only `if (session?.access_token)`, while
`getTenantId()` falls back past the session to localStorage and then to a hardcoded `"tenant_demo"`. The
session lives in sessionStorage (per-tab); the tenant id in localStorage (persists). So a fresh tab sends
tenant-scoped requests with a tenant id and no token — 200 today, **401 on every screen** once the authorizer
lands. The client fix must ship BEFORE the authorizer, same ordering as the artifact boundary.

**Client fix built 2026-09-28 (undeployed):** session moved to localStorage with a migration from
sessionStorage, and `apiRequest` now refuses to send a tenant-scoped request without an `access_token`
(`anonymous: true` opts in the five `/auth/*` calls). Decided with the user: localStorage over a per-tab
session, so the token lasts as long as the tenant id it travels with.

**A correction that came out of that fix, and it downgrades the measurement.** The shadow logger decodes
claims WITHOUT checking signature or expiry, so `would_allow` counts EXPIRED tokens as fine — and nothing
refreshes. `handlers/auth.py:295-296` returns `refresh_token` and `expires_in` and **neither is read
anywhere**; there is no `/auth/refresh` route. A Cognito access token lasts an hour, so after enforcement an
open dashboard starts 401ing about an hour in, wherever the session is stored — and moving it to localStorage
makes sessions live long enough to reach that, which is the price of fixing the token-less tab. **A refresh
path is therefore a hard Phase 2 prerequisite, not Phase 3 polish:** one `POST /auth/refresh` using Cognito
`REFRESH_TOKEN_AUTH`, plus a client that retries once on 401. Read `would_allow = 1,340` as "carried a
token-shaped thing", not "would have been admitted".

**Refresh BUILT 2026-09-28 (undeployed).** `POST /auth/refresh` + proactive client renewal two minutes before
expiry, single-flight, one retry on 401, and a `jb:session-ended` event so the store returns to the login form
instead of leaving a rendered dashboard whose every screen fails. Pool verified to allow
`ALLOW_REFRESH_TOKEN_AUTH` (30-day refresh, 60-minute access). No new IAM: `initiate_auth` is an
unauthenticated Cognito API. **What remains for Phase 2 is the authorizer itself.**

**Phase 1 built 2026-09-25** — `plans/API_AUTHENTICATION.md`. The boundary is written down as data in
`stripe_link/api_auth.py`: 58 public routes of 202, classified per METHOD (`POST /leads` is a stranger
filling in a form, `GET /leads` returns those strangers' addresses), failing CLOSED so an unclassified
route is private. A shadow logger in `tenant_id_from_event` — the funnel every handler already passes
through — reports what an authorizer would have done, and enforces nothing. Phase 2 attaches the Cognito
authorizer once the logs are quiet.

**The fix is not small**, which is why it is recorded rather than attempted: a Cognito authorizer on the
RestApi, `tenant_id` derived from the verified claims instead of the request, and every handler that calls
`tenant_id_from_event` re-pointed at it — including the genuinely public endpoints (`/purchase/manage`,
`/leads`, published-page checkout) which must keep working WITHOUT a token and therefore need the boundary
drawn explicitly rather than by omission. Pre-launch is the cheapest time.

### ⭐⭐ stop returning the Connect OAuth token ciphertext to the browser — SHIPPED dev+prod 2026-08-30 (175bce7)

`SENSITIVE_FIELDS` (src/stripe_link/security.py) is a DENYLIST that never grew with the
schema. It lists only the BYO-key era fields:

    secret_key, secret_key_ref, webhook_secret, webhook_secret_ref

When Connect OAuth was added later, `connect_access_token_ref` and
`connect_refresh_token_ref` were introduced (encrypted at stripe_connect.py:274,281) but
nobody added them to the list. So `redact_sensitive_fields` runs on every response path,
dutifully masks the four fields it knows about, and passes the two Connect refs through
in full KMS ciphertext.

Three endpoints ship them to the dashboard:

  - stripe_keys.py:34,51        GET/PUT /stripe/keys
  - stripe_connect.py:315,328,356  connect status
  - billing.py:63              /billing/connect-card

Severity: NOT directly exploitable — the values are `kms:v1:` envelope ciphertext and
decrypting needs KMS permission the browser does not have. But these are the tenant's
Stripe OAuth tokens, the highest-value credential in the system, and they have no reason
to leave the backend. One over-broad key policy, one log sink, or one support screenshot
away from mattering. Treat as defence-in-depth, not an active incident.

NOT a problem, for the record: `publishable_key` (pk_live_...) appears in these payloads
and is meant to be public — it ships in every checkout page's client JS. Nothing to
rotate there.

DONE (175bce7): both fields added to SENSITIVE_FIELDS. The naive two-line version would
have introduced a WORSE bug -- stripe_connect.status_handler spreads the client body into
its write (**document), so once a mask exists any caller echoing back a redacted GET would
persist "********" over the stored ciphertext and destroy the connection. So the restore
guard is now shared and driven by SENSITIVE_FIELDS itself (security.restore_redacted_fields),
applied in both stripe_connect.py and stripe_keys.py. tests/test_secret_redaction.py pins
the whole field set so the denylist cannot drift again. Confirmed on sandbox and prod:
refs read "********", and saving keys leaves the account connected.

STILL OPEN (the better fix): invert to an ALLOWLIST — build responses from the fields
the UI actually needs rather than subtracting the ones it must not see. A denylist fails
silently and invisibly every time the schema grows, which is exactly what happened here.
Pairs naturally with hiding the raw JSON panels (below).

### MEDIUM — Junior Bay Partner Program (design locked 2026-09-06)

Turn the tenant base into a distribution network: any merchant can refer businesses to Junior Bay and earn
a share of the platform fees those businesses generate. **Junior Bay pays only when Junior Bay is paid** —
commission is a percentage of collected platform fees, never a per-signup bounty, which makes fraud
self-defeating (a fake tenant that never sells generates nothing to pay on).

Full design in **`plans/PARTNER_REFERRAL_PLAN.md`**. Locked: 20% for 12 months then a 5% lifetime tail;
first-touch attribution stamped write-once at registration; the commission clock starts at the referred
tenant's **first qualifying sale**, not signup; v1 pays account credit only, with the balance modelled as
cash-capable from day one.

The foundation already exists and is why this is worth doing here: the append-only ledger is per-tenant and
idempotent and already records `platform_fee` on every sale, the fee rate is server-authoritative, and the
email footer shipped 2026-09-06 is already on every free tenant's outbound mail.

Three things to settle before building:

- **Does `?ref=` survive the signup round-trip?** Captured client-side on a static homepage, it has to
  reach `register_tenant` through the auth redirect. If that flow round-trips a hosted auth UI, query
  params can be dropped. A broken chain here is invisible — it looks exactly like nobody referring anyone —
  so verify it against the real flow FIRST.
- **The redemption gap.** `application_fee` is collected atomically at charge time, so credit cannot
  retroactively offset a fee already taken. Credit can cleanly pay a Premium invoice; a free tenant who
  never upgrades has nowhere to spend it. Either accept that (it drives upgrades) or bring the cash rail
  forward.
- **The footer must revert to quiet wording.** What shipped is promotional ("Want to start your own online
  store?"), which is too much on a customer's receipt once it also earns the merchant money. It becomes
  "Powered by Junior Bay" with the code invisible in the link, and the destination page does the selling.
  Counsel should review the final copy — an earning link is a material connection under FTC guidance.

Also note: a commission accrues to the *partner's* ledger from the *referred tenant's* sale — the one
deliberate cross-tenant write in the system. It needs to be an explicit reviewed exception, not a side
effect of passing a different `tenant_id`.

### MEDIUM — modify the Leads screen (raised 2026-09-04, details to come)

Leads now arrive from two sources — the inline lead form and a Page Ribbon's gated download — and all three
shapes (email only, phone only, both) were confirmed captured on 2026-09-04. The screen does its job but
was built before the ribbon existed.

Author will specify. Things visible from the current screen that are worth raising when they do:

- **A lead does not say where it came from.** Ribbon downloads store `provenance.source = "page_ribbon"`
  and the `section_id`, but the card shows neither, so a tenant cannot tell a form fill from a download.
- **The card title is whichever field exists** — an email address for one lead, a bare phone number for the
  next. Fine for three leads, hard to scan at three hundred.
- **No search, and status filter only.** The other list screens moved to the shared indexed-list machinery
  (paged projections + server-side search); this one did not.
- **Which page or offer produced it** is shown as the offer name only.

### MEDIUM — look deeper into the visual picker (Offers + Page Ribbon, 2026-09-04)

`SelectorCard.vue` was extracted when the ribbon's page picker, written by copying the Offers item
selector's classes, diverged from it — images cropped where the original's did not, and the title was
clipped out of a card whose rows were sized for a price line it never had. Both now render one component.

What the extraction did NOT settle, and should be looked at properly:

- **`contain` vs `cover`.** `contain` shows the whole product, which is the point of a visual selector, but
  leaves neutral space around off-ratio images. Offers' grid changed appearance as a side effect. Either
  tune the image row height, or decide per-screen — but a `fit` prop would let the two diverge again,
  which is what the extraction removed.
- **Whether the two selectors should share more than the card.** Both have a search box, an empty state, a
  scroll region and a footer; only the card is shared today.
- **Other pickers that predate this.** `coupon-selector-grid` and `wizard-offer-list` are the same idea
  with their own markup, and were not touched.
- **The overlay variant.** Currently a boolean prop. If a third caller wants something between the two
  layouts, that flag becomes a mode and wants naming rather than extending.

### MEDIUM — audit for silent agreement failures (framing agreed 2026-08-30)
- **New instance, 2026-09-01:** `handlers/offers.py` documented that the offer label and slug come from ONE
  OfferSemanticModel "so they can't diverge" — but a tenant-typed name bypassed the model while the slug kept
  deriving from products ("Workout Bundle" -> `dietary-supplement-bundle`). Stated invariant, nothing enforcing
  it. Fixed + asserted.
- **Related debt — RESOLVED 2026-09-01.** The slug rules now live in `domain/slugs.py` + its mirror
  `composables/slugs.js`, and `tests/test_slug_parity.py` runs BOTH over `tests/fixtures/slug_cases.json`.
  Note the technique: an algorithm can't be shared across runtimes the way `composition_rules.json` is, so
  the FIXTURES are shared instead. Verified the guard actually bites by breaking the JS deliberately.
  `smartOfferSlug`/`smart_offer_slug` (the semantic-model half) is NOT yet covered by fixtures — it needs a
  product/service model as input, so its cases are a bigger fixture. Next candidate.

Not a general bug hunt. Every defect found on 2026-08-30 shared one shape: TWO THINGS THAT
MUST AGREE, WITH NOTHING FORCING THEM TO. All four were silent -- no error, no failing test,
no broken build. Three shipped to prod.

  1. styles.css had an unterminated `/*`. A CSS comment runs to the next `*/`, 65 lines
     later, so nine rules were commented out. Valid CSS, so the build passed. (e65a4e6)
  2. MediaListField bound :disabled="busy" with busy = ref(""). Vue's includeBooleanAttr
     treats "" as TRUE for boolean attributes (HTML disabled="" means disabled), so every
     button was permanently disabled. (d4b1d35)
  3. SENSITIVE_FIELDS was a denylist that never grew with the schema. Connect OAuth token
     refs added later were never listed, so they shipped to the browser in full ciphertext
     on three endpoints. (175bce7)
  4. schemas/UserPreferences.schema.json declares additionalProperties:false and other
     constraints that NOTHING enforces -- the file is never loaded at runtime or in tests,
     and the hand-written validator does not police unknown keys.

The audit is therefore mechanically searchable rather than open-ended. Look for:

  - hand-maintained lists that mirror a schema or document shape (denylists, allowlists,
    field tuples, enum copies) with no test pinning them together
  - schemas/*.schema.json files that nothing loads -- which ones are enforced, which are
     merely aspirational documentation? Say so in each file.
  - build/lint steps that accept malformed input silently. CSS is the known one; check
    whether the Vue/Vite pipeline warns on anything comparable.
  - client-side copies of server-side constants (see the Phase 2 warning in
    plans/DEVELOPER_MODE.md -- the diagnostics bundle must reuse SENSITIVE_FIELDS, not
    restate it)
  - boolean-ish bindings where the falsy value is "" or 0 rather than false

The cure already exists in the repo and generalises: OfferSemanticModel pins its validator
to its schema with a test (domain/semantic_schema.py:5; documents.py:1764 -- "the validator
IS the schema"). Adopt that wherever a second source of truth is found, or delete the
second source.

Caveat for whoever picks this up: the density found on 2026-08-30 partly reflects that one
area was being read very closely that day. Do not assume it is uniform across the codebase
-- sample broadly before concluding anything about overall quality.

### MEDIUM — stop storing credentials nothing reads (audit stripe_keys document, 2026-08-30)

Fallout from the redaction fix: three credential fields on the stripe_keys document are
written and never consumed. Each is blast radius with no upside.

  connect_access_token_ref   written stripe_connect.py:274, read NOWHERE
  connect_refresh_token_ref  written stripe_connect.py:281, read NOWHERE
  webhook_secret_ref         written/redacted in stripe_keys.py only; signature
                             verification uses get_platform_webhook_secret
                             (stripe_webhook.py:66,152,182), never the tenant's

Why they are unused: connected tenants call Stripe with the PLATFORM secret key plus a
Stripe-Account header (checkout_credentials, stripe_platform_secrets.py:136-149), and
Connect webhooks arrive at the platform endpoint signed with the platform secret. Note the
Standard-account OAuth access_token is effectively a live secret key for the connected
account, so this is real credential material, not a token of convenience.

Still genuinely used, do NOT remove:
  secret_key_ref    the BYO-keys fallback path for tenants who never connect via OAuth
                    (checkout_credentials' second branch). Unused by CONNECTED tenants
                    only. Retiring it is a product decision about whether BYO onboarding
                    stays supported -- not a cleanup.
  publishable_key   BNPL on-page messaging (publishing.py:897, html.py:1348/1433/2392);
                    documents.py:1325 also requires it OR connect_account_id to validate.

Decide per field: stop persisting it, or write down why it is retained (e.g. refresh
tokens kept for a future token-refresh flow). Whatever is kept stays in SENSITIVE_FIELDS.

Prereq/related: the allowlist rewrite in the HIGH item above -- doing both together means
touching the response shape once.

### MEDIUM — pre-launch QA: lead-capture end-to-end verification

The lead rail is more complete than assumed (see FORM_BUILDER.md §2.5 correction), so this is
VERIFICATION, not repair. Exercise each shipped action against a published page, not just the dashboard:

  capture_email / capture_phone / capture_email_phone
    - submit valid -> lead lands in LeadsTable and appears on the Leads screen
    - omit a required field -> server rejects (client attrs bypassed; post directly)
    - send an undeclared field -> silently dropped, not stored
    - email without "@" and phone without a digit -> rejected
    - oversize: >25 fields, >2000-char value -> rejected
    - honeypot filled -> HTTP 202 accept-and-drop, nothing stored
    - same idempotency_key twice -> one lead, second returns "duplicate"
    - both GDPR opt-ins recorded correctly, independently
  call_number / external_url
    - CTA renders and navigates
    - KNOWN: neither records a lead (tel:/redirect only), so nothing reaches the Leads screen.
      Confirm that is intended -- call tracking is how lead-gen businesses in these verticals
      actually measure, and its absence may be a product gap rather than a QA finding.

KNOWN DEFECT, do not re-report: fields render with placeholders derived from the field name and no
<label>. Live in production, fixed by FORM_BUILDER P0/P1.

### MEDIUM — Junior Bay Courses: sell knowledge from the same storefront (raised 2026-09-07)

`../sam/image-processing` (see docs/EXTERNAL_SERVICES.md) is a thin utility: presign, copy, resize
photos with sharp. Non-images are stored and served verbatim -- no transcode, no adaptive streaming.

Fine for hero video. NOT fine for the online-course direction the author intends it to carry:

  - no transcode -- every student streams the tenant's original file at full bitrate, no adaptive
    quality, no bandwidth ladder
  - `/upload/multiple` is presigned-POST only; the multipart branch exists in createUpload.js but is
    not on the path stripe-link uses. S3 caps a single POST at 5GB, and reliability degrades long
    before that on a phone
  - no HLS/DASH packaging, no thumbnails/poster frames, no duration or dimension metadata for video
  - no signed/expiring playback URLs, so course video would be as public as a hero clip

**Reframed and raised to MEDIUM 2026-09-07 — full design in `plans/COURSES.md`.**

The framing changed, and it changes what gets built. This is not a video delivery service; it is
**knowledge as another thing a tenant can sell**, through the storefront, checkout, customers and
analytics they already have. The pitch is *"you already have a store, now sell a course from it"* —
which is a different and much stronger position than competing with Teachable or Kajabi.

Three things the earlier note did not have:

- **Entitlement is NOT the delivery mechanism.** Commercial rules (purchased, subscription, enrolled,
  drip, free preview) live above a video system that knows only *"user X may access resource Y"*. Half of
  that is already built — `downloads.serve_handler` does exactly this for paid downloads.
- **⚠️ CloudFront signed cookies will not reliably work here.** A published page can be served from a
  tenant's custom domain, `*.jbay.uk`/`*.jbay.be`, or the platform host, so a cookie set for a media
  distribution is a THIRD-PARTY cookie — blocked by Safari, being removed by Chrome. The textbook AWS
  answer assumes player and media share an origin; here they usually will not. Signed-manifest is the
  recommended alternative. **This blocks Phase 1 and must be settled first.**
- **Video costs DELIVERY, not storage** — a different business from images. Instrument GB delivered from
  day one, and do not bury it inside an unlimited $19/month plan before that ratio is known.

Sequencing also inverted: build the video primitive BEFORE the course product. It is independently
useful, and designing curriculum against a delivery layer that does not exist yet is backwards.

**Live streaming is Phases 5-6 of the same plan, not a separate feature** (addendum, 2026-09-07). VOD and
live differ only in the backend -- MediaConvert processes a file, MediaLive continuously processes a feed
-- and both emit HLS, so one player and one commerce layer serve both. Live events, paid workshops and
subscriber-only broadcasts are the existing offer -> payment -> entitlement chain with a different
resource on the end. Live -> VOD then sells the replay with no new infrastructure.

**Phase 7 is Livestream SEO** (2026-09-07): `BroadcastEvent` markup makes a stream ELIGIBLE for Google's
LIVE badge, and Google's Indexing API can be told to crawl at start and at end. Eligibility and timing,
not a ranking boost -- but a live event is worthless to discover an hour late, so timing is the value.
Livestreams are one of only TWO things the Indexing API officially supports (the other is JobPosting), so
this is well-supported rather than a trick. The URL survives the broadcast and becomes the replay, which
is the SEO flywheel and the clearest instance of the Attention primitive yet.

**Phase 8 is IndexNow / Bing**, and it is SMALLER than Phase 7 despite looking bigger from outside: SEO-15
already scopes an IndexNow submitter, so this adds the live transitions as extra triggers rather than a
new integration. Microsoft explicitly names "Live Stream Announcements" as an IndexNow use case, and one
submission reaches multiple participating engines -- so there is no separate Yahoo integration to write.

It is also EASIER to automate than the Google path, for a concrete reason: Google's Indexing API needs a
service account owning a Search Console property (an account-level relationship per tenant domain), while
IndexNow needs a key FILE at the domain root -- a publishing operation this platform already performs. It
may therefore ship before Phase 7. Be more cautious about the payoff though: Bing documents no LIVE-badge
equivalent, only rapid discovery and video indexing.

The philosophy to hold: build ONE live-discovery system and broadcast through the appropriate protocols,
not "Google SEO + Bing SEO + Yahoo SEO".

Its architectural consequence lands in Phase 5, not 7: published pages are STATIC S3 artifacts that change
only when a human saves them, and a live page must change state three times at event-driven moments with
the markup in the SERVED html. So the publish pipeline has to become triggerable by the stream lifecycle.
Design that in Phase 5.

Two hazards recorded there because they are not obvious from the architecture: a MediaLive channel bills
for every hour it RUNS, so a tenant who forgets to end a stream burns money all night (needs idle-stop and
a hard maximum, not a reminder); and the real barrier is that MediaLive ingests RTMP, so the tenant needs
OBS -- which most small tenants do not have. **AWS IVS is likely the better fit** for "small tenants go
live occasionally" and should be evaluated before committing to MediaLive.

Still open, and only for Phase 1: grow this service (MediaConvert + HLS) or adopt one (Mux, Cloudflare
Stream, api.video). Phases 2-4 are the same work either way. Nothing in the current design blocks either
path, and the size ceilings are deploy-time parameters rather than code (b7a0f27 in that repo).

### MEDIUM — icon-picker is an imperative DOM helper, not a Vue component (noted 2026-08-31)

`dashboard/src/icon-picker.js` exports `showIconPicker(current, onPick, title)` — a function that builds
and tears down its own DOM, called imperatively from templates. Everything else in the dashboard is a
Vue component. Consequences: no reactivity, no `v-model`, state lives outside Vue, it cannot be styled
by the app's scoped rules, and each call site passes a callback instead of binding a value.

Convert to a component (`shared/IconPicker.vue`) with `v-model` + a `title` prop, then update every
call site. Callers today: trust badges, and the countdown start/end icons (wired to the existing helper
2026-08-31 so the countdown at least matches trust-badge behaviour).

Not urgent — the helper works. It is an architectural inconsistency, and the kind that quietly spreads
as more icon fields appear.

### Form Builder — plan plans/FORM_BUILDER.md, 2026-08-30, not built

An EXTENSION of lead capture, not a new subsystem: `lead_capture.fields[]` is already declared,
validated and rendered, and `lead_submission.fields` is already a free-form dict, so richer forms need
NO storage change. Decision: NO `Form` entity -- the Product is already the reusable unit, and a field
list is "what is collected", which the offer/product rule puts on the product.

Found while planning:
  - `field.type` is not an enum (any string validates; the renderer silently falls back to "text")
  - every field renders as `<input>` -- no textarea/select/checkbox/radio
  - labels are DERIVED FROM THE FIELD NAME and used as placeholders. That is a live accessibility
    defect in shipped code, not just a missing feature -- it affects today's email capture
  - no dashboard UI at all (stores/products.js hardcodes the field list per action)
  - submissions are NOT validated against declared fields; `required` is client-side only

Multi-step (quiz-funnel) forms are FIRST-CLASS, not deferred (plan 4a): one question per screen, card
options, auto-advance, contact last. A flat form is just one step, and `fields[]` normalizes to
`steps:[{fields}]` so there is no migration. Get the nesting into the schema at P0 -- retrofitting steps
into a flat renderer means rebuilding it. `form_id` is inert (written, never read): remove the prompt
rather than auto-generating a value, since product_id already identifies the form.

Resilience/"continue later" = a CLIENT-SIDE localStorage draft (TTL, cleared on submit), NOT server-side
partials: "save but don't use" fails under GDPR because storage is processing (Art. 4(2)), and partial
rows would pollute the leads list and entitlement gate. Cross-device resume needs an identifier, so it is
only reachable post-contact -- i.e. the already-consent-clean abandoned-funnel capture. Drafts MUST be
tenant-namespaced: every creator page shares the jbay.page origin in the VISITOR's browser, same hazard
as the sl_cart_id_* keys.

P3 EXTENDS the existing validator: `validate_and_extract_fields` (domain/leads.py:48) already enforces
declared-only, required-present, email/phone shape and size caps. `options[]` membership for
select/radio must ship WITH that renderer -- an unconstrained choice field is a free-text field in
disguise. Retires `open_form` + `form_id`, which with
`social_redirect` takes the action vocabulary from seven to five, both by removal.

### ✅ FIXED 2026-09-25 — the default favicon was a 30KB 200x200 PNG on EVERY published page (found 2026-09-23)

Found while checking the footer mark on the new email template; the author immediately spotted the larger
consequence: **the same asset is the default favicon for every published page**, so this is page weight on
tenant landing pages, not an email detail.

**Verified, 2026-09-23:**

- `default_favicon_url()` (`platform_config.py:47`) returns `{public_asset_base_url}/icon/favicon.png`, and
  `public_asset_base_url` is `https://images.juniorbay.com` in **both** dev and prod app_config. The email
  signature's `SIGNATURE_LOGO_URL` is that same literal URL. One asset, both surfaces.
- `curl` on it: **HTTP 200, `content-length: 30115`, a 200x200 PNG**.
- It is rendered at `width="20"` in email and linked as `icon` / `shortcut icon` / `apple-touch-icon` on
  every page (`render_favicon_tags`, `html.py:7305`) — one fetch, three tags.
- **No `Cache-Control` header at all.** Response carries `content-type`, `content-length`, `last-modified`,
  `etag`, and nothing else, so caching falls to browser heuristics rather than an explicit directive.
- `last-modified: Thu, 07 May 2020` — the asset predates stripe-link entirely.

**Why it matters more than 30KB sounds.** A favicon is fetched on first paint of every page, competing with
the LCP image for connections. 30KB for something displayed at 32x32 is roughly 15x oversized; a 32x32 or
40x40 PNG of the same mark is ~2KB. This lands squarely in the lane the font work already moved a real page
+18 PageSpeed points in — and unlike fonts, it is one file and one config value.

**Why it is not fixed here.** `images.juniorbay.com` is served by the sibling `../sam/image-processing`
repo, and this repo only holds the URL. The CDN ignores resize parameters (`?w=40` returns the identical
30115 bytes) and no smaller variant is published, so the fix is to publish a properly sized asset there.

**The work:**

1. In `image-processing`: publish `icon/favicon-32.png` (~2KB) and keep the 200x200 for `apple-touch-icon`,
   which genuinely wants ~180x180. Set an explicit long `Cache-Control` (a favicon is immutable in
   practice; if it ever changes, change the filename).
2. Here: `render_favicon_tags` emits the small file for `icon`/`shortcut icon` and the large one for
   `apple-touch-icon` — today all three point at the same 30KB file.
3. Email: point `SIGNATURE_LOGO_URL` at the 40x40 (2x of its 20x20 render).

`tests/test_platform_signature.py` pins the current URL, so step 3 will fail loudly rather than drift.

**Done, 2026-09-25.** All three steps:

1. Published `icon/favicon-32.png` (**2,993 bytes**) and `icon/favicon-40.png` (3,928) to
   `s3://images.juniorbay.net`, both with `Cache-Control: public, max-age=31536000, immutable`. Added as
   NEW keys — the 200x200 is untouched, so nothing that already points at it broke. Verified over the CDN.
2. `render_favicon_tags` emits the 32 for `icon`/`shortcut icon` and the 200 for `apple-touch-icon`, which
   wants a big square and is only fetched when someone adds the page to a home screen. The split applies
   to the PLATFORM DEFAULT only: a tenant gave us one file at one size, and deriving a "-32" URL from it
   would 404. A deployment whose config predates the small asset falls back to the large one.
3. `SIGNATURE_LOGO_URL` is the 40 — the 2x of its 20x20 render.

**90% off the file every published page fetches on first paint**, and the apple-touch-icon left where it
costs nothing. The 180x180 the entry suggested was not published: at 28,578 bytes it is 5% smaller than
the 200x200 and would have been a second near-identical asset for no gain.

### ⭐ HIGH — add the font service to published pages — SHIPPED dev+prod 2026-09-08 (plan plans/FONT_SERVICE.md §12)

**DONE:** pages emit the stylesheet; presets carry pairings; per-page picker in Page Settings → Appearance;
catalogue audited (34 families, zero broken entries) and the picker widened 11 → 31; Source Code Pro and
Source Sans 3 moved to variable; every pairing subset to Latin — **4,228 KB → 1,344 KB** weighted by preset
usage, which moved a real page +18 PageSpeed points.

**STILL OPEN, tracked in the plan, not here:**
- §9's tenant-wide preference **UI** (the four-level resolution order it feeds is already live)
- §10 font import (TTF→WOFF2) — the only step with a legal surface, deliberately last
- **The CORS failure is unexplained** (§12e). `fs=true` embeds the bytes and removes the request rather than
  explaining it; every server-side layer measures correct from the user's own machine while their browsers
  still refuse the header. Read §12b's ruled-out list before re-investigating.
- The font stylesheet is **never edge-cached** — every first load invokes a Lambda for a render-blocking
  resource. Seven pairings could be pre-generated as static CSS behind a real CloudFront distribution, which
  would also let the service serve its own font files and close the two-host split (§12e).

The original entry follows.

### The stack is 99.4% full — 6,047 bytes left (measured 2026-10-09)

`993,953 / 1,000,000`, read from the deployed stack with `get-template --template-stage Processed`. One
more route fits. Not two. Full write-up in **`plans/TRANSFORM_BUDGET.md`**.

**Neither hypothesis was right.** All 46 tables are **3%** of the template, so deleting them buys 31KB
and they are all in use. 14 of 72 functions were never invoked in 30 days, but they are `registration`,
`booking`, `custom-domains`, `reviews-public` — features nobody has used yet on a pre-launch stack, not
dead code.

**The problem is 84 environment variables on every function** — 4,887 bytes each, **362,538 total, 36%
of the budget**. `jb-support-contact` carries the names of all 46 tables. Measured by the repository
factories each handler actually calls, the median handler needs **2** table vars and the heaviest
(`stripe_webhook`) needs 22. Moving them out of `Globals` is worth **~267KB (27%)**, taking headroom
from 6KB to ~270KB.

**Tractable because the analysis exists**: `tests/test_table_grants.py` already computes which handler
reaches which table transitively, and caught exactly what `OrdersFunction` needed when the refund route
landed. Incremental, heaviest first, every deploy strictly smaller.

**The risk**: a missing env var is a RUNTIME failure, not a deploy failure. Extend the grant test to env
vars BEFORE converting anything — a conversion that outruns its test is how this becomes an outage.

### The textable voucher — a card terminal that is a link (noted 2026-10-09, client request)

A cash-only service business with no POS wants to take cards. The request arrived as "a textable coupon";
the need is card acceptance without hardware or a merchant account. Full write-up in
**`plans/TEXTABLE_VOUCHER.md`**.

**Mostly already built.** Published page on a free `*.jbay.be` host, business NAP, `offer.discount`, and
a `buy` CTA. "Dumb" vs "smart" is the `call` vs `buy` CTA type the composition design already enumerates.
Payment happens AFTER the service from the same link, which dissolves both redemption and
chargeback-before-delivery — paying is redeeming.

**Missing: two things.** A real `expires_at` with SERVER-SIDE enforcement (`offer.context` is a
deprecated enum with no date), and a compare-at render (`~~$80~~ $70`) in the shared price card. Days.

**Build it as a `voucher` GOAL**, not a document type — `Coupon` already means a Stripe discount code
with `stripe_coupon_id`, and a second Coupon would be ambiguous in the UI and in every conversation after.

**Do first, costing nothing:** get her live on what exists — Stripe connected, service priced, page
published, link texted. Warn her that Stripe IS the merchant account (self-serve, no hardware), that it
will verify her and a cash business often has loose ends, and that ~$2.33 of a $70 service goes in fees
with none of Stripe's returned on a refund.

Priority unset — a real client is waiting, so this is the author's call rather than mine.

### LOW — Junior Bay as an MCP server for Claude (noted 2026-10-09)

Expose the platform as Model Context Protocol tools so a tenant can operate their store conversationally:
what sold, which orders, build me a landing page for this product. Full write-up in
**`plans/MCP_SERVER.md`**.

**Why it fits better than it sounds.** 34 JSON schemas and a JSON-first architecture, and
`plans/AI_AND_COMMERCE_ARCHITECTURE.md` already locks "AI page-gen emits schema-valid JSON not HTML" —
MCP is the delivery surface for something already designed. It also needs no new API Gateway resources,
so unlike every other integration it does not wait on the SAM transform limit.

~~**The prerequisite is Phase 2 of `plans/API_AUTHENTICATION.md`**~~ — **CLEARED 2026-10-11.** The
authorizer is enforcing: a private route with no token returns 401 on dev AND prod (verified 2026-11-01).
Nothing blocks this now except priority.

**The commercial case got stronger (2026-11-01).** `ai_byok.py` already lets a tenant pay for their own AI
with their own API key — but a Claude or ChatGPT **subscription is not an API key**, so subscribers cannot
use what they already pay for. MCP is the only door that reaches them, because the inference happens inside
their client. Treat it as DISTRIBUTION ("start a store from inside Claude") rather than cost: it is a third
door beside Bedrock and BYOK, not a replacement, and publish-time generation can never move to it.

**Build it as a thin adapter over the domain layer the dashboard already calls**, never a second code path,
or the two doors drift on what a valid offer is. Measured: a v1 surface (offers, products, pages, config,
collections) is 1,270 lines with 48 `event` call sites to lift, and repos are already injected. Do the
spine extraction plus a LOCAL MCP server first — it defers OAuth/DCR, which is the whole cost — and the
extraction is worth having even if MCP never ships.

**Phased read-only → drafts → nothing that moves money.** No refunds, no live price changes, ever. A
republish is what fixed the funnel on 2026-10-08 and a misfired one is what served a buyer the wrong page;
an agent with a refund button is a liability.

LOW because the platform is pre-launch and the core payment path was only verified end-to-end on
2026-10-09. Revisit when tenants ask for it.

### LOW — adding a font is five manual steps across three repos (noted 2026-09-08)

Registering a new family means: upload the WOFF2; add it to `fonts-api/src/font_definitions.py` and deploy
that stack; add it to `SERVABLE_FAMILIES` in `src/stripe_link/domain/fonts.py`; add it to
`builderFontFamilies` in `LandingPages.vue`; deploy stripe-link + dashboard. **The builder dropdown does not
update on its own.**

Two of the three seams are already guarded; one is not:

| seam | guard |
|---|---|
| bucket ↔ fonts-api catalogue | `fonts-api/tools/sync_catalogue.py` — but only when someone remembers to run it |
| catalogue ↔ `SERVABLE_FAMILIES` | **nothing** |
| `SERVABLE_FAMILIES` ↔ dropdown | `tests/test_font_picker_options.py`, automatic |

So steps 3 and 4 cannot drift apart, but **nothing reports a font that was registered and never reached the
picker** — it is simply servable and invisible. Skipping step 3 is worse than invisible: the picker would
offer a family `families_to_load` filters out, so the page names it in the CSS stack, never downloads it,
and silently renders the fallback.

Benign today — the only unoffered families are the three deliberate exclusions (Themify is an icon font,
Futura is a licensing exposure, Ubuntu Titling is the Junior Bay wordmark) — but a font added tomorrow lands
in the same silent gap.

**Preferred fix: a test**, not automation. It reads the fonts-api catalogue and fails when a family is
servable but neither offered nor on an explicit exclusion list, which also forces the exclusions to be
*stated* rather than implied. Deriving `SERVABLE_FAMILIES` from the catalogue instead would remove steps 3
and 4, but the dashboard cannot import Python and a runtime fetch adds a request to the builder — and the
exclusions need a human anyway: no derivation would have caught that Themify maps 0 of 62 Latin letters.


### LOW — the font pipeline is Latin-only, deliberately (decided 2026-09-09)

Every font we accept is subset to Latin (ASCII + Latin-1 + Latin Extended-A) and, when it is variable,
instanced down to the `wght` axis alone. That is what makes tenant font import work at all: before
subsetting, Noto Sans, Noto Serif and Merriweather all returned 504 at API Gateway's 29-second ceiling;
after subsetting and axis pinning, Merriweather is 273K and everything else is under 60K.

**The cost is that a non-Latin script is not merely unsupported — it is silently stripped.** A tenant who
uploads a Cyrillic, Greek, Arabic or CJK font gets a working file back with their glyphs removed.

**Why we are not fixing it now.** The obvious-looking fix — a presigned S3 upload, so a font larger than
Lambda's 6MB request ceiling can be ingested — does not work. Measured 2026-09-09 against Noto Sans SC:

| | |
|---|---|
| source file | 14 MB (over the 6MB ceiling, hence the presigned idea) |
| what Google emits for ONE weight | **101** `@font-face` blocks, ~23 KB each, 2,353 KB total |
| what our pipeline would emit | ONE file per weight, ~2.3 MB, downloaded whole by every visitor |

Google splits CJK across 101 `unicode-range` slices so a visitor fetches only the ranges their text
touches. We would hand the tenant a single file more than twice the size of the unpinned Merriweather we
rejected as too heavy. **The uploader unlocks a worse outcome than the one it was meant to fix.**

**So the real work is a data-model change, not an uploader.** There is no `unicode-range` anywhere in either
codebase, and `fonts-api/src/app.py` `generate_single_font_css` emits exactly one `src: url(...)` per face.
Supporting non-Latin means a face becomes a *set* of files, which touches the CSS generator, the font
definitions, and the tenant `@font-face` emission in `runtime/html.py`.

**Revisit when a tenant asks for a script we cannot slice** — not when a font is merely heavy, which axis
pinning already solved. For that first tenant the cheapest correct answer is probably a Google Fonts
*reference* (`fonts.googleapis.com` has already done the slicing), accepted only as a validated family name
we build the tag from — never as pasted markup. That path was declined for heavy Latin fonts on 2026-09-09
because it sends every visitor's IP to Google for no benefit; for a script we genuinely cannot serve, the
trade is different, and a CJK store is less likely to be an EU establishment.

Related: the Latin subset itself is defined in `font-converter/src/handler.mjs` (`LATIN_SUBSET`), which
deliberately includes Latin Extended-A so Polish, Czech, Turkish, Hungarian, Romanian, Croatian and the
Baltic languages keep their characters.

### 📄 SUPERSEDED — add the font service to published pages (found 2026-09-03, plan plans/FONT_SERVICE.md)

**This is the ORIGINAL entry, kept for its design reasoning. The work SHIPPED — see the entry above.**
It no longer carries a priority: it was still marked ⭐ HIGH on 2026-09-09 and read as an eighth open HIGH item.

**Scope extended 2026-09-07 (§9-§11 of the plan).** Presets will carry font PAIRINGS, not just colour —
"presets already carry the page's whole visual identity except its type" — but they PROPOSE rather than
own, so a tenant's explicit choice survives a preset change. Four-level resolution, most specific winning:
system fallback ← preset ← tenant preference (behind an explicit "Override font presets with these"
toggle) ← page override. Same shape as the colour-token override in ADVANCED_COLOR_SETTINGS, deliberately,
so type and colour need one mental model rather than two.

Also adds tenant font IMPORT, which is mostly wiring: `../sam/font-converter` already exists (Node 20,
ttf2woff2, upload endpoint). Two things recorded there because they are easy to get wrong: **a static TTF
cannot become a variable WOFF2** -- WOFF2 compresses, it does not add axes, which is exactly what bit us
on 2026-09-03 when a full Google TTF set converted to statics -- and the converter's current variable
detection is a substring search over file bytes plus a filename guess, where it needs to read the fvar
table. Licensing needs an upload-time affirmation of web-embedding rights: desktop licences frequently do
not cover serving a font publicly from the platform's CDN.


Published landing pages load NO webfonts. `runtime/html.py` emits no `@font-face` and no link to
`fonts.juniorbay.com`; its only preconnect is for the hero image host. `font_stack()` still produces
`Montserrat,-apple-system,...`, so the named family applies only if the visitor happens to have it
installed — in practice every page renders in whatever sans that device ships. **The same page looks
different on macOS, Windows and Android.** The homepage wires the service up correctly; published pages
never got the same treatment.

Found while checking whether the service carries Inter for the Quote element (it does not — 404).

Second finding, and the reason the fix is two-part: **nothing writes `theme.fonts`.** The renderer reads
it, but no builder control and none of the 16 presets set it, so every page is `family: "system"` and
loading the service alone would change nothing visible. Presets need typography before this is real.

Preview and published both render through `render_page` (the preview POSTs to `/pages/render`), so ONE
change covers both surfaces with nothing to keep in sync.

Service capabilities, probed rather than assumed: `?family=X:400,700` gives both weights, a bare
`?family=X` silently gives regular only (every 700 heading would be faux-bold), and the Google `wght@`
syntax 404s.

**The service advertises 30 families and the bucket holds THREE** (Montserrat, Roboto, Ubuntu Titling).
`?family=Poppins` returns valid CSS whose every `@font-face` 404s, so the text silently falls back with no
visible error — the same failure mode this task exists to fix. The catalogue is 221 hardcoded entries in
`../fonts-api/src/font_definitions.py`.

Inter was uploaded 2026-09-03 but into the LEGACY `s3://juniorbay.com` bucket; the live origin is
`jb-homepage-prod-150544707159` (distribution E1RX3M3RT2BWUZ), managed by this repo's template. Its
18/24/28pt split is Inter's optical sizes and constrains nothing — the catalogue maps file name to family
name already. The real cost is that the files are full-charset at ~116KB each, unsubsetted.

### ⭐ HIGH — the dashboard is not usable on a phone (found 2026-08-31, plan plans/MOBILE_EDITING.md)

Reported from a real device: from `sandbox.juniorbay.com` on a phone, the menus cannot be navigated to
reach the landing-page builder at all. Not "awkward" — unreachable.

Scale of the gap: `dashboard/src/styles.css` carries THREE responsive breakpoints (two `max-width:900px`,
one `max-width:60rem`) and NOTHING below that. The sidebar has no collapsed/drawer state. The dashboard
was built desktop-first and phone width was never designed for.

Known work:
  - **Sidebar → drawer.** It is a fixed column today, so on a phone it either eats the screen or the
    content is unreachable behind it. This is the blocker.
  - **The builder is inherently two-pane** (form + Live Preview side by side). On a phone that has to
    become tabbed or stacked — a design decision, not just a media query. Note the preview already has a
    Desktop/Mobile toggle whose Desktop mode hides the form; that pairing may be the seed of the answer.
  - **Modals should go full-screen below a phone breakpoint.** Page Settings and the section editor are
    centred cards sized for a laptop.
  - **Tap targets and control heights.** The 2026-08-29 density pass tuned everything for a mouse:
    3.2rem controls and 1.2rem text are fine on a desktop and small on a phone.
  - **Tables/wide rows** (Orders, Customers, Leads) need a card layout or horizontal scroll containers.

Related symptom already fixed (8994e6d, and the follow-up removing overflow:hidden from the settings
accordion): at a merely SHORTER viewport the open accordion collapsed to one line and would not scroll,
because `overflow:hidden` on a grid item sets its automatic minimum size to zero and therefore makes it
compressible. Expect more of this class — the layout has not been exercised at small sizes, so bugs that
only appear when space is tight have had nowhere to surface.

**DECIDED 2026-08-31: full parity — a tenant should be able to do EVERYTHING on a phone.** That is the
larger of the two possible targets, and it makes the builder in-scope rather than view-only.

### Consequence: drag-reorder does not work on touch AT ALL

The section reorder shipped in this work uses the HTML5 drag-and-drop API (`draggable`, `dragstart`,
`drop`). Mobile browsers do not fire those for touch — iOS Safari and Android Chrome both ignore them.
So on a phone, section order is not awkward, it is IMPOSSIBLE. Same for the media list in
MediaListField and the element cards.

The identical gap exists on desktop for keyboard users: there is no way to tab to a handle and reorder.
So one fix serves both, and the accessible answer is the simpler one:

  - **Explicit move controls** (▲/▼ on each row, or a "Move to…" affordance) driving the same
    `moveSectionBefore`. Works with touch, mouse, keyboard and screen readers, and needs no gesture
    library.
  - Keep the drag as a mouse-only enhancement on top; do NOT try to reimplement dragging with pointer
    events, which is where this normally goes wrong.

Worth doing regardless of the mobile timeline — the keyboard gap is a real accessibility defect today
(WCAG 2.1.1 Keyboard), not just a phone problem.

### ⭐ HIGH — the baseline order is a hand-authored list of 39, and it has drifted (designed 2026-10-15)

Design: **`plans/BUILDER_SECTION_ORDER.md` §4d** — slot/rank/mode assigned for all 39, ready to argue with
element by element. **Not built.**

§4a researched a good sequence and shipped it as `default_order`: 39 **absolute positions, authored by
hand**. That gives a new element no rule about where it belongs, so every element added since has been
wedged in by whoever added it. The researched spine survives (`product_details → rating → testimonials →
… → trust_badges → offer_price_selector → checkout_cta → refund_policy`) but `event_date`, `coupon`,
`brand_hero`, `seller_profile`, `social_links`, `catalog_grid`, `link_cards` and `tip_jar` now sort **in
front of `product_details`** — which is why the default reads as arbitrary. More elements are certain, so
a flat list keeps producing this.

**The model:** an element declares *what question it answers*, not what index it occupies. Nine narrative
slots (`announce → identity → what → proof → explain → objection → ask → reassure → after`), a `rank`
within the slot, and `baseline_order()` derives the flat list. An element cannot ship without a slot.

**Three things it fixes that are separately on this list:**

- **The sandwich.** A repeated element may declare one slot PER INSTANCE, so a second **Date** lands
  beside the ask instead of against the first one. Only five elements repeat, so the surface is tiny.
- **Content blocks.** Structural elements take their position from the slot; **editorial** ones
  (`content_block`, `photo`, `video`, `numbered_list`, `info_cards`, `quote`) take it from the author and
  append at the end of the free band. "Three in a row, other elements, then two more" then costs zero
  drags — today the fourth jumps backwards to join the first three.
- **Reviews below the footer.** Both review blocks join the catalog here (`proof` and `after`), which is
  the same change as giving them a placement at all — today they are appended after the whole body and
  are in no band.

**Also unlocks the unfinished half of §4a:** per-goal overrides are supported and deliberately undefined,
because re-authoring 39 entries per goal is guesswork. Reordering **nine slots** is not.

**No tenant data migrates** — `page.section_order` holds deltas and a stored order always wins (§4c).
Parity still binds: `tests/test_section_order_parity.py` runs both runtimes over the same fixtures, so the
derivation lands in `composition.baseline_order()` and `pageComposer.baselineOrder()` together or not at
all.

### ✅ Builder section order: the form IS the page map — SHIPPED (verified 2026-09-07)

**Verified shipped 2026-09-07.** The invariant holds: Page Settings is a separate group above Page
Content (the builder cites `BUILDER_SECTION_ORDER.md §2` at the code site), rows are compact with modal
editing, `default_order` lives in `composition_rules.json` and is read by `composition.baseline_order()`,
and the standalone Section-order list was retired (`b51078e`, `023ab04`, `ae013c0`, `5dd7659`).

Original framing, kept for the reasoning:

Invariant to create: THE BUILDER FORM READS TOP-TO-BOTTOM IN THE SAME ORDER THE PAGE RENDERS. cart has
this; link does not, and two attempts to bolt ordering on without it both shipped and both are wrong --
the Section order list (4f1fe07) is correct but invisible, and the form-block handles (e5428e3) are a
ghost drag where the page reorders but the dragged block does not move.

Three groups, not two: SETTINGS (favicon/theme/colours/SEO/analytics -- not sections at all, no
position), FIXED SECTIONS (countdown, hero+H1, footer), DRAGGABLE (everything else incl. element cards,
index 0 = first after hero). Maps onto the placement bands already shipped in 6f2676d. Settings are
currently INTERLEAVED with sections, which is much of why order is unreadable.

Also re-phrases the semantic rule: "the FIRST pinned_top section carries the H1 and is the LCP element",
not "the hero does" -- a heroless quiz page (FORM_BUILDER §4a) must still have a defined H1 owner.

Also defines a RESEARCHED BASELINE order (plan 4a) so tenants need not reorder anything: trust badges
move beside the price/CTA (seals work at the moment of commitment, not a screen away), and elements get
a default sequence at all -- today it is insertion order, so adding FAQ before testimonials pins FAQ
first forever. Deliberately does NOT move price/CTA above the fold: checkout_cta is non-repeatable, so
the single ask belongs after the persuasion. The baseline lives as default_order per offer_type with
per-goal overrides in composition_rules.json; page.goal already encodes traffic temperature. Goal stays
on the PAGE (one offer can have a cold-ads page AND a bio page) and is DERIVED from the offer when
unset, never stored twice.

Replaces both earlier attempts. Reshapes the most-used screen, so sandbox-soak before prod.

PHASE 2 (agreed 2026-08-30, not built): compact rows + MODAL editing. Phase 1's rows are expanded
editors, which leaves a long page as metres of form and -- decisively -- makes tall cards undraggable: a
testimonials section with 20 items is a ~2000px card you cannot drag without scrolling mid-gesture. Rows
become handle/name/summary/Edit/Remove; editing happens in a modal and ONLY there, so there is no
inline-vs-modal split. Adding opens the same modal empty, so Cancel creates nothing and empty cards stop
existing (superseding 6ce24e1).



### MEDIUM — verify the social backlink check host by host, with real tenant profiles (raised 2026-09-09)

The checker works. What is NOT yet known is whether a real tenant can complete the round trip on each
allowlisted network, because the two halves are independent: can the tenant get our URL onto that profile
at all, and does the profile then expose it in HTML we can fetch?

**Proven end to end (real tenant profile, real backlink, green badge):**

| host | status |
|---|---|
| github.com | ✅ CONFIRMED 2026-09-09 — profile URL field, no ownership proof needed |

**Probed only, with a public proxy profile (nasa/sindresorhus), NOT with a tenant link:**

| host | probe result | what is still unknown |
|---|---|---|
| youtube.com | website found, via the /redirect? shim | whether a tenant's channel links behave the same |
| linkedin.com | website found | company page vs personal profile may differ |
| x.com | website found | whether a low-follower/new account is served the same HTML |
| facebook.com | website found (honest UA only) | Pages vs profiles; login-walling varies by page |
| pinterest.com | website found | **BLOCKED, see below** |
| threads.net | website found (honest UA only) | |
| yelp.com / trustpilot.com / bbb.org / crunchbase.com | UNPROBED | these are third-party listings ABOUT the business — the tenant may not control the website field at all |

**Pinterest — half unblocked 2026-09-09.** Claiming the domain is required before Pinterest shows a
website at all, and `seo.pinterest_site_verification` now emits `<meta name="p:domain_verify">` on every
page of the Site, alongside the google/bing tokens. What is STILL outstanding is a page at `/`: the Site
root 404s because nothing is attached there, and Pinterest is expected to fetch the root (unconfirmed — it
may accept any URL on the domain, in which case the existing pages already carry the tag). The Homepage
picker on the Sites form should cover it. Note the claim is PER DOMAIN, so claiming a `.jbay.be` sandbox
address is throwaway work — claim on the live Site, or wait for the tenant's real custom domain.
Facebook domain verification uses the identical mechanism (`facebook-domain-verification`) and would be
one more line if it is ever wanted.

**Known unverifiable by design:** instagram.com, tiktok.com (login wall / JS shell). wikipedia.org,
wikidata.org excluded on purpose — anyone can edit them, so a positive result proves nothing.

**Record per host as it is tested:** where the tenant enters the URL, whether ownership proof is required
first, and whether the check goes green. The probes used high-profile public accounts as proxies; a new or
low-traffic tenant account may well be served different HTML, which is exactly the assumption this item
exists to retire.


### ✅ FIXED 2026-09-25 — the dashboard had no linter, and it cost nine days of broken product editing (2026-09-10)

`Products.vue` called `productStore.fetchFull(row)` while declaring `const store = useProductsStore()`.
Editing any product failed with `ReferenceError: productStore is not defined`. Shipped 2026-09-01
(97186eb7), reported 2026-09-10.

**Nothing caught it because nothing could.** Vite does not resolve identifiers inside a function body, so
the build succeeded. The error only exists when the handler runs, and no test exercises the dashboard's
JavaScript. There is no ESLint config in `dashboard/` at all — so `no-undef`, the rule that exists precisely
for this, has never run against this codebase.

`tests/test_dashboard_store_references.py` now pins the one shape that bit us: every `*Store` a component
references must be declared in that component. That is a stand-in, not a fix. It catches `productStore`
and would have caught this bug nine days earlier; it catches nothing about a mistyped method, an undefined
helper, or an unused import.

**The real fix is ESLint with `no-undef` + `eslint-plugin-vue`**, wired into the dashboard build so a
broken identifier fails the build rather than the browser. That is a dependency and config decision rather
than a code change, which is why it is recorded here instead of done: it needs a call on whether the build
should fail on lint errors (it should) and how noisy the first run will be on an existing codebase.

**Done, 2026-09-25.** Both questions answered by measuring rather than guessing.

*How noisy:* the first run found **88 problems — and zero `no-undef`**. The codebase is already clean on
the one rule that mattered, which is what made the next decision easy. The noise is 41 `no-unused-vars`
and 46 `vue/no-mutating-props` in code that has shipped for months.

*Should the build fail:* yes, on ERRORS. `no-undef` and three real Vue mistakes are errors and gate
`npm run build`; the 87 pre-existing findings are WARNINGS. As errors they would have failed the build on
day one, which means someone turns the linter off — and then it catches nothing at all. As warnings they
are visible and countable, while the rule that breaks the product still blocks.

*Proven, not assumed:* reintroducing the exact 2026-09-01 bug — `productStore.fetchFull` against
`const store` — makes `npm run build` exit 1 with `'productStore' is not defined`. Removing it, exit 0.

`tests/test_dashboard_lint.py` runs eslint from the Python suite, so the guarantee holds without anyone
remembering to run it, and pins the warning count at 88 so it cannot quietly grow.
`tests/test_dashboard_store_references.py` — the stand-in this entry described — is now redundant but
harmless; it can go whenever someone touches it.


### ✅ "Recurring" pricing saves cleanly and then charges ONCE — FIXED dev 2026-09-15

Raised by the author against the wizard's Pricing step ("Recurring — needs work"). It is not only a missing
interval picker; the model is not wired end to end, and it fails as a **plausible wrong answer** — the same
shape as the half-imported tip jar, and the worst shape there is.

**What I verified in the code today:**

1. **No interval is ever asked for.** `PricingCard` offers the radio and nothing else — no interval, no
   interval count. `defaultPriceForm()` in `stores/products.js` has no field to hold one either. (The flat
   `recurring_interval` on `utils/priceForm.js` belongs to TIPS and is only read on the `customer_chooses`
   branch.)
2. **Nothing is written.** `buildPriceDocument` (`stores/pricing.js`) writes `pricing_model: "recurring"` and
   never writes a `recurring` object.
3. **So Stripe gets a one-off price.** `build_price_params` (`domain/stripe_products.py`) sets
   `params["recurring"]` only when `price["recurring"]["interval"]` is present. It never is.
4. **And checkout would not subscribe even if it were.** `checkout.py` flips the session to
   `mode: "subscription"` on `item.get("recurring")` (line ~307), while the price-level fallback
   (`item.get("recurring") or price.get("recurring")`, line ~365) is read further down when building the line
   — so a price-level interval alone does not reach the mode decision.

**So today:** a tenant picks Recurring, the product saves with no error, the Stripe price is one-time, and the
buyer is charged once. Nothing anywhere says so.

**What the fix needs.** An interval control on `PricingCard` (interval + interval_count) writing a nested
`recurring` object; `buildPriceDocument` carrying it; the offer resolver lifting it onto the line so the mode
decision sees it; and a validator rule that a `recurring` price MUST have an interval, so this can never
again save as a silent one-off. The tip jar's own repeating path is separate and already works — reuse its
interval vocabulary (`tips.INTERVALS`), and note §5h's decision that the UI offers only month/year while the
runtime supports all four.

**What shipped**, built against the legacy spec the author supplied
(`stripe-cart/plans/one-time-and-recurring-payment-product-implementation.md` §1.3 and its Recurring screen):

- **Builder** — `PricingCard` grew a Billing block: interval (all four of Stripe's), "every N unit(s)"
  capped per interval, and an optional trial with a length and a price. The interval starts EMPTY and both
  the save and the wizard's Continue refuse without it; defaulting it to "month" would have been the same
  bug wearing a hat, silently choosing a billing frequency on the tenant's behalf.
- **Document** — `buildPriceDocument` writes the nested `recurring {interval, interval_count}` Stripe takes,
  plus `trial_period_days` / `trial_price`. `priceFormFromDocument` reads that nested shape back rather than
  through the tip's month-or-year field, which would have turned a weekly subscription into a monthly one.
- **Validator** — `validate_recurring_price`: an interval is REQUIRED and enum-checked, interval_count is
  bounded by what Stripe will actually bill, a trial is bounded at 730 days, and a trial fee with no trial is
  refused. This is the rule that makes the original bug impossible to reproduce.
- **Resolver** — `ResolvedOfferItem` carries `recurring` / trial terms, gated on `pricing_model` so a stale
  block left on a price switched back to one-time cannot resubscribe anybody.
- **Checkout** — the session flips to `subscription` off the resolved line (so it works for a SYNCED Stripe
  price too, where there is no inline `price_data` to read), adds `subscription_data[trial_period_days]`, and
  charges a PAID trial as its own one-time line indexed past every real line. Stripe has no paid trial — its
  trial is free by definition and Checkout always renders "X days free" — so this matches the legacy shape.
- **Published page** — `recurring_suffix` appends "/month" or "every 3 weeks" to the amount. A subscription
  rendered as a bare number was the buyer-facing half of the same bug.

32 tests in `tests/test_recurring_pricing.py` walk the whole chain, because every link was individually
reasonable and the gap only existed BETWEEN them.

**Why a PAID trial exists at all** (author, 2026-09-15, and worth protecting from being "simplified" into a
free one): a physical product has a real unit cost before shipping is even counted, so giving one away for a
trial period is a straightforward way to lose money on every sign-up. A paid trial covers that cost and keeps
freeloaders out, while still pricing the first period below the subscription. It is not a watered-down free
trial — it is the only trial a physical subscription can afford to offer.

**The fee class for a subscription follows the PRODUCT TYPE** — confirmed by the author 2026-09-15, closing
the question this entry previously left open. `fee_class_for` keying off `product_type` is correct and
deliberate: a physical subscription and a digital one have different costs behind them and the fee schedule
already distinguishes them. `pricing_model` does not enter into it (except for `customer_chooses`, which is
its own class because a tip is its own kind of transaction). Nothing to change; recorded so the next person
does not re-derive it as a bug.

**QA is outstanding and is tracked as its own HIGH item below** — the author owns it (see "QA: watch a real
subscription renew"). Nothing here has been exercised against live Stripe.

### ✅ DONE 2026-09-26 — QA: watch a real subscription renew (author's, 2026-09-15)

**Owner: the author.** This is manual QA against live Stripe test mode, not a code task — recorded here so it
is not mistaken for done just because the unit tests are green.

**Done, and it earned its place.** Five renewals watched 2026-09-24 to 09-26. The unit tests were green
throughout and the renewals were still wrong in three separate ways, every one of them invisible to the
suite: the order was written but HOLLOW (empty subscription_id, empty price/product ids, no metadata)
because the account is on an API version that moved three fields; the receipt line read "1 x $197.92 (at
$197.92 / day)" because with no product id there was nothing to name it; and no renewal carried a shipping
address because subscription checkout never asked for one. Watching it happen is what found all three.

Recurring pricing shipped to dev on 2026-09-15 with 32 tests walking the chain (see the entry above), but
every one of them stops at the payload. **Nothing has been watched actually happen at Stripe.** That matters
more than usual here: the bug this replaced was precisely "correct everywhere except in production" — a price
that saved cleanly, synced cleanly, and charged once.

**What only a live run can tell us**, because it is where the interval, the trial boundary and the fee all
meet for the first time:

1. The Stripe Price is created as `type: recurring` with the interval and count the builder sent.
2. Checkout opens in `subscription` mode and the buyer sees the interval before paying.
3. A **free trial** delays the first charge by the right number of days.
4. A **paid trial** charges its one-time line up front AND still starts the trial — Checkout renders "X days
   free" regardless, so the two have to be seen together to confirm the fee was not lost.
5. The **renewal invoice** arrives on schedule, for the right amount, with
   `subscription_data[application_fee_percent]` taking the platform's cut — the percent is computed from the
   subtotal at session time, so this is the first moment it is applied to a real charge.
6. Editing the interval on a live product replaces the Stripe price rather than mutating it (`price_differs`),
   and existing subscribers keep their original terms.

Stripe test clocks are the practical way to do 5 without waiting a month.

### ✅ SHIPPED PROD 2026-09-18 — `jbay.page` link-in-bio serving is LIVE

Application side is done and shipped behind `CreatorServingEnabled="false"` — plans/CREATOR_DOMAIN_SERVING.md.
A Site now emits a THIRD domain-index record (`jbay.page/{username}`) alongside its custom-domain and
platform-host records; no second Site, no duplicated infrastructure.

**DONE:** zone + `A jbay.page` (proxied) + `jbay.page/*` Worker route + `CreatorServingEnabled=true` on prod
+ the hub 301 off the platform host. `jbay.page/poliaxis-nutrition` serves; `jbay.uk/link-bio` redirects to
it; the apex is `X-Robots-Tag: noindex`. Sequence recorded in plans/CREATOR_DOMAIN_SERVING.md §5.

**STILL OPEN, and it is the one that matters:**

1. ⭐ **plans/CREATOR_LINK_POLICY.md — code complete 2026-09-20, ops half outstanding.** Allowlist and adult
   interstitial shipped 2026-09-11; reporting (`POST /report`, footer link, throttle) and the §7 staleness
   test shipped 2026-09-20; fast suspension was already true via Site archive. **Still needed before the
   domain carries third-party traffic: a monitored abuse address, a named owner, and a written target
   response time.** An endpoint recording reports nobody reads is worse than none — it implies a process
   that does not exist. The queue that makes it actionable is recorded in **plans/ADMIN_SITE.md §1**, whose
   §3 notes the prerequisite: an admin surface needs an admin ROLE, and this repo has none — it lands on the
   ⭐⭐ authorization gap below.
2. Public Suffix List submission — slow, start early.
3. Dev serving (`test.jbay.page`) has no DNS or route; dev stays dark until someone needs it.

Then the dashboard surface: show a tenant their creator URL, and decide whether a username may differ from
the store label (today it IS the platform subdomain label, which buys one namespace, one registry and the
reserved wordlist for free — see the doc §3 before adding a second field).

### MEDIUM — the "Search-friendly" goal does not mean what a tenant reads it to mean (raised 2026-09-17)

Author, 2026-09-17: *"if I want to create a page that can rank on Google, that's the choice I want to make.
Clearly adding structured data and FAQ are not nearly enough."*

**What it does today.** `search_seo` carries exactly one pack, `discoverability`, whose entire contents are
seeding an `faq` element and making `structured_data` available (`composition_rules.json`). The tenant picks
a goal named "Search-friendly", is shown the note "adds search-friendly content", and gets an FAQ box. Two of
the five goals (`email_list`, `minimal`) already carry no packs at all, so the goal layer is thin generally --
but this is the only one whose LABEL promises an outcome the product is responsible for delivering.

**What the tenant reads it as.** "Set this page up to rank." That is a real job, and most of its parts either
exist unconnected or are already planned:

1. **On-page fundamentals** -- heading outline, unique-content floor, image alt. All three already have
   checkers (`heading_outline_warnings`, `thin_content_warnings`, `accessibility_warnings`, runtime/html.py)
   and surface in the builder's Page health panel. They are not connected to the goal in either direction.
2. **Google Business Profile** -- plans/BUSINESS_PROFILE_AND_GBP.md Phase 2 (GBP OAuth + sync), deferred.
   The canonical NAP that feeds LocalBusiness JSON-LD is Phase 1 of the same doc.
3. **Backlinks** -- the social backlink verification already built for `sameAs` is the nearest existing
   machinery; whether an SEO goal should do more than verify is undecided.
4. **Indexability itself** -- the thing a tenant would most expect this switch to control, and the one thing
   it has no bearing on whatsoever. `page_robots_directive` (html.py:1697) needs a verified custom domain and
   verified Connect; a platform host is noindex,nofollow regardless of goal. A tenant who picks
   "Search-friendly" on a platform-hosted page has been told they are optimising for a search index the page
   cannot enter.

**The sharpest single change, and the reason this is worth doing.** The page-health warnings matter MOST when
the goal is search, and mostly do not matter otherwise -- so gate them on the goal:

- **SEO-only, gate on `goal == "search_seo"`:** thin content, heading outline. Both are about ranking. Note
  `thin_content_warnings` has already been carved back twice by hand (every lead shape, then tip jars) for
  exactly this reason -- "a warning has to name something the tenant can do AND should do". The goal is the
  general form of those two special cases, and would subsume both.
- **ALWAYS, never gated:** image alt text. A screen-reader user does not care what the page's marketing goal
  is, and alt text is an accessibility floor with legal weight, not an SEO nicety. Heading outline is
  genuinely dual-purpose (screen readers navigate by headings), so if it moves behind the goal the
  accessibility half of its value moves with it -- worth deciding deliberately rather than by omission.

Also consider suppressing the SEO-only warnings on any page whose robots directive is already noindex: today
they fire on pages that cannot be indexed at all, which is the same unactionable-notice failure in bulk.

**Not** an argument for making the goal picker do more work at create time. The goal governs composition; the
gap is that a name promising search performance is attached to a pack that seeds an FAQ.

### ⭐ HIGH — the Products wizard promises a booking flow that does not exist (raised 2026-09-18)

Plan: **plans/SERVICE_WIZARD.md**. Picking "Service — opens booking flow" runs the physical-product path,
package dimensions and all: `WIZARD_FLOWS` branches on intent and nothing in Products.vue branches on
product_type. Meanwhile the only way to create a Service is a 22-field modal for a document whose validator
requires three fields.

The scope is smaller than it looks. The SELLING half is built and tested -- expand_offer resolves service_id,
checkout handles service lines, `booking` is a real CTA with a handler behind it, 59 tests pass across five
service/booking files, multi-calendar shipped. The gap is authoring: nobody can create a service.

Blocked on one decision (doc §3): is a "service" a Product with product_type=service, or a Service document
with fulfillment_mode scheduled|no_booking? Today both exist and nothing links them. Recommendation is the
latter -- one concept, two modes -- which dissolves the confusion instead of documenting it.

Zero service products and zero prod Services exist, so there is nothing to migrate. Cheapest possible moment.

### ✅ FIXED + MIGRATED 2026-09-20 — one domain-index row served TWO mode-partitioned Sites

Found on prod while baselining a deploy: `poliaxis-nutrition.jbay.uk/link-bio` 404s, and so does
`jbay.page/poliaxis-nutrition`.

Not a bug in the creator domain. The Sites table holds **two rows for one Site** -- `SITE#live#site_GCT...`
and `SITE#test#site_GCT...` -- because Sites are partitioned by Stripe mode. The domain index holds **ONE**
row per hostname (`CUSTOM_DOMAIN#poliaxis-nutrition.jbay.uk`), carrying a single `stripe_mode` field to pick
the artifact partition. So both mode copies project onto the same row and the last publish wins.

Today the LIVE Site is archived and the TEST Site is active. The shared row says `status=archived,
stripe_mode=live`, so the hostname serves nothing in either mode.

**The collision is pre-existing; the 2026-09-18 archive change made it consequential.** Before it, platform
records were always `status: "active"`, so mode-fighting only swapped `routes`/`target_page_id` and the
damage was invisible. Now one mode's archive is a kill switch for the other.

**DECIDED (author): a hostname per mode**, "that's how it was set up in stripe-cart" — where test pages
served on their own `test.juniorbay.com` (`src/test_page_serve.py`), separate from live.

Shape: **`{label}-test.{domain}`**. One label level, so the existing `*.jbay.uk` certificate and the
zone-wide Worker route cover it with no new infrastructure. `{label}.test.{domain}` would be collision-proof
but sits two levels deep, which Universal SSL does not cover and Advanced Certificate Manager charges for.

Because `maria-test` is itself a legal label, claiming `maria` now claims **both** names in the registry —
otherwise a second tenant could register `maria-test` and take over the first tenant's sandbox host.

`jbay.page/{username}` is **live-mode only** for the same reason: one public name per creator, and the apex
is an identity rather than a sandbox.

**DONE.** Code shipped dev+prod and `deploy/migrate_mode_hostnames.py --apply` run on both (1 Site on
prod, 6 on dev). Verified after: **zero hostnames shared by two modes** in either environment — prod went
from 1 shared hostname to 2 distinct, dev from 7 to 8. The script is idempotent; a second dry run finds
nothing. The code also self-heals on save, so a Site created before this corrects itself when next edited.

**Left for the author, and neither is a defect:**

- Re-publish an affected Site's pages to push its new hostname into the edge index. Until then the new host
  has no row and 404s; the old host keeps whatever the surviving mode last wrote, which is now correct.
- `poliaxis-nutrition.jbay.uk` is free for the LIVE Site again, but that Site is archived — so `/link-bio`
  and `jbay.page/poliaxis-nutrition` stay 404 until it is reactivated. That is the sunset feature working,
  not the collision.

### ✅ FIXED 2026-09-20 — a recurring SERVICE price silently charged once

Plan: **plans/RECURRING_SERVICES.md**. Proven, not suspected:

```
service price says:   pricing_model=recurring, monthly
resolved line says:   recurring = None
Stripe session mode:  payment  ->  charged ONCE
```

`resolve_service_offer_item` never applies `recurring_terms(price)` (the PRODUCT resolver does), and
`validate_service` accepts a recurring service price. The only thing preventing a mis-charge is the pricing
dropdown offering one option — the same "two things that must agree with nothing forcing them to" shape as
the product recurring bug of 2026-09-15.

**FIXED by refusing, not honouring** — honouring would ship half a feature: Stripe billing monthly while
nothing creates the appointments each cycle pays for.

- `validate_service` refuses any `pricing_model` but `one_time`, in BOTH the `prices[]` entries and the
  legacy single `price` every service still carries. The message names the plan.
- `resolve_service_offer_item` refuses one too, as defence in depth. Refusing a checkout is bad; charging a
  subscriber once and never again is worse, and silent. Only a hand-edited or imported document can reach it.
- A test binds the services form's offered models to what the validator accepts — the two things that must
  agree, with something now forcing them to. Verified by making the dropdown drift and watching it fail.

Zero services in dev or prod carried a non-`one_time` price, so nothing needed migrating.

Also corrects a stale note: plans/BOOKING_AS_PRIMITIVE.md says "no code yet". Appointments already use the
canonical `services[]` shape, with slot locks, manage/cancel/reschedule tokens and real Google Calendar sync.
What does not exist is anything producing appointments OVER TIME.

### LOW — a draft page's Site URL serves a raw CloudFront 403 (found 2026-09-18)

Noticed while verifying the new edge error page. A page attached to a Site but still a DRAFT has no published
artifact, so the resolver hands the Worker an origin_url that does not exist and the visitor gets
CloudFront's own 403 — platform plumbing, in the one place a stranger might land. Three dev Sites do this
today (`/creatine-gummies`, `/mini-guard-cam`, `/emergency-water-damage`).

It should be the same 404 page everything else now gets. Pre-existing and unrelated to the archive work, but
the same class: a visitor seeing our internals because a URL resolved further than the content did. Cheapest
fix is probably the Worker treating a non-OK origin response as a not-found rather than proxying it through.

### LOW — three shipped presets pair their CTA gradient with white below WCAG AA (measured 2026-09-17)

Found while fixing the section tones, and deliberately NOT fixed there. Measured on the shipped
`UNIVERSAL_BUNDLE_THEME_PRESETS`, `cta_text` (`#ffffff`) against the first gradient stop:

| preset | first stop | contrast | AA-large |
|---|---|---|---|
| natural-calm | `#22c55e` | 2.28 | 3.0 |
| clean-slate | `#0ea5e9` | 2.77 | 3.0 |
| coral-sunrise | `#f97316` | 2.80 | 3.0 |

This is not a tone bug and not a regression: it is the pair those presets have always used, so it is already
true of **every ordinary CTA button** on every page wearing them — the tones only made it measurable. The
other thirteen presets clear 3.0 on all three tones (`tests/test_section_tone_contrast.py` prints the grid).

Why it is left alone: changing a preset's `cta_text` or gradient restyles every page already wearing it,
including pages whose artifacts were baked at publish time and would then disagree with pages republished
later. Nudging the stops darker (`#16a34a`, `#0284c7`, `#ea580c` all clear 3.0) is the small fix, but it is
a product-wide visual change and the author's call, not a quiet one to make inside a bug fix.

### MEDIUM — a just-provisioned tip jar shows no URL until the page is refreshed (found 2026-09-15)

Reported by the author immediately after the provisioner shipped. Clicking "Create your free Tip Jar page"
creates everything correctly and the toast is right, but the "Goes to …" line stays empty until a reload.

**Cause, confirmed not guessed.** `deriveOfferType()` calls `offerIsTipJar(offer)`, which looks the offer's
items up in `products.value` to find a `customer_chooses` price. The provisioning response pushes the new
PAGE and OFFER into their lists but not the PRODUCT, so the lookup misses, the offer reads as `single`, the
brand-new page is filtered out of `tipJarPages`, and `applyTipJarPage` resolves nothing. A refresh reloads
products and it all resolves.

**Two fixes, and the second is the real one.**

1. Push `body.product` into `products.value` alongside the other two. One line, fixes this screen.
2. Stamp `pricing_model: "customer_chooses"` onto the SEEDED OFFER document. `stamp_tip_jar()` already does
   exactly this at render time, for exactly this reason — "the composer takes the OFFER and never its
   products". A seeded offer that says what it is needs no product lookup from anyone, ever, and the class of
   bug (a derivation that silently needs a second document to be loaded) stops applying to it.

Do both. (2) alone would fix this symptom, but (1) is what keeps the three lists this screen reasons about
honest after a write.

### Tip Jar ("Customer chooses") — BUILT; two POLICY questions remain (plan plans/PAY_WHAT_YOU_WANT.md, 2026-09-13)

**The "MIS-PRICES TODAY" headline this entry carried until 2026-09-26 was three weeks stale** — the price
model, wizard and runtime all shipped 2026-09-13 and the net refund 2026-09-26. What is left is not code:
the refund WORDING and whether a tip is an order, both of which need a decision before an implementation.
Kept in full below because the original diagnosis is the useful part of the record.

Originally: a live bug, not a missing feature. stripe-cart ships this; stripe-link imported the fee class and the form
control and stopped. `pricing.js` writes `min_amount`/`suggested_amount` on top of a normal `unit_amount` from
the Sales price field, and `pricing_model` appears NOWHERE in `checkout.py`, `pricing.py` or
`runtime/html.py` — so a tip jar saves without error and **sells at whatever the tenant typed**. A plausible
wrong answer, which is the worst failure shape.

**Nothing ever tracked it.** The only mention of `tip_jar` in this file was the FEE TABLE below — the pricing
decision was recorded, the feature was not, and the gap had no owner. Noted because that is the failure worth
learning from: a fee class for a thing nobody built reads as evidence the thing exists.

`additionalProperties: false` on `Price.schema.json` was NOT a deliberate deferral — every schema in the repo
is closed, it is house style. It silently refused the rest of the legacy model without anyone noticing, which
is the closed-schema default doing its job with nobody reading the result.

- ✅ **Price model DONE 2026-09-13** — `presets[]`, `preset_charges[]`, `max_amount`, `allow_custom`,
  `allow_recurring`, `recurring_interval`; a `customer_chooses` price must now offer SOME way to choose,
  which is the rule that stops this recurring. A preset stores BOTH numbers — what the tenant keeps and what
  the buyer pays (§5e, reversing the first day's "presets are charged amounts").
- ✅ **Product wizard DONE 2026-09-13** (`LEAD_GEN_PAGES.md` §10) — intent first, tip jar as a third answer;
  tips file themselves as `digital`/`tip`, and each amount previews "customer pays / you keep".
- ✅ **Runtime DONE 2026-09-13** — a card per preset plus an optional "Other" box priced through the server's
  own `/prices/calculate`; `apply_tip_amount` re-decides the charge at checkout; a repeating tip becomes a
  Stripe subscription; the page composes as `tip_jar` (no trust badges — nothing ships).
- ✅ **Refund a tip NET, not gross DONE 2026-09-26** (DECIDED 2026-09-14, plan §5f): a refund returns the TIP,
  and whoever paid the fees loses them — the fee mode applied a second time. Under `net_guaranteed` (the
  default) the creator ends at $0.00 on a refunded tip; under `standard` they absorb ~11% for doing nothing.
  One rule gives the right answer under both modes, which is why `domain/tips.py refund_amount()` is one
  function: refund the keyed amount, clamped to what was actually charged.
  - (1) The keyed amount was ALREADY being recorded — `checkout.py:746` writes `metadata[tip_keyed_amount]`
    on the session and `:756` on `subscription_data`, and both order builders carry the metadata block onto
    the order verbatim, so a recurring tip's renewals refund net as well. The TODO's premise was stale.
  - (2) `handlers/refunds.py` now refunds `refund_amount(order)`. The subtlety: a FULL refund of a tip is a
    PARTIAL refund at Stripe, so the amount has to be stated explicitly — omitting it is exactly what tells
    Stripe to return the whole charge.
  - (3) Two surfaces, one of which does not exist yet. The receipt now breaks out "Tip" and "Fees you
    covered" beside the total (the split the buyer already saw on the card), and `refundable_ceiling()` makes
    the ORDER read as fully refunded instead of sitting at "partially refunded, $1.00 refundable" — which
    would have invited a tenant to give back money that never reached their balance. `amount_paid` stays the
    real charge. **There is no refund-confirmation email in the codebase at all**; that half rides with
    `docs/NOTIFICATION_EMITTERS.md`, not with this entry.
  - (4) NOT in the original list, found while doing (3): the confirm dialog would have named the WRONG
    NUMBER. It showed `amount.paid_amount` ($11.00) while the server sent the tip ($10.00), and the shipped
    fee sentence read "you refund the full amount your customer paid" -- false for exactly this case. The
    refund request now freezes `amount.refundable_amount` at creation, from the order already in hand, so
    the dialog costs no extra read (which is what the entry below says the "this will cost you $X" figure
    would cost). The tip case gets its own sentence; every other order keeps the old one.
  - Untested against real data: 0 of 22 prod orders carry `tip_keyed_amount`, because no tip has been sold
    through the live path yet. The first one is the real verification.
- **Open: the refund policy WORDING** (plan §5f, raised 2026-09-13). There is nothing to return, so the policy has
  to answer a different question: how long may a supporter change their mind, and who decides? Known so far:
  Stripe sets no card-refund deadline (the 180-day limit is ACH/SEPA); Ko-fi and Buy Me a Coffee both say
  tips are non-refundable and leave it to the creator, and Ko-fi caps its own refund flow at 180 days; the
  binding deadline is really the chargeback window (~120 days, longer in some cases). Still unanswered:
  whether a gratuity is a "sale" under consumer statutes at all (jurisdictional — needs someone qualified),
  who owns the decision under direct charges, what happens to the platform fee, and how a recurring tip is
  cancelled (there is no buyer-facing way today). Pairs with the tip-income tax question.
- ✅ **Recurring tips are unblocked**: the cancel link shipped 2026-09-14 (next entry). The re-send page and
  the support runbook are still open, so a supporter whose receipt never arrived still has no self-serve
  route.
- **Open: is a tip an ORDER** — receipts/refunds/fees/ledger all assume one, and a tip has nothing to
  fulfil. Plus gratuity tax treatment.

### ✅ CLOSED 2026-09-26 — the DEPLOYED fee table was three weeks stale, on dev AND prod (found 2026-09-14)

The Payments screen showed a free tenant "Physical 10% / Digital 15%". Not a display bug: `/prices/calculate`
on dev really answered 10% (probed live — $100 keyed, split fees, came back $107.06 with a $10.71 platform
fee instead of $104.27 / $5.21).

**Cause.** `deploy.sh` uploads `schemas/examples/global-billing-config.json` to the config bucket, and
`cached_billing_config()` prefers that S3 object over `DEFAULT_GLOBAL_BILLING_CONFIG`. The 2026-08-26 pricing
pivot updated the code default (5/6/7 free, 2/2/2/0 premium) and never touched the file, so the deployed
config silently outranked the decision. The file still said basic 10/15, standard 8/13, pro 5/10/2, and had
no `service` class at all — services fell through to the code default and were accidentally right while
physical and digital were wrong. `tip_jar` was 5% in BOTH tables, which is why three weeks of tip-jar work
never tripped over it.

**It was visibly inconsistent the whole time.** The dashboard's own `TIER_RATES` mirror in `stores/pricing.js`
carried the correct post-pivot rates, so the authoring preview quoted $104.27 while the server charged
$107.06. A tenant could read one number and be billed another.

**A test was pinning it in place.** `test_billing_connect_card_uses_tenant_tier_and_billing_config` asserted
`physical == 10.0` against that fixture — the bug had a passing test.

**Second bug, same cause.** `set -euo pipefail` plus `sam deploy` exiting non-zero on "No changes to deploy"
meant the script stopped BEFORE the config upload whenever the stack itself was unchanged — so a
config-only change could never be deployed. Fixed with `--no-fail-on-empty-changeset`.

- ✅ Fixed 2026-09-14: file now matches the code default; `deploy.sh` reaches the upload; the stale test
  assertion corrected; `tests/test_billing_config_deployed.py` pins the deployed document to
  `DEFAULT_GLOBAL_BILLING_CONFIG` field for field, checks every tier prices every fee class, and asserts the
  path `deploy.sh` actually uploads.
- ✅ Dev config re-uploaded and verified in the bucket (the running Lambdas pick it up within the 300s
  `BILLING_CONFIG_CACHE_TTL_SECONDS`).
- ✅ **Prod is current, verified 2026-09-26.** The S3 object at `s3://jb-config-prod-…/global_billing_config.json`
  is field-for-field identical to `DEFAULT_GLOBAL_BILLING_CONFIG` (the only textual difference is `2.9` vs
  `Decimal("2.9")`, the same number after JSON). Deployed rates: free 5/6/7 physical/service/digital with
  tip_jar 5, premium 2/2/2/0. One of the many prod deploys between 09-14 and today carried it — the entry
  simply outlived the fix.
- ✅ **Nothing was over-collected. The number is $0.00** (measured 2026-09-26, both sides):
  - `jb-orders-prod` holds 22 orders, 21 of them on/after the pivot, and **every one is `stripe_mode: test`**.
    A test-mode `application_fee_amount` moves no real money.
  - Asked Stripe directly with the LIVE key — `GET /v1/application_fees?created[gte]=<pivot>` returns
    **zero fees, $0.00 total**. No live tenant has transacted at all.
  So there is nothing to give back and no policy call to make. Worth recording WHY rather than just "none":
  the exposure was real for three weeks and happened to cost nothing only because no live tenant existed
  yet. The same bug after launch is a refund programme.
- **Deeper smell worth fixing:** the canonical RUNTIME config lives in `schemas/examples/` and reads as test
  data, which is exactly why a pricing change skipped it. Move it to a real config path (e.g.
  `config/global_billing_config.json`) so the next person editing fee rates finds it.

### MEDIUM — say on the refund dialog that the fees are not coming back (DECIDED 2026-09-14)

`handlers/refunds.py` issues refunds without `refund_application_fee`, which defaults to **false** — so the
platform keeps its application fee on every refunded order. The module docstring calls it "legacy behavior",
carried from stripe-cart; it had never been a decision and was stated to tenants nowhere in the product.

**DECIDED: keep the fee, and disclose it** (author, 2026-09-14). Keeping it prices refund risk to the only
party who can reduce it — the tenant chooses what to sell, how to describe it and how to fulfil it, and we
do not. A tenant whose products generate constant refunds would otherwise be subsidised by every tenant
whose products do not. What was missing was not the policy but the sentence.

**Where it goes: the "Issue refund?" confirm dialog** (`dashboard/src/components/Refunds.vue`) — the last
screen before money moves, where the tenant can still choose a replacement or a partial instead. Wording to
be plain and NON-numeric (author): *Stripe's fee and the Junior Bay fee are not returned. You refund the
full amount your customer paid, and those fees come out of your own pocket.*

**NOT on the pricing form** (author overruled the earlier proposal, and was right): a refund caveat beside a
price is unactionable at that moment — the tenant is deciding what to charge, and the only "action" it
suggests is switching fee mode, which the break-even below shows is the wrong move. It would be a scare that
costs them money.

✅ **The sentence SHIPPED 2026-09-14** on the confirm dialog (`Refunds.vue`), with a test that also pins it
OFF the pricing form.

**Still to add: "this refund will cost you $X", in the same dialog** (author approved the placement). Not
free, which is why it did not ship with the sentence: a refund request carries `amount.paid_amount` and
nothing about fees, and the accurate figure needs the ORDER (its `amount_total` + the `product_type` /
`tenant_plan` metadata `fee_breakdown_from_session` reads). Two ways:
- Look the order up in `list_refund_requests` — a new Orders read from the Notifications function, so a
  template grant too, and a per-row lookup.
- **Freeze the fee cost onto the refund request when it is created** (`save_refund_request`). Preferred: it
  matches the derive-vs-freeze rule this codebase already follows for financial records, needs no grant and
  no lookup, and the number is then the one that was true at the time rather than a recomputation. Pairs
  with the tip work, which must freeze `tip_keyed_amount` on the order for the same reason.
Do NOT compute it in the dashboard: the fee maths has one implementation, server-side, and a second copy on
a refund screen is the drift this repo keeps paying for.

What it costs them, run through `calculate_price` on a $100 keyed product, free tier, physical (5%):

| mode | buyer pays | Stripe | Junior Bay | tenant nets | **after a refund** | if we returned ours |
|---|---|---|---|---|---|---|
| `standard` | $100.00 | $3.20 | $5.00 | $91.80 | **−$8.20** | −$3.20 |
| `split` | $104.27 | $3.33 | $5.21 | $95.73 | **−$8.54** | −$3.33 |
| `net_guaranteed` | $108.91 | $3.46 | $5.45 | $100.00 | **−$8.91** | −$3.46 |

Digital (7%, free tier) is worse: −$10.20 / −$10.74 / **−$11.32**. Premium (2%): −$5.20 / −$5.33 / −$5.47.

**The finding that matters: `net_guaranteed` is the WORST mode for a tenant on a product refund** — exactly
inverted from tips (§5f), where it is the mode that saves them. The fees scale with the gross, and
`net_guaranteed` has the biggest gross: the tenant received $100 and returns $108.91. The net-refund trick
that makes a tip cost $0.00 cannot rescue this, because for a product the grossed number IS the advertised
price and the buyer is owed all of it back.

The only lever is our own fee, worth $5.00–$7.79 per refunded $100 to the tenant. Weighed and KEPT (above).
The case against keeping it, recorded because it is the one a tenant will make: the fee is the entire revenue
model of a free tier whose pitch is "you keep more", and a charge levied on a sale that no longer exists is
the kind of thing tenants screenshot.

**But `net_guaranteed` is NOT the risk it looks like, and a warning aimed at it would mislead.** Per $100
order it earns the tenant **+$8.20** on every completed sale and costs **+$0.71** on a refunded one
(digital: +$10.21 / +$1.12). Break-even is a refund rate of **92%** (digital 90%) — so `net_guaranteed` is
the better deal for any real business, and steering a tenant to `standard` to dodge $0.71 would cost them
$8.20 per sale. The ~$8.20 baseline loss is the REFUND, not the mode. Any disclosure has to be about what a
refund costs, in every mode, not about net-guaranteed.

Good news on defaults: products already default to `standard` (`utils/priceForm.js` defaultPriceForm) and
only tips default to `net_guaranteed` (the wizard sets it). That split is already right.

For proportion: a CHARGEBACK costs the tenant the full $108.91 plus a ~$15 dispute fee. A refund at −$8.91
is the cheap outcome, which argues for making refunds easy however this is decided.

NOT the same question as tips, where §5f settles it: there the buyer volunteered the fee and the page says
so, so keeping it costs the tenant nothing. For products under `net_guaranteed` the grossed amount IS the
advertised price — a net refund there short-changes the buyer for a returned good, so the refund must stay
gross and the only live question is whether WE return our cut.

Decide, then say it somewhere a tenant reads before their first refund.

### ⭐ HIGH — one button for "stop charging me / I want my money back" — v1 SHIPPED dev 2026-09-14 (plan plans/PURCHASE_SELF_SERVICE.md §9)

**Still open after v1** (the lookup POST is now gated — honeypot + per-contact and per-tenant counters,
failing open): policy-aware copy on the transaction page ("6 days left"
vs "non-refundable", which is where PAY_WHAT_YOU_WANT.md §5f's tip rule gets written for buyers); SMS
delivery for the phone path; and re-download / booking cancellation as actions.

A customer who wants to cancel or be refunded has two routes today: find our email, or find the tenant. This
is the third and the one they will look for — a link at the bottom of the page NEXT TO THE REFUND POLICY,
because that is where someone goes when they want the money to stop (author). Tenant-agnostic: any Junior
Bay page can start a request about any Junior Bay purchase.

The rule it runs on: **actions that cost the tenant nothing are self-serve (cancel a subscription, download
again); actions that move money are a REQUEST the tenant answers.** And it identifies exactly ONE
transaction — the latest, or the nearest to an approximate date the customer gives — and never enumerates.
A list behind one emailed link is both a privacy target and the screen that ends three subscriptions instead
of the one they came for.

It is the missing FRONT DOOR for things already built: `refund_request` documents, the tenant notification,
approve/reject/execute on the Refunds screen, and a creation endpoint (`PUT /notifications/refund-requests`)
that nothing calls.

**v1 is TENANT-SCOPED** — the button handles purchases made from that tenant's page. Stripe cannot do better:
`customers/search` matches email/phone but only within ONE account, and under direct charges every tenant is
their own; charges and payment intents cannot be searched by email at all; and a Customer object only exists
for subscriptions or when we ask, so a one-off purchase is invisible to an email search. Our own orders are
the index.

- ⬜ **Widen to cross-tenant in a later version** (plan §5a). Wanted because a link-in-bio page can be
  SWAPPED by the creator, so the page a charge came from may be gone (author, 2026-09-14) — though the
  receipt link is page-independent and already covers that case. Needs an index spanning every tenant, which
  is the buyer graph of the whole platform in one place and wants its own access rules. Build it when
  support volume shows people arriving at the wrong page, not on speculation.
- ⬜ **No GSI needed for v1**: orders are keyed `(tenant_id, order_id)`, so once the tenant is known the
  lookup is a query on that tenant filtered by email — the index is a scale optimisation, not a
  prerequisite. Still **add `contact_key` to the order record BEFORE any index** (plan §5b). A GSI can be added to a live table
  with no downtime, but it only indexes items that carry its key attribute, and CloudFormation allows ONE
  index change per stack update. Stamping the attribute early means a later backfill covers history only.

Supersedes the tip-specific re-send page in PAY_WHAT_YOU_WANT.md §5g, which becomes one narrow answer here.

### ✅ HIGH — a supporter cannot cancel a recurring tip — SHIPPED dev 2026-09-14 (plan §5g)

Checkout now opens a real `mode: subscription` session for a repeating tip. Nothing lets the supporter stop
it: the only path today is asking the creator to cancel it in their Stripe dashboard — the Ko-fi behaviour
we spent a design conversation arguing against. **Recurring tips must not be enabled for live tenants until
this ships.** Not a polish item: a recurring charge nobody can stop is a chargeback generator, and under
direct charges the dispute fee AND the ratio land on the TENANT's account.

**DECIDED: a tokenized link, not a buyer account** (author: "NO, we don't want to create a buyer-side
product, at least not initially... I certainly don't want to create friction between customers and tenants
when it comes to giving them a tip or purchasing a product"). The reasoning, including the lost-email
objection and why an account does not actually answer it, is §5g — worth reading before anyone reopens it.

- ✅ **Receipt link**, minted as an opaque `secrets.token_urlsafe(24)` when the subscription is created,
  stored with a 400-day TTL (a supporter may cancel a year in).
- ✅ **Portal session** on the CONNECTED account (`handlers/tip_manage.py`, `GET /tips/manage?t=`).
- ✅ **`metadata[tip_keyed_amount]`** stamped on the session — the §5f refund prerequisite, captured here
  because this is what first put a tip through checkout.
- ✅ **A fresh link on every charge** (`notify_tip_renewal`): each renewal emails a short notice carrying a
  new token, so the newest email always works. Also the first time a repeat charge produced any email from
  us at all. Intervals narrowed to monthly + yearly in the BUILDER only — the runtime still handles all four.
- ⬜ **The re-send path** — SUPERSEDED by plans/PURCHASE_SELF_SERVICE.md, where it becomes one answer from
  a tenant-agnostic "manage a purchase" flow rather than a tip-specific page. NOT built.
- ⬜ **A support runbook**: verify ONE of card last-4 + expiry / exact amount + date / billing postcode, then
  cancel. The bar is low on purpose — cancellation is fail-safe, and an agent who refuses to act sends the
  supporter to their bank instead, which costs the tenant a dispute fee. NOT written.
- ⬜ **Verify the portal is configured** on a connected account in live mode before relying on it: Stripe
  requires a billing-portal configuration per account, and an unconfigured one answers an error the endpoint
  currently renders as "try again in a minute".

**Deferred, on its own merits:** buyer-side accounts. The question they belong to is "do we want a
buyer-side product?" (a supporter dashboard across creators, i.e. plans/DIGITAL_MARKETPLACE.md), not "how do
people cancel?". If they ever arrive they are ADDITIVE — an optional prompt after the tip, never a gate
before it.

### FUTURE — SMS capture is its OWN page, not a checkbox on the phone one (author, 2026-09-16)

Decided while finishing the phone-capture page, and recorded because the cheap-looking version is wrong.

A phone capture collects a number so the tenant can **call the person back**. That is an inquiry the visitor
asked for. Marketing texts to the same number are a different permission entirely: in the US, TCPA requires
prior express **written** consent for marketing calls and texts, with its own disclosure wording, its own
record-keeping, and statutory damages per message when it is missing. The email opt-ins were removed from
the phone page for a related reason — no address means no list — and reusing either box for SMS would
manufacture a consent that does not meet that bar.

So when marketing SMS is enabled it gets its own page shape (a fifth alongside capture / call / bridge /
social), with its own consent language, not a third checkbox on this one. Gated on the SMS capability being
live; the note in `render_email_cta` points here.

### ⭐ HIGH — Lead-generation pages: four shapes, not one (plan plans/LEAD_GEN_PAGES.md, 2026-09-10)

A lead-gen offer currently builds a **checkout page with the price hidden**. Observed on a real page: trust
badges, a refund policy, the product name as both brand and headline, and a "Social page" CTA redirecting
to one profile. The composer switching on `product_intent` (shipped) removes the price selector and is not
enough — the seven lead-capture actions want genuinely different pages.

- **Seven actions collapse to FOUR shapes:** capture form (the three `capture_*`), call, bridge
  (`external_url`), link-in-bio (`social_redirect`).
- **`open_form` is REMOVED, not deferred** — `form_id` read by nothing, blocked on a form builder that does
  not exist, and verified ZERO products use it in dev or prod.
- **The bridge page is ALWAYS noindex,nofollow**, no override. It is a thin bridge page by definition;
  indexing one risks the Site's reputation for a page with no content of its own. Legitimate beyond
  affiliate links — redirecting a stale but popular domain to a new one — and those uses do not want
  indexing either.
- **The composer must see the ACTION**, which means denormalising `lead_capture_action` onto the Offer the
  way `product_intent` already is.
- **Fix FIRST:** `builderIntent` and `deriveOfferType` derive intent differently, and the offer index row
  stores `""` rather than null. That split is what put trust badges on the observed page.
- Product creation becomes a WIZARD (intent first, then action, skipping transactional fields). A separate
  top-level section like Services was considered and rejected: a lead-gen product is the same entity.

### MEDIUM — Reddit is its own study, NOT another entry in the social allowlist (raised 2026-09-09)

**Deliberately excluded from `SAME_AS_HOSTS` on 2026-09-09.** Adding it would have been a one-line change
and it would have been wrong. Recording why, so it is not "fixed" later by someone adding the line.

**1. It does not fit `sameAs` semantically.** `sameAs` asserts *this entity IS that profile*. A subreddit is
a COMMUNITY, ordinarily not owned by the business — asserting `sameAs` on `r/whatever` claims an identity
relationship that does not exist, and on a general-topic or competitor subreddit it is a false claim we
would be emitting in our own structured data. A `/user/` account is a person, not the business. So the one
field we would slot it into is the one place it does not belong. Yelp, BBB and Crunchbase are all
third-party pages ABOUT the business; a subreddit is not.

**2. The value on offer is CITATION, not identity.** The reason to care about Reddit is that its threads
rank well and are heavily cited in AI answers — a visibility and content play. That is the
`ATTENTION_PRIMITIVE.md` family (offer → channel → attribution), not a Business Profile field. Slotting it
into `same_as` would file a content strategy under an identity claim and guarantee it gets built wrong.

**3. Getting it wrong is worse than not doing it.** Reddit removes self-promotion, subreddits enforce their
own rules, and astroturfing is bannable and reputationally expensive — for the TENANT, whose account and
brand carry the damage, and for us if we built a feature that encouraged it. A naive "post your link"
integration is a liability, not a channel. This is the strongest reason to design before building.

**What to study before designing anything:**
- Which URL shape, if any, we would ever record: `/r/<sub>`, `/user/<name>`, or a specific thread. They have
  different owners and different meanings; only one of them could plausibly be an identity claim, and it is
  probably `/user/` for a solo creator whose Reddit account IS their public presence.
- Whether verification is even possible: `old.reddit.com` serves more in raw HTML than `www`, so a sidebar
  or profile backlink check may work where the modern UI does not. UNMEASURED — probe before promising it,
  the way Instagram/TikTok were probed (§7a-i).
- Reddit's API terms and rate limits post-2023, which are paid and restrictive, and its robots policy. What
  is technically possible and what is permitted are different questions here.
- Whether the right primitive is participation (a tenant genuinely answering in their niche) rather than
  anything automated. If so the product is guidance and measurement, not posting.

**Do not add `reddit.com` to `SAME_AS_HOSTS` as a step toward any of this.** The allowlist is for identity
claims. If Reddit earns a place in the product it will be somewhere else.

### ⭐ HIGH — Social Media Pages (link-in-bio) — P0–P4 SHIPPED PROD 2026-09-10 (plan plans/SOCIAL_MEDIA_PAGES.md)

**Built and live in prod:** server-owned `same_as` verification + the backlink verifier (P0), the
`social_media` composition with `social_links` and `link_cards` and builder support for both (P2),
republish-on-domain-disconnect (P3), and derived page conversions/revenue plus the view-counting rail (P4).

**What remains:**
- `profile_avatar` — belongs to `SOCIALITE_PARITY.md`, not here.
- **`PLATFORM_LINKABLE_HOSTS` is still just the 16 identity hosts**, so Amazon, Etsy, Substack and Patreon
  render as inert tiles on a free `*.jbay.uk` address. This is the gap between "built" and "usable" for a
  free-tier creator page, and it needs an abuse story rather than a longer list — see §7 on why the reason
  is the URL bar and not SEO. **The abuse story is now written: `plans/CREATOR_LINK_POLICY.md` (2026-09-11)**
  — creator-shaped allowlist, host-derived adult warning, reporting/takedown, and why it gates `jbay.page`.
- Per-link click counts: the rail exists (P4) and takes a second event type; not wired.

The original entry follows.

The "Social page" lead-capture action was a placeholder for this and is currently WRONG:
`Offers.vue:1214` handles `social_redirect` in the SAME branch as `external_url` and emits
an identical CTA contract, so it is a duplicate of "Go to URL" with an unread `platform`
field. The intent was a creator link-in-bio page (Stan / juicy.bio / linkcloud).

Key finding: this is a COMPOSITION, not a new page type, and a ZERO-primary-offer (storefront-shaped)
page -- so it needs no exception to "one primary offer per page". That rule is now stated precisely in
PAGE_COMPOSER.md § Cardinality after the loose "one offer, one landing page" wording caused the same
design conversation three times. `seller_profile` already renders
identity + social links, `catalog_grid` is repeatable and already resolves each card's own
offer, and the avatar tokens exist. The gap is that every offer_type composes to one
`checkout_cta`; nothing pairs an identity header with a repeated per-destination grid.

GAP found while planning (plan 8a): `catalog_grid` cards are internal-only by design
(`internal_href(slug)`, for crawlable subfolder authority), so a creator's external links cannot be
cards. Resolved with a separate external-only `link_cards` element rather than adding a url field to
`catalog_grid` -- keeps the SEO contract intact and gives the §7 trust policy one enforcement site
instead of two that must agree.

BLOCKERS found while planning (both RE-VERIFIED 2026-09-09, still true; line numbers had drifted):
  - `same_as` has NO dashboard UI — validated, never enterable. Nothing works until P0.
  - `same_as[].verified` is READ (now html.py:3646 and 5089) but SET NOWHERE, so no social link
    renders today and "verified" is self-assertable — the anti-impersonation guarantee does
    not currently exist. Same silent-drift shape as the SENSITIVE_FIELDS denylist.

**Verification DECIDED 2026-09-09 — see SOCIAL_MEDIA_PAGES.md §7a-i.** Measured with a throwaway Lambda,
not assumed: `rel="me"` is emitted by just ONE of the ten hosts tested (GitHub, as `rel="nofollow me"` —
corrected from an initial "zero" that came from a regex requiring the value to be exactly `me`), so a
rel-parser would verify one host where a URL-presence check verifies eight. Lambda fetches BETTER than a laptop, and an honest user-agent beats
a browser string (Facebook returned 400 to Chrome, 200 to us). 8 of 10 hosts verifiable; Instagram and TikTok
are not, by any unauthenticated means. Wikipedia/Wikidata excluded — anyone can edit them, which is the
impersonation vector itself. Two-tier result: unverifiable links still RENDER, they just never enter `sameAs`,
so the traffic-dominant platforms are unaffected. IG/TikTok verification later rides the aggregator already
planned for campaign publishing.

Trust model reuses the existing "reputation-isolation floor" (html.py:1193): verified
business links render + feed sameAs; tenant overrides render nofollow but NEVER enter
sameAs, and are blocked at publish on platform hosts. Gate on `on_custom_domain`, NOT on a
plan tier (landing pages are free-forever post-pivot).

Vanity URL DECIDED 2026-08-30: `jbay.page/username` (path-on-apex, $10.20/yr). Top constraint
is surviving Instagram/TikTok link filters -- `.cc` was the front-runner until testing found it
blocked. `.page` is HSTS-preloaded at TLD level (Google Registry, like .app/.dev) so abuse never
concentrated there. Two consequences are now REQUIRED, not optional: namespace the localStorage
cart keys by tenant_id (all creator pages share one origin), and reserve a path wordlist before
the first username is claimed.

~~Also supersedes: retire `social_redirect`~~ — **REVERSED 2026-09-10**, see `SOCIAL_MEDIA_PAGES.md` §10:
it is unfinished, not redundant, and the whole `lead_social` composition is now built on it. `open_form`
was REMOVED 2026-09-10 (`LEAD_GEN_PAGES.md` §6). Admission ticket for the domain:
`plans/CREATOR_LINK_POLICY.md`.

### ⭐ HIGH — Developer Mode: hide the raw JSON panels (plan: plans/DEVELOPER_MODE.md, 2026-08-30, not built)

13 `<pre>{{ JSON.stringify(...) }}</pre>` dumps across 10 components (Products, Offers x2,
Orders, Customers, Invoices, Coupons, Services, Notifications, LandingPages x3, StripeKeys).

Considered and REJECTED: a support-issued 5-minute unlock key. It buys no confidentiality
— every panel renders an object the browser already holds from the tenant's own
authenticated API calls, so DevTools > Network shows the identical JSON. It would cost a
week (issuance, expiry, redemption, audit, support tooling) and would RAISE support load,
since support must mint a key before the tenant can gather what support asked for.

Do instead:
  1. One shared <JsonPanel> replacing all 13 sites, gated on a PER-USER preference. A
     user preferences store already exists (/preferences keyed by tenant_id+user_id,
     backing theme/default_stripe_mode/dashboard_home/sidebar_collapsed, reached from the
     avatar dropdown), so developer_mode extends it -- NOT Configuration.vue, which
     governs the whole tenant, and not localStorage, which is per-device. Keep ?debug=1
     as a non-persistent one-shot for support. Note UserPreferences.schema.json says
     additionalProperties:false but is NEVER LOADED (runtime or tests) -- the hand-written
     validate_user_preferences does not police unknown keys and the repository stores
     **document as-is, so the field works WITHOUT the schema edit. Declare it anyway: the
     schema is the only written spec of the shape, and letting it drift is how the
     SENSITIVE_FIELDS denylist leaked the Connect token refs.
  2. A "Copy diagnostics" action emitting a purpose-built REDACTED bundle (entity id,
     schema_version, environment, app version, scrubbed document) — more useful to
     support than a raw dump and safe to paste into a ticket.

Note the schema itself cannot be kept secret: shipping a JSON API to a browser SPA
discloses it. These changes are about polish and accidental exposure, not secrecy.

## Platform architecture

### LOW — a creator directory: find a tenant by NAME (raised 2026-09-14)

**What:** a platform-level way to look a creator up by name and land on their storefront, the way an
Instagram profile works. Raised while designing the refund button — a customer who cannot find the page they
bought from could search for the creator instead.

**A Site is NOT this** (author, 2026-09-14). A Site is a BUSINESS — one tenant can run many — and a tenant
profile identifies the PERSON, which is exactly the creator case: someone who may run three businesses but
is one identity to their audience. An Instagram profile is person-level; a Site is not. So this is a real
missing layer, not a renaming of one we have.

**It is LOW because the refund button does not need it.** That button lands on every page of a Site
(including its home), and the receipt link works regardless of what happened to any page. What a profile and
a directory add is DISCOVERABILITY — finding a creator by name — which is worth deciding on its own merits.

**Decide it on its own merits, not as a side effect:**
- It is the marketplace direction (plans/DIGITAL_MARKETPLACE.md) and adjacent to the `jbay.page/name` vanity
  idea in plans/CREATOR_LINK_POLICY.md — the same identity, so decide them together.
- It is a small reopening of "do we want a buyer-facing surface?" (plans/PAY_WHAT_YOU_WANT.md §5g settled
  the ACCOUNT half as no). A directory is not an account, but it is a platform-owned page listing other
  people's creators.
- **It is a moderation surface.** A directory is closer to endorsement than hosting is, which is precisely
  the abuse argument that gates `jbay.page`. Whatever allowlist/takedown policy that lands on, this inherits.

### ✅ MEDIUM — migrate `fonts-api` off python3.9 — SHIPPED 2026-09-09 (fonts-api 2898a7a)

- **What:** `fonts-api/template.yaml` declares `Runtime: python3.9`, which AWS has deprecated. It is the only
  stack still on it that we actively develop; `stripe-link` is on `python3.12` (141 deployed functions) and
  `image-processing` on `nodejs20.x`, both current.
- **Target `python3.12`, not the newest.** `python3.13` is the latest Lambda offers (confirmed against the
  runtime enum 2026-09-08), but matching `stripe-link` is worth more than being newest: one Python version
  across the platform removes "which version does this service use" as a question anyone has to ask.
- **Low risk — confirmed.** `fonts-api` is pure Python — no requirements.txt, boto3 comes from the runtime — so
  there was no native wheel to rebuild. It was a one-line template change plus a redeploy, exactly as predicted.
- **DONE 2026-09-09.** `Runtime: python3.12`, deployed and confirmed on the live function. Verified by
  equivalence, not inspection: the live endpoint WAS the 3.9 build, so its output was captured first and
  re-diffed after the deploy. All eight queries byte-identical, including `family=*` (the whole catalogue) and
  three `fs=true` embeds up to 317KB / 10 faces.
- **The one real risk was `fs=true`**, which reads font files from S3 via boto3 — and 3.12 bundles a newer
  boto3 than 3.9 did. It also fails SOFT: `font_bytes()` swallows the exception and falls back to a plain
  `url()`, so a broken S3 read still returns 200 with a plausible stylesheet and merely stops embedding.
  Counting `data:` URIs rather than status codes is what makes that visible. Worth remembering as the same
  shape as every other silent-degradation bug on this list.
- **Raised while asking whether the Node image processor was at risk.** It is not: AWS deprecates runtime
  VERSIONS, not languages, and Python gets the same treatment. Worth recording so the question is not
  re-litigated — and `sharp` is Node-only anyway (libvips binding; Python's equivalent is `pyvips`), so a
  port would swap one platform-specific binary trap for an identical one while putting the working crop
  geometry and rendition ladder back on the table for no functional gain.
- **Also visible in the account, unrelated to this stack:** 29 functions on `nodejs12.x`, 17 on `nodejs8.10`,
  23 on `python3.9`. Most are almost certainly the legacy stacks already being retired — worth a sweep to
  confirm nothing live is hiding among them.

### ⭐⭐ Decouple Stripe mode (test/live) from platform environment (dev/prod) — SHIPPED + CUT OVER PROD 2026-08-02
- **What it did:** the dashboard test/live toggle used to swap the WHOLE backend (test→dev, live→prod), so a tenant's
  Stripe-**test** sandbox structurally WAS the dev backend. Now: hostname→backend (app=prod, sandbox=dev, dev = pure
  staging) + a per-tenant **Stripe-mode toggle within prod** — a tenant's test/"sandbox" mode runs on the production
  platform with test Stripe keys. Full plan + per-phase detail in **`plans/STRIPE_MODE_DECOUPLING.md`**.
- **DONE (P0–P6), merged to `main`, deployed, and CUT OVER in prod 2026-08-02** (commit `774aaa3`; verified by a
  Stripe-**test** purchase completing on the **prod** backend at `app.juniorbay.com`; test-mode data now lives on the
  prod tables, e.g. `OFFER#test#…`/`PAGE#test#…`):
  - P0 request helper + dashboard scaffolding · P0.5 stripe-keys → one per-deployment table keyed `(tenant, mode)` ·
    P1 hostname→backend + Stripe mode as `?mode=`/`X-Stripe-Mode` · P2 **mode-in-key** data model (`{TYPE}#{mode}#{id}`,
    so test/live copies coexist) across all tenant entities · P3 webhook mode-from-`livemode` · P4 host-agnostic
    checkout + Buy-URL `?mode=` · P5 mode-partitioned artifact paths (`test/` prefix) + forced `noindex` · P6 cutover
    (script run dev→prod, webhooks repointed with per-mode secrets, Connect OAuth re-run per mode). **1335 tests.**
- **Unblocked** the clean onboarding streamline; **superseded** the earlier mode-follows-environment fix.
- **Serve-host slice** (2026-08-19, `plans/SERVE_HOST_SCHEME.md`): the `{stage}-{mode}.juniorbay.com` hosts;
  `TEST_PAGES_HOST` + preview base de-hardcoded into `app_config`; `preview.juniorbay.com`/`test.juniorbay.com`
  retired — the config-driven serving layer on top of P5's artifact-path partitioning.

### Streamline Connect onboarding — live-first + opt-in Stripe-test sandbox — SHIPPED (code) 2026-08-02
- **What:** default new tenants to LIVE; the wizard onboards their live Stripe only (with expanded `stripe_user[]`
  prefill). A Payments-screen button "Set up a sandbox for your funnels" triggers the **Stripe-test** onboarding on
  demand, then reveals the top test/live toggle. Distinct TEST Connect branding (a no-code Stripe-dashboard setting).
  Eliminates the confusing double-onboarding for tenants who never need test, while preserving the sandbox for those
  who do. Author's chosen model (#4). Built on the Stripe-mode decoupling (sandbox = Stripe-test-on-prod).
- **Built:**
  - Default-to-live was already in place (`getStripeMode()` → `"live"`, api/client.js).
  - **Toggle gating:** the top test/live pill+button (App.vue) is hidden until the tenant has a test sandbox
    (`stripeKeys.hasTestSandbox` getter — test connected or test keys saved); a stale stored `"test"` mode is coerced
    to live on load so nobody is stranded in a hidden mode; `modes` is repopulated on every mode switch so the toggle
    can't vanish mid-use.
  - **"Set up a sandbox for your funnels"** card on the Payments screen (`StripeKeys.vue`, shown only when no test
    sandbox) — persists test mode then starts a test-mode Connect OAuth; on return the toggle is revealed in test mode.
  - **Expanded `stripe_user[]` prefill** (`stripe_connect.py` `_stripe_user_prefill`): email + business_name +
    first/last name + phone_number from the tenant profile.
  - **TEST Connect branding** steps documented in `docs/CONNECT_TEST_BRANDING.md` (no-code; author action).
- **Follow-ups (not built):** prefill business `url`/`country` once a canonical Business Profile exists (today the
  `business` identity on user_profile is Stripe-seeded and often empty pre-connect); optional auto-switch-to-test UX
  polish after sandbox setup.

### Multiple legal entities (tenants) under one dashboard login — DEFERRED (assessed 2026-08-28)
- **Today:** one login (Cognito user) = one tenant = one Stripe Connect account per mode. A second legal entity
  (LLC, corp) needs a second Junior Bay account. Tenant identity is resolved from the auth session across every
  handler, so a switcher is a wide (not deep) change.
- **Assessment — not worth building now:** the population needing it is small (multi-entity owners, agencies)
  and the creator competitors don't offer it either (Stan = one store per account; Shopify only at the org tier).
  The per-Site statement descriptor above covers the far more common "appear separate" need for sole props;
  true risk isolation only comes from genuinely separate entities anyway, which means separate Stripe accounts
  = separate tenants.
- **If/when demanded, the shape is an "Organization/workspace" layer:** a `user ↔ tenant` membership table with
  roles, a tenant switcher in the topbar, and tenant_id resolved from membership + selected workspace instead of
  from the user — the same layer that would give **team/staff logins to one tenant** (the more common ask, and
  adjacent to the existing fulfillers concept). Build both together, not piecemeal.
- **Cheap interim:** separate logins per entity (browser profiles); optionally a "linked accounts" quick-switch
  that just re-auths another Cognito identity (no data-model change).

### Branded Connect onboarding intro (Standard-account UX polish) — SHIPPED PROD 2026-08-27
- **Context:** onboarding redirects straight to Stripe's **OAuth** flow (Standard accounts), which feels intimidating
  vs Stan's branded intro + hosted/embedded flow. **Staying on Standard** — Express was rejected **NOT for fees**
  (`application_fee` works identically on Standard/Express/Custom) but because Standard keeps dispute / negative-balance
  **liability with the merchant** and avoids a go-forward account migration. Standard **cannot embed** onboarding, so
  the realistic win is a friendly wrapper around the OAuth redirect (Plan A).
- **Plan A (what to build):**
  - **Branded intro/interstitial page** in the dashboard before the redirect: "Set up payments — Junior Bay partners
    with Stripe," what to have ready (gov-ID + bank details), a reassuring "you'll finish securely on Stripe and come
    right back," home-country context, clear CTA. Removes most of the "leaving to a scary form" feeling.
  - **Maximize `stripe_user[]` prefill** (extend `stripe_connect.py` `_stripe_user_prefill`): add business `url` /
    `country` / address / MCC once a canonical Business Profile exists (already a follow-up on the streamline item
    above) so the Stripe form arrives pre-filled and fast.
  - **Platform Connect branding** (no-code Stripe setting): logo + brand color + platform name so the OAuth screens
    show Junior Bay (mirror the TEST-branding steps in `docs/CONNECT_TEST_BRANDING.md`, for live).
- **Not available on Standard:** embedded onboarding components (the never-leave-the-app screens Stan uses) require
  Express/Custom — out of scope while we stay Standard.
- **✅ Reuse VERIFIED 2026-08-28 (no code change needed):** controlled test — baseline 1 connected account per mode,
  ran the full flow (intro modal → Stripe → **"Select the account you'd like to connect" → Connect**), result **still
  1 per mode**, tenant wired to the existing `acct_1TA08M…`. So the account **chooser reuses correctly**; the
  June duplicates came from taking **"Create a new account"** on that screen during rehearsals, NOT from our
  `stripe_user[]` prefill. Prefill stays as-is. Guidance for tenants/rehearsals: on Stripe's screen pick the
  existing account, never "Create a new account".
- **SHIPPED 2026-08-27:** `ConnectIntroModal` (mounted once in App.vue; every `startConnect()` entry point opens
  it) — JB 🤝 Stripe brandline, "Start selling & get paid", what-to-have-ready checklist, Home Country picker
  (→ `?country=` → `stripe_user[country]`), reassurance line, mode-aware TEST copy. **Still manual (author):**
  live-mode Connect branding in the Stripe Dashboard; deeper prefill waits on the Business Profile.

## Dashboard / UX

### Auto-attach a page to its Site on Publish (publish → attach in one action) — SHIPPED 2026-08-03
- **What:** publishing a page now attaches it to a Site in the same action, so a page never lands published-but-
  homeless (which stranded it on the bare artifact viewer URL instead of a real `{site}.jbay.uk/slug` store URL).
  Behavior by Site count: **one Site** → attach silently; **several** → publish, then the existing "Attach to a
  Site" modal opens to pick one (publish is not blocked); **zero** → publish only (nothing to attach to yet).
  Already-attached pages are left as-is (no re-attach, no prompt).
- **Where:** `dashboard/src/components/LandingPages.vue` — `ensureSiteAttachmentOnPublish()`, called from both
  publish paths (`publishPage` list menu + `saveBuilderPageWithStatus("published")` builder). Reuses the existing
  `attachPageToSiteCore` / `pageAttachKind` / attach modal and `sitesStore.attachPage` (backend `attach_page`);
  `attachPage._replace` refreshes the store so the list badge + nice URL update reactively. Frontend-only.
- **Draft URL hint — SHIPPED 2026-08-03:** an attached *draft* now shows a muted "Will publish to
  {site}.jbay.uk/slug" line (`pendingSiteUrl()`), so the tenant sees its real store home. The URL row above keeps
  the working preview link and Copy/Preview stay on the render (the store URL 404s until published), so the hint is
  informational only — "" for published pages (live URL is already the main line) and for unattached drafts.

### Fix the Live-mode dark theme — RESOLVED 2026-08-27 (dark theme RETIRED, option #2)
- **What:** the dashboard switches to a dark theme when the env toggle is on **Live** (`theme-live` class on the app
  shell; e.g. `.theme-live input { background:#1f2937 }` in `dashboard/src/styles.css`), but the dark styling is only
  partial: modals/cards/wizards (e.g. the 5-step Create Landing Page wizard) keep dark-on-dark fields with
  near-invisible borders, while **Test** stays light and looks correct. Screenshot evidence: same wizard, Live = murky
  low-contrast panels; Test = clean white modal.
- **Fix direction:** audit every surface under `.theme-live` (modals, cards, wizard steps, dropdowns, tables) and give
  the dark theme a complete token set (backgrounds, borders, text, focus rings) — or, simpler, **reconsider whether
  Live should be dark at all** (the mode pill + accent color may be enough env signal; a full theme swap doubles the
  styling surface to maintain). Decide, then make whichever theme(s) remain fully consistent.
- **Related:** the earlier env-toggle repaint issue in [dashboard env + caching] — same toggle, adjacent polish.

### Show the connected Stripe account under the avatar (topbar user pill) — SHIPPED PROD 2026-08-28
- **What:** the topbar user pill's subtitle is the static word "user" (App.vue `.user-pill small`). Replace it with
  the **connected Stripe account for the active mode** — the Connect email (`connect_email`, e.g.
  keith@juniorbay.net) or business name (`connect_business_name`) from `stripeKeys.connectCard.stripe_connect`;
  fall back to "Not connected" / "user" when there is none. **Truncate** (CSS `max-width` + `text-overflow:
  ellipsis`, ~22ch, full value in `title=`) so a long email can't distort the pill.
- **Why:** during onboarding verification the author mixed up which tenant owned which Stripe account (a Payments
  screen showed a live acct on the yahoo test tenant while the Dashboard — a different login — said "not
  connected"). Surfacing the connected account's identity at the top of every screen makes "which Stripe am I
  wired to?" glanceable and prevents that confusion for tenants with multiple logins/accounts.
- **Where:** App.vue user pill markup + `stripeKeys` store (already loads the connect card per mode; reuse, no new
  API). Mode-aware: shows the test account in Test, the live account in Live.
- **SHIPPED 2026-08-28:** pill shows business name → email → acct id (truncated 22ch + full value in the tooltip:
  "Connected Stripe (live): Acme Supply Co · owner@example.com · acct_…"), "No Stripe connected" when none.
  Falls back to `stripeKeys.modes[env]` so it names the account as soon as `/stripe/keys` returns.
  **Also fixed (same pass):** the onboarding wizard's step 3 asked to "Configure {other} environment"
  UNCONDITIONALLY — a legacy test-first-then-live leftover. It now checks `stripeKeys.modeConfigured(mode)` and
  shows "You're all set — Test and Live are both connected" (title "Setup complete") when both are done.

### Consolidate the side menu into collapsible groups
- The side menu has grown cluttered and lost its original simplicity. Look into grouping items into collapsible
  sections. Deferred to AFTER BNPL ships (plans/BNPL_PAYMENT_METHODS.md) — the right grouping will be clearer then.

### Build the beginner-friendly custom-domain wizard
- **What:** Replace the current bare custom-domain form with the guided, auto-polling wizard designed
  in **`docs/CUSTOM_DOMAIN_WIZARD.md`** (single flow for beginners + power users; reveals DNS records
  progressively; explains propagation; auto-checks status so users rarely click "Check Status").
- **Current behavior:** the backend is in place (`src/handlers/custom_domains.py` +
  `custom_domains_resolve.py`, Cloudflare Worker + resolve API); the dashboard only exposes the simple
  TenantConfig-based form inside `dashboard/src/components/Configuration.vue`.
- **Where to fix:** build the wizard as a dashboard component (its own multi-step flow) per the
  reference design; wire it to the existing custom-domains endpoints. No backend changes needed.
- **Why deferred:** the functional path works via the Configuration form; the wizard is a UX upgrade.
  Reference design written 2026-07-03, not yet built.

### Notification emitters + toasts (see docs/NOTIFICATION_EMITTERS.md)
- **Emitters — done:** `order`/sale (completed checkout, retitled "New sale" 2026-07-23), `paid_invoice`,
  `lead`, and `refund_request` (shipped 2026-07-23, commit 486fece).
- **Toasts (Tier 3) — SHIPPED 2026-07-23:** transient dashboard toasts for sale / refund request / set up
  Stripe (`stores/toasts.js` + `ToastHost.vue`, diffed in `App.vue`). See docs/NOTIFICATION_EMITTERS.md.
- **Still to build (blocked on other features):** `stripe_connect` status, `system`/Stripe-key-failure,
  `shipping` (needs shipping integration), `system`/support (needs a support system).

## Commerce

### LOW — the default trust badges assert facts on the tenant's behalf (found 2026-09-29)

`LandingPages.vue:3532` seeds every new trust_badges element with three hardcoded badges:

    🚀 Fast Checkout · ✅ Satisfaction Guarantee · 🇺🇸 Ships from USA

**"Ships from USA" is a checkable claim about provenance**, applied by default to a tenant who may ship from
anywhere, and "Satisfaction Guarantee" states a policy the tenant may not offer. The platform is making these
assertions on the tenant's behalf, and a tenant who never opens that element never knows.

Found while auditing a generated page for fabricated claims. **The AI was not the culprit and could not have
been** — `trust_badges` is in `ai_floor.FLOOR_SECTIONS` ("a badge asserts a certification someone can check")
and has no generation shape, so the model cannot emit one. The floor did its job; the DEFAULTS predate it.
Which is the interesting part: the AI is now held to a standard the builder is not.

**DECIDED 2026-09-30 (author): a trust badge is crafted for the OFFER, or it is not shown at all.** No
defaults. The author's reasoning, on being told the AI had not authored these: *"Trust badges should be
carefully crafted according to the offer (or not presented at all)."* A badge is a claim, and a claim nobody
chose is a claim nobody stands behind — defaulting them is the platform putting words in a tenant's mouth,
which is the same standard the field floor already holds the AI to.

**Partly done.** The AI flow now seeds `trust_badges` with an EMPTY badge list
(`domain/ai_provision._structural_defaults`), so a generated page never asserts provenance or a guarantee
nobody chose. **Still open:** `LandingPages.vue:3532` seeds the same three on every hand-built page. That is
the larger half and it needs the decision above applied — empty by default, with the tenant choosing.

**Where derived badges could be honest, later:** `ShippingConfig.ship_from` for an origin claim, and the
tenant's own `refund_policy` for a guarantee one. Both are facts the platform already holds, which is the
difference between a derived badge and an invented one.

### ⭐⭐ HIGH — the default thank-you page promises FREE SHIPPING and a delivery window, unverified (found 2026-09-30)

`runtime/upsell_pages.py:329` puts this card on the DEFAULT thank-you page:

    {"icon": "📦", "title": "Free Shipping", "desc": "Your order will arrive within 5–7 business days."}

Mirrored in `dashboard/src/components/Configuration.vue:361` and `LandingPages.vue:2591`.

**Two buyer-facing promises, neither verified by anything:** that shipping was free, and that it arrives in 5–7
business days. Shown AFTER purchase to every tenant who does not edit the default — including, once shipping
charges exist, a buyer who just paid for shipping and is being told it was free. The delivery window is invented
outright: nothing in the system knows a transit time, and `transit_days_min/max` on a shipping option is the
only place one could come from.

**Third instance of the same fault in one day** — the refund-policy literal, the dead shipping inputs, and this.
A platform default that makes a commercial promise on the tenant's behalf, where the tenant never chose it and
the system cannot keep it. *Customer-facing commercial promises should never be implicit*
(`plans/REFUND_POLICY.md`).

Made worse by zones (`plans/SHIPPING_ELEMENT.md`): "free shipping" is scoped to a destination, so even a tenant
for whom it is true domestically is asserting it to a Canadian buyer who paid.

**Fix (designed in `plans/SHIPPING_ELEMENT.md`, "The thank-you page needs its own element"):** a
`shipping_summary` element that reads the ORDER. Cheaper than it looks — `handlers/upsell.py:71` already serves
a public, session-gated `/upsell/session` that published pages fetch at runtime and that already returns
`shipping_address`. It needs one extra Stripe expand (`shipping_cost.shipping_rate`) and the existing
`shipping_charges.buyer_paid_shipping()` reader, which is the same function the webhook uses — so the
thank-you page and the order cannot disagree.

The expand also makes the WINDOW honest: Stripe's shipping_rate carries `delivery_estimate`, which is the
tenant's own `transit_days_min/max`. The invented "5–7 business days" is replaced by the real one from the
same source that priced the parcel.

The default footer's tracking promise, by contrast, is **sound** — `handlers/orders.py:202` emails the buyer
via `notify_buyer` when the tenant records a shipment, and `domain/carriers.service_has_tracking` decides
whether to promise a tracking NUMBER at all because USPS First-Class carries none. Checked rather than assumed;
the shipping card is the only false claim on that page.

### ✅ FIXED 2026-09-30 — the Shipping screen dropped the box `kind` it collected

Found while building "What buyers pay". `buildPayload` in `Shipping.vue` mapped a box to
name/length/width/height/empty_weight/max_weight and **never sent `kind`**, which the form collects and the
schema warns about in its own words:

> *"a padded mailer's stated height is its FLAT measurement; stuffed, it bulges... Pricing one as the other is
> why an 8x5x2 pouch used to climb to a carton."*

**Confirmed in live dev data:** the one real shipping config has a box named "Padded mailer (9x6x1)" stored with
no `kind`, so the packer has been treating it as a rigid carton — oversizing parcels and overpaying postage,
which is the exact regression that comment was written to prevent.

Fourth instance in one day of a control whose value is discarded (refund literal, dead shipping inputs, the
thank-you card, this). The cheapest one to fix and the only one with a measurable cost per order. **Existing
stored boxes are not rewritten** — a tenant's mailer regains its `kind` when they next save, which is the
organic rule this repo follows.

### ⭐⭐ HIGH — a shared carrier account needs a prepaid wallet first (author's design, 2026-10-01)

**Plan: `plans/SHIPPING_WALLET.md`.** Tenants each procure their own Shippo key today, which is a three-day
wait before shipping works at all. A shared platform account removes that, but postage is bought AFTER the
sale, so the platform would front every tenant's postage and chase it afterwards.

The author's answer: a **prepaid shipping balance**. Tenant tops up, labels debit postage plus a JB fee, and
the platform never carries a receivable.

**Cheaper than it looks, for two reasons found 2026-10-01.** Tenants are ALREADY Stripe customers on the
platform account (`TenantProfile.stripe_customer_id`, created by `platform_subscription.py`), so auto-recharge
is a PaymentIntent on a saved card rather than a new rail — and a prepaid balance needs **no metering**, which
is the expensive half of what `plans/IDENTITY_VERIFICATION.md` proposed. The ledger also already has
`shipping_revenue` and an unwritten `shipping_cost` component waiting for exactly this.

**Must verify before building:** whether EasyPost Forge's centralised billing and FlexRate (platform margin on
rates shown to child accounts) work as described, and whether Shippo has an equivalent. If only one does, that
decides the provider — and the wallet's shape depends on whether the provider applies the margin or we do.

**Smaller first step that needs none of it:** a platform key for RATING ONLY. Quotes cost nothing and carry no
liability, and it would make *Try a rate* work on signup.

### ⭐⭐ HIGH — the Shipping screen collects two values nothing reads (found 2026-09-30)

`dashboard/src/components/Shipping.vue:249-255` renders two inputs under "Rate & Label Options":

    Markup Amount (cents)            [    ]
    Free Shipping Threshold (cents)  [    ]

A tenant can fill both in and save. The store persists them
(`rate_options.markup_amount`, `rate_options.free_shipping_threshold`), the schema declares them, and **nothing
in `src/` reads either one.** The only mention is a docstring in `domain/rate_policy.py` saying they *"belong to
charging the BUYER, which is a different question with a different latency budget, and they are untouched
here."*

**Same fault as the refund-policy literal: a control that implies a promise the system does not keep.**
Arguably worse, because a tenant who types "Free Shipping Threshold: 5000" has made a deliberate commercial
decision that is silently discarded — where the refund literal at least produced a policy.

✅ **Inputs removed 2026-09-30** — "What buyers pay" replaces them, and a stored value is carried through on
save rather than deleted, so no tenant loses data to a screen that stopped showing it. **Still open:** the
fields themselves remain in the schema, and `markup_amount` becoming a real handling fee on a quoted rate
belongs with the handling-fee work (its granularity — per parcel, order or item — is still undecided).

Verify both tables are empty before retiring the fields, the way the `UserPreferences` refund slot was checked.

### ⭐⭐ HIGH — the ledger reports `profit` and `tax_liability` from components NOTHING writes (found 2026-09-30)

`domain/ledger.py:15` declares `AMOUNT_COMPONENTS = (gross, stripe_fee, platform_fee, tax, cogs,
shipping_cost)` and `summarize()` computes:

    net    = gross + stripe_fee + platform_fee
    profit = net + cogs + shipping_cost - tax
    tax_liability = tax

`sale_entry` accepts `tax` and `cogs`, both defaulting to 0, and **neither webhook caller passes either**
(`stripe_webhook.py:1092` and `:1205` pass only gross and the two fees). Nothing writes a `shipping_cost`
entry either. So:

- **`tax_liability` is structurally always 0.** A tenant reading "tax liability: $0" would reasonably conclude
  they owe nothing.
- **`profit` equals `net`** — it deducts no cost of goods and no postage, so it overstates by the entire cost
  base. On a $50 sale of a $10 item with $6 postage it reports about $48 instead of about $32.

`handlers/ledger.py:31` serves this as `summary` on `/ledger`. **The dashboard does not display it yet**, so
nobody is being shown a wrong number today — it is a trap rather than an active lie, and the moment anyone
builds a P&L widget on `/ledger` they get these figures. Worth fixing before that, not after.

The two missing inputs each belong to a plan already written:

- **`cogs`** is exactly what `plans/INVENTORY_COST_BASIS.md` produces — its step 5 stamps `cost_basis` on the
  order item, which is the number this component wants.
- **`tax`** needs `total_details.amount_tax` captured from the session, which needs Stripe Tax to be on, which
  is per-tenant (below).
- **`shipping_cost`** needs `plans/SHIPPING_CHARGES.md`, where the entry type already exists in the schema.

Cheapest interim honesty, if the full fix waits: have `summarize()` omit `profit` and `tax_liability` (or
return them alongside a flag saying which components have no source) rather than publishing a figure that
looks authoritative and cannot be right. Same principle as the refund-policy fix — a number with no
provenance is worse than a missing one.

### ⭐⭐ HIGH — Stripe Tax is per-tenant and nothing knows whether a tenant has it (found 2026-09-30)

**Plan: `plans/TAX_STATUS_AND_THRESHOLDS.md`** (written 2026-09-30) — read the tenant's status, show it as a
read-only row with a deep link (never a toggle), nudge in-app and by email toward Stripe's FREE threshold
monitoring, and compute no nexus. Phase 2 (status row + link) carries most of the value and cannot fail.

The author, 2026-09-30: *"each tenant must enable Stripe Tax on their own."* Stripe Tax lives on the
CONNECTED account — the tenant registers jurisdictions and enables it in their own Dashboard. The platform
cannot do it for them and must not assume it.

No `automatic_tax` appears anywhere in `src/`, so **no tax is collected on anything today**. When it is wired:

> Send `automatic_tax[enabled]=true` only on evidence that THIS tenant's account has tax active. On no
> evidence, omit it and collect none. Fail open — an uncollected tax is recoverable and the tenant can be
> told; a refused checkout is revenue that never arrives.

Sending it unconditionally risks no session at all for every tenant who has not set tax up, which is all of
them. The same shape as the `application_fee_percent` trap: a platform-level assumption about a per-tenant
setting, invisible until it fires.

Needs: a per-tenant tax status (Stripe's Tax Settings API on the connected account is the likely source —
**verify the shape**), cached the way `fees.py` caches billing config rather than read in the buyer's path;
`connect_sync.py` currently learns `charges_enabled` and `details_submitted` and nothing about tax. Plus a
tenant-level `tax_behavior` stance (inclusive/exclusive) which `plans/SHIPPING_CHARGES.md` deliberately did
not invent a field for, and an actionable notice for a tenant who is probably required to collect and is not.

**This is its own plan and has none yet.** Shipping classifies its line correctly
(`txcd_92010001`, `tax_behavior` passed through) and does not otherwise "handle tax".

### ⭐⭐ HIGH — no UI can define what a buyer pays for shipping (found 2026-09-30)

**Plan: `plans/SHIPPING_ELEMENT.md`** (written 2026-09-30) — the author's three-level architecture: tenant
defines capability and enabled services, offer defines physical contents and eligibility, a page element
defines how the customer interacts. Rates are computed at runtime and **never stored in the Page**.

The backend primitive shipped (below); nothing can configure it.

**Pricing is tiered, so the buyer is asked for as little as possible** (author's flat-rate insight,
2026-09-30): a tenant flat table needs nothing; a **carrier flat-rate box needs only the country**, because
USPS/UPS flat rate is destination-independent domestically and `ShippingConfig.$defs.box.template` already
exists for it; a live carrier quote needs country + postcode and is the only tier requiring the public
endpoint, cache and throttle. So the element ships for the common case long before any of that.

Two things that plan flags as blockers rather than follow-ups: **an item fitting no flat-rate box has no
destination-free price** (tier 3 or a tenant-absorbed flat amount — there is no third option), and
**multi-parcel quoting is refused today** (`handlers/shipping.py:289`) — which the author's own 3-bottle →
6-bottle example triggers, six bottles being exactly when a second box appears.

### ⭐⭐ HIGH — there is no primitive for shipping CHARGES (found 2026-09-30)

Plan: **`plans/SHIPPING_CHARGES.md`**. The author, 2026-09-30: *"I was so focused on 'free shipping' that
there is no primitive for shipping charges."*

**Checkout collects a shipping address and charges nothing.** The whole shipping surface at checkout is
`handlers/checkout.py:763-765` — `shipping_address_collection[allowed_countries]`, and that is all.
`ShippingConfig.rate_options` declares `markup_amount` and `free_shipping_threshold`, and `rate_policy.py`
says in its own docstring that charging the buyer is a different question it is not answering.

**Not a missing Stripe call — a missing representation.** `order.shipping_amount` does not exist, so the
ledger cannot see shipping revenue, `fees.py` has no shipping fee class and therefore no answer to whether
the platform charges a percentage on postage, tax cannot tax it where jurisdictions do, and a refund cannot
know whether shipping comes back. Every downstream system already has a shipping-shaped hole.

**Two numbers, not one** (author, 2026-09-30): `order.shipping_amount` is what the BUYER paid,
`order.shipping_cost` is what the CARRIER charged the tenant. Collapsing them loses shipping margin — the
only commercially interesting figure — and they are known at different times by different actors, so one
field would have to mean two things.

**Interacts with SMART_PRICING**, which models outbound shipping as a cost line — i.e. baked into the price.
A tenant who bakes it AND charges for it is paid twice. The plan resolves this as a stated invariant: an
offer may charge the buyer for outbound shipping **or** carry it in its Smart Pricing cost profile, never
both. Following it through collapsed the mode to two values — `charged` | `free` — because `baked` and
`free` are identical to the buyer and differ only in whether the price recovered the cost, which is a Smart
Pricing fact and does not belong in a checkout mode.

**Two rules must be settled before Checkout is wired** (author): whether the platform fee applies to
shipping (an explicit rule in `fees.py`, never inferred from Stripe's transaction total), and the invariant
above. Checkout is where a wrong answer becomes a charge to a real buyer.

### ⭐⭐ HIGH — there is no cost basis: "what did I pay to acquire these units?" (raised 2026-09-30)

Plan: **`plans/INVENTORY_COST_BASIS.md`**. The author: *"a lightweight inventory/cost-basis module is
justified, but I would not build a full inventory-management system yet."*

**Nothing to migrate.** stripe-link has no inventory concept; stripe-cart has an `inventory` key on the offer
(`api_offers.py:523,606`) that is written and **never read**. No behaviour to preserve.

**The seam is narrower than it looks.** SMART_PRICING §2 already models "Source cost", "Inbound freight" and
"Import duties" as per-unit cost lines — the tenant just divides by hand. A lot derives lines Smart Pricing
already understands, and where a lot exists, actual duties replace the estimated `pct_of_cost` rate. §6
staleness already handles "a new lot costs more than the price assumes"; do not build that twice.

**Two decisions the sketch left open, both settled in the plan:** with multiple lots at different costs,
*which* lot a sale consumes (DECIDED: oldest open lot first by `received_at`, not configurable — that is a
sort and a loop, not the excluded FIFO/LIFO accounting), and therefore that the resolved `cost_basis` must be
**stamped on the order item at sale time** — because late duty invoices are normal, and editing a lot must not
retroactively rewrite the margin of orders that already shipped.

**V1 records, it does not enforce.** No oversell blocking, and `units_remaining` is allowed to go negative
because "you sold more than you recorded receiving" is true and actionable. `total_cost` and `unit_cost` are
derived, never stored — $1,000 over 3 units does not divide evenly, and two stored numbers that disagree have
no correct answer.

**Absence means unknown, not zero.** Digital goods and services will never have a lot; a zero cost basis
would report infinite margin. Same rule the shipping plan reached for `shipping_cost`.

Three numbers called shipping, three names: `inbound_shipping` (lot, acquisition), `shipping_cost` (order,
carrier), `shipping_amount` (order, buyer-paid). Only the outbound pair needs the double-count invariant.

### Smart Pricing — cost profiles, and a price the tenant does not have to guess (plan plans/SMART_PRICING.md, 2026-09-28)

A tenant states what a thing costs them and what they want to earn; the platform states what to
charge. Raised while testing the AI wizard, which forces a price up front and so makes tenants guess
before they have thought about cost.

**The control has a name (author, 2026-09-29): "Delay Pricing", on the Pricing step of the product
wizard** — the exact moment the tenant is being asked to guess, which is the only place an escape hatch
helps. Plan §7. It is the PAIR to the calculator, not a standalone: delaying is only reasonable because
§2–§4 can work the price out afterwards, and shipping the button without the engine would leave tenants
holding unpriced products with no way forward. Nothing of it exists yet — the red "Delay Pricing" label
seen on sandbox 2026-09-29 was injected by a browser extension, not by us; the string appears nowhere in
`dashboard/src` or the built bundle.

**Most of it already exists.** `fees.py`'s net_guaranteed gross-up IS the solve — some costs are fixed
per unit and others are a percentage of the sale, so a higher price raises the fees that raised it,
and you solve rather than multiply. The tip jar already ships the reverse engine in miniature
("creator nets $10, charge $11"). Smart Pricing computes the cost base and hands it to
`calculate_price`; there must never be a second pricing engine.

**Decided in the plan:** one generic list of cost lines with three kinds (`fixed`, `pct_of_cost` for
duties levied on landed cost, `pct_of_price`), plus `returns` as its own kind because a return costs
the whole sale plus outbound shipping plus the platform fee we keep — not a percentage of price.
Markup applies to TOTAL cost including fees, which the original sketch's own worked example got wrong
(it printed 12% beside a profit that was 10.8%). The profile lives on the PRICE, since that is the
sellable unit and variants share one today. Stripe and platform fees are never tenant-entered.

**`pricing_readiness`** joins `product_readiness` and `label_readiness`: an unpriced product exists,
is editable and can have its page generated, but is blocked from Stripe sync and publishing. That is
the honest form of "price this later".

**AI has almost nothing to do with it** — a deterministic primitive the AI merely uses. It must never
suggest a price from what comparable products sell for: market data we do not hold, which the model
will confabulate, and the tenant will act on. Belongs on the §A.7 floor.

Step 1 (cost profile + pure engine) earns its keep alone: it is the same data the transaction ledger
P&L needs, and profit cannot be reported without knowing cost.


### ⭐⭐ HIGH — AI page generation (AI_AND_COMMERCE Part A) — Bedrock VERIFIED 2026-09-27, adapter not built

Plan: **plans/AI_AND_COMMERCE_ARCHITECTURE.md**. The plan's own entry, which it did not have until
2026-09-27 — a 288-line locked design was tracked only as a footnote to the Offer Semantic Analyzer's
P4.1 gate, at the bottom of this file. That is why its status read as untouched when most of it had
shipped. Phase mapping, so the next reader does not repeat the mistake:

| Phase | Where it actually is |
| --- | --- |
| 0 — foundations | mostly ✅ but credited elsewhere: composition refactor (Page Composer), media pipeline (`image-processing`), `offer_type` validated. **Open:** actual-fee reconciliation = "transaction ledger P&L" below; order → `line_items[]` + per-line `tax_amount` = "Listicle L3 ripples" below |
| 1 — AI MVP | **the real work, unbuilt.** Only the provider adapter was ever tracked; resolvers (A.4), blueprint library, generation policy (A.5), the pipeline (A.3) and A.6/A.7 security were tracked nowhere |
| 2 — AI expansion | tracked nowhere. Carries the SSRF + prompt-injection surface, and there is no VPC, so all of it is code |
| 3/4 — listicle + cart | ✅ shipped, see "Listicle L2" below. Nothing said these were this plan's phases |
| 5 — tax | only the §D.4 "not our job" half (Stripe Tax monitoring). **§D.2 "reserve tax fields NOW" never happened** — no `tax_amount` anywhere, and orders are the one document with no schema at all |
| 6+ | deferred by design, correctly absent |

**Measured 2026-09-27 (~$0.02 of real Bedrock calls, `us-west-2`) — the central bet holds.** Four
Claude models emitted schema-valid JSON that rendered through the real `runtime/html.py` **first try,
zero repair rounds**, against production section shapes. Full numbers and all eight findings in the
plan's §A.7. The ones that change what gets built:

- **The guardrail named the wrong risk.** Told not to invent reviews, the models complied. What they
  invented was **commercial terms** — two of four volunteered "no lock-in, no fees" — and, on the
  cheapest model, **dosing and efficacy claims** ("5g per gummy" from a given "5g per serving").
  §A.7 is now a resolver-owned field floor absent from the generation schema. **FAQ is the highest-risk
  surface**, because "can I cancel anytime?" invites a policy statement.
- **The cheap model is the dangerous one.** Haiku 4.5 was 4x cheaper and did all the factual drifting.
  "Use a cheap model for page-gen to save COGS" is closed.
- **`Page.schema.json` is not a sufficient AI contract** — `sections[]` is `additionalProperties: true`
  needing only `id`+`type`, so unrenderable output validates. The generation schema must derive from
  the section catalog, stricter, with a test locking them equivalent.
- **`list-foundation-models` lists models the account cannot call.** Every GPT-5.x/6 and Claude 5.x is
  `AccessDeniedException` while showing `ACTIVE` with a live profile. So connect/verify must *invoke*.
- **The one entitled OpenAI model fails the contract** (`gpt-oss-120b`: array-wrapped, then malformed
  JSON). Provider-agnosticism is **unproven** until a frontier OpenAI model is enabled — console action
  pending with the author.
- **Rates are not machine-readable.** All 1052 `us-west-2` Bedrock price records carry zero
  current-generation models. Cost table is hand-maintained config — same trap as the stale
  `global_billing_config.json` fee table.

**Billing, revised (§A.1):** two paths behind one `provider` setting — `byok` (tenant's key, tenant's
bill, every plan incl. free, so the acquisition feature stays in the free tier) and `bedrock` (platform's
bill, plan-gated). Bedrock reverses who pays, so **the bundled allowance must be countable and the
per-tenant cap ships in the first commit** — no usage metering exists anywhere in this repo today, and
it is the same counter as A.6's abuse cap. At ~$0.046/generation (Sonnet 4.6, tripled for a full page),
**50 generations/month is ~12% of a $19 subscription**; 200/month is 49%.

**ENTITLEMENT + COST MODEL DECIDED 2026-09-29** (plan §A.8/§A.9, with the author). Three gates, deliberately
not one number: **capability** (`ai_builder`, absent from the free tier, present on trial/paid, plus a carve-out
for verified BYOK because withholding it would stop someone spending their own money), **quota** (trial = **3
generations LIFETIME** under period key `"trial"`; paid = 50/calendar month; BYOK = safety ceiling only), and a
**platform budget** ceiling that is identity-independent and skipped for BYOK.

Three findings that shaped it. The calendar counter does not do what a "hard limit" implies — a trial starting
25 September spans two periods and hands out the allowance twice. The free tier's `basic: 5` must be **deleted**
rather than zeroed, and the `FALLBACK_PLAN` grant-on-unreadable-plan has to become a retryable third state.
And **there is a live race**: `ai_generate.py:140-150` reads `used`, decides, then consumes and throws away the
returned total, so two concurrent requests both pass at `used=2, allowance=3` — while the comment above it
claims they cannot. `consume()` already returns the new total for exactly this reason. **Fix that first; it is
small and independent of everything else here.**

**Gate 1 is advisory until the authorizer ships** — `tenant_id` still comes from the request, so a free tenant
can claim to be a trial tenant. That makes the platform budget the only real protection today, and it is
another reason the API-auth Phase 2 above matters.

**LEDGER BUILT 2026-09-29** (`ai_generation_events`, undeployed): a third AI record type, because three
lifecycles were hiding inside "AI usage" — quota state expires with its period, job state expires in 7 days,
and the permanent record of what was charged and authorized must not expire at all. The second reason only
surfaced while building it: the brief snapshot decided in AI_PAGE_BRIEF v2 was going onto the JOB, so the
evidence of what the model was licensed to assert would have been gone in a week. `generation_id` correlates
all three. The rule, which generalises beyond AI: **if deleting a record would lose evidence of what Junior Bay
charged, generated, or authorized, it does not belong in an expiring operational table.**

**Cost accounting (§A.9):** AI inference is exact and real-time and accumulates on the existing `ai_usage` row
as integer `cost_micros` — no new table. Infrastructure per tenant is an *allocation*, not a measurement. The
real AWS bill lags a day and is account-level only, so it is a reconciliation anchor rather than a display,
the same estimate-then-true-up shape already used for Stripe fees. Two traps carried: the rate table is
hand-maintained (needs a `rates_verified_at` shown next to every figure), and the 90-day TTL on usage rows
**deletes cost history** — roll up to a durable summary before the first row expires, because afterwards it is
simply gone. Admin surface: `plans/ADMIN_SITE.md` §5.

**FORK BUILT 2026-09-29 (dev+prod undeployed).** Backend: `POST /ai/generate` takes a `product_id` and the
brief is PROJECTED from the product + tenant config + `Product.ai_context` (`domain/product_brief.py`).
Frontend: `BuildWithAi.vue` asks two required fields with five optional ones, reachable at the end of the
product wizard and from any product row; the standalone `AiPageWizard.vue` and its menu entry are GONE.
**Remaining cleanup:** `ai_provision.product_document` is unreachable from the UI but still reachable via a
brief-only API call — deleting it needs `product_id` made mandatory plus ~8 test rewrites, sequenced after the
Oct 1 deadline rather than rushed.

**FLOW REWORKED 2026-09-29 (design only, nothing built).** `AiPageWizard.vue` shipped as a standalone
nine-step wizard and the author's verdict was that it **duplicates the product wizard** — measured, it re-asks
kind, name, description, category and price, and asks for guarantee/terms that `ai_floor.py` already says must
come from the tenant's `refund_policy`. `plans/AI_PAGE_BRIEF.md` is now **v2**: the wizard becomes a FORK off
the product wizard, offered both at the end of it and as an action on any existing product. Three decisions
taken with the author:

- **The AI flow never creates a Product** — it always starts from one. `domain/ai_provision.py`'s product half
  becomes unreachable and should be deleted rather than left as a second way to create catalogue rows; its
  Offer half stays, since the product wizard does not create Offers.
- **The brief is PROJECTED at generate time** from Product + config + one step, and **snapshotted onto the
  job**. Projection so a fixed refund policy propagates on the next generation; the snapshot so there is an
  immutable record of what the AI was licensed to assert, which is what the floor was checked against.
- **One step, two required fields** (`audience`, `facts[]`) with evidence/certifications/tone/must_say/
  must_not_say optional and labelled with what each unlocks.

Also clarified: v1's "create everything as draft" meant **landing pages**, not the catalogue — and that is the
only reading the schemas permit, since `Product.status` is `["active","archived"]` with no draft.

**Deferred with the research done** (plan §A.1): **Anthropic Workload Identity Federation** as a third,
platform-paid provider — no stored secret, short-lived IAM-anchored tokens, and it bypasses Bedrock
entitlement entirely. Parked because it is a PLATFORM credential and cannot serve BYOK. Parked with it:
the measured tolerance of one shared AI credential across tenants — throughput is a non-issue (~500
generations/min at the entry tier) but the **monthly spend cap is a shared outage** (~$500 at Start,
~530 premium tenants' worth; reaching it pauses everyone until the 1st with no `retry-after`).
Anthropic has no per-tenant limits, so our own quota is the only thing between one tenant and everyone
else. **One known gap to fix before any platform path ships:** `ai_byok.py` maps a spend-cap 429 to
"busy, try again shortly" when the truth is "exhausted until the 1st".

**Slice order** (Phase 1 is five slices, not one): (1) adapter + provider config + verify-by-invoking —
self-contained, and the gate on P4.1, the ad-copy generator and page-gen at once; (2) resolvers +
the §A.7 floor, deterministic, zero API calls; (3) manual brief → deterministic Product+Offer;
(4) Page JSON + validate/repair → draft; (5) job polling + builder hand-off. URL ingestion stays in
Phase 2 where the plan put it.

**Ready to build against:** `KmsSecretCipher` + `stripe_keys.py` (the BYOK pattern), `stripe_client.py`
(raw-urllib, no deps — and Bedrock needs none since boto3 ships in the runtime, so
`src/requirements.txt` stays empty), `semantic_schema.py`'s `check_schema` (the repair loop's validator,
built for exactly this), the three `rate(15 minutes)` sweeps (the async pattern — no Step Functions
exist, and the plan permits a worker Lambda for the MVP), the A/B engine (A.5 policy tests),
`composition_rules.json` (the section catalog), `TenantProfile.brand`, and `POST /upload/from-url` in
`image-processing` (A.3 step 5 needs a proxy route, not new infra). 213 of 500 CFN resources used.
**Verify before committing:** that the python3.12 runtime's *bundled* boto3 is new enough for
`converse` — if not, vendoring boto3 is the ~24MB/6.5s cold-start problem `requirements.txt` exists to
prevent. **Design in from commit one:** prompt caching (1024-token min, 1h TTL) — the system prompt is
byte-identical across generations and grows with the catalog, making it a bigger COGS lever than model
choice.


### ⭐ SaaS billing paywall + trial-first onboarding — SHIPPED PROD 2026-08-03
- **Shipped:** table-driven `PlatformPlansTable` (Bay Pass $9.58/mo, editable) + repo/cached loader; subscribe via
  Stripe Checkout(subscription) + Billing Portal; SEPARATE platform-billing webhook (`/webhook/platform-billing`,
  own signing secret kind=`platform_billing`) driving `billing_status`; EXEMPT flag + config bypass list; special-link
  promotions (trial override + Stripe discount); **plan entitlements** (per-feature on/off, denormalized onto the
  tenant, backend-gated at all 10 feature chokepoints + disable-menu UI); **trial-first onboarding** (14-day
  full-access platform trial stamped at registration, `TrialPeriodDays` env-configurable dev=1/prod=14, hard wall at
  expiry via `trial_expired` + guard backstop); Billing screen + trial banner; auth "Start your free trial" reframe.
  Full design in `plans/SAAS_BILLING_PAYWALL.md`. Deployed dev+prod, `main` consolidated, 1406 tests.
- **Follow-ups (non-blocking):** reload Billing on Checkout success-return; per-use promo `max_redemptions` counting;
  custom-domain takedown-on-suspension sweep; "trial ending/ended" emails (scheduled sweep); resync existing
  subscribers on a plan-entitlements edit; admin plan-CRUD screen (P3, MVP = hand-edit the table); price-migration
  batch tool (P4).

### ⭐ Pricing pivot — free-forever + transaction-fee model — FULLY SHIPPED PROD 2026-08-27
- **Direction:** move from the shipped **hard-wall-at-trial-expiry** to a **free-forever** model. Basic is always free
  and never shuts a store down or blocks a sale — the tenant just pays the basic transaction fee. The 14-day trial
  grants **premium** features (booking, GMB, AI, shipping, A/B); at expiry those features gate off (existing
  entitlement chokepoints) but **pages/checkout keep serving at the basic fee**. Premium (~$19/mo target) unlocks
  those features **and** drops the transaction fee (~2%). Strategy = Beacons' free-forever acquisition + Shopify's
  fee-graduation + a Stan-style trial that **downgrades gracefully** instead of locking out — you never lose the
  tenant and keep earning the fee forever.
- **(a) Paywall change — SHIPPED DEV+PROD 2026-08-27:** hard wall replaced with the free-forever downgrade
  (entitlements floor `landing_pages+sites+collections`; BLOCKED statuses = suspended only; free-plan banner).
  Shipped alongside: **Premium $19 plan cutover** (docs/PLATFORM_PLANS.md), **tier_id sync** (subscribe→plan
  fee_tier, deleted→basic), **server-authoritative fee tier** in /prices/calculate (+ TenantProfiles IAM grant,
  tier-aware price-form preview), **webhook ordering guard** (last_billing_event_at; fixes incomplete-after-paid
  past_due), honest past_due presentation, and **in-app Cancel/Resume subscription** (cancel_at_period_end; the
  Stripe portal demoted to a muted card/invoices link + past_due-only button). Full upgrade→cancel→resume loop
  verified on sandbox (tenant 08f12390); prod verified via routes/calc/bundle checks.
- **(b) Fee table — SHIPPED DEV+PROD 2026-08-26** (`fees.py` defaults + both S3 `global_billing_config.json`
  objects + dashboard preview rates; new `service` fee class live; verified via `/prices/calculate` on
  dev.juniorbay.com AND prod.juniorbay.com — 5/6/7 free, 2% pro, 0% pro tips; 1420 tests green):

  | fee class | Free | Premium ($19/mo) |
  |---|---:|---:|
  | physical | **5%** | **2%** |
  | service *(new class)* | **6%** | **2%** |
  | digital | **7%** | **2%** |
  | tip_jar | **5%** | **0%** ("keep 100% of tips") |

  Ladder tracks margin (physical thinnest → lowest). Digital 7% **undercuts Beacons 9% / Gumroad 10%** — launch
  positioning. Crossovers (GMV where premium wins): digital ~$380/mo, service ~$475, physical ~$630. **Ratchet
  accepted:** fees can be *lowered* later (a gift) but never raised (scandal + baked net-guaranteed prices erode) —
  7% digital is the forever-ceiling, chosen deliberately (merchant's-eye: 7%+Stripe ≈ a bearable ~10% all-in).
  **Tier-key mapping:** Free=`basic`, Premium=`pro`; `standard` stays as a dormant legacy key (zero migration).
  **Code change (small):** `fee_class_for()` currently routes `service`→`digital` (deliberate, PRD STORY-4.1) —
  add a real `"service"` class + table entries + fallback for configs lacking the key.
- **(b2) Fee-split preset — SHIPPED DEV+PROD 2026-08-26** (generalized `calculate_price` around
  `MERCHANT_FEE_SHARES`; schema + service validation; third radio in shared PricingCard + preview; verified live
  both envs: digital $100→buyer $105.37/merchant $94.63, physical $100→$104.27/$95.73; 1423 tests): a THIRD
  fee-handling option, **"Split 50/50"**, on the price
  form's Fee handling radio group (Products → Pricing, between "Standard fees deducted" and "Net-guaranteed fees
  added on top"). Merchant and buyer share the fees: generalized gross-up
  `unit = (keyed + (1−s)·fixed) / (1 − (1−s)·rate)` where `s` = merchant's absorption share (standard s=1,
  net_guaranteed s=0, split s=0.5) — the existing `calculate_price` loop generalizes with one parameter. Worked
  example (digital free tier, $100 keyed): standard $100/$89.80, **split $105.36/$94.63**, net-guar $111.43/$100 —
  split lands the buyer markup at ~5.4% (surcharge-tolerance territory) while halving the merchant's fee hit; the
  **killer preset for thin-margin physical sellers**. **Presets only, NO slider** (store a numeric absorption share
  internally — 100/50/0 — for future flexibility; UI exposes exactly three radio choices). Plain-language labels:
  "I cover the fees / Split 50/50 / My buyers cover the fees," live buyer-price preview per option. Downgrade
  behavior identical to net_guaranteed (baked buyer price holds; merchant's realized net dips until re-price).
- **Already true in code (no work needed):** price is **baked at setup** (`prices.py` net-guaranteed gross-up →
  `Product.unit_amount`) while the **fee is computed live at checkout** from the tenant's current `tier_id`
  (`fees.py build_fee_context`). So upgrade/downgrade already "just work": buyer price stays stable; on **upgrade** the
  tenant keeps the ~8% windfall (their price was grossed for the old high fee). **No re-price prompt — deliberately
  not building it:** a tenant who wants a different price adds another `Product.prices[]` entry + flips
  `default_price_id` (self-serve in the UI today).
- **Wiring:** premium subscription (`billing_status` / `PlatformPlansTable`) → `tier_id` → live fee + entitlements
  (the subscription rail already ships; reuse it). Prereq for the homepage "always free" reword (Production setup).
- **(c) Feature packaging — FIXED vs METERED (deep-dive TBD):** the purpose of premium/value-add is to **mitigate
  metered COGS**, so split features by *cost-to-us*, not one-by-one:
  - *Free forever:* the core earning loop — landing pages, checkout, digital delivery, basic products, flat-rate
    shipping (never gate a sale).
  - *Premium (bundled, ~$19 + ~2% fee):* all **zero-marginal-cost** features — GMB, integrations (Zapier/HubSpot),
    A/B, booking, carrier-calculated shipping/labels. Already gateable by flipping each plan's **entitlements map**
    (`entitlements.py` / `PlatformPlansTable`) — minimal build. Resist Shopify-style à la carte add-ons for these
    (decision fatigue for a creator audience; the transaction fee already captures success-based upside).
  - *Metered (real per-use COGS — needs a usage-billing rail that is NOT built):* **AI generation, SMS, maybe email.**
    Flat-rating these is a margin sink; if offered in-house, price as an included monthly allowance + overage, or a
    metered add-on.
  - **⭐ V1 likely decision:** **side-step in-house metered features** and offer **simple integrations** instead
    (bring-your-own AI / email / SMS) so there is **no metered COGS to recover** and no usage rail to build
    (reportedly how Stan works today). Revisit in-house metered offerings only when demand/margin justifies the rail.
- **Code facts (verified 2026-08-26):** fee is config-driven (no hardcoded % at charge sites); plans + per-feature
  entitlements are **table-driven** (edits take effect within a cache TTL, no deploy). **Caveats:** Stripe Prices are
  **immutable** — editing a plan's dollar amount re-prices only NEW subscribers; existing ones need a new Price +
  migration (deferred tool). The subscription is a **single line item** today (no multi-item/add-on billing), and
  there is **no metered/usage rail** yet (same gap the Identity gate flagged).

### ⭐⭐ HIGH — Digital Marketplace (starter inventory + provisioning engine) — plan 2026-08-28, not built
- **What:** a curated, **first-party** catalog of ready-to-sell digital assets. A tenant buys one and Junior Bay
  provisions the whole business in one click — license + product + offer + draft landing page. Solves the
  **empty-catalog cold start**; monetized not by the item margin but by the **GMV it creates** (the free-forever
  transaction fee). Full design: **`plans/DIGITAL_MARKETPLACE.md`**.
- **Keystone decision — FIRST-PARTY CONTENT ONLY in v1:** a `SourceContractSha256` proves a supplier's contract
  wasn't altered, **not that they ever held the rights**. A "Verified by Junior Bay" badge over third-party
  content makes *us* the target of any claim. Owning the content removes supplier warranties, indemnification,
  DMCA cascades, and revocation-across-live-stores entirely. Third-party supply is deferred and needs its own design.
- **Never say "PLR" customer-facing** — "starter inventory" / "done-for-you products". The rights schema stays.
- **The durable primitive is the PROVISIONING ENGINE**, not the catalog (pluggable supply source).
- **Architecture caveats:** source proposal assumed single-table DynamoDB + TypeScript; this repo is **Python 3.12,
  table-per-entity**. Also **DynamoDB transactions don't span tables**, so provisioning is an **idempotent,
  resumable state machine** (+ stuck-license sweep), NOT `TransactWriteItems`. Provisioned Product/Offer/Page must
  be ordinary tenant entities (reuse existing repos/validators/screens).
- **Money flow:** platform is the seller → rides the **existing platform-billing rail** (as Premium), not Connect.

### ⭐⭐ HIGH — Site is the business identity (emails sign with the wrong business) — plan 2026-11-03, not built
- **The bug, reported from a real email:** a review invite signed **"Poliaxis Nutrition"** for an offer whose
  Site is **Quill**. `handlers/review_invites.py` does `identity.get("business_name") or org.get("name")` —
  the USER PROFILE wins over `Site.organization` — and `_tenant_organization` takes the **first Site with an
  organization** (its own docstring says "multi-Site precision is a future refinement").
- **This reverses the 2026-09-23 sender consolidation, deliberately.** `domain/business_email.py` centralised
  identity so a shop could not appear as two businesses across two emails. That goal STAYS; what changes is
  the scope of "one" — per **Site**, not per tenant. Author direction 2026-11-03: each Site is its own
  business with its own NAP and email; every landing page under it inherits that.
- **Blocker (plans/SITE_AS_BUSINESS_IDENTITY.md §3.3): `Site.organization.email` is NOT verified.** The
  tenant business email is gated behind a code/TTL/attempt flow because "SES will not check whether the
  reply-to belongs to the tenant". Using the Site's free-text address as Reply-To re-opens that hole.
  Three options; recommendation is **Site name + tenant's verified Reply-To** until per-Site verification
  is worth building.
- **Other gaps:** `Page` has no `site_id` (link runs Site→pages only); orders DO carry `page_id` but **no
  emitter reads it** (receipts, cart_recovery, reminders, invoices, purchase_manage, notifications_content);
  and some sends have **no Site at all** (manual invoices, platform notices), so the tenant fields cannot
  simply be deleted — they become a declared fallback.
- Full plan + phasing + 4 open decisions: **`plans/SITE_AS_BUSINESS_IDENTITY.md`**.

### ⭐⭐ HIGH — Attention Primitive (offer → campaign → attribution) — plan 2026-08-28; **A0+A2 SHIPPED, A1 domain built**
- **STATUS 2026-11-01.** **A0 shipped** (`facts.positioning` on the semantic model + the enrich operation +
  the "Understanding" button). **A2 shipped dev+prod** (`?src=` first-touch capture, per-source arrivals and
  GMV, the Traffic sources panel and its link builder). **A1's read surface is built in `../sam/attention`**
  — its own private GitHub repo and its own SAM stack: five pillars, per-channel hooks, AttentionContext +
  a per-offer cache, the entitlement gate, `GET /health|/me/context|/me/briefs`, `template.yaml` and a
  deploy script. 133 tests. Still open in A1: the generation call over the BYO-key adapter and a dashboard
  surface (today the API answers only to `curl` with an id_token). See `ATTENTION_PRIMITIVE.md` §10a.
- **A1 COMPLETE, dev 2026-11-02.** Attention panel in the offer modal (angles + per-channel hooks +
  copy-all), and `operation: "generate_copy"` on `/ai/generate` writes the finished post. Generation runs
  in stripe-link, NOT in attention: that function owns the provider adapter, the BYOK config and the usage
  counter. Spends the PAGE counter like enrichment does. Prod needs one non-code write:
  `environments.{dev,prod}.attention_api_base` in the prod `app_config` document (the panel is gated on
  it, so prod shows nothing until then).
- **A3 + A4 SHIPPED dev 2026-11-02.** Campaign engine (`attention-campaigns`/`attention-posts`, mode in
  both sort keys, `due_at` zero-padded in the posts key so the calendar and A5's sweep are each ONE range
  query) + the dated calendar in the offer modal with skip/restore, ±1d/±1w, clipboard and CSV export.
  Planning is free and deterministic; only writing a post's copy is metered. Drag-and-drop DEFERRED.
- **A5 and A6 are BLOCKED on things that are not code.** A5 needs §11's paid one-week vendor spike (a real
  IG account, publish a carousel + a video, revoke a token mid-queue) plus an Outstand/Ayrshare account —
  the plan's own words: "vendor claims are unverified marketing until this passes". A6 needs Meta/TikTok/
  YouTube app review, §6.2's "weeks-to-months", and only makes sense after A5 has connected tenants.
- ⚠️ **A5 has a THIRD-PARTY VETO on it (author, 2026-11-03, plans/ATTENTION_PRIMITIVE.md §6.2a).** Outstand
  permits **resale only with their WRITTEN PERMISSION**, requested and **not yet granted**, and the $19 plan
  is **developer access only** — so §6.2's "first ~50 tenants inside the $19 base" is probably priced off
  the wrong tier and the "<1% of a $69 tier" conclusion is unsupported until the reply names the resale
  tier. **This re-orders §11: get the permission first, spike second** — paying to test a vendor who may
  not permit resale buys an answer the reply gives free. If they refuse, the options are Ayrshare (same
  unknowns, its own resale clause), own app reviews (weeks-to-months, which §6.2 says the author is not
  positioned to do), or **ship A4 only** — a dated plan plus CSV export, already built and already working.
  The §6.1 adapter contract is unaffected; that is what it was insurance for.
- ⚠️ **PRE-EXISTING BYOK GAP found 2026-11-02, not fixed:** nothing in the generation path decrypts
  `ai_provider_config.api_key_ref`. The page, enrich and copy operations all pass no `api_key`, so a BYOK
  tenant admitted by `can_use_ai_builder` reaches `_byok_loop` with an EMPTY key. Everything runs on
  platform Bedrock today. Fix is one resolver all three call — deliberately not papered over with a fourth
  private decrypt.
- **`attention` is now a CAPABILITY, and the FIRST member of `BETA_CAPABILITIES`** (`domain/entitlements.py`).
  That keeps an unreleased, unpriced feature off every comped account and every live trial — the one thing a
  beta must not do. The ways in today are a `beta: ["attention"]` grant on the tenant profile or a plan that
  sells it. **Graduating it means deleting it from `BETA_CAPABILITIES` AND from `BETA_ONLY` in
  `../sam/attention/src/attention/entitlement.py`**, which mirrors the rule across the stack boundary.
  Consequence worth knowing: "everything" (exempt / live trial) is `GENERAL_CAPABILITIES`, not
  `CAPABILITIES` — three tests asserted the latter and only passed because the beta set had been empty.
- **NEW 2026-09-02 — §4a, the OWNED channel.** Every channel in the plan is RENTED (IG/TikTok/YT decide who
  sees a post); the tenant's published page is the one surface they own, and it carries no attention surface
  today. **Attention Block** is the primitive, **Page Ribbon** its first presentation (image · eyebrow ·
  headline · copy · CTA, mid-scroll).
- Ten of the twelve uses the author listed are STATIC; only the cart-threshold and live-count ones need
  per-visitor state. Published pages are static S3 artifacts rendered once at publish time, so those need
  client-side hydration — a separate phase, not part of the element.
- A-P1 is buildable now and is a normal element build (~26 refs in html.py, ~11 in LandingPages.vue by the
  FAQ yardstick). Capped at two per page: three ribbons become wallpaper, which destroys the only property
  that makes it work.
- **What:** derive a multi-platform social campaign **from the offer itself**, schedule it, publish it, and
  attribute real GMV back to each post and pillar. Solves the second cold start — **"nobody visits my store"** —
  and is the most differentiating item on the roadmap. Full design: **`plans/ATTENTION_PRIMITIVE.md`**.
- **Architecturally it's the sibling of ConversionContext:** `AttentionContext` is a **consumer of
  `OfferSemanticModel`** (`plans/OFFER_SEMANTIC_ANALYZER.md`, design-locked, **prerequisite**) — not a second
  semantic extraction. The analyzer already names Meta/TikTok listings among its intended consumers.
- **COGS is largely solved already:** `AI_AND_COMMERCE_ARCHITECTURE.md` §A.1 locks **BYO AI key ("cost is the
  tenant's")** + §A.2's provider adapter — so text generation costs the platform **nothing** and this does NOT
  reverse the "integrations, not in-house metered features" decision. **Only AI video** is a real platform cost →
  ration it, meter it, show remaining credits.
- **Trial:** keep the shipped homepage promise ("Full access for 14 days — free") by capping **usage**, not
  features — e.g. a 7-day sample campaign, one video. Never feature-gate it out of the trial.
- **Publishing:** vendor-agnostic adapter; aggregator first because **platform app review is the real blocker**
  (weeks–months). Candidate **Outstand.so** (unverified: $19/mo base incl. 3,000 posts, unlimited profiles →
  first ~50 tenants inside the base). **Managed Keys → BYOK forces tenant re-authorization** (OAuth tokens are
  bound to the issuing app) → launch on Managed Keys, run app reviews in parallel, **migrate while the tenant
  count is small**. Treat reconnection as a first-class state (queue posts, banner, auto-resume).
- **Scheduling:** reuse the existing `rate(15 minutes)` sweep pattern (3 already exist), NOT per-post EventBridge.
- **Ship attribution EARLY** (before autopilot generation) — it makes hand-posted content measurable, is cheap,
  and produces the data that makes generation smart.
- **Tier:** extra-premium ~$69/mo, modeled as a **higher plan tier** (billing is single-line-item today).
- **Verify before building A5:** paid one-week vendor spike incl. deliberately revoking a token mid-queue.

### ⭐ HIGH — Per-Site statement descriptor (dynamic descriptor suffix) — noted 2026-08-28, not built
- **What:** let each **Site** carry an optional `statement_descriptor_suffix` so charges from different storefronts
  on ONE Stripe account read differently on the buyer's card statement (e.g. `KEITH HARRIS* CODERBAY` vs
  `KEITH HARRIS* JBSTORE`). Most tenants are sole proprietors with one Stripe account and (soon) several
  brands/Sites — this is how those businesses *appear* separate without separate legal entities.
- **How Stripe does it:** the account's descriptor is NOT fixed for life. Card charges support a **dynamic
  suffix**: `payment_intent_data[statement_descriptor_suffix]` on Checkout Sessions / `statement_descriptor_suffix`
  on PaymentIntents. Stripe renders `<account shortened descriptor prefix>* <suffix>`, **22 chars total**, so the
  allowed suffix length = 22 − len(prefix) − 2. The prefix comes from the connected account's
  `settings.payments.statement_descriptor_prefix` (readable by the platform) — **if the tenant hasn't set a
  shortened descriptor in Stripe, the suffix is ignored**, so the UI must read the prefix, show the remaining
  budget, and prompt the tenant to set a prefix in Stripe when missing. Allowed chars: letters/digits/spaces,
  no `< > \ ' " *`; must contain a letter. Subscriptions (recurring Checkout) don't take the suffix on the
  session — set it on the subscription's invoices (`subscription_data` / invoice settings) or accept the account
  default for recurring.
- **Where:** `Site.schema.json` (+ Sites screen field with live "reads as: PREFIX* SUFFIX" preview + length
  budget); apply in every charge path — `checkout.py`, `cart_checkout.py`, `upsell.py` (PaymentIntent), `booking.py`,
  `invoices.py` — resolved from the page's Site (fallback: none → account default). Validate server-side with the
  live prefix length.
- **Why high:** the single real seam in "one Stripe account, several brands" — the author (tenant #1) will run
  a digital store + coderbay.net services on one account and needs buyers to recognize each charge.

### "Sabbath mode" — optional weekly store closure (noted 2026-08-27, not built)
- **What:** an opt-in toggle (OFF by default) letting a tenant close their store for the Sabbath. When enabled:
  - The closure window runs from **Friday sundown − buffer** to **Saturday sundown + buffer** (the full Sabbath
    plus the buffer at each end), sundown computed for the tenant's **local location/timezone** (varies daily).
    **CONFIRMED by the author 2026-08-27.** The resume message shows the **Saturday** date + end time.
  - **Two INDEPENDENT buffers (author, 2026-08-28):** *before Friday sundown* and *after Saturday sundown*, each
    tenant-adjustable **0–60 min** — do NOT assume they match. Jewish practice commonly uses **~18 min before**
    (candle-lighting) and **~40 min after** (nightfall; some customs go to ~50), so those are the natural
    defaults — *pin the shipped defaults at build time* (18/40 common practice vs 60/60 maximum). **Zero on both =
    the checkout closes exactly at Friday sundown and reopens exactly at Saturday sundown.** (The Sabbath itself
    is ~24h sundown-to-sundown, so 60/60 spans ~26h — the earlier "25-hour" figure was a slip.)
  - **Polar edge case (author, 2026-08-27):** in far-northern/southern locations (Alaska, northern Norway/Russia,
    etc.) the sun may not set — or rise — for weeks. When the solar algorithm yields no sundown for the date, the
    tenant supplies an **arbitrary manual window** instead: a start day/time + duration of **no less than 24 hours
    and no more than 25 hours** (validated). Detect automatically (e.g. `astral` raises when there is no sunset)
    and prompt for / fall back to the manual window; optionally let any tenant use the manual window as an
    override.
  - **Artwork already exists (found 2026-09-07).** `s3://www.juniorbay.net/images/frontpage/sabbath/` holds
    **16 curated Sabbath photos** (`1.jpg`…`16.jpg`), from a 2020 attempt at this same idea — the old
    homepage was to show them during Sabbath hours, and it died when the external sunset API it depended on
    went away. The Lambda and its stack are deleted; the images are deliberately kept. The closure page
    needs exactly one, so pick from there rather than sourcing new art.
  - **Do not reach for an external sunset service.** That dependency is precisely what killed the 2020
    version. Sundown is pure math from lat/long and date, which is why this plan already specifies a local
    solar algorithm (`astral`) — no availability risk, and the polar no-sundown case surfaces as an
    exception rather than a failed HTTP call.
  - During the window, checkout is **replaced by a branded closure page**: *"Happy Sabbath! This store is
    temporarily closed for business in observance of God's Holiday. We will resume business again on {date} at
    {end-of-Sabbath-mode time}."* — same design family as the existing "This store is temporarily offline"
    billing page (dark-blue card, JB wordmark, status chip, orange-accent headline, trust strip). Resume time
    rendered in the tenant's local time with zone abbreviation.
- **Design notes for the build:**
  - **Sundown math:** needs the tenant's coordinates + IANA timezone. Source: Business Address (Profile) geocoded
    - **SHIPPED dev 2026-11-05.** `organization.geo` had only two hand-typed number inputs, so every Site that
      had never been hand-edited reported "No location" to Sabbath mode while holding a complete postal address.
      `POST /geocode` (`domain/geocoding.py`, Nominatim, no key) backs a **Calculate from address** button in the
      Sites editor. Called by a person editing a Site, never at runtime -- sundown stays pure maths, so no store's
      closing time depends on a third party being up. Two attempts only: the address as typed, then the same
      query with `street` DROPPED (not cleaned -- "176 W 300 S" in St. George returns *Trailblazer Boulevard* in
      another postcode). `matched: address|area` and the matched place name are both shown, because a geocoder
      fails by answering confidently about somewhere else and only the tenant can see that.
    once, or explicit lat/long + timezone fields on the setting. Compute with a solar algorithm (e.g. the `astral`
    package or NOAA formula) — pure math, no external API, works offline in Lambda.
  - **Where to enforce:** at the **checkout/cart/booking/upsell handlers** (dynamic API — reliable), returning the
    closure page instead of a Stripe session; published landing pages are CloudFront-cached so don't rely on
    page-render gating (optionally add a small "closed for Sabbath" notice via the JS island). This is a
    TENANT-chosen gate, so it doesn't conflict with the free-forever "never block a sale" rule.
  - **Scope of the setting:** the UI lives in **User Preferences**, but the closure is a **store (tenant)** property —
    store it on the tenant profile/config, not per-user preferences, so every login sees the same state.
  - Future: additional holy days (Yom Kippur etc.) as a date list; a "closed now / reopens at" preview in the
    Preferences UI so the tenant can sanity-check their buffer.
- **STATUS: P1 SHIPPED dev 2026-11-05 — the maths, the setting, and the checkout gate.**
  - `domain/sabbath.py`: NOAA sundown in **pure stdlib**, not `astral`. `src/requirements.txt` is
    intentionally empty and a dep there is bundled into ~49 function packages; fifty lines of trigonometry
    is the cheaper side of that trade, and it honours the harder rule — no external sunset service, which
    is what killed the 2020 version.
  - Verified against real places and dates in both hemispheres (London 21:22 BST midsummer, Sydney 20:06
    AEDT in December and 16:54 in June, St George 20:58 / 17:21). Tromso returns None in June AND December
    but a real time at the equinox, so the polar case is seasonal rather than a refusal of high latitudes.
  - **The bug worth remembering:** the first version was twelve hours out, because J2000.0 is NOON and the
    Julian-day helper returns midnight. It produced sunrise times that looked plausible city by city. The
    equator-at-equinox case is in the suite specifically to catch it.
  - Two sundowns, never one plus 24h. The window looks BACK to the Friday on or before now, so a closure
    whose end spills past midnight still contains the small hours — the high-latitude case.
  - Setting on the TENANT (`profile.sabbath`), per this plan; coordinates per-SITE from
    `organization.geo`; timezone from `store_timezone.working_day`, Site before account.
  - **Fails OPEN at every missing input** — off by default, open with no coordinates, open at a pole with
    no manual window, open if the maths raises. Refusing a sale the tenant did not ask to refuse is worse
    than taking one during a window we could not compute.
  - Checkout refuses with **503 `store_closed_sabbath`** carrying `resume_at` + `timezone`. 503 not 403:
    this is temporary and the shopper should come back. It runs AFTER billing and suspension so a
    platform refusal is never masked by the friendlier message.
- **P2a SHIPPED dev 2026-11-05 — every place that takes money is gated identically.** `sabbath_gate.py`
  decides the status, the error code and the body shape once, so `checkout`, `cart_checkout`, `upsell` and
  `booking` cannot tell a shopper two different things. `booking` turned out to have had NEITHER platform
  gate (billing or suspension) — found while adding this one, fixed in the same pass.
- **P2b SHIPPED dev 2026-11-05 — the setting moved to `TenantConfig`, not the tenant profile.** The profile
  would have been free (every paying handler already holds it) but the billing webhook writes it as
  `tenant_repo.put({**tenant, **updates})`, a load-mutate-put: a tenant saving this in the ~100ms between
  that read and that write would have it silently reverted. `TenantConfig` has exactly one writer — the
  tenant. One keyed read against a Stripe round trip.
- **P2c SHIPPED dev 2026-11-05 — the Preferences UI, with the server-computed preview.**
  - A **separate `GET`/`PUT /sabbath`**, not a second writer of `PUT /config`. The Configuration screen
    saves that document WHOLE; a load-mutate-put from Preferences would restore its own stale copy of the
    refund policies and legal links over whatever Configuration had just saved, and would look like it had
    worked. `SimpleKeyRepository.set_attribute` writes one attribute and upserts, because the config table
    starts empty and a tenant with no document is the likeliest to be switching this on.
  - **The preview is not a decoration: without it the toggle lies.** Everything in `domain/sabbath` fails
    open, so an enabled setting on a Site with no `organization.geo` is a store that never closes, with no
    error and nothing to look at. The read answers per Site with the resolved window, and distinguishes
    *no coordinates* (add them in Sites) from *no sundown* (set a manual window) — two problems with two
    different fixes. `effective: false` beside an enabled setting is the sentence that breaks the silence.
  - `domain/sabbath.status()` and the gate share ONE resolution path (`_span`), so the preview cannot drift
    from what actually happens. The solar maths stays server-side; a JavaScript copy would be a second
    implementation of the one number this feature is about. `upcoming_span` is the preview's question only —
    the gate asks about now, or it would close the store on a Tuesday.
  - **The bug the tests caught:** `validate_manual_window` CLAMPS the duration, so normalizing before
    validating turned a tenant's "3 hours" into 24 and stored it as though they had asked — while
    `PUT /config` refuses the same input. Validate first, then normalize. Buffers still clamp (90 means
    "as much as you allow"); a 3-hour "Sabbath" is a different thing being configured, so it is refused.
  - The manual-window editor ships with it, opening on its own when a Site reports no sundown.
- **STILL TO BUILD (P3):** the branded closure page (artwork already exists at
  `s3://www.juniorbay.net/images/frontpage/sabbath/`, 16 photos — pick one, do not source new art); the
  optional JS-island notice on cached pages; **Sabbath has not shipped to PROD at all yet.**
- **Why deferred:** feature idea captured for prioritization; no code.

### Age / identity verification gate (Stripe Identity)
- **UNBLOCKED 2026-08-03** — the SaaS billing subscription rail it needed now ships in prod. Verification charging can
  ride the tenant subscription (metered
  SubscriptionItem or a "verified" tier), so build the paywall rail first.
- **What:** let tenants mark products/offers age- or identity-restricted; the buyer must pass a **Stripe Identity**
  check (gov-ID + selfie) before checkout; the platform bills the tenant per verification. Full design in
  **`plans/IDENTITY_VERIFICATION.md`**.
- **Key facts:** VerificationSession runs on the PLATFORM account (buyer verification, not Connect KYC); reading
  `dob` for age gating needs a **restricted API key**; cost $1.50/verification (doc+selfie), no monthly minimum.
- **Charging (primary open decision):** **no platform→tenant billing rail exists** (application_fee is a take-rate
  on the buyer's payment). Recommended Phase-1 MVP = flat verification fee (~$2.50-3.00) added to the *converting*
  order's application_fee (tenant nets it out; platform absorbs non-converting verifications via the markup;
  per-tenant daily cap). Phase-2 (deferred) = a real metered platform→tenant billing rail (reusable for other
  features).
- **Why deferred:** planned 2026-08-02, no code. Current tenants sell supplements (not gated) — hold the design,
  build when an age-restricted tenant onboards (or ship P1a free as a differentiator). Awaiting the charging-model
  decision.



### Editable funnel Page docs — the only open item from SALES_FUNNELS.md
- **What:** the funnel steps (`/upsell`, `/downsell`, `/thank-you`) render from ephemeral synthesized S3
  artifacts, not tenant-customizable **Page** docs. Make them editable Page docs (stripe-cart parity, plan
  §Auto-provisioning / P2); converges with the Upsell Phase 2 "scoped landing builder" idea.
- **Why deferred:** deliberate — the author chose reserved-slug routing over editable funnel pages.
- **Tackle alongside this task:** "Draggable upsell order" (below, Commerce) and the carousel "Default 'no image'
  placeholder" (below, Landing Pages / SEO) — kept as their own entries, but slated to be done during this work.
- **Everything else in `plans/SALES_FUNNELS.md` is DONE and live in PROD** (verified 2026-07-31 against the
  deployed Lambda code): P1 pre-purchase (reserved slugs + `/sale`//`/flash-sale` price mechanism + flash
  client-side time-states), P2 (order bumps via Stripe `optional_items`, post-purchase funnel engine,
  reserved-slug custom-domain serving), the re-publish-on-domain-verification remediation, and the 3 landing
  multi-product/cart bugs (all fixed + tested). **P3** (advanced branching `Funnel` doc, funnel builder UX,
  per-step analytics, AI copy) is intentional FUTURE scope tracked in the plan — not part of closing this task.

### ⭐ Platform-hostname Site serving (`*.jbay.uk`) — navigable free/test stores + env parity
- **What:** serve every Site on its free `{label}.jbay.uk` platform hostname in BOTH environments, so storefronts
  / offer pages / funnels / sale views are fully navigable (clean slugs) without a custom domain. Fixes the core
  sticking point that clean-slug nav only exists on a live custom domain (prod) — the reason a storefront can't
  be built/previewed in test and its cards die (`mart.automizepro.com` NXDOMAIN, 2026-07-30). "Go live" becomes
  "connect a custom domain" (the indexed upgrade); unlocks free-tier stores + a clean test→live promote flow.
- **Design greenlit 2026-07-30 → `plans/PLATFORM_HOSTNAME_SERVING.md`.** Key point: it REUSES the custom-domain
  resolver, route table, funnel/context slugs, SEO toggle, and re-publish — additive, not a rewrite; the ~1218
  tests fence the custom-domain behavior. Low infra: we own the jbay.uk zone and Universal SSL covers one-level
  `*.jbay.uk` (no per-tenant cert). Careful area = decoupling `home_url` (navigable chrome) from indexing
  (platform host stays `noindex`). Phases: P1 serve on platform host (index record + `*.jbay.uk` Worker route +
  home_url decouple + host-relative links + host-aware funnel redirects) → P2 Site-level copy test→live → P3
  free-tier surface + dashboard store URL.
- **Not built.** Next step is the scoping pass on the open decisions in the plan.

### Draggable upsell order (tenant-controlled funnel sequence)
- **What:** let the tenant choose the order in which upsells are presented, by dragging the accordion steps in
  the builder's **Post-Checkout Flow** panel. Today the order is implicit — whatever order the upsell-context
  opportunities happen to sit in on the offer.
- **Current behavior:** `post_purchase_plan` (`src/stripe_link/domain/funnels.py`) builds the upsell list from
  `funnel_context_items(offer, …, "upsell")`, which walks `opportunities_from_offer(offer)` in document order
  and `enumerate(…, start=1)` assigns the 1-based **`sequence`**. So the sequence follows the offer's
  `funnel.upsells` array order — there is no UI to reorder it.
- **Where to build:** the Post-Checkout Flow accordion lives in `LandingPages.vue` (the `funnelSteps` computed +
  `openFunnelStep`/`toggleFunnelStep`); add drag-to-reorder over the **upsell** steps only (not thank-you).
  **Key architectural note:** the order is a property of the **offer** (`offer.funnel.upsells`), not the page,
  so a reorder must persist to the **offer document** (Offers.vue / the offer save path), not `page.post_checkout`.
  The builder edits a page; it would need to write the reordered `funnel.upsells` back to the owning offer (or
  surface the reorder control on the offer editor and mirror it read-only in the builder).
- **Watch out:** `sequence` is the idempotency key `process_upsell` charges under (`handlers/upsell.py`), so
  renumbering is fine for new funnel runs but must not silently rebind an in-flight session's already-charged
  sequence. Downsells pair to upsells **by product_id** (not sequence), so they follow the reorder for free.
- **Why deferred:** enhancement only; the software-chosen order is correct, just not tenant-adjustable. Noted
  2026-07-29 at author request.

### Listicle L2 — server-side cart + multi-line checkout + recovery (Slices A–D SHIPPED)
- **Shipped dev+prod 2026-07-23**: server-backed cart (ad4e35a/d1c9718), multi-line Stripe checkout
  (c31d8b7), and abandoned-cart recovery via opaque-token identified links (7993aae/9c4739f/018ffb8).
  Full detail in `plans/LISTICLE_AND_CART.md`.
- **Still pending:**
  - **Service-line cart checkout.** `resolved_items_for_checkout` rejects service lines today (booking has its
    own pay-then-book/book-then-pay flow); mixing cart + booking fan-out is its own slice.
    - **(Very low priority) Service-listicle abandonment recovery.** Once service lines are cart-eligible,
      extend the recovery sweep to service listicles too.
  - **Tenant-wide email suppression.** Cart-recovery unsubscribe is per-cart today; a tenant-wide email
    opt-out list is a future refinement.
  - **Tenant outreach campaign tooling.** The `cart_token` primitive supports identified "Items just for you"
    links, but composing/bulk-sending them (recipient lists, templates) is a separate feature; not built.
  - **L3 order-model ripples** (per-line refunds/receipts/fees/downloads) — build only when L2 is proven.

### Transaction ledger — finish P&L, canonicalization, and reporting
- **Core shipped:** append-only `domain/ledger.py` (sale/refund/dispute entries + `summarize()` derived
  totals) + `LedgerTable` + `ledger_repository` + read-only `GET /ledger`; sale/refund entries recorded from
  the Stripe webhook. Full design + accurate build state in **`plans/TRANSACTION_LEDGER_STRIPE_LINK.md`**.
- **Still to build (in rough priority order):**
  - **COGS + shipping-cost entries** so `profit` is real (today only fees are netted) — needs product-cost +
    shipping-cost inputs at sale time.
  - **Make the ledger canonical:** demote order `amount_paid`/`amount_refunded` to a *derived cache* off the
    ledger (currently authored by overwrite, so they drift on missed/double webhooks) — the plan's core aim.
  - **Tax-liability-by-jurisdiction** reporting (group `tax` by `metadata.tax_jurisdiction`; feeds PRD Phase 8).
  - **Rollups**, **reversing-entry corrections**, **migration/backfill**, and a **dashboard reporting UI**
    (no ledger view exists in `dashboard`).
- **Why deferred:** the money-movement substrate works and orders report correctly today; this is the P&L /
  tax-reporting layer on top.

### ⭐⭐ HIGH — tenant suspension SHIPPED dev 2026-10-16; prod pending

plans/ADMIN_SITE.md §1c. The Admin Site can now list every tenant and shut one down: published pages come
off the air in seconds, checkout refuses on links already in the wild, the dashboard locks at sign-in and
refresh, and nothing can publish. Reversible — restore puts the pages back through the ordinary publish
path. Nothing of the tenant's is deleted.

`platform_status` is its own field, **not** `billing_status`, which is rewritten wholesale by
`platform_subscription_sync` and would lift a suspension on the tenant's next Stripe event.

**Left:**
1. **Prod.** Dev only so far.
2. **Custom domains keep resolving** to a platform that now 404s. Pulling the Cloudflare route on
   suspension is a slower, separate action.
3. **No notification to the tenant.** They discover it at sign-in, which names the reason. An email at
   suspension time is a legal statement and should be written as one, not invented in a handler.
4. **Resolving an abuse report** still has no screen — a suspension does not close the report that
   prompted it.

### ⭐ NEW — Higgsfield video generation: VENDOR CLEARED 2026-11-01, nothing built

plans/HIGGSFIELD_INTEGRATION.md (was VIRALSPY_INTEGRATION.md). A metered gateway in front of a third-party
generation API: check balance, debit, add the platform key, forward.

**THE VENDOR BLOCK IS GONE.** The predecessor died because `viralspy.ai` has no API and sells single-seat
accounts. Higgsfield is the opposite: a documented API, **"pay per generation, no subscriptions and no
seats"**, and a licence covering *"building applications for end users"* with End User defined as someone
using YOUR application. Multi-tenant is contemplated, not tolerated. **The gateway design applied
unchanged** — it was written against "a metered REST API behind a master key", not against a vendor.

**§11.5 IS THE BINDING CONSTRAINT, AND IT INVALIDATES THE ORIGINAL SKETCH.** No pass-through or service
bureau "without independent value added". "Check balance → debit → forward" is a billing wrapper around
someone else's endpoint; metering is not value. **So: generate from the OFFER, never a prompt box.** The
test for any tool added later — *could the tenant get this by signing up to Higgsfield directly?* If yes it
is relayed access; if no, because it needed their catalogue, brand and funnel, it is an application. Same
conclusion `plans/MCP_SERVER.md` reaches from the other direction.

**Still to confirm IN WRITING before building:** the current §11 and the content-licence clause. Secondary
coverage disagrees about whether the July 2026 update grants a broad perpetual licence over user inputs and
outputs — and we would be passing tenant product photography into it. Cheap to ask; the predecessor died at
exactly this step.

**Goes in `../sam/ai-image-generator`, not a third repo** — that sibling already does metered generation
against a platform key, with a quality ceiling as config, CDN URLs and takedown-with-purge. Video is
another generator in the same service. `stripe-link` keeps the quota rail (`ai_quota.entitlement_for` is
already parameterised by operation); video is `video#<period>` and the unit is **SECONDS**, because
Higgsfield bills video per second and a flat "20 videos" allowance is a bill nobody predicted.

**Capacity is a VARIABLE.** Concurrency is account-level and funding-tiered (2/10/20/40) on a **rolling
28-day window**, so a quiet month silently halves it, and excess may be REJECTED rather than queued. The
worker must discover capacity and back off on the retryable error, never assert it — this codebase's
signature failure is a constant that changed without telling anyone. Per-tenant cap of ~2 active jobs so
one tenant cannot take every platform slot.

**PRICING DECIDED 2026-11-01: video starts at the ATTENTION tier (~$69). There is NO standalone video rung** — a $39 creative tier was proposed and rejected, because selling generation without distribution is the weakest §11.5 position and the one that attracts generation-farming billed to us. Monthly allowance that EXPIRES. No rollover,
no per-generation pricing, no purchased tokens in Phase 1. Expiry because the choices are not equally
reversible — adding rollover later is a gift, removing it is a clawback — and because there is no usage
data yet. Accepted cost: a month-end rush against the concurrency ceiling, absorbed by the QUEUE rather
than by changing `ai_quota.period_key`, which chose calendar month deliberately for legibility. Revisit if
the ledger shows most tenants using under half their allowance (churn signal, not breakage); if rollover
ever lands, cap at one month and forfeit on downgrade.

**Free reuse:** the completion webhook is the shape `src/handlers/shipping_tracking.py` shipped 2026-11-01
— URL token compared constant-time, fails closed, OUR id in the vendor's metadata so we resolve by our
identifier, idempotent on replay, ordering guards. Lift it.

The original sketch's other gaps still stand: the debit and the upstream call are a distributed transaction
(debit first, refund on anything not 2xx, idempotent by request id); the cost table is DATA not code; and
the platform key spends OUR money, so the controls protect us rather than the tenant. **The cache lever is
gone** — a video bound to one tenant's offer is useless to anyone else, so margin has to come from an
honest allowance instead of a shared hit rate.

### ⭐⭐ HIGH — mode-decoupling sweep (2026-10-18): one fixed, one real leak found

**Delete Test Data — FIXED, shipped dev.** It was broken in both directions at once. It deleted too much:
document tables share one partition per tenant (`PK=TENANT#{id}`, mode only in the sort key) and it
deleted the partition — survivable while the action was dev-only, a live-data wipe the moment a tenant
can be in test mode on a backend holding their live documents. And it deleted too little, silently: money
tables key on `TENANT#{id}#{mode}` now, it queried `tenant_id`, DynamoDB refused, the broad `except`
swallowed it, and it reported 0. Now deletes only what PROVES it is test, refuses live mode outright, and
reports `kept_not_mode_scoped`. The button also stopped being offered on the prod backend, where the
function does not exist (`Condition: IsNonProd`).

**Checked and CORRECT** — these already resolve mode per request: A/B testing (`experiments_resolve` uses
the experiment's own stored mode for the artifact path), services + appointments (mode-scoped; scheduling
config deliberately is not), carts, invoices, pages, offers, products, coupons, sites. No handler builds a
mode-scoped repository without a mode — the repository refuses rather than tolerating it, and that guard
is doing its job.

**THE LEAK — CLOSED 2026-10-18 (dev).** Reviews are stamped with `stripe_mode` at submission, placed from
their `order_id` when they predate the stamp (no backfill: the id always said so), and filtered strictly
on a published page but leniently in the tenant's own list. `delete test data` can now identify them too.
The census's `KNOWN_GAP` is empty.

Original finding, kept because it is the clearest statement of why it mattered:

**reviews carry no mode at all.** `reviews_repository()` is not mode-scoped and review documents
have no `stripe_mode` — verified in prod and dev. Two consequences:

1. **A review written from a TEST purchase renders on the LIVE page and feeds its star rating.** The
   invite is mode-scoped (fixed 2026-09-23, because the sweep emails real customers) but the review it
   produces is not. A tenant testing their own checkout can put a review in front of real buyers.
2. **Delete Test Data cannot remove test reviews**, because nothing distinguishes them — they come back in
   `kept_not_mode_scoped`.

Fixing it means making reviews mode-scoped, which is a migration: existing review documents have no mode
and would need one backfilled (live is the safe assumption — they are already public). Not done, because
it is a data migration on the one entity whose integrity is a public claim, and it deserves its own slice.

**Judgement calls, not bugs:** leads are deliberately mode-agnostic CRM records ("a lead is a person, not
a transaction") — a test form submission does land in the real list; `refund_requests` are not mode-scoped
though the orders they reference are, so a test refund request would show on the live Refunds screen.
Both are defensible; both are worth a decision rather than a discovery.

### ⭐ WATCH — platform billing webhook: one endpoint per deployment, and it must stay that way

Checked 2026-10-18 during the mode sweep. `platform_billing_webhook` picks its signing secret from the
EVENT's livemode — the pattern that was WRONG for the Connect webhook and cost prod 0/36 of its own
events (plans/TODO.md, the duplicate-signer incident). It is correct here only because of configuration:
each deployment holds exactly one platform-billing secret, in its own mode —

    dev:  whsec_platform_billing_test   (no _live)
    prod: whsec_platform_billing_live   (no _test)

— whereas the Connect webhooks hold BOTH in each environment, which is what let an endpoint receive
events of the other mode.

**If a second mode's platform-billing endpoint is ever registered on the same URL**, this needs the
Connect webhook's fix: try the other mode's cached secret on `secret_mismatch` only, and log
`webhook_secret_cross_mode`. Until then the failure would be loud rather than silent — an unconfigured
mode returns 500, Stripe retries, and eventually disables the endpoint, which is how the October
incident was noticed.

Not fixed now, deliberately: the fallback cannot be exercised in this configuration, and an untested code
path on the money webhook is its own risk.

**Billing is otherwise clean.** The two axes are properly separate: PLATFORM billing mode (deploy
parameter / event livemode) chooses the plan rows and the platform Stripe account; the TENANT's Stripe
toggle never reaches it — neither billing handler calls `resolve_stripe_mode`, and the subscription sync
writes only to the tenant profile, which is not mode-scoped. A tenant flipping to test mode cannot change
whether they are subscribed. Prod has no subscribers yet (all three tenants `trial`); dev has two real
subscriptions, so the path has been exercised.

## Business Profile & Reviews

### Business Profile — GBP Phases 2 & 3 (Google Business Profile sync)
- **What:** P1 (canonical Business Profile identity + LocalBusiness derive + category→specific `@type`) is
  **shipped**. **P2** = Google Business Profile OAuth + two-way sync (pull NAP/hours/reviews, push updates);
  **P3** = AI-managed GBP. Design in **`plans/BUSINESS_PROFILE_AND_GBP.md`**.
- **Verified not built** — no GBP OAuth / My Business API code exists yet.
- **Why deferred:** P1 already covers the on-page identity + local-SEO need; live GBP sync is a separate
  external-integration effort (Google API access + app verification), similar in shape to the calendar OAuth
  path — best started when GBP management becomes a priority.

### ⭐ HIGH — reviews: the integrity work and the admin queue SHIPPED dev 2026-10-15; the tenant's report path is what remains

**Shipped:** submission requires the invite token and the tokenless form no longer renders; reviews publish
on submission; the harm filter holds objectively unpublishable content without ever reading the rating; the
author can withdraw from the same email; the dashboard lost Approve/Reject/Delete and gained the
verified-purchase badge. **And the admin queue now exists** — `../admin-site`, a sibling repo with its own
stack ([[ADMIN_SITE]] §1b), deployed to dev: the allow-list, the held-review queue, release, and removal
with a **server-supplied** reason code. Verified against live dev data, not only in tests. That closes
item 1 below and item 3: the reason list is in code with a test that `low_rating` is not in it, and the
screen renders what the API returns, so a reason cannot be added by editing the front end.

**What is left, in the order it matters:**

1. **`verified_purchase` on the PAGE and in the JSON-LD.** It is read in the dashboard now and nowhere
   else, and once every review is a verified purchase it is also the claim worth making to a reader.
2. **Resolving a report.** Rows stay `open` forever today; the admin can remove the review but cannot say
   "looked at it, nothing wrong". Needs its own small screen, and deliberately was not guessed at — the
   IAM grant is read-only so the gap cannot be closed by accident.
3. **The page-report queue** (§1's original purpose) is still unread by any screen, even though §1b's
   reports now sit in the same table next to them.
4. **The monitored address and a target response time.** The part no screen supplies, and the merchant is
   the one waiting now that they cannot take a review down themselves.
5. ~~**Prod.**~~ **SHIPPED PROD 2026-10-15** — 90 resource modifications, no adds, no removes, no
   replacements, no table or bucket touched. Verified live: the admin site serves the Reported view, the
   admin API reads `jb-abuse-reports-prod`, and `GET /reviews` offers the report reasons.

**The tenant report path SHIPPED dev 2026-10-15** and closed what used to be item 1: `POST /reviews` with
`action: "report"`, authenticated rather than the public `/report` the plan first suggested, because the
"is this a pattern?" count needs a verified reporter. Proved end to end on live dev — report filed, review
still `approved`, held queue still empty.

Original finding, kept because the reasoning is why the order above is the order:

### ⭐⭐ (original) anyone can post a review; the tenant decides which ones survive (found 2026-10-15)

Two halves of one problem, and neither is safe to fix alone. Design: **`plans/REVIEWS.md` "Review integrity"**
+ **`plans/ADMIN_SITE.md` §1b**.

**Half one — writing.** The public review form takes **anonymous submissions**. `GET /review` renders for
anyone with a `tenant_id` and `product_id`, and `submit_review` accepts a tokenless POST — `_consume_invite`
says so: *"an open/tokenless submission is fine — just not verified."* Both ids are **in the public HTML of
every published page** (`checkout-tenant-id`, `checkout-product-id`, emitted for the checkout script;
verified against a live page). There is **no rate limit** — a honeypot and nothing else. Today moderation is
the only thing between an anonymous POST and a merchant's live page.

**Half two — curating.** A tenant can approve the good reviews and reject the bad ones, which makes
`AggregateRating` a claim about a set they chose. `verified_purchase` is written at
`reviews_public.py:165` and read **nowhere**, so a tenant moderating cannot even tell a real buyer from a
stranger.

**The fix, in order — and the order matters:**

1. **Require the invite token to submit.** Single-use, already bound to `(order, product)`. Every review
   becomes a verified purchase by construction. Stop rendering the tokenless form, do not merely refuse it.
2. **Then remove the approval step.** Reviews publish on submission; the tenant cannot approve, reject or
   delete. Doing this *before* step 1 would turn the anonymous hole into an open publishing vector.
3. **Three removal paths**: an automated **harm** filter (phone numbers, emails, URLs, slurs — never
   sentiment, rating is not an input), **reviewer self-erasure** via a tokenized link (the tip-jar /
   cart-unsubscribe pattern), and **tenant report → platform admin** via the existing abuse intake.
   Removal always carries a reason code; **"low rating" is not on the list and no UI offers it**.
4. **A report never hides the review** — otherwise tenants flag every two-star and recover curation with a
   delay.
5. **Surface `verified_purchase`** on the page, in the JSON-LD and in the dashboard.

**Why ⭐⭐:** half one is an open write path to live merchant pages with markup Google reads, today. Half two
undermines the entire reason the review system exists. A tenant may still hide **all** reviews via the
Phase 2.5 element (markup goes with them) — all-or-nothing is not curation.

**Cost to accept:** the merchant can no longer protect their own page, so platform response time becomes
their exposure. Paths in (3) keep the urgent cases off the queue; the monitored address and a target
response time are the part no screen supplies.

### ⭐ HIGH — reviews render in the wrong places (found 2026-10-15, walking a live purchase)

Two defects in shipped behaviour, both visible to buyers today. Neither is a plan gap — the reviews work,
they are just put in the wrong place on the page.

- **Both review blocks render BELOW the page footer.** `legal_footer` is a `pinned_bottom` element inside the
  page body; `render_reviews_block()` and `render_business_reviews_block()` are appended after the whole
  body (`html.py`, the `reviews_block` / `business_reviews_block` entries in the page assembly). The footer
  must be the last thing on the page. **Fix belongs with the element-ordering work** — recorded here so it
  is not rediscovered a third time.
- **Business reviews render on TRANSACTIONAL pages.** `render_business_reviews_block()` is called
  unconditionally on every page, so "What our customers say" sits on checkout landing pages beside the
  product's own reviews — competing with the only review set that can earn a snippet. Business reviews
  belong on the non-transactional surfaces (Store profile / storefront / category), which **already exist**
  as page kinds. Rule written up in `plans/REVIEWS.md` "Where each kind of review surfaces".

**Why HIGH:** both are on live pages now, cost nothing to reason about, and the second one actively works
against the product-star strategy the whole reviews system exists to serve.

### ⭐ HIGH — the "Reviews" builder element (REVIEWS.md Phase 2.5)

- **What:** a palette element that *controls* the auto-appended reviews block — heading, placement,
  show/hide — instead of the block silently appending itself. Today a tenant cannot move it, retitle it or
  suppress it on one page. Asked for directly (2026-10-15: *"the Reviews element is NOT there"*).
- **The constraint that matters:** **"hide" must drop the markup too.** Leaving `AggregateRating` in the
  head while removing the visible reviews is exactly the mismatch Google's guidelines forbid, and it is the
  one way this element could do real harm. Placement is free; visibility and markup move together.
- **Also in Phase 2.5:** re-label the hand-typed **"Rating"** element (it is an external cited rating,
  visible-text-only, no markup) so it stops reading as the reviews system. Do NOT rename it to "Reviews" —
  two conflicting star displays on one page.

### ⭐ HIGH — the Google review rail: routing, and the stop signal it does not have

- **What:** route invited buyers to Google's `writereview?placeid=` deep link as an alternative destination,
  with the destination **derived from the Site's offers** rather than asked. Full design in
  `plans/REVIEWS.md` (amended 2026-10-15) + `plans/BUSINESS_PROFILE_AND_GBP.md` "Productized services".
- **Why HIGH — the demand is not theoretical.** Service business owners want Google reviews badly enough to
  stand over a customer while they post one (author, 2026-10-15). This is the growth engine they cannot
  build themselves.
- **The hard part, decided but not built:** Google has **no create-review API and no callback**, so we
  cannot know the review happened and cannot cancel the follow-up sequence. Ship **click-stops-the-sequence
  + a shorter Google cadence**, upgrade to **GBP API read-back** when OAuth lands (GBP P2, above). Shipping
  the Google destination on the full 4-touch cadence with no stop signal is the one version not to build —
  it nags people who already reviewed, and they blame us, not Google.
- **Dependencies:** a valid `place_id` (guard: fall back to Junior Bay rather than send a dead link); SMS
  channel gated on 10DLC; polite cancellation gated on GBP OAuth.
- **Compliance, non-negotiable:** no sentiment gating — every invited buyer gets the same ask and the same
  link. And **no UI copy may promise stars**: meeting Google's requirements makes a page *eligible*, it does
  not guarantee display.

### Reviews — future phases
- **What:** the first-party review aggregator + post-purchase invite sequence shipped (Phases 1–2). Still
  planned (all in **`plans/REVIEWS.md`**): Merchant Center product-review **feed** (P3); GBP/third-party
  review **read-back** (display-only, never in markup); **per-product** invite targeting; invite
  **timing-offset** setting; a **verified-review auto-approve** toggle; the **SMS** invite channel (gated on
  10DLC below); and testimonials/`social_proof` auto-wiring from approved reviews.
- **Why deferred:** core review capture + Product star snippets are live and compliant; these are additive
  enhancements.

## Stripe integrations (backlog — investigated 2026-08-02)

### Capture more Connect-onboarding data via account.updated
- **What:** we ALREADY capture the tenant's business identity (name/email/phone/address) from the `account.updated`
  webhook via `business_profile_seed` (`src/stripe_link/domain/connect_sync.py:66`) → seeds the business profile
  (fill-empty-only, `reconcile_account_updated` in `stripe_webhook.py`). Expand it to capture more `business_profile`
  fields (website/url, product_description, MCC, support contacts) + store on the tenant/business profile.
- **Caveats:** Stripe redacts sensitive KYC PII (tax_id/SSN/DOB/bank) on Standard accounts — business identity only,
  not raw PII. The tax product-type selection is a Stripe Tax setting (see below), not Connect onboarding data.
- **Small:** additive to the existing account.updated handler. Not built.

### Stripe Tax threshold monitoring — toggle + on-demand panel in the dashboard
- **What:** let a tenant enable Stripe's free sales-tax **threshold monitoring** ("when/where you need to collect")
  from our dashboard, popped out on demand. Stripe ships it as a **Connect embedded component**
  ([tax-threshold-monitoring](https://docs.stripe.com/connect/supported-embedded-components/tax-threshold-monitoring)):
  create an Account Session (`components[tax_threshold_monitoring][enabled]=true`) + render via `@stripe/connect-js`.
- **Notes:** monitoring is FREE; tax *calculation* on transactions costs (~0.5%/txn). Prereq: also render the Tax
  **settings** + **registrations** components (the [Tax-for-platforms](https://docs.stripe.com/tax/tax-for-platforms)
  setup). **VERIFY:** whether embedded components support our **Standard OAuth** connected accounts (platform-liable
  model fits Express/Custom better); if not, fall back to a deep-link to the tenant's own Stripe Tax settings or use
  the [Tax Settings API](https://docs.stripe.com/tax/settings-api) to read/enable status (BNPL-toggle pattern).
- **Own plan when prioritized.** ✅ Written: `plans/TAX_STATUS_AND_THRESHOLDS.md` (2026-09-30). The embedded
  panel is its phase 5 and is explicitly conditional — if Standard OAuth does not support embedded components
  that phase is DELETED rather than deferred, because the deep link in phase 2 already does the job.

#### Answering the author's two questions, 2026-09-30

**"Is there a mechanism to notify tenants after a certain amount of gross sales to consider enabling Stripe
Tax?"** No. Every piece needed exists — a NotificationsTable with live emitters (`handlers/booking.py`,
`handlers/leads.py`), scheduled sweeps on 5- and 15-minute rates that a check could ride, and per-tenant gross
in the ledger — but nothing joins them up.

**Recommendation: do NOT build a nexus tracker.** A flat "you crossed $X gross" nudge is the wrong shape and a
real one is the wrong project:

- **US economic nexus is PER STATE**, not per total — commonly $100k or 200 transactions, with the figure, the
  measurement period and whether it counts gross or taxable sales all varying by state. A global threshold
  would fire for a tenant with $120k spread thinly across forty states (nexus nowhere) and stay silent for one
  with $99k in a single $75k-threshold state (nexus for months).
- **We could approximate per-state**: orders carry `shipping_address` (`stripe_webhook.py:2108`), so
  destination gross is computable for physical goods. But digital and service sales have no shipping address,
  and their nexus turns on the buyer's location, which we do not reliably hold. A tracker that silently covers
  only part of a tenant's revenue is worse than none, because it reads as coverage.
- **Stripe already does this, free, and keeps the rules current.** Threshold monitoring is a free Connect
  embedded component. Maintaining fifty states' thresholds ourselves would be a permanent correctness
  liability for something a tenant can have accurately for nothing.

**What is worth building** is the small honest version: surface Stripe's own monitoring (the component above,
or a deep link), plus ONE actionable notice that defers the determination rather than making it —
*"You've taken $X in Y states. Stripe can tell you for free where you may need to register."* Per the repo's
`feedback_notices_only_when_actionable` rule, the action is "look at Stripe's monitoring", not "register in
Ohio", because only Stripe (and the tenant's accountant) can say the latter.

**"Does the app have the ability to enable Stripe Tax now (a toggle in preferences)?"** No, and a toggle would
be the wrong control even if the API allowed it.

Enabling Stripe Tax is not one switch. It requires the tenant to declare tax **registrations** per
jurisdiction, and a registration is a **legal declaration that they have nexus there and will remit**. The
platform must not make that declaration on a tenant's behalf under any circumstances — a toggle labelled
"Enable Stripe Tax" would imply the platform can, and a tenant clicking it would reasonably believe they were
now compliant. (Whether Standard OAuth even permits platform-side registration writes is the VERIFY item
above; the answer does not change the recommendation.)

**The honest UI is a status row, not a toggle:** read the tenant's tax status (Tax Settings API), show it
plainly — *"Stripe Tax: not enabled. No sales tax is being collected."* — and link out to their own Stripe Tax
settings. Same pattern the BNPL work already uses, where a toggle records display INTENT and Stripe remains
the authority on what is actually active (`plans/BNPL_PAYMENT_METHODS.md`). Here even the intent belongs to the
tenant, so there is nothing for us to toggle.

### LOW — the app never mentions sales tax to a tenant (noted 2026-09-30)

**Plan: `plans/TAX_STATUS_AND_THRESHOLDS.md`, phase 2 ONLY.** The author's decision, 2026-09-30: Stripe
notifies tenants and tenants are responsible for enabling their own tax, so phases 3-5 (in-app notice, email,
embedded panel) are **dropped**, not deferred.

What is left is one read-only row on the Payments screen:

    Sales tax                                        Not enabled
    No sales tax is being collected on your orders.
    Stripe can monitor for free where you may need to register.   [Open Stripe Tax ↗]

**Why it is still worth a day eventually.** Dropping the rest rests on Stripe notifying a tenant who has
**never enabled Stripe Tax** — and that is one of the plan's unverified items. Threshold monitoring is free,
but free is not the same as on-by-default, and a tenant who never opens their Stripe Dashboard's tax section
may hear nothing from anyone. The row makes no claim about liability and turns silence into a pointer.

Low priority because it is nobody's blocker: it changes no behaviour, collects no tax, and the liability is
the tenant's either way. Trigger to revisit: the first tenant who asks about sales tax, or verification that
Stripe does NOT notify unenrolled accounts.

## Production setup

### ✅ PITR SHIPPED dev+prod 2026-10-19 — log retention still open (noted 2026-09-29)

**Point-in-time recovery is ON for all 48 tables in both environments**, verified by describing every one
rather than trusting the deploy. Declared on every `AWS::DynamoDB::Table` (in `template-data.yaml` since 2026-12-07) (not a console
toggle) so a new table is covered the day it is added and no stack update undoes it;
`tests/test_table_backups.py` fails if any table lacks it, checked by removing one and watching it fail.
Changeset was 47 table modifies + 1 incidental stream mapping, **zero replacements**. Cost in transform
budget: 3,478 bytes.

The cost framing below was right and the priority was wrong. Severity moved, not price: before launch an
accidental delete costs a test fixture, after it costs a merchant's order history. The same day a
destructive action shipped to production was the day this stopped being LOW.

**STILL OPEN: log retention.** 140 Lambda log groups still never expire, and that one *reduces* the bill.

### LOW — the original entry (noted 2026-09-29)

**Measured 2026-09-29:** point-in-time recovery is **disabled on all 90 `jb-` DynamoDB tables**, prod orders,
customers, refunds and ledger included. All **140 Lambda log groups never expire**.

**The cost objection does not apply here, which is the point of writing the numbers down.** The 90 tables hold
**0.89 MiB between them** — PITR at roughly $0.20/GB-month is about **$0.0002/month**. Log retention *reduces*
the bill: 80 MiB today at ~$0.03/GB-month is trivial, but it grows without bound forever. One of these two
costs a fraction of a cent and the other saves money. Deferred on priority, not on price.

**Why it is LOW today and what makes it not-LOW.** PITR only protects forward from the moment it is enabled —
turning it on after a bad migration recovers nothing. Right now every row in both silos is debris awaiting the
table wipe, so there is genuinely nothing to protect. **The trigger is the first real customer data, not a
date.** The natural moment is the table wipe itself: enable PITR as part of it and the new baseline is covered
from its first write.

**Decision needed for the log side:** a retention period per environment. Suggested 90 days dev / 365 prod —
long enough to investigate an incident, short enough not to hoard customer data indefinitely. Those logs carry
tenant ids, page ids and customer email addresses, so "we keep everything forever with no stated period" is a
weak answer to a privacy question as well as a growing bill.

**Both are small template changes:** `PointInTimeRecoverySpecification` on the table definitions, and explicit
`AWS::Logs::LogGroup` resources with `RetentionInDays` (watch the resource ceiling — the stack is at 441/500 on
dev, and 140 explicit log groups would blow it; prefer setting retention out-of-band or only on the noisy ones).

**Where this came from, and what was deliberately NOT adopted.** A social ad aimed at SaaS founders asked about
ISO 27001 / SOC 2 / Essential Eight. Conclusion: **do not pursue certification** — it is demand-led, nobody has
asked, and the paperwork half (policies, risk register, access reviews) is genuinely fast to produce when a
customer does ask. That is exactly what the compliance-automation vendors sell and it is the cheap part. Only
two categories cannot be bought later: **evidence that must accrue over time** (a SOC 2 Type II audits a 3–12
month window; the past cannot be backfilled) and **architecture that is expensive to retrofit** (tenant
isolation, the auth boundary, audit trails, per-tenant deletion). Backups and log retention are the first kind.
Revisit frameworks only when a real buyer names one — they will say which, and that is the only reliable way to
know which matters. Note for anyone asked about Essential Eight specifically: it targets Windows enterprise
endpoints, and several of the eight (application control, Office macros, user application hardening) do not map
to a serverless backend at all; the honest answer is a scoped one.

**Two related gaps, same category, also not urgent yet:**
- **No admin audit trail.** `document_events` records document changes, but nothing records who did what in the
  dashboard. Cheap to add now, impossible to reconstruct later, and the first thing any of the three frameworks
  asks for.
- **Long-lived IAM keys.** Deploys run as the `jbay` IAM user with static access keys. A short-lived role and
  MFA on root is the finding every framework raises first, and independently the likeliest way an account is
  actually compromised. Worth checking root MFA regardless of any of this.

### ⭐ Public marketing homepage — `juniorbay.com` (apex) — SHIPPED PROD 2026-08-24 (open: "always free" reword)
- **What:** a public, SEO-facing **sales page** at `https://juniorbay.com` whose only job is **Start free trial** /
  **Sign in** → `app.juniorbay.com`. **Plain static HTML/CSS/JS** (no framework, no build — SEO + speed), hosted in
  **this repo** with an **isolated deploy** (own S3 bucket + CloudFront + apex Route 53 alias; reuses the existing
  `*.juniorbay.com`/apex cert `1a72b7c6`). **No pricing shown** (trial-first; affordability hint *"It costs less than
  your coffee habit"* — keep the money vague so it survives repricing); footer **Terms/Privacy/Refund → the `/legal/*`
  pages**; identity from `app_config.legal`. Full plan: **`plans/HOMEPAGE.md`**.
- **Front-end cleanup — DONE 2026-08-24:** retired the legacy plain-JS `dashboard/` folder and renamed
  `dashboard-vue` → `dashboard` (drop the `-vue` suffix); the new homepage folder will be `homepage/`. Updated the one
  functional reference (`deploy/deploy-dashboard.sh`), the npm package name, the `/dashboard/` `.gitignore` line, and
  the doc mentions.
- **Unblocks** the Google OAuth verification task below (which requires a public homepage + privacy policy on
  `juniorbay.com`), and gives the `legal.website` link a real destination.
- **SHIPPED PROD 2026-08-24:** homepage built + deployed and the apex `juniorbay.com` (+ `www`) cut over from the old
  classifieds distribution to the new homepage CloudFront (`HomepageEnabled`; bundled fonts; `/legal/*` proxied to the
  API; sitemap submitted to Search Console; Cloudflare Web Analytics beacon on). Old classifieds app → `juniorbay.net`
  (tenant to retire the old dist/bucket). Full record in `plans/HOMEPAGE.md`.
- **Pricing reword — SHIPPED PROD 2026-08-27:** CTA now **"Full access for 14 days — free"** + micro line
  **"No credit card · Always free checkout pages."** (hero + final CTA); coffee-habit hint retired; footer
  "© Junior Bay Corporation". No fee specifics on the front page (specifics live inside the app). Shipped after
  the paywall reversal made the promise true.

### Brand logo in the email sender avatar (BIMI) — LOW priority / deferred on cost, noted 2026-08-28
- **What:** show the Junior Bay logo instead of Gmail's generic letter avatar on mail from
  `support@juniorbay.net` (the treatment PayPal/Apple have). The standard is **BIMI**.
- **Prereqs ALREADY met on `juniorbay.net`** (verified 2026-08-28): SPF `include:amazonses.com`, SES **DKIM
  verified**, and **DMARC at `p=quarantine`** — the enforcement policy most senders fail. Nothing to fix there.
- **⚠️ Blocker is cost, not tech:** Gmail (and Apple Mail) render BIMI logos only with a **Verified Mark
  Certificate (VMC)**, which requires a **registered trademark** for the logo and runs **~$1,000–1,500/yr**
  (Entrust/DigiCert). **Deliberately deferred** — not worth it pre-revenue; revisit only if/when the trademark
  exists and the revenue justifies it.
- **Do instead (free, most of the benefit):** set a **profile photo on the `support@juniorbay.net` Google
  Workspace account** — Gmail recipients then see the logo with no BIMI, no certificate, no cost.
- **Cheap prep if wanted later:** produce the logo as **SVG Tiny PS** (square, solid background, no external
  refs, no scripts) and publish a `default._bimi.juniorbay.net` TXT record (`v=BIMI1; l=<svg url>; a=<vmc url>`).
  Some non-Gmail clients honor BIMI without a VMC; the record is harmless without one.

### Email auth for `juniorbay.com` — anti-spoofing SHIPPED PROD 2026-08-28 (sending-from-.com still deferred)
- **Today:** all platform mail sends from **`juniorbay.net`**, which is fully authenticated and has a **pristine
  reputation** — SPF `v=spf1 include:amazonses.com ~all`, SES DKIM verified, DMARC `p=quarantine` with rua/ruf to
  support@. Verified 2026-08-28; form submissions land in the inbox. **`juniorbay.com` has NO SPF and NO DMARC**,
  and nothing sends from it.
- **⚠️ History that must inform any change:** `juniorbay.com` was **lost and recently recovered**, and carries a
  **poor historical spam reputation** from earlier misuse. `.net` is deliberately the sending domain *because* of
  this. **Do NOT move platform sending to `.com`** on a whim — that would trade a pristine reputation for a
  damaged one.
- **What to do when it matters** (e.g. if tenant-facing mail should ever appear to come from the apex brand):
  1. ✅ **DONE 2026-08-28** — `HomepageApexSpfRecord` + `HomepageApexDmarcRecord` in `template.yaml` publish
     **`v=spf1 -all`** and **`v=DMARC1; p=reject; rua=mailto:support@juniorbay.net; fo=1;`** on the apex. Chose
     `p=reject` over `p=none` because the domain sends nothing, so nothing can break. The apex TXT record set
     also carries the pre-existing **Google site-verification** string (a TXT set holds all its strings — an
     SPF-only record would have deleted it). Verified live via public DNS.
  2. **Only if/when sending from `.com`:** verify it in SES, enable DKIM, switch SPF to `include:amazonses.com`,
     then **warm it slowly** (low volume first) and watch the DMARC reports — a recovered domain with past abuse
     needs re-earned reputation, not a cold cutover.
- **Why deferred:** nothing sends from `.com` today and `.net` works perfectly; this is protection + future
  optionality, not a fix.

### Optimize prod CloudFront (pages) for indexing + aggressive caching
- **What:** Optimize prod CloudFront (`dlxn0y34f7dbz`) for indexing, follow, archiving, aggressive
  caching, long TTLs, and optimized compression.
- **Context:** non-prod pages are already locked down (dev pages dist `drjfn283z66uz` = X-Robots-Tag
  noindex,nofollow,noarchive + Managed-CachingDisabled), gated on the `IsNonProd` condition in
  `template.yaml`. Prod was deliberately left as-is: it currently uses Managed-CachingOptimized
  (`658327ea-f89d-4fab-a63d-7e88639e58f6`) and carries **no** distribution-level robots header — correct,
  because prod pages indexing is controlled **per-page** by the baked robots meta (`page_robots_directive`),
  and this distribution is the **origin custom domains reverse-proxy through**, so a blanket noindex header
  here would leak onto indexable custom-domain pages.
- **Where to fix:** `PagesDistribution` in `template.yaml` (the prod branch of the existing `!If [IsNonProd, …]`
  cache-policy expression). Consider a **custom CachePolicy** (longer default/max TTL than CachingOptimized's
  defaults) rather than the managed one, tuned for the published-page artifacts + crawl files; keep
  `Compress: true`. Do **not** add a distribution-wide noindex ResponseHeadersPolicy — indexing stays per-page.
- **Why deferred:** user's call to tune prod separately (2026-07-23). Dev is done.

### Pretty preview host — `preview.juniorbay.com` for live-mode draft previews — SHIPPED PROD 2026-08-19
- **What:** live-mode draft previews served on the raw preview-distribution domain; now branded as
  **`preview.juniorbay.com`** (→ the prod preview CloudFront dist). Test mode keeps its `test.juniorbay.com` viewer.
- **Shipped (all IaC + one config value):**
  - `PreviewDistribution` gets param-driven `Aliases` + `ViewerCertificate` (prod: `preview.juniorbay.com` on the
    existing `*.juniorbay.com` wildcard cert `1a72b7c6…`; dev leaves the params empty → no alias). `template.yaml`.
  - **Route 53** alias record `PreviewCustomDomainRecord` (A → the preview dist, zone `juniorbay.com` is in Route 53
    in the same account — NOT Cloudflare). Created by CloudFormation, prod-only.
  - Prod app-config **`environments.prod.pages_preview_base_url = https://preview.juniorbay.com`** (top-level
    `environments`, the shape the dashboard's `getPreviewPagesBaseUrl()` reads).
  - Verified: TLS valid, a real preview artifact serves HTTP 200 via the new host.
- **Bonus fix:** prod had no `pages_preview_base_url`, so the dashboard defaulted to the **dev** preview dist —
  prod live previews were misrouted. Now corrected.
- **Remaining tidiness:** the dev stack template lags `main` (params default empty → functional no-op); it syncs
  on dev's next deploy. Optional: add an AAAA alias (dashboard pattern is A-only) for IPv6-only clients.

### Create a separate prod Google OAuth client (calendar)
- **What:** Before enabling calendar sync in **prod**, create a *separate* Google OAuth 2.0 client
  for production (option #2 — isolated credentials per environment), in the same Google Cloud project
  / consent screen as dev.
- **Steps:** (1) Google Cloud → Credentials → create a new OAuth client (Web application);
  (2) add the prod redirect URI `https://prod.juniorbay.com/calendar/callback` to it;
  (3) store its creds with `./deploy/google-oauth-secrets.sh prod` (client_id + client_secret only —
  the refresh token is optional/test-only); (4) submit the app for **Google verification** (sensitive
  scopes) before serving real tenants — has lead time, start early.
- **Already handled:** the secret is per-env (`jb/google-oauth/prod`), the deploy auto-derives
  `CalendarRedirectUri` from the prod API domain, and the CalendarFunction reads the prod secret.
- **Why deferred:** dev calendar work is validated on the dev client; prod client is only needed when
  calendar sync goes live in prod.

### Apply for 10DLC (AWS End User Messaging SMS) — required before real SMS sending
Gates Phase C.2 (appointment reminders) and the SMS-delivery option for payable invoices. Submit-and-
wait review, **several business days to ~2–3 weeks**; start early. Code can be built/tested against a
fake in the meantime.
- **Prep:** legal business name + **EIN**, business address, website; a **website privacy policy that
  mentions SMS**; the **opt-in story** (customer enters phone at booking and is told they'll get
  reminders + "reply STOP to opt out" — the booking flow needs this consent line when C.2 is built);
  2–3 **sample messages** (e.g. "Reminder: your [Business] appointment is tomorrow at 2:00 PM. Reply
  STOP to opt out.").
- **Steps:** (1) AWS Console → **AWS End User Messaging SMS**; (2) Phone numbers → Registrations →
  **10DLC company (brand)** — legal name/EIN/address/website/vertical → submit (usually fast);
  (3) **10DLC campaign** tied to the brand, use case **Customer Care / Low Volume Mixed** (reminders
  are transactional), with sample messages + opt-in + HELP/STOP text → submit (the slow vetting step);
  (4) once approved, **request a 10DLC phone number** and associate it with the campaign;
  (5) create a **configuration set** for delivery receipts.
- **Costs (approx, pass-through):** one-time brand (~a few $) + campaign vetting (~$15) + **~$10–15/mo**
  per campaign + small per-message carrier fees.
- **Platform model:** register **one** platform brand + campaign; the platform number sends reminders
  that *reference* each tenant's business (simplest compliant model for multi-tenant SaaS).
- **C.2 code status (built 2026-07-07, dev):** the reminder engine ships and runs against a fake — pure
  `src/stripe_link/domain/reminders.py` (plan/due/cancel/format), the `src/stripe_link/sms.py` adapter
  (`pinpoint-sms-voice-v2`), and the `RemindersFunction` sweep (`handlers/reminders.py`, EventBridge
  `rate(15 minutes)`). Reminders are planned on confirm/paid/reschedule and canceled on cancel.
  **To go live once the number is approved:** run `./deploy/sms-origination-secrets.sh prod` and enter
  the approved 10DLC number (or phone-pool ARN) + optional configuration set. It is stored in Secrets
  Manager (`jb/sms-origination/{env}`) and read at **runtime** by the sweep — so it takes effect on the
  next sweep (~15 min) with **no redeploy**, and can be rotated the same way. Until it is set the sweep
  no-ops (`skipped: sms_not_configured`). The **opt-in consent line** is already on the public booking
  form; STOP/HELP + the opt-out list are handled by End User Messaging itself, and `sms_opted_out` on
  the customer is honored as a belt-and-suspenders. Use a test/simulator number in dev the same way.
- **Future precision upgrade (optional):** swap the 15-min sweep for a per-booking **EventBridge
  Scheduler** one-shot (exact-minute delivery). The `domain/reminders.py` planning is model-agnostic, so
  only the handler/infra changes; a two-way inbound-STOP SNS handler could also record app-level opt-out.

### Verify the Google OAuth app (Calendar sensitive scopes) — before prod calendar at scale
Removes the "unverified app" warning, the ~100-user cap, and the 7-day refresh-token expiry. Review
takes **days to a couple of weeks**. Calendar scopes are *sensitive* (not *restricted*), so **no**
third-party security assessment is required.
- **Prep:** a public **homepage** on the domain (`https://juniorbay.com`); a **privacy policy URL** on
  that domain disclosing Google user-data usage + **Limited Use** compliance (can be generated from the
  legal-pages system — needs the Google-specific language added); **verify domain ownership** in Google
  Search Console; an **unlisted YouTube demo video** showing the consent flow + each scope in use (the
  C.1b connect flow on dev can be screen-recorded for this).
- **Steps:** (1) Google Cloud → **APIs & Services → OAuth consent screen**; (2) complete app name, logo,
  support email, home page, privacy policy + terms URLs, **Authorized domains** (`juniorbay.com`);
  (3) confirm scopes `calendar.events` + `calendar.readonly`; (4) **Publish App** (Testing → In
  production); (5) **Prepare for verification** — submit scope justifications + demo video + policy URLs;
  (6) wait for approval.

## Landing Pages / SEO

### ✅ Additional content elements for the landing page builder — COMPLETE, shipped prod 2026-09-06

Step 0 (the section-scoped theme override) plus all seven elements are built, deployed and verified
in prod. Sequence and per-element notes in **`plans/LANDING_ELEMENTS_UNIT.md`**; the Page Ribbon's
five CTA actions in **`plans/RIBBON_ACTIONS.md`**.

- **Built as a unit (2026-09-02 → 2026-09-06):**
  1. **Page Ribbon** — new element. Attention Block's first presentation; see ATTENTION_PRIMITIVE.md §4a.
     Image · eyebrow · headline · copy · CTA, capped at two per page, three presentations. A-P1 there is the
     static version; the context-aware layer is A-P3 and needs client-side hydration, because published
     pages are static S3 artifacts.
  2. **Price Highlight** — new element (legacy "Price & Urgency"); see plans/PRICE_HIGHLIGHT.md. Standalone
     bargain block: regular price struck through + sale price + two authored lines, no CTA. Numbers DERIVED
     from the offer, tokens reused from `offer_price_selector` so every preset styles it already. Open
     Tiered offers show the LOWEST price behind a locked "as low as" prefix — which makes it a claim about
     the range rather than about the visitor's selection, so it cannot contradict the price selector and
     needs no script. The strikethrough must pair with that same tier's compare-at, never a higher one.
  3. **Author Bio** — new element; see plans/AUTHOR_BIO.md. Fixed structure (photo → name → credibility
     headline → paragraph) and an OPTIONAL pattern break that overrides the page preset for that section.
     Build the override as a general section-scoped `theme` map, not two fields on this element, or the next
     pattern-breaking element duplicates it. The foreground must be DERIVED from the chosen background by
     luminance — the legacy offers background and border pickers but no text colour, so a wrong pick makes
     the paragraph invisible with no warning.
  4. **Bragging Points** — new element; see plans/AUTHOR_BIO.md §4a. Repeatable `{value, label}` cards that
     reflow (1 wide / 2 columns / 2+1). STANDALONE (decided 2026-09-02) — it is the "stats band" already
     wanted ("10,000 customers served") and the author's brag, with one implementation. It is also the SECOND consumer of the section-scoped theme override, which
     confirms building that mechanism generally rather than as per-element colour fields.
  5. **Quote** — new element; pull-quote with a vertical accent bar, plus the OPTIONAL attribution the
     legacy lacks. Not `testimonials`: that carries an endorsement, this carries an idea.
  6. **Numbered List** (legacy "Benefit List") — heading + ordered authored lines on numbered cards, cap 12.
     ONE element for benefits AND "how it works" steps — same component, the title is the only difference —
     so it is named for the shape, not one use. Heading markup (`**coloured**`, `^^highlighted^^`) already
     exists in `render_headline_markup`.
  7. **Brand Marquee** — ENHANCEMENT of the existing `client_marquee`; see plans/BRAND_MARQUEE.md.
- **Sequenced in plans/LANDING_ELEMENTS_UNIT.md, with a STEP 0:** four of the six break the page preset, so
  the section-scoped theme override is built first, once. Quote proves it must be a TOKEN MAP rather than a
  background field — it needs an accent (the bar) as well as a background.
     Text-or-logo entries (text is silently dropped today — a bug), three-state scroll control, and the
     countdown's 🐢/🐇 speed slider reused rather than re-derived.
- **Absorbed by design, not skipped:** *how-it-works steps* became Numbered List (one element; the
  heading is the only difference between the two uses) and *stats band* became Bragging Points, which was
  made standalone precisely so it could serve both it and the author's brag.
- **Deferred by decision, tracked in their own plans:** the ribbon's part-2 event capture + analytics
  screen (`RIBBON_ACTIONS.md` §0 — a click record with nothing to consume it is write-only), true call
  tracking (§5b, v2, low priority), and the ribbon's A-P2 attribution / A-P3 hydration layers
  (`ATTENTION_PRIMITIVE.md`).

### MEDIUM — image cropper: crop/zoom/reposition behind every image button (plan 2026-09-06)

A shared `ImageCropper.vue` used by every image uploader in the dashboard, so a tenant controls what part
of a photo survives instead of accepting whatever `object-fit` picks. Full design in
**`plans/IMAGE_CROPPER.md`**.

**It is one stack extended, not a new service.** `OnDemandResizeFunction` in `image-processing-stack`
already has sharp, source-bucket read, target-bucket write, the metadata table and immutable cache headers.
Cropping is `sharp.extract()` plus query params — roughly 40–60 lines. The bulk of the work is the Vue
component, so this is mostly a front-end project.

Key decisions already made: the **consuming element declares the aspect ratio** and the cropper enforces it
(which is what makes one component serve avatars, heroes and a Before/After pair alike); the crop rect is
stored as **normalized fractions**, not pixels, so it survives every rendition the processor makes; and it
is applied via `object-position` first, with derivative baking as a later delivery optimisation.

Three traps recorded in the plan, all of which survive naive testing:

- **The `/resize` cache key omits the transform** (`custom_{w}x{h}.{fmt}`), so two crops at the same output
  size overwrite each other — behind `max-age=31536000, immutable`. Must be fixed BEFORE any crop param.
- **`.extract()` must come after `.rotate()`**, or portrait phone photos crop the wrong region while every
  landscape desktop test image passes.
- **`ALLOWED_ORIGINS` on that function excludes `app.juniorbay.com` and `sandbox.juniorbay.com`**, so a
  direct browser call is blocked by CORS. Proxy through `upload.py` if baking is ever wanted.

Also fixes a live latent bug: builder file-input refs are keyed by `element.id` alone, so any element with
two images collides (second ref wins, shared spinner, shared error). Nothing hits it today because no
element has two images — Before/After would be the first. Fixed structurally by the shared component
owning its own input.

### ✅ Three remaining landing elements — ALL RESOLVED 2026-09-07

Named in the original discussion. Two shipped, one dropped on the author's call — recorded so the
dropped one reads as a decision rather than an omission:

- ~~**Comparison table**~~ — **DROPPED 2026-09-07 (author).** Narrowest use, hardest mobile problem
  (a three-column table has to become card-per-column below ~600px), and the only element carrying
  third-party legal exposure, since it makes claims about competitors rather than about the tenant. If a
  need resurfaces, the safe shape is a single-column "What's included" checklist with no competitor column
  at all.
- ~~**Standalone video**~~ — **SHIPPED 2026-09-07.** Takes an uploaded file OR a YouTube/Vimeo link,
  inheriting the click-to-load facade, poster handling and provider parsing from `render_media_slide`
  rather than restating any of it. Deliberately never autoplays: the hero can, because the visitor has
  just arrived and the media is the first impression, but a video that starts itself halfway down a page
  is noise, and content playing past five seconds with no stop fails WCAG 2.2.2.
- ~~**Before / after**~~ — **SHIPPED 2026-09-07.** The divider is a real `<input type="range">`, so
  keyboard, touch, click-to-jump and assistive technology come from the browser and the script is one
  assignment; without JS it rests at the authored position, which is a legible side-by-side rather than a
  broken control. Both layers are the SAME box with the top one **clipped**, not resized — sizing it to
  the divider would make its image narrower than the one beneath and the seam would visibly jump. The
  element owns ONE shape that both photos crop to, which is what removed the alignment problem entirely.

Social and lead-specific elements still wait for those page types to exist.

### Shared indexed-list machinery — ALL FOUR SCREENS MIGRATED, SHIPPED 2026-09-02
- SHIPPED: `composables/indexedList.js` (loadIndex / fetchFullDocument / searchText / matchesSearch /
  filterRows / shownMessage) + `domain/service_index.py` + `?view=index` on the shared `document_route`,
  so registering an entity in `_INDEX_PROJECTIONS` gives it an index. **Services is the pilot consumer.**
- SHIPPED: **Products** migrated 2026-09-02 — `filteredProducts` is now `filterRows(...)` with
  `PRODUCT_SEARCH_FIELDS`, its type filter passed as the new `where` predicate, and `load`/`fetchFull`
  going through `loadIndex`/`fetchFullDocument`.
- SHIPPED: **Offers and Landing Pages** migrated 2026-09-02. All four screens now filter through
  `filterRows`. The item join became `extraText`, the Site filter became `where`, and `route.slug` and the
  template label became function fields — configuration, not code, exactly as the shapes were designed for.
- **Landing Pages has no page index yet** and still loads full page documents (they carry sections):
  measured at ~2.9KB avg, so 1,000 pages is 2.74MB, 46% of the ceiling. Less urgent than products or
  offers were — tenants have fewer pages than products — but it is the last unindexed list. Registering
  one is now a small job: a `domain/page_index.py` plus an entry in the projections map.
- **Known gap:** store modules cannot be loaded under raw node (their import graph is extensionless, the
  Vite convention), so the shared machinery is tested directly and the per-entity FIELD LISTS are not
  covered by a test that reads them. Closing that means an extension pass across the store graph — worth
  doing if these migrations keep going, not worth a detour now.
- Why it matters more than the current field lists: virtualized rendering and any future server-side search
  land ONCE in the composable instead of four times. The field lists differ legitimately and stay per-entity.

### List virtualization — BLOCKED on a UX decision, not effort (plans/LIST_VIRTUALIZATION.md)
- Prerequisites are done: one shared filter path, uniform row heights, payload already solved by the
  indexes. This is purely render cost.
- **Blocker:** no list has its own scroll container — `.product-card-list` is a plain grid and the PAGE
  scrolls. So it is either window-scroll virtualization (no UX change, more code, nastier failure modes)
  or giving the list `overflow-y: auto` (simple code, introduces a nested scrollbar — a real UX change).
- Recommendation: window-scroll, triggered when a real list passes ~1,000 rows. ~156px per row, so 1,000
  rows is ~156,000px of DOM and ~4,000 elements. No hard failure, just degradation — unlike the payload
  cliff.
- Deliberately NOT built blind: scroll math looks right in code and is wrong in the browser, and there is
  no list of that size to test against yet.

### Clamp overflow in ListCard — SHIPPED 2026-09-02
- `shared/ListCard.vue` IS already shared by Offers, Products and Services (the card chrome is done). What
  is missing is overflow protection: `min-width: 0` prevents a grid blowout but there is no line clamp and
  no ellipsis, so a 500-word product description just makes a very tall card.
- The Offers card only looks robust because the limiting lives in its CONTENT (`itemSummary`: 3 names,
  `+N more`, 90-char cap, full text in the title). Products and Services pass raw text and get nothing.
- SHIPPED: `-webkit-line-clamp: 2` on the description, single-line ellipsis on the title, `min-width: 0`
  so a long title truncates instead of pushing the status badge out, `overflow-wrap: anywhere` so an
  unbreakable string (a pasted URL, an id) cannot widen the card, and the full text on each element's
  `title` attribute — clamping may hide characters, it must not hide information.
- Content composition left alone: "3 names then +N more" is offer semantics and belongs with the offer.
- Landing Pages deliberately excluded: its cards carry a URL row, copy button, stats, preset and kebab menu.
- **This unblocks virtualization.** Rows are now uniform height per list, so the remaining work is
  fixed-height windowing (~50 lines) rather than measuring virtualization with an offset map.
- Guarded by tests/test_list_card_clamp.py, which reads the stylesheet directly — CSS is not covered by the
  renderer tests, and a clamp is easy to delete during an unrelated edit. Verified it fails without it.

### Slim indexes — BOTH SHIPPED 2026-09-02 (plans/OFFER_ITEM_VISIBILITY.md §7)
- SHIPPED: `GET /offers?view=index` (10% of a document) and `GET /products?view=index` (34% — prices are
  irreducible, the Offers screen derives funnel roles from them). Both consumed by the dashboard; View and
  Edit fetch the single full document they need. 2,000 products: 4.74MB -> 1.61MB.
- REMAINING: virtualized list RENDERING (window the DOM). A render-cost problem, not payload. NOT infinite
  scroll — the indexes load whole, which is what keeps client-side search complete.
- **The product payload is the bigger half and arrives first.** Product documents average ~3.1KB (larger
  than offers) and tenants usually have more of them; the Offers screen loads the whole catalog on mount
  for item names, funnel-role derivation and the image fallback. 2,000 products = 5.9MB = 99% of the limit.
  A product index is the same shape of work as the offer one.
- Then virtualize the list RENDERING — window the DOM. Not infinite scroll: the index loads whole, which is
  what keeps client-side search complete. Paginating it would leave search covering only what was fetched.
- Ordering gap, relevant to mobile infinite scroll: the sort key is `OFFER#{mode}#{offer_id}`, so pages
  come back in id order and there is no chronological index. While the index loads whole you can sort
  client-side on its `created_at`; past that you need a GSI. The GSI solves ORDER, never the cliff.
- Watch `JuniorBay/Api` -> `ResponseBytes` (docs/RESPONSE_SIZE_MONITORING.md). Alarm at 3MB, half the
  ceiling, so there is room to act. Trigger on BYTES, not record counts.

### Cached suggestion field — SHIPPED 2026-09-02 (plans/CACHED_SUGGESTION_FIELD.md §7)
- The product category autocomplete calls the API on every focus AND every 180ms typing pause, each one a
  Lambda invoke plus a full DynamoDB scan. No cache in the util, the component, or apiRequest.
- `plans/PRODUCT_CATEGORY_AUTOCOMPLETE.md` line 90 already asked for fetch-once-and-filter-locally. It said
  "may", nothing enforced it, and it fell out — the SECOND dropped requirement found on 2026-09-01, after
  service-only offer naming. Neither had a test.
- Extract as a composable FROM the category field, which is the only server-backed typeahead in the
  dashboard today. Thin, not a generic search engine; let a second consumer reshape it.

### Offer items invisible on cards and in search — phases 1-3 SHIPPED 2026-09-01; phase 0 OPEN (plans/OFFER_ITEM_VISIBILITY.md)
- A product added as an order bump appears NOWHERE on the Offers screen: not on the card (which reads the
  landing-only `items[]`) and not in search (which matches only name/slug/type/intent). The only way to
  find it is to open every offer and read its Purchase Flow. Landing items like "Whey Protein" are equally
  unsearchable, so this is not just a funnel problem.
- Same hole one screen over: Landing Pages searches `offer_id` but not the offer's NAME or any item name.
  The general pattern is that a list screen searches its OWN document's fields and never the entities it
  references. Fixing only the offer card would leave the sibling gap in place.
- SHIPPED: card role counts, offer search through item names/ids across every stage, and Landing Pages
  searching through to its offer. Shared composable + node-run regression tests.
- Phase 0 CONTRACT SHIPPED 2026-09-02: `GET /offers?limit=&cursor=`, opaque cursor, 500 cap, byte-identical
  when unused; `list_page_for_tenant` added alongside the untouched `list_for_tenant`. Client adoption and
  the card projection are deferred on purpose — see plans/OFFER_ITEM_VISIBILITY.md §7, which records why
  paginating without moving search first would break search.
- ORIGINAL NOTE — **phase 0, list projection + pagination.** `list_for_tenant` fetches all pages uncapped and
  returns full documents (~2.9KB each): 500 offers = 1.4MB, 2000 = 5.8MB, which BREACHES the 6MB Lambda
  proxy limit and the screen stops loading entirely. A cliff, not a slope. Do the API shape + pagination
  pre-launch, while nothing else consumes these endpoints; keep filtering client-side over the projection.
  Trigger for moving filtering server-side: any tenant past ~500 offers, or p95 list payload over 1MB.


### Flesh out the search_seo / discoverability pack in depth — MEDIUM
- FAQ + `structured_data` already ship (they are the `discoverability` pack today). What is NOT decided is
  the rest of the modern discoverability surface: llms.txt, breadcrumb/Organization schema, IndexNow,
  sitemap/robots. Several are already blocked on the Site object in the On-page SEO Phase 2 item — this is
  the goal-axis half of that work, and the two should be planned together rather than twice.
- Placeholder seeding + the FTC-accurate warning copy: see plans/GOAL_SEEDING_AND_PACKS.md.



### Contrasting theme accents — the lever is the PRESET, not the element — LOW, worth considering later
- **Where this came from:** the FAQ chevron uses `--sl-accent`; the refund policy's `+` falls back to `brand`.
  On `tiktok-dark` that produced a striking two-tone (cyan chevron against a magenta `+`/CTA) the author liked
  a lot. It was NOT designed — it is an accident of two different token defaults meeting.
- **The finding:** measured across all 16 presets, `accent` is the same hue as `brand` (median gap **2 degrees**),
  just a few points lighter. `tiktok-dark` is the ONLY preset where they differ in hue (**163 degrees**, near
  complementary) — faithful, because that IS TikTok's brand identity.
- **So:** *if you want that contrast on other themes, the lever is the preset's accent value, not the chevron.*
  Give `coral-sunrise` a teal accent instead of a paler orange and you get the same effect there. Cheap to try,
  one value per preset in `UNIVERSAL_BUNDLE_THEME_PRESETS`, entirely separate from any element's CSS.
- **Still open (deliberately deferred):** the `+` and the chevron use different tokens for the same interaction.
  Unifying both on one token (recommended: `accent`, the decorative token already used for the testimonial quote
  mark, avatar ring and notice icon) would make the affordance consistent and keep TikTok's cyan. Not done —
  the author paused the design thread.


### Default "no image" placeholder so image-less products stay swipeable in the carousel — SHIPPED 2026-08-03
- **What was broken:** the landing multi-product carousel syncs each product's tier block to the hero image
  carousel by index, but `render_hero_media` FILTERED OUT slides with no image — so an image-less product got no
  hero slide, the slide count no longer matched the product count, and the buyer couldn't swipe to it (its tier
  block never activated).
- **Fix (`src/stripe_link/runtime/html.py`):** a shared inline-SVG **`PLACEHOLDER_IMAGE`** data-URI (open box + "0"
  badge, matching the author's illustration — swap the `_PLACEHOLDER_IMAGE_SVG` string to change the art). The
  listicle hero now keeps **one slide per product** (`slide["image"] or PLACEHOLDER_IMAGE`), and price-option tier
  cards fall back to it too (`price_image(...) or PLACEHOLDER_IMAGE`). Kept **out of SEO** — Product/Offer JSON-LD
  and og:image read `product["images"]` directly, which is never mutated (regression test asserts this).
- **Not applicable:** the mini-cart renders name/qty/amount only (no image), so there was nothing to place there.
- **Still open (complement, not needed for the fix):** arrow/dot nav that drives the tier sync directly, so
  swipeability doesn't depend on images at all (`plans/LANDING_CAROUSEL_FIXES.md`).

### Media field parity — SHIPPED (verified 2026-09-02)
- `MediaListField` has Upload Image / Upload Video / Video URL and drag-reorder; `uploadVideo()` posts to the
  image-processing service (`../sam/image-processing`, see docs/EXTERNAL_SERVICES.md), which gained video
  support and raised caps. Confirmed working on a live hero carousel (image + video, reordered).
- The notes below are the original stripe-cart reference, kept for the transcode/poster ideas that were NOT
  ported (no MediaConvert step; the service returns the uploaded asset directly).

### Original plan notes (reference only)
- **What:** `MediaListField.vue` (the ported stripe-cart "HERO MEDIA" component) supports **Upload Image** and
  **Video URL** today. **Upload Video** is behind an `allowVideoUpload` prop that is OFF, because stripe-link has
  no video-upload path — `handlers/upload.py` proxies an **image** service (`/upload/multiple`).
- **What stripe-cart did** (reference, `dist/dashboard/js/lp-media.js`): `POST /admin/video-upload-url` returns a
  **presigned S3 POST**; the client uploads directly, then **polls for a transcoded `web.mp4`** ("Video optimized
  for fast playback"). It also supported a per-video **poster image** upload.
- **To build:** presigned-POST endpoint + a video bucket/prefix, optional transcode (MediaConvert) + poll, then
  flip `allow-video-upload` on. Poster images would need a storage shape change (today media is a flat URL array,
  and kind is DERIVED from the extension by `runtime/html.py is_video_url()` — no schema change so far).
- **⭐ ALSO IN SCOPE — drag-reorder parity.** stripe-cart lets the tenant **drag page SECTIONS** to reorder them
  (the ⠿ handles on HERO MEDIA / HEADLINE); stripe-link only drags the addable `builder.elements`, not the fixed
  sections. `MediaListField` already drags media items WITHIN the list; section-level reordering is the gap.
- **Why HIGH / pre-launch (author 2026-08-30):** the field currently advertises media management the backend
  can't complete, and reordering is core builder UX. Both must work before launch.

### Reorganize the Landing Page Builder and optimize its CSS
- Reorganize the Landing Page Builder and optimize its CSS.
- **Context for when we pick this up:** the Live Preview is no longer a Vue reimplementation — it renders
  the real page through `POST /pages/render` into an iframe (see plans/PAGE_COMPOSER.md, "one renderer,
  not two"). So the builder is now *only* a form, and a lot of `styles.css` exists to style a preview that
  no longer exists: the `.preview-*` rules (hero, badges, price cards, blurbs, testimonials, marquee, faq,
  refund, legal, cta) are dead except `.landing-live-preview` preset blocks, which survive solely so
  `.preview-token-probe` can expose `--preview-*` values to Advanced Color Settings. Retiring them means
  deciding where the colour pickers read preset values from instead.
- Related dead JS left by the same change (price-preview cluster, `headlineHtml`, `defaultLegalLinks`, …)
  is listed at the end of plans/PAGE_COMPOSER.md.

### Match stripe-link's CSS style to stripe-cart's
- **What:** bring stripe-link's rendered visual style into line with the legacy **stripe-cart** look (the
  behavioral/visual reference). Audit where the two diverge and update stripe-link's CSS to match.
- **Scope to confirm when picked up:** primarily the storefront/landing-page styles
  (`src/stripe_link/runtime/html.py` style block); clarify whether the dashboard chrome is in scope too.
- **Why:** visual parity with the legacy experience users know; per CLAUDE.md, stripe-cart is the reference.

### Implement an on-page SEO checklist for landing pages
- **What:** Emit proper on-page SEO for rendered landing pages: unique `<title>`, `<meta name="description">`,
  canonical URL, **Open Graph** + **Twitter Card** tags, and **JSON-LD structured data** (e.g.,
  `Product`/`Offer` with price/availability, `BreadcrumbList`; `Service` for booking pages), plus
  sensible robots/`hreflang` defaults, semantic headings, and descriptive image `alt` text.
- **Where to fix:** the storefront renderer (`src/stripe_link/runtime/html.py`) is where page `<head>`
  and body markup are produced; the SEO fields should live on the **Page document** (title,
  description, social image, structured-data hints) so tenants — and the AI generator — can set them.
- **Ties into:** the composition/preset system (PRD Phase 1) — SEO metadata is part of the page
  vocabulary the AI emits; and product/offer data already on the page (for `Product`/`Offer` JSON-LD).
- **Why deferred:** functional pages render today; SEO is an enhancement layer. Best done alongside the
  Phase 1 composition refactor so the metadata surface is designed once.
- **Low-priority follow-up — localized (pretty) image URLs:** most on-page SEO signals for local/service
  pages are **shipped** (localized alt, `<figcaption>` NAP, LocalBusiness JSON-LD incl. category→specific
  `@type`, image dims — see `plans/LOCAL_SEO_SIGNALS.md`). The one remaining piece is **hybrid pretty image
  URLs** via a CloudFront edge-alias — fully designed in **`plans/LOCALIZED_IMAGE_URLS.md`**, not built.
  Lowest-leverage SEO item (incremental Image-Pack ranking only), so it waits for the higher-priority work
  above. That plan also carries a **separate, decoupled** task: renaming the media **API** endpoint to
  `https://media.juniorbay.com/v3` (agreed to plan, execution timing TBD).

### Future enhancement — SEO page analyzer with a score
- **What:** an SEO analyzer that checks every critical on-page SEO point for a landing page and returns a
  **score** (e.g. 0–100) plus a per-check breakdown with pass/warn/fail + a fix hint. Think Yoast/RankMath's
  content analysis, adapted to our renderer.
- **What it would check (build on signals we already compute):** title present + length + Buy-formula;
  meta description present + length; canonical; OG/Twitter tags; complete `Product`/`Offer` JSON-LD
  (`structured_data_warnings`); heading outline (one H1, ordered H2/H3 — `heading_outline_warnings`);
  image alt/dims; **thin-content word count vs the 150 floor** (`indexable_word_count`/`THIN_CONTENT_MIN_WORDS`,
  `thin_content_warnings`); the effective **robots state** (`page_robots_directive`) + WHY it's noindex
  (thin / eligibility pending / SEO toggle off / funnel page_type); internal links / breadcrumb; and Site-level
  eligibility (verified domain + Connect + `indexing.seo_enabled`).
- **Where:** the per-check pieces mostly EXIST as `*_warnings` helpers in `src/stripe_link/runtime/html.py`
  and are already returned by `/pages/render` as `warnings.page_health`. The analyzer would consolidate them
  into one scored report and surface it in the builder (and, if wanted, drive the deferred list-card SEO badge
  below).
- **Deferred sub-idea (2026-07-30 discussion): a per-page SEO/indexing BADGE on the Landing Pages list card**
  (Indexed / Thin — not indexed / Not indexed). Blocked on the same thing: the effective robots/thin status is
  computed at publish from the rendered HTML and is NOT on the page doc the list reads. To badge it, persist a
  tiny SEO summary on the page at publish (robots + `thin` flag + word count) **with a stream-filter guard** so
  writing it back doesn't re-trigger publish (page write → `should_publish_record` → re-publish loop). Chose
  "let it be" for now — the builder page-health panel already surfaces thin content when editing.
- **Why deferred:** nothing is broken; the raw signals already surface in the builder page-health panel. This
  is a visibility/UX polish layer. Noted 2026-07-30 at author request.

## Offer Semantic Model

### ⭐ HIGH — AI provider adapter (AI_AND_COMMERCE Phase 1) — MOVED 2026-09-27 to `## Commerce`

**This entry is now a pointer.** The adapter is Phase 1 of a seven-phase plan, and tracking it here —
inside the Offer Semantic Model section, as a gate on P4.1 — is what kept the whole AI plan invisible
for a month. See **"⭐⭐ HIGH — AI page generation (AI_AND_COMMERCE Part A)"** under `## Commerce` for
the phase mapping, the 2026-09-27 Bedrock measurements, the §A.7 field floor, and the slice order.
Everything below is the original sequencing note, kept because the gate history matters.

**Priority HIGH, but deliberately NOT next.** Author's sequencing 2026-08-30: pick this up
once the remaining modules are complete — the pre-launch work first (see "Media field
parity: video FILE upload + drag-reorder", tagged BEFORE LAUNCH).

**Note 2026-09-09: that specific gate has CLEARED.** Media field parity shipped and was verified
2026-09-02. The sequencing intent (finish the remaining modules first) still stands, but the one
blocker this entry named by name is done — so re-read the intent rather than treating this as
still-blocked.

**Note 2026-09-27: the sequencing intent has effectively cleared too.** "Finish the remaining modules
first" meant Parts B/C/D, and the audit found them substantially shipped under other entries. The
author moved to this plan deliberately on 2026-09-27.

**Why it is on the critical path at all:** it is the gate on the Offer Semantic Analyzer's
last phase. P1-P3 and P4.0 are SHIPPED; `smart_offer_slug` is already a thin wrapper over
`slug_from_model(analyze_offer(...))`. The only thing left is **P4.1, the AI enrichment
tier**, and per plans/OFFER_SEMANTIC_P4.md it deliberately does NOT build its own AI stack —
it reuses the provider adapter from `AI_AND_COMMERCE_ARCHITECTURE.md` §A.2. So "continue the
analyzer" actually means "build the provider adapter first". Recording that here so the real
first task is not mistaken for a small next step.

**Also unblocks:** P4.2a ad-copy generator (AI; a deterministic floor can ship without it),
P4.2c AI content (needs AI_AND_COMMERCE Part A page-gen too). NOT a blocker for P4.2b
Merchant feed, which is deterministic and gated on the Site object instead.

**Cost note:** §A.1 locks BYO AI key ("cost is the tenant's"), so text generation costs the
platform nothing — this is an engineering-time decision, not a COGS one.

**Do not start with P4.1.** Start by scoping AI_AND_COMMERCE Phase 1 (the provider adapter);
P4.1 is downstream of it.

### JSON-Schema ↔ model drift — RESOLVED 2026-07-28
- **Done (option (a) from the original note):** the model schema now lives in code as the single source of truth
  (`OFFER_SEMANTIC_MODEL_SCHEMA` in `src/stripe_link/domain/semantic_schema.py`), enforced by a small in-repo,
  dependency-free `check_schema` interpreter. `validate_semantic_model` now *is* the schema (no separate
  hand-written rules to drift), and a test locks `schemas/OfferSemanticModel.schema.json` equal to the code
  schema minus annotations — so validator, schema, and file cannot disagree. This is the contract P4.1 will hand
  to the AI provider's structured-output mode. No `jsonschema` dependency added.

### Semantic-model caching — write path still deferred to P4.1
- **Done in P4.0:** the `offer.semantic_model` field is now **reserved** — validated when present
  (`validate_offer_document`) and documented in `schemas/Offer.schema.json` — and the `resolve_semantic_model`
  read seam recomputes deterministically when it's absent/stale.
- **Still deferred (intentionally):** the cache **write** at offer-save, `generated_at` stamping, and
  invalidation-on-offer/product/brand-change. The deterministic model is cheap to recompute, so the cache only
  earns its keep once the **expensive AI enrichment** (P4.1) exists — build the write path then, alongside the
  enrichment flow, per the 2026-07-28 decision ("worry about cache when everything else is finalized").
- **Gated on:** P4.1 cannot start until the AI provider adapter exists — see the ⭐ HIGH entry at the top of this
  section, which the author sequenced AFTER the remaining modules (2026-08-30).
