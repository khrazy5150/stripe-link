"""An event that changes must reach the pages that show it, and a reminder must carry the way in.

Both found on one real event, 2026-12-14. The tenant uploaded their recording after publishing the
registration page, and the page went on saying "the host has not posted the link yet": a page bakes its
event in at publish and nothing re-rendered it. And the reminder for an automated event said "we'll send
the link shortly" to every registrant, because it looked only for a join link, which such an event never
has.
"""
import json
import pathlib
import unittest

from stripe_link.domain.event_pages import pages_showing_event, republish_pages_for_event
from stripe_link.domain.registration_email import registration_reminder, watch_url

ROOT = pathlib.Path(__file__).resolve().parents[1]
TENANT = "t1"


class Repo:
    def __init__(self, rows, id_field):
        self.rows = {row[id_field]: dict(row) for row in rows}
        self.id_field = id_field
        self.puts = []
        self.requests = []

    def list_for_tenant(self, tenant_id):
        return [dict(row) for row in self.rows.values()]

    def get(self, tenant_id, document_id):
        row = self.rows.get(document_id)
        return dict(row) if row else None

    def put(self, document):
        self.rows[document[self.id_field]] = dict(document)
        self.puts.append(dict(document))
        return document

    def request_republish(self, tenant_id, document_id, *, now, drafts=False):
        """The narrow update: one attribute, only while the page is still published (or, when drafts
        are asked for, still a draft)."""
        row = self.rows.get(document_id)
        if row is None or row.get("status") not in (("published", "draft") if drafts else ("published",)):
            return False
        row["republish_requested_at"] = now
        self.requests.append((document_id, now))
        return True


def world():
    products = Repo([
        {"product_id": "p_event", "lead_capture": {"event_id": "ev_1"}},
        {"product_id": "p_other_event", "lead_capture": {"event_id": "ev_2"}},
        {"product_id": "p_plain"},
    ], "product_id")
    offers = Repo([
        {"offer_id": "o_event", "items": [{"product_id": "p_event", "price_id": "x", "quantity": 1}]},
        {"offer_id": "o_other", "items": [{"product_id": "p_other_event", "price_id": "x", "quantity": 1}]},
        {"offer_id": "o_plain", "items": [{"product_id": "p_plain", "price_id": "x", "quantity": 1}]},
    ], "offer_id")
    pages = Repo([
        {"page_id": "pg_live", "offer_id": "o_event", "status": "published", "updated_at": 1},
        {"page_id": "pg_draft", "offer_id": "o_event", "status": "draft", "updated_at": 1},
        {"page_id": "pg_other", "offer_id": "o_other", "status": "published", "updated_at": 1},
        {"page_id": "pg_plain", "offer_id": "o_plain", "status": "published", "updated_at": 1},
        {"page_id": "pg_archived", "offer_id": "o_event", "status": "archived", "updated_at": 1},
    ], "page_id")
    return products, offers, pages


class WhichPagesShowAnEventTests(unittest.TestCase):
    def find(self, event_id):
        products, offers, pages = world()
        return pages_showing_event(TENANT, event_id, products_repo=products, offers_repo=offers,
                                   pages_repo=pages)

    def test_the_published_page_whose_offer_registers_for_it(self):
        self.assertEqual(["pg_live"], self.find("ev_1"))

    def test_a_draft_is_left_alone_unless_asked_for(self):
        """The horizon sweep renews what visitors are served, and asks only for published pages."""
        self.assertNotIn("pg_draft", self.find("ev_1"))

    def test_a_draft_is_found_when_drafts_are_asked_for(self):
        """A draft has a stored preview, and that goes stale exactly as a published page does
        (plans/WEBINAR_SALES.md §25.17)."""
        products, offers, pages = world()
        found = pages_showing_event(TENANT, "ev_1", products_repo=products, offers_repo=offers,
                                    pages_repo=pages, drafts=True)
        self.assertEqual(["pg_live", "pg_draft"], found)

    def test_an_archived_page_is_never_found(self):
        products, offers, pages = world()
        for drafts in (False, True):
            self.assertNotIn("pg_archived", pages_showing_event(
                TENANT, "ev_1", products_repo=products, offers_repo=offers, pages_repo=pages, drafts=drafts))

    def test_another_events_page_is_not_touched(self):
        self.assertEqual(["pg_other"], self.find("ev_2"))

    def test_an_event_nothing_registers_for_finds_nothing(self):
        self.assertEqual([], self.find("ev_unknown"))

    def test_no_event_id_finds_nothing_rather_than_everything(self):
        """Every plain product has an EMPTY event id. Matching "" would republish the whole tenant."""
        self.assertEqual([], self.find(""))


class SavingAnEventRepublishesItsPagesTests(unittest.TestCase):
    def test_both_modes_are_walked_and_no_page_is_written_back(self):
        """A request, never a re-put (plans/WEBINAR_SALES.md §7.3): re-putting a page the tenant is
        editing is how a re-render undid a save or reversed an unpublish."""
        worlds = {"test": world(), "live": world()}
        done = republish_pages_for_event(TENANT, "ev_1", repositories_for=worlds.__getitem__, now=500)
        self.assertEqual(["test:pg_live", "test:pg_draft", "live:pg_live", "live:pg_draft"], done)
        for mode in ("test", "live"):
            products, offers, pages = worlds[mode]
            self.assertEqual([("pg_live", 500), ("pg_draft", 500)], pages.requests)
            # THE DRAFT'S PREVIEW IS ASKED FOR, AND THE DRAFT STAYS A DRAFT (§25.17): the author saved
            # their webinar and the preview still served the page as rendered before the save.
            self.assertEqual(pages.rows["pg_draft"], {"page_id": "pg_draft", "offer_id": "o_event", "status": "draft",
                                                      "updated_at": 1, "republish_requested_at": 500})
            self.assertNotIn("republish_requested_at", pages.rows["pg_archived"])
            self.assertEqual(pages.rows["pg_live"], {"page_id": "pg_live", "offer_id": "o_event", "status": "published",
                                                     "updated_at": 1, "republish_requested_at": 500})
            self.assertEqual(([], [], []), (pages.puts, products.puts, offers.puts))

    def test_a_page_unpublished_between_the_search_and_the_request_stays_unpublished(self):
        """The tenant's unpublish racing the re-render: nothing is written back, so the page stays
        the draft its tenant made it. What is asked for is that draft's preview, which is all the
        render of a draft produces."""
        products, offers, pages = world()

        class Racing(Repo):
            def list_for_tenant(inner, tenant_id):
                rows = Repo.list_for_tenant(inner, tenant_id)        # the search sees it published...
                inner.rows["pg_live"]["status"] = "draft"             # ...and the tenant unpublishes
                return rows

        racing = Racing(list(pages.rows.values()), "page_id")
        done = republish_pages_for_event(TENANT, "ev_1", repositories_for=lambda mode: (products, offers, racing), now=9)
        self.assertEqual([], racing.puts)
        self.assertEqual(racing.rows["pg_live"]["status"], "draft")
        self.assertIn("test:pg_live", done)

    def test_a_page_archived_between_the_search_and_the_request_is_not_asked_for(self):
        """The request is conditional: a page that is gone from use is refused and nothing is written."""
        products, offers, pages = world()

        class Racing(Repo):
            def list_for_tenant(inner, tenant_id):
                rows = Repo.list_for_tenant(inner, tenant_id)
                inner.rows["pg_live"]["status"] = "archived"
                inner.rows["pg_draft"]["status"] = "archived"
                return rows

        racing = Racing(list(pages.rows.values()), "page_id")
        done = republish_pages_for_event(TENANT, "ev_1", repositories_for=lambda mode: (products, offers, racing), now=9)
        self.assertEqual(([], [], []), (done, racing.requests, racing.puts))
        self.assertNotIn("republish_requested_at", racing.rows["pg_live"])

    def test_a_repository_that_could_only_re_put_is_refused_rather_than_used(self):
        products, offers, pages = world()

        class NoNarrow:
            def __init__(self, inner):
                self.inner, self.puts = inner, []
            list_for_tenant = lambda self, tenant_id: self.inner.list_for_tenant(tenant_id)   # noqa: E731
            get = lambda self, tenant_id, page_id: self.inner.get(tenant_id, page_id)         # noqa: E731
            put = lambda self, document: self.puts.append(document)                           # noqa: E731

        old = NoNarrow(pages)
        with self.assertLogs("stripe_link.domain.event_pages", level="ERROR"):
            done = republish_pages_for_event(TENANT, "ev_1", repositories_for=lambda mode: (products, offers, old), now=9)
        self.assertEqual(([], []), (done, old.puts))

    def test_one_mode_failing_does_not_stop_the_other(self):
        live = world()

        def repositories_for(mode):
            if mode == "test":
                raise RuntimeError("no table")
            return live

        with self.assertLogs("stripe_link.domain.event_pages", level="ERROR"):
            done = republish_pages_for_event(TENANT, "ev_1", repositories_for=repositories_for, now=5)
        self.assertEqual(["live:pg_live", "live:pg_draft"], done)

    def test_the_handler_republishes_on_a_save_and_only_then(self):
        from handlers import events as handler_module

        class Events:
            def get(self, tenant_id, event_id):
                return None

            def put(self, document):
                return document

            def put_if_revision(self, document, *, expected):
                return True

            def list_for_tenant(self, tenant_id):
                return []

        calls = []
        body = {"schema_version": "1.0", "document_type": "event", "tenant_id": TENANT,
                "event_id": "ev_1", "title": "Session", "occurrences": []}
        response = handler_module.handler(
            {"httpMethod": "POST", "body": json.dumps(body)}, None, events_repo=Events(),
            republish_fn=lambda tenant_id, event_id: calls.append((tenant_id, event_id)))
        self.assertEqual(201, response["statusCode"])
        self.assertEqual([(TENANT, "ev_1")], calls)

        calls.clear()
        refused = handler_module.handler(
            {"httpMethod": "POST", "body": json.dumps({"tenant_id": TENANT, "event_id": "ev_1"})}, None,
            events_repo=Events(), republish_fn=lambda *a: calls.append(a))
        self.assertNotEqual(201, refused["statusCode"])
        self.assertEqual([], calls, "a save that was refused changed nothing, so nothing is re-rendered")

        calls.clear()
        handler_module.handler(
            {"httpMethod": "GET", "queryStringParameters": {"tenant_id": TENANT}}, None,
            events_repo=Events(), republish_fn=lambda *a: calls.append(a))
        self.assertEqual([], calls)

    def test_a_failed_republish_does_not_fail_the_save(self):
        from stripe_link.document_route import save_document

        class Events:
            def put(self, document):
                return document

        def explode(saved):
            raise RuntimeError("pages table unreachable")

        with self.assertLogs("stripe_link.document_route", level="WARNING"):
            response = save_document({"body": json.dumps({"tenant_id": TENANT})}, Events(),
                                     lambda document: None, "event", "invalid_event", on_saved=explode)
        self.assertEqual(201, response["statusCode"])

    def test_the_events_function_is_granted_what_the_republish_reaches(self):
        template = (ROOT / "template.yaml").read_text(encoding="utf-8")
        block = template[template.index("  EventsFunction:"):template.index("  ReviewsPublicFunction:")]
        self.assertIn('DynamoDBCrudPolicy:\n            TableName: !ImportValue {Fn::Sub: '
                      '"${ProjectPrefix}-data-${Environment}:PagesTable"}', block)
        for table in ("ProductsTable", "OffersTable"):
            self.assertIn('DynamoDBReadPolicy:\n            TableName: !ImportValue {Fn::Sub: '
                          f'"${{ProjectPrefix}}-data-${{Environment}}:{table}"}}', block)


AUTO = {"title": "Session", "delivery": "auto", "video_url": "https://cdn.example/v.mp4"}
LIVE = {"title": "Session", "delivery": "live"}
OCCURRENCE = {"occurrence_id": "occ_1", "starts_at": 1_900_000_000, "timezone": "UTC"}


class TheRequestIsConditionalInTheTableTests(unittest.TestCase):
    """The real repository's narrow update, against a recording table."""

    def ask(self, **kwargs):
        from stripe_link.repositories.documents import DynamoDocumentRepository

        class Table:
            calls = []

            def update_item(self, **call):
                self.calls.append(call)

        table = Table()
        repo = DynamoDocumentRepository("jb-pages-dev", document_type="PAGE", id_field="page_id", table=table, mode="test")
        self.assertTrue(repo.request_republish(TENANT, "pg_1", now=7, **kwargs))
        return table.calls[0]

    def test_by_default_only_a_published_page(self):
        call = self.ask()
        self.assertEqual(call["ConditionExpression"], "attribute_exists(PK) AND #s = :published")
        self.assertEqual(call["ExpressionAttributeValues"], {":now": 7, ":published": "published"})

    def test_with_drafts_a_published_or_draft_page_and_never_an_archived_one(self):
        call = self.ask(drafts=True)
        self.assertEqual(call["ConditionExpression"], "attribute_exists(PK) AND #s IN (:published, :draft)")
        self.assertEqual(call["ExpressionAttributeValues"], {":now": 7, ":published": "published", ":draft": "draft"})

    def test_it_sets_one_attribute_and_nothing_else(self):
        for kwargs in ({}, {"drafts": True}):
            call = self.ask(**kwargs)
            self.assertEqual(call["UpdateExpression"], "SET #r = :now")
            self.assertEqual(call["ExpressionAttributeNames"], {"#r": "republish_requested_at", "#s": "status"})


class TheReminderCarriesTheWayInTests(unittest.TestCase):
    def test_an_automated_event_links_back_to_the_registration_page(self):
        link = watch_url(AUTO, "https://shop.example/webinar", "lead_1", "tok")
        message = registration_reminder(AUTO, OCCURRENCE, 60, name="Sam", watch_url=link)
        self.assertEqual("https://shop.example/webinar?r=lead_1&k=tok", link)
        self.assertIn(link.replace("&", "&amp;"), message["html"])
        self.assertIn(f"Join here: {link}", message["text"])
        self.assertNotIn("send the link", message["text"])

    def test_an_automated_event_never_promises_a_link_that_is_not_coming(self):
        """A registration made before the page address was kept has nothing to build a link from."""
        message = registration_reminder(AUTO, OCCURRENCE, 60, watch_url=watch_url(AUTO, "", "lead_1", "tok"))
        for body in (message["text"], message["html"]):
            self.assertNotIn("send the link", body)
            self.assertIn("page you registered on", body)

    def test_a_live_event_keeps_its_join_link(self):
        event = {**LIVE, "join_url": "https://meet.example/room"}
        self.assertEqual("", watch_url(event, "https://shop.example/webinar", "lead_1", "tok"))
        message = registration_reminder(event, OCCURRENCE, 60)
        self.assertIn("Join here: https://meet.example/room", message["text"])

    def test_a_live_event_with_no_link_yet_still_says_one_is_coming(self):
        self.assertIn("We'll send the link shortly.", registration_reminder(LIVE, OCCURRENCE, 60)["text"])

    def test_the_sweep_hands_the_registrants_own_link_to_the_mail(self):
        from handlers import event_reminders

        class Leads:
            def list_for_tenant(self, tenant_id):
                return [{"lead_id": "lead_1", "attend_token": "tok", "occurrence_id": "occ_1",
                         "event_id": "ev_1", "page_id": "pg", "stripe_mode": "test", "status": "new",
                         "page_url": "https://shop.example/webinar",
                         "fields": {"email": "jane@example.com", "name": "Jane"}}]

        registrant = event_reminders._registrants_for(Leads(), TENANT, "occ_1", "ev_1")[0]
        self.assertEqual("https://shop.example/webinar?r=lead_1&k=tok",
                         watch_url(AUTO, registrant["page_url"], registrant["lead_id"],
                                   registrant["attend_token"]))
        source = (ROOT / "src/handlers/event_reminders.py").read_text(encoding="utf-8")
        self.assertIn("watch_url=watch_url(record,", source)


class TheRegistrationRemembersItsPageTests(unittest.TestCase):
    """The reminder sweep has no request to read an address from. The lead has to carry it."""

    def register(self, headers, **body):
        from handlers.leads import handler
        from tests.fakes import FakeDocumentRepository
        from tests.test_lead_capture import _offer, _product

        leads = FakeDocumentRepository("lead_id")
        offers = FakeDocumentRepository("offer_id")
        products = FakeDocumentRepository("product_id")
        events = FakeDocumentRepository("event_id")
        from tests.registration_fixtures import page_in, registering_product, store_over

        offers.put(_offer())
        products.put(registering_product())
        events.put({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1",
                    "event_id": "ev_1", "title": "Session",
                    "occurrences": [{"occurrence_id": "o1", "starts_at": 1_800_086_400}]})
        payload = {"tenant_id": "t1", "offer_id": "off_1", "page_id": "pg_1",
                   "fields": {"email": "jane@example.com"}, **body}
        response = handler(
            {"httpMethod": "POST", "body": json.dumps(payload), "headers": headers,
             "requestContext": {"identity": {"sourceIp": "1.2.3.4"}}}, None,
            leads_repo=leads, offers_repo=offers, products_repo=products,
            notifications_repo=FakeDocumentRepository("notification_id"), events_repo=events,
            now_fn=lambda: 1_800_000_000, sittings=store_over(leads, events),
            # This test is about the address that is KEPT; that the address serves test mode is given.
            served_mode=lambda *a: "test", page_in=page_in)
        self.assertEqual(201, response["statusCode"])
        return leads.list_for_tenant("t1")[0]

    def test_a_registration_keeps_the_page_it_was_made_on(self):
        lead = self.register({"Referer": "https://shop.example/"}, event_id="ev_1", occurrence_id="o1",
                             page_url="https://shop.example/webinar?utm=x")
        self.assertEqual("https://shop.example/webinar", lead["page_url"])

    def test_an_ordinary_lead_does_not(self):
        lead = self.register({"Referer": "https://shop.example/"},
                             page_url="https://shop.example/webinar")
        self.assertNotIn("page_url", lead)


class TheLinkOpensAWebinarRoomTests(unittest.TestCase):
    """The mail says "Join the session" and landed a registrant at the top of the sales page, with the
    form they had already filled in and nowhere to watch. For them the page is a room with one job at a
    time: reserved, starting soon, in progress, ended, and a replay when the host offers one."""

    @classmethod
    def setUpClass(cls):
        from stripe_link.runtime import webinar_room

        cls.room = webinar_room
        cls.source = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")
        cls.script = "\n".join(webinar_room.ROOM_SCRIPT_LINES)
        cls.markup = webinar_room.render_webinar_room("Build <a> list")

    def test_it_has_a_panel_for_every_state(self):
        for panel in ("registered", "soon", "live", "ended", "replay"):
            self.assertIn(f'data-room-panel="{panel}" hidden', self.markup)

    def test_every_panel_starts_hidden_so_a_stranger_never_sees_the_room(self):
        self.assertEqual(self.markup.count("data-room-panel="), self.markup.count('" hidden>\n          <p'))

    def test_the_title_is_escaped(self):
        self.assertIn("Build &lt;a&gt; list", self.markup)
        self.assertNotIn("<a> list", self.markup)

    def test_it_adds_no_headings_to_the_sales_pages_outline(self):
        import re

        self.assertIsNone(re.search(r"<h[1-6]\b", self.markup))

    def test_it_never_uses_a_merchant_word(self):
        for word in ("upsell", "downsell", "order bump", "funnel", "postage"):
            self.assertNotIn(word, self.markup.lower())

    def test_the_calendar_offers_the_three_clients_and_a_file(self):
        for name in ("google", "apple", "outlook", "ics"):
            self.assertIn(f'data-room-cal-link="{name}"', self.markup)
        self.assertIn("calendar.google.com/calendar/render?action=TEMPLATE", self.script)
        self.assertIn("outlook.live.com/calendar/0/deeplink/compose", self.script)

    def test_the_calendar_file_is_the_servers_own_with_the_personal_link_added(self):
        self.assertIn("session.ics.replace('STATUS:CONFIRMED'", self.script)
        self.assertIn("icsFold('URL:' + here)", self.script)

    def test_playback_is_counted_by_the_player_and_told_as_soon_as_it_is_five_seconds(self):
        """plans/WEBINAR_SALES.md §17.10: a second is counted only while the recording is running and
        its position has moved, so opening, pausing and scrubbing add nothing."""
        self.assertIn("const playhead = film && !film.paused && !film.seeking ? film.currentTime : -1;", self.script)
        # Seconds the recording moved, not runs of the loop: runs called three seconds "watched" on DEV.
        self.assertIn("if (playhead > roomPlayedAt && roomPlayedAt >= 0) roomPlayed += "
                      "Math.min(playhead - roomPlayedAt, 1.5);", self.script)
        self.assertNotIn("roomPlayed += 1;", self.script)
        self.assertIn("if (!roomPlayedTold && roomPlayed >= 5) { roomPlayedTold = true; roomAskedAt = 0; }", self.script)
        self.assertIn("{ played: Math.floor(roomPlayed) }", self.script)

    def test_a_replay_beacon_never_claims_the_scheduled_session(self):
        # The watch beacon belongs to the running session's panel; everything after it is `action: 'room'`.
        self.assertIn("if (live && (!live.paused || keep === 'final') && roomPanel === 'live') return roomSend(", self.script)
        self.assertIn("const after = Object.assign({ action: 'room', played: Math.floor(roomPlayed) }", self.script)
        self.assertIn("return roomSend(Object.assign({}, roomPanel === 'live' ? seen : {}, after), keep);", self.script)

    def test_the_room_learns_of_a_purchase_made_in_the_other_tab_by_itself(self):
        """Asked more often for fifteen minutes after the buy button opened checkout, and at once when
        the registrant comes back to this tab. No reload, and the recording is never touched."""
        self.assertIn("roomBuyUntil = Math.floor(Date.now() / 1000) + roomSkew + 900;", self.script)
        self.assertIn("const paying = now < roomBuyUntil && !(roomState && roomState.bought);", self.script)
        self.assertIn("(waiting || due ? 5 : (paying ? 10 : 30))", self.script)
        # Coming back asks at once -- and since §26.20 a waiting room does too, so a session cancelled
        # while the tab was away is known when it is looked at again.
        # A live-delivery waiting room asks nothing, as before (§26.22: it is outside that correction).
        self.assertIn("document.addEventListener('visibilitychange', () => { if (!document.hidden && roomPanel "
                      "&& roomOn() && (recordedOnly || roomPanel !== 'registered')) "
                      "roomAsk(Math.floor(Date.now() / 1000) + roomSkew); });", self.script)

    def test_checkout_still_opens_in_a_tab_of_its_own(self):
        self.assertIn("const tab = window.open('', '_blank');", self.script)
        self.assertIn("tab.opener = null; tab.location = body.checkout_url;", self.script)

    def test_the_offer_is_shown_when_the_server_sends_it_not_when_the_page_guesses(self):
        self.assertIn("const due = Boolean(roomState && !roomState.offer && roomState.offer_due_at && now >= roomState.offer_due_at);",
                      self.script)

    def test_the_credential_is_taken_off_the_address_and_kept_for_the_tab(self):
        self.assertIn("window.sessionStorage.setItem(regStore, JSON.stringify({ r: regId, k: regKey, o: regParams.get('o') || '' }));",
                      self.source)
        self.assertIn("shown.delete('r'); shown.delete('k');", self.source)
        self.assertIn("window.history.replaceState(null, '', window.location.pathname", self.source)
        self.assertNotIn("localStorage.setItem(regStore", self.source, "this tab only, never the whole browser")

    def test_an_event_page_tells_other_sites_no_more_than_its_origin(self):
        from stripe_link.runtime import html

        self.assertEqual(html.EVENT_REFERRER_META, '  <meta name="referrer" content="strict-origin">')
        before_title = self.source.index('(EVENT_REFERRER_META if "data-event-cta" in body else ""),')
        head = self.source.index('"  <meta charset=\\"utf-8\\">",')
        self.assertLess(head, before_title)
        self.assertLess(before_title, self.source.index('"  <style>",', head), "before anything the head loads")

    def test_the_state_is_chosen_from_the_registrants_own_sitting(self):
        # The server's session, then the link's; the page's own list only for a link that names none
        # (§26.20: a named session is never replaced by another; tests/test_webinar_cancelled_link.py).
        self.assertIn("const wanted = (told && told.id) || regWanted;", self.script)
        self.assertIn("if (!wanted) return slPickSession(sessions, '', now);", self.script)
        # A live-delivery webinar picks exactly as it always did (§26.22: out of that correction's scope).
        self.assertIn("if (!recordedOnly) return slPickSession(sessions, regWanted, now);", self.script)
        self.assertEqual(self.script.count("slPickSession("), 2, "those two callers and no other")
        self.assertIn("list.find((s) => s.id && s.id === wanted)", "\n".join(self.room.PURCHASE_RETURN_SCRIPT_LINES))
        self.assertIn(f"left > {self.room.STARTING_SOON_SECONDS} ? 'registered'", self.script)

    def test_the_one_player_is_moved_into_the_room_not_copied(self):
        self.assertIn("slot.appendChild(screen);", self.script)
        self.assertNotIn("cloneNode", self.script)

    def test_the_replay_shows_only_while_its_window_is_open(self):
        self.assertIn("const open = session.replay_until > now && (!recordedOnly || Boolean(roomState && roomState.phase === 'replay'));", self.script)
        # And what it plays is the server's to give, not the page's to hold.
        self.assertNotIn("replaySrc", self.script)
        self.assertIn("roomState.recording.src", self.script)
        self.assertIn("data-room-replay hidden", self.markup)

    def test_only_a_registrant_who_still_holds_the_seat_is_in_the_room(self):
        # ...and is in it whenever the link names a session, listed here or not: a cancelled session is
        # no longer listed, and that is when the room has something to say (§26.20).
        # (A prerecorded webinar's link only: a live-delivery room is its page's list, as before.)
        self.assertIn("const roomOn = () => Boolean(room && knownRegistrant && !seatGivenBack\n"
                      "          && (sessions.length || (recordedOnly && (regWanted || roomState))));", self.script)
        self.assertIn("const state = roomOn() ? 'room'", self.source)

    def test_the_gate_hands_the_page_back_if_the_stage_never_appears(self):
        from stripe_link.runtime.html import WATCH_GATE_SCRIPT

        self.assertIn("classList.add('sl-watch')", WATCH_GATE_SCRIPT)
        self.assertIn("if(!document.querySelector('.sl-watch-stage'))d.classList.remove('sl-watch')",
                      WATCH_GATE_SCRIPT)

    def test_only_a_page_with_an_event_carries_the_gate(self):
        self.assertIn('(WATCH_GATE_SCRIPT if "data-event-cta" in body else ""),', self.source)

    def test_cancelling_hands_the_sales_page_back(self):
        self.assertIn("document.documentElement.classList.remove('sl-watch');", self.source)

    def test_the_player_reads_its_window_when_asked_not_when_loaded(self):
        """Opened before the start, it kept the window of whichever sitting the page was published
        against, and seated the registrant at the END of the recording when theirs began."""
        self.assertNotIn('"        const startsAt = Number(autoPlayer.dataset.startsAt) || 0;",', self.source)

    def test_the_link_names_the_sitting(self):
        self.assertEqual("https://shop.example/webinar?r=lead_1&k=tok&o=occ_1",
                         watch_url(AUTO, "https://shop.example/webinar", "lead_1", "tok", "occ_1"))


class TheSessionPlayerIsABroadcastTests(unittest.TestCase):
    """Author, 2026-12-15: "the video must auto play AND the controls removed except for the fullscreen
    button"."""

    @classmethod
    def setUpClass(cls):
        from stripe_link.runtime.html import render_event_live

        cls.source = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")
        cls.markup = render_event_live(
            {"delivery": "auto", "video_url": "https://cdn.example/v.mp4", "duration_minutes": 20},
            {"occurrence_id": "o1", "starts_at": 1_900_000_000}, None)
        cls.video = cls.markup[cls.markup.index("<video"):cls.markup.index("</video>")]

    def test_it_has_no_transport_controls(self):
        self.assertNotIn("controls", self.video)

    def test_full_screen_is_the_control_it_keeps(self):
        self.assertIn('data-screen-full aria-label="Full screen"', self.markup)
        self.assertEqual(2, self.markup.count("<button"), "full screen, and the nudge a browser may force")

    def test_it_never_starts_behind_the_sign_up_form(self):
        """The element is in every visitor's page, hidden. The attribute would play an hour of sound
        behind a form; the script starts it only when a session is on AND it is on screen."""
        self.assertNotIn("autoplay", self.video)
        self.assertIn('preload="metadata"', self.video)
        self.assertIn("&& autoPlayer.offsetParent !== null && Boolean(autoPlayer.getAttribute('src'));",
                      self.source)

    def test_it_starts_itself_and_falls_back_to_muted_when_sound_is_refused(self):
        # Once a second, as before; the same tick now also keeps a RUNNING player in step (§26.36).
        self.assertIn("setInterval(() => { keepOnAir(); keepInStep(); }, 1000);", self.source)
        self.assertIn("autoPlayer.muted = true;", self.source)
        self.assertIn("'Tap to play' : 'Tap for sound'", self.source)

    def test_starting_late_still_lands_at_the_live_edge(self):
        self.assertIn("autoPlayer.addEventListener('play', seat);", self.source)

    def test_it_stops_when_the_session_does(self):
        self.assertIn("else if (!autoPlayer.paused) { autoPlayer.pause(); }", self.source)


class TheRegistrationDialogIsCentredTests(unittest.TestCase):
    def test_the_reset_does_not_leave_it_in_the_corner(self):
        """`*{margin:0}` removes the browser default that centres a modal dialog."""
        import re

        source = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")
        rule = re.search(r"\.sl-lead-dialog\{[^}]*\}", source).group(0)
        self.assertIn("margin:auto", rule)
        self.assertIn("overflow-y:auto", rule)
        self.assertIn("max-height:calc(100vh - 3.2rem)", rule)


class ReplayIsTheHostsChoiceTests(unittest.TestCase):
    def setUp(self):
        from stripe_link.domain import events

        self.events = events
        self.occurrence = {"occurrence_id": "o1", "starts_at": 1_900_000_000}
        self.event = {"delivery": "auto", "video_url": "https://cdn.example/v.mp4", "duration_minutes": 60}

    def test_there_is_none_unless_the_host_turns_it_on(self):
        self.assertEqual(0, self.events.replay_until(self.event, self.occurrence))
        self.assertEqual("", self.events.replay_source(self.event))

    def test_it_closes_the_chosen_number_of_days_after_the_END(self):
        event = {**self.event, "replay_days": 2}
        self.assertEqual(1_900_000_000 + 3600 + 2 * 86_400, self.events.replay_until(event, self.occurrence))
        self.assertEqual("https://cdn.example/v.mp4", self.events.replay_source(event))

    def test_a_live_event_has_nothing_to_replay(self):
        event = {**self.event, "delivery": "live", "replay_days": 7}
        self.assertEqual(0, self.events.replay_until(event, self.occurrence))

    def test_no_recording_means_no_replay(self):
        self.assertEqual(0, self.events.replay_until({"delivery": "auto", "replay_days": 7}, self.occurrence))

    def test_nonsense_is_no_replay_and_a_typo_is_bounded(self):
        for bad in (True, "soon", -3, None):
            self.assertEqual(0, self.events.replay_days({"replay_days": bad}))
        self.assertEqual(self.events.MAX_REPLAY_DAYS, self.events.replay_days({"replay_days": 99_999}))

    def test_the_document_refuses_what_the_rule_would_only_tolerate(self):
        from stripe_link.domain.documents import DocumentValidationError, validate_event

        base = {"schema_version": "1.0", "document_type": "event", "tenant_id": TENANT, "event_id": "ev_1",
                "title": "Session", "occurrences": []}
        validate_event({**base, "replay_days": 7})
        validate_event({**base, "replay_days": 0})
        for bad in (-1, 1.5, True, 366, "7"):
            with self.assertRaises(DocumentValidationError):
                validate_event({**base, "replay_days": bad})


if __name__ == "__main__":
    unittest.main()
