import { defineStore } from "pinia";
import { apiRequest, getTenantId } from "../api/client";

// Scheduled events — a webinar and the occurrences it runs at (plans/WEBINAR.md P1). An event is the thing;
// an occurrence is one running of it. Registrations are LEADS pointing at an occurrence, so they live in the
// leads store, not here.
//
// NOT per-environment, unlike collections: an event carries no Stripe state, and a tenant flipping between
// test and live should not find their sessions have vanished.
export const useEventsStore = defineStore("events", {
  state: () => ({ events: [], loaded: false, loading: false, error: "", offers: [], offersError: "" }),
  getters: {
    byId: (state) => (eventId) => state.events.find((e) => e.event_id === eventId) || null,
  },
  actions: {
    async ensureLoaded() {
      if (!this.loaded && !this.loading) await this.load();
    },
    async load() {
      this.loading = true;
      this.error = "";
      try {
        const body = await apiRequest("/events");
        this.events = Array.isArray(body.events) ? body.events : [];
        this.loaded = true;
      } catch (error) {
        this.error = error.message || "Failed to load events.";
      } finally {
        this.loading = false;
      }
    },
    // The offers a webinar room could show. Offers ARE per-mode (they hold Stripe prices), so this is the
    // list for the mode the dashboard is in, reloaded each time the editor opens. Whether an offer can be
    // sold from a room is the server's answer at save, not a guess made here from a list.
    async loadOffers() {
      this.offersError = "";
      try {
        const body = await apiRequest("/offers");
        this.offers = (Array.isArray(body.offers) ? body.offers : [])
          .filter((offer) => offer.status !== "archived")
          .map((offer) => ({ offer_id: offer.offer_id, name: offer.name || offer.offer_id }));
      } catch (error) {
        this.offersError = error.message || "Could not load your offers.";
      }
    },
    async save(document, { confirm = "" } = {}) {
      // Stamped HERE rather than in the editor, so every caller gets it and only one place can forget.
      // `validate_event` requires it, and without it the save failed with "tenant_id must be a non-empty
      // string" -- a message about a field no tenant ever sees (reported 2026-10-14).
      // `confirm` answers a question the server asked on the previous attempt (a recording-length change
      // that moves booked sessions' end times). It is never sent on a first save.
      const body = await apiRequest("/events", {
        method: "POST", body: { ...document, tenant_id: document.tenant_id || getTenantId() },
        params: confirm ? { confirm } : {},
      });
      const saved = body.event || document;
      const index = this.events.findIndex((e) => e.event_id === saved.event_id);
      if (index >= 0) this.events.splice(index, 1, saved);
      else this.events.push(saved);
      return saved;
    },
    // What a schedule WOULD produce, before it is saved. The server computes it, time zones and clock
    // changes included, so the editor never shows a session the page would not.
    // `length` is {duration_minutes, duration_seconds?} as the event would be saved with them, so the
    // overlap the preview reports is measured against the same length the save will be.
    async previewSchedule(schedule, length) {
      const fields = typeof length === "object" && length ? length : { duration_minutes: length };
      const body = await apiRequest("/events/schedule-preview", { method: "POST", body: { schedule, ...fields } });
      return Array.isArray(body.sessions) ? body.sessions : [];
    },
    // Booked and upcoming sessions with THIS mode's own counts (the request carries the dashboard's mode).
    // `recount` names one session whose figures the server rebuilds from the facts and returns beside
    // the list (plans/WEBINAR_SALES.md §9.3). It reads; it corrects nothing.
    async loadSessions(eventId, { recount = "" } = {}) {
      return apiRequest(`/events/${encodeURIComponent(eventId)}/sessions`, recount ? { params: { recount } } : {});
    },
    async cancelSession(eventId, occurrenceId) {
      const body = await apiRequest(
        `/events/${encodeURIComponent(eventId)}/sessions/${encodeURIComponent(occurrenceId)}/cancel`,
        { method: "POST", body: {} });
      if (body.event) {
        const index = this.events.findIndex((e) => e.event_id === body.event.event_id);
        if (index >= 0) this.events.splice(index, 1, body.event);
      }
      return body;
    },
    // A copy the server returned to somebody else's save (the Webinar Builder saves through its own
    // sequencing): the list shows it without a reload.
    upsert(saved) {
      if (!saved?.event_id) return;
      const index = this.events.findIndex((e) => e.event_id === saved.event_id);
      if (index >= 0) this.events.splice(index, 1, saved);
      else this.events.push(saved);
    },
    async remove(eventId) {
      await apiRequest(`/events/${encodeURIComponent(eventId)}`, { method: "DELETE" });
      this.events = this.events.filter((e) => e.event_id !== eventId);
    },
    reset() {
      this.events = [];
      this.loaded = false;
      this.error = "";
    },
  },
});
