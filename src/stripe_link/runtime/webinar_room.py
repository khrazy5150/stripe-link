"""The webinar room: what a REGISTRANT sees when they follow the link in their mail.

The registration page is a sales page. The link in a confirmation says "Join the session", and landing a
registrant on the pitch they already accepted -- with the session several screens down -- was the wrong
answer (found on a real confirmation, 2026-12-14). For them the page becomes a room with one job at a
time, chosen by THEIR clock, because a published page is a static artifact:

    reserved  ->  starting soon  ->  in progress  ->  ended  (->  replay, when the host offers one)

Everything here is presentation. Which sitting is theirs is on the link; when it starts, when it ends and
until when a replay may be watched are baked onto the page as data by the renderer, from the domain. The
script chooses a panel and fills in numbers. It decides nothing the server has to honour: registration is
still refused by the server on its own clock, and attendance is still counted from the beacon.

WHAT THE PAGE DOES NOT HOLD (plans/WEBINAR_SALES.md §7.1). The recording's address and the offer are not
in the artifact. The room asks the registrant endpoint with the credential on the link, and is told the
state of ITS session: the recording while it or its replay is open, the offer once it has started, and
whether this registrant already bought it. The script reveals the offer at the moment the session
reaches it, which is the session's moment and not the viewer's, so a refresh or a late arrival changes
nothing. The price shown is the one the server will charge; the button asks the server, which decides.

Kept out of `runtime/html.py` for the reason `slot_picker` is: a self-contained component with its own
markup, styles and script, which that file composes rather than contains.

BUYER-FACING COPY. Nothing in here names a funnel, an upsell or any other merchant term.
"""
from __future__ import annotations

from html import escape
from typing import Any

# The last stretch before the start, when "17 days" has become "stay where you are".
STARTING_SOON_SECONDS = 300

_ICON = {
    "check": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="currentColor"/>'
             '<path d="M7 12.5l3.2 3.2L17 9" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round"'
             ' stroke-linejoin="round"/></svg>',
    "calendar": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"'
                ' stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="5" width="17" height="15" rx="3"/>'
                '<path d="M3.5 10h17M8 3v4M16 3v4"/></svg>',
    "mail": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"'
            ' stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5.5" width="18" height="13" rx="2.5"/>'
            '<path d="M3.5 7l8.5 6 8.5-6"/></svg>',
    "play": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"'
            ' stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/>'
            '<path d="M10.2 8.6v6.8l5.4-3.4z" fill="currentColor" stroke="none"/></svg>',
    "screen": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"'
              ' stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4.5" width="18" height="12" rx="2.5"/>'
              '<path d="M9 20h6M12 16.5V20"/><path d="M10.6 8.2v4.6l3.8-2.3z" fill="currentColor" stroke="none"/></svg>',
    "clock": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"'
             ' stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/></svg>',
    "download": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"'
                ' stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11M7.5 11l4.5 4.5 4.5-4.5M5 20h14"/></svg>',
}


def render_webinar_room(title: str) -> str:
    """The room's five panels. All hidden; the island shows one.

    NO HEADINGS. The page's outline is the sales page's (one H1, the hero), and this markup is in the
    document for every visitor whether or not they ever see it. The titles are styled paragraphs with a
    heading ROLE, which is what a screen reader in the room needs and what the outline check ignores.
    """
    name = escape(str(title or "").strip())
    title_row = (f'          <p class="sl-room-title" role="heading" aria-level="2">{name}</p>' if name else "")
    return "\n".join(row for row in [
        '    <section class="sl-room" data-room aria-live="polite">',
        '      <div class="sl-room-card">',

        # RESERVED: am I in, when is it, put it in my calendar, what do I do now.
        '        <div class="sl-room-panel" data-room-panel="registered" hidden>',
        f'          <p class="sl-room-pill is-ok">{_ICON["check"]}<span>Your spot is reserved!</span></p>',
        title_row,
        '          <p class="sl-room-sub">You\'re officially registered. We look forward to seeing you!</p>',
        f'          <div class="sl-room-date"><span class="sl-room-chip">{_ICON["calendar"]}</span>'
        '<div><strong data-room-date></strong><span data-room-time></span></div></div>',
        '          <p class="sl-room-rule"><span>The webinar begins in</span></p>',
        '          <div class="sl-room-tiles" role="timer">'
        '<div><b data-room-d>0</b><span>Days</span></div><div><b data-room-h>00</b><span>Hours</span></div>'
        '<div><b data-room-m>00</b><span>Minutes</span></div><div><b data-room-s>00</b><span>Seconds</span></div>'
        '</div>',
        '          <div class="sl-room-cal" data-room-cal>',
        f'            <button class="sl-cta sl-room-cal-toggle" type="button" data-room-cal-toggle'
        f' aria-expanded="false">{_ICON["calendar"]}<span>Add to my calendar</span></button>',
        '            <div class="sl-room-cal-menu" data-room-cal-menu hidden>',
        '              <a data-room-cal-link="google" target="_blank" rel="noopener">Google Calendar</a>',
        '              <a data-room-cal-link="apple" download="webinar.ics">Apple Calendar</a>',
        '              <a data-room-cal-link="outlook" target="_blank" rel="noopener">Outlook Calendar</a>',
        f'              <a data-room-cal-link="ics" download="webinar.ics">{_ICON["download"]}'
        '<span>Download .ics file</span></a>',
        '            </div>',
        '          </div>',
        # Not a button: there is nothing to press yet, and a disabled control still invites the attempt.
        f'          <div class="sl-room-wait">{_ICON["play"]}<div><strong>Join webinar</strong>'
        '<span>Available when the webinar begins</span></div></div>',
        '          <div class="sl-room-next">',
        '            <p class="sl-room-next-title" role="heading" aria-level="3">What happens next?</p>',
        f'            <div class="sl-room-step"><span class="sl-room-chip">{_ICON["mail"]}</span><div>'
        '<strong>Check your inbox</strong><span>Your registration email contains your personal webinar '
        'access link.</span></div></div>',
        f'            <div class="sl-room-step"><span class="sl-room-chip">{_ICON["calendar"]}</span><div>'
        '<strong>Save the date</strong><span>Add this event to your calendar so you don\'t miss it.</span>'
        '</div></div>',
        f'            <div class="sl-room-step"><span class="sl-room-chip">{_ICON["screen"]}</span><div>'
        '<strong>Return here to watch</strong><span>This page will become your webinar room when the event '
        'begins.</span></div></div>',
        '          </div>',
        '        </div>',

        # STARTING SOON: stop planning, stay put.
        '        <div class="sl-room-panel" data-room-panel="soon" hidden>',
        '          <p class="sl-room-pill">Starting soon</p>',
        f'          <p class="sl-room-big-icon">{_ICON["clock"]}</p>',
        '          <p class="sl-room-title" role="heading" aria-level="2">We\'re starting shortly!</p>',
        '          <p class="sl-room-clock" role="timer" data-room-clock>00 : 00</p>',
        '          <p class="sl-room-sub">Stay on this page. The webinar will begin here automatically.</p>',
        '          <p class="sl-room-waiting"><span class="sl-room-spinner"></span>Waiting for webinar to begin…</p>',
        '        </div>',

        # IN PROGRESS. The slot is filled by MOVING the page's one player (or join link) into it: that
        # element is what the broadcast clock and the attendance beacon are bound to, and a copy would
        # play without either.
        '        <div class="sl-room-panel" data-room-panel="live" hidden>',
        '          <p class="sl-room-pill is-live"><span class="sl-room-dot"></span>In progress</p>',
        '          <div class="sl-room-screen" data-room-live-slot></div>',
        (f'          <p class="sl-room-now" role="heading" aria-level="2"><span class="sl-room-dot"></span>{name}</p>'
         if name else ""),
        '          <p class="sl-room-sub is-left">Welcome to the webinar.</p>',
        '        </div>',

        # ENDED. The replay control exists only when the host offers one and its window is still open;
        # the island reveals it, so a page with no replay says nothing about one.
        '        <div class="sl-room-panel" data-room-panel="ended" hidden>',
        f'          <p class="sl-room-big-icon is-ok">{_ICON["check"]}</p>',
        '          <p class="sl-room-title" role="heading" aria-level="2">Thank you for joining us!</p>',
        '          <p class="sl-room-sub">This webinar has ended.</p>',
        f'          <button class="sl-cta sl-room-replay" type="button" data-room-replay hidden>'
        f'{_ICON["play"]}<span>Watch the replay</span></button>',
        '          <p class="sl-room-note" data-room-replay-note hidden></p>',
        '        </div>',

        # REPLAY: the recording as a recording. No broadcast clock -- the session is over, and the only
        # reason scrubbing was refused during it was that it was not.
        '        <div class="sl-room-panel" data-room-panel="replay" hidden>',
        '          <p class="sl-room-pill">Replay</p>',
        '          <div class="sl-room-screen" data-room-replay-slot></div>',
        (f'          <p class="sl-room-now" role="heading" aria-level="2">{name}</p>' if name else ""),
        '        </div>',

        # THE OFFER. One card under whichever panel is up, filled from the room state and hidden until
        # the session reaches it. Empty in the artifact on purpose: what is for sale, and for how much, is
        # the server's to say at the time, not the page's to remember.
        '        <div class="sl-room-offer" data-room-offer hidden>',
        '          <p class="sl-room-offer-name" data-room-offer-name></p>',
        # The limited-time price (P2): the regular price struck through above it and the time left
        # beneath. Both stay hidden unless the server says that price is on sale right now.
        '          <p class="sl-room-offer-was" data-room-offer-was hidden></p>',
        '          <p class="sl-room-offer-price" data-room-offer-price></p>',
        '          <p class="sl-room-offer-clock" data-room-offer-clock role="timer" hidden></p>',
        '          <button class="sl-cta" type="button" data-room-offer-buy></button>',
        '          <p class="sl-room-note" data-room-offer-note role="status" hidden></p>',
        '        </div>',
        f'        <p class="sl-room-offer-thanks" data-room-offer-thanks hidden>{_ICON["check"]}'
        '<span>You have this. Check your email for your purchase details.</span></p>',
        '      </div>',
        '    </section>',
    ] if row)


_TINT = "color-mix(in srgb,var(--sl-accent) 9%,transparent)"
_OK = "#16a34a"

ROOM_CSS = [
    # THE WATCH VIEW: brand, room and legal footer, and none of the page that sold the session. Hidden
    # rather than removed, so giving the seat back can hand the whole page back.
    "    html.sl-watch main>:not(.sl-brand-label):not(.sl-watch-stage):not(.sl-legal){display:none}",
    # Wider than the sales page's column, which is sized for reading: a room holds a video. The selector
    # carries the cap rule's own `:not()`s so it outranks it.
    "    html.sl-watch main>.sl-watch-stage:not(.sl-countdown):not(.sl-checkout-cta){width:min(76rem,calc(100% - 3.2rem));padding:0.8rem 0 2rem}",
    # `hidden` loses to the control's own display rule without this, and the cancel link stayed under
    # a session that had already run.
    "    .sl-event-unregister[hidden]{display:none}",
    "    .sl-room{text-align:center;color:var(--sl-text)}",
    "    .sl-room-card{background:var(--sl-price-card-bg,#fff);border:1px solid var(--sl-price-card-border);border-radius:2rem;padding:clamp(2rem,4vw,3.6rem);box-shadow:0 1.2rem 4rem rgba(15,23,42,.06)}",
    "    .sl-room-panel[hidden],.sl-room [hidden]{display:none}",
    "    .sl-room-panel{display:grid;gap:1.6rem;justify-items:center}",
    "    .sl-room-panel>*{margin:0;max-width:100%}",
    f"    .sl-room-pill{{display:inline-flex;align-items:center;gap:0.8rem;padding:0.7rem 1.6rem;border-radius:99rem;background:{_TINT};color:var(--sl-accent);font-size:1.3rem;font-weight:800;letter-spacing:0.12em;text-transform:uppercase}}",
    f"    .sl-room-pill.is-ok{{background:color-mix(in srgb,{_OK} 12%,transparent);color:{_OK};font-size:1.6rem;letter-spacing:0;text-transform:none}}",
    "    .sl-room-pill.is-live{background:var(--sl-accent);color:#fff}",
    "    .sl-room-pill svg{width:2.2rem;height:2.2rem}",
    "    .sl-room-dot{width:1rem;height:1rem;border-radius:50%;background:currentColor;display:inline-block;flex:none}",
    "    .sl-room-now .sl-room-dot{background:#ef4444;margin-right:1rem}",
    # THE "IN PROGRESS" DOT PULSES (author, 2026-12-19). The brand dot's own animation, by name
    # (`sl-brand-pulse`, runtime/html.py: these styles are spliced into the same sheet), so the page has one
    # pulse and not two that drift. Only this dot: the pill exists in the live panel alone, and a hidden
    # panel is `display:none`, where an animation does not run -- so it moves while the session is in
    # progress and at no other time, with no script deciding it.
    "    .sl-room-pill.is-live .sl-room-dot{animation:sl-brand-pulse 1.8s ease-in-out infinite}",
    "    .sl-room-title{font-family:var(--sl-font-heading);font-size:clamp(2.6rem,5.4vw,4rem);font-weight:800;line-height:1.15;color:var(--sl-price-title)}",
    "    .sl-room-sub{font-size:1.7rem;line-height:1.5;color:var(--sl-muted)}",
    "    .sl-room-sub.is-left,.sl-room-now{justify-self:start;text-align:left}",
    "    .sl-room-now{font-family:var(--sl-font-heading);font-size:clamp(1.9rem,3.6vw,2.6rem);font-weight:700;color:var(--sl-price-title);display:flex;align-items:center}",
    "    .sl-room-date{display:flex;align-items:center;gap:1.6rem;width:100%;padding:1.6rem 2rem;border:1px solid var(--sl-price-card-border);border-radius:1.4rem;text-align:left}",
    "    .sl-room-date div,.sl-room-step div,.sl-room-wait div{display:grid;gap:0.2rem}",
    "    .sl-room-date strong{font-size:1.9rem;color:var(--sl-price-title)}",
    "    .sl-room-date span,.sl-room-step span,.sl-room-wait span{font-size:1.5rem;color:var(--sl-muted);line-height:1.4}",
    f"    .sl-room-chip{{display:inline-flex;align-items:center;justify-content:center;flex:none;width:4.4rem;height:4.4rem;border-radius:1.2rem;background:{_TINT};color:var(--sl-accent)}}",
    "    .sl-room-chip svg{width:2.4rem;height:2.4rem}",
    "    .sl-room-rule{display:flex;align-items:center;gap:1.6rem;width:100%;font-size:1.3rem;font-weight:800;letter-spacing:0.14em;text-transform:uppercase;color:var(--sl-muted)}",
    "    .sl-room-rule::before,.sl-room-rule::after{content:'';flex:1;height:1px;background:var(--sl-price-card-border)}",
    "    .sl-room-tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:1rem;width:100%}",
    f"    .sl-room-tiles div{{display:grid;gap:0.2rem;padding:1.4rem 0.4rem;border-radius:1.4rem;background:{_TINT}}}",
    "    .sl-room-tiles b{font-size:clamp(2.8rem,7vw,4.4rem);font-weight:800;line-height:1;color:var(--sl-accent);font-variant-numeric:tabular-nums}",
    "    .sl-room-tiles span{font-size:clamp(1rem,2.4vw,1.3rem);font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:var(--sl-muted)}",
    "    .sl-room-cal{position:relative;width:100%}",
    "    .sl-room .sl-cta{width:100%;gap:1rem;cursor:pointer}",
    "    .sl-room .sl-cta svg{width:2.4rem;height:2.4rem}",
    "    .sl-room-cal-toggle::after{content:'';width:0.9rem;height:0.9rem;border-right:2px solid currentColor;border-bottom:2px solid currentColor;transform:rotate(45deg) translateY(-0.3rem);margin-left:0.6rem}",
    "    .sl-room-cal-menu{margin-top:0.8rem;border:1px solid var(--sl-price-card-border);border-radius:1.2rem;overflow:hidden;text-align:left;background:var(--sl-price-card-bg,#fff)}",
    "    .sl-room-cal-menu a{display:flex;align-items:center;gap:1rem;padding:1.4rem 1.8rem;font-size:1.6rem;font-weight:600;color:var(--sl-price-title);text-decoration:none;border-top:1px solid var(--sl-price-card-border);cursor:pointer}",
    "    .sl-room-cal-menu a:first-child{border-top:0}",
    f"    .sl-room-cal-menu a:hover,.sl-room-cal-menu a:focus-visible{{background:{_TINT}}}",
    "    .sl-room-cal-menu svg{width:2rem;height:2rem}",
    "    .sl-room-wait{display:flex;align-items:center;justify-content:center;gap:1.2rem;width:100%;padding:1.4rem;border-radius:1rem;background:color-mix(in srgb,var(--sl-text) 7%,transparent);color:var(--sl-muted);text-align:left}",
    "    .sl-room-wait svg{width:2.8rem;height:2.8rem;flex:none}",
    "    .sl-room-wait strong{font-size:1.7rem}",
    "    .sl-room-next{display:grid;gap:1.4rem;width:100%;padding:2rem;border:1px solid var(--sl-price-card-border);border-radius:1.4rem;text-align:left}",
    "    .sl-room-next-title{margin:0;font-family:var(--sl-font-heading);font-size:2rem;font-weight:800;color:var(--sl-price-title)}",
    "    .sl-room-step{display:flex;align-items:center;gap:1.4rem}",
    "    .sl-room-step strong{font-size:1.6rem;color:var(--sl-price-title)}",
    "    .sl-room-big-icon{color:var(--sl-accent);line-height:0}",
    "    .sl-room-big-icon svg{width:8rem;height:8rem}",
    f"    .sl-room-big-icon.is-ok{{color:{_OK}}}",
    "    .sl-room-clock{font-size:clamp(6rem,16vw,10rem);font-weight:900;line-height:1;color:var(--sl-accent);font-variant-numeric:tabular-nums}",
    "    .sl-room-waiting{display:flex;align-items:center;justify-content:center;gap:1.2rem;width:100%;padding:1.8rem;border-radius:1.2rem;background:color-mix(in srgb,var(--sl-text) 6%,transparent);font-size:1.7rem;font-weight:600;color:var(--sl-muted)}",
    f"    .sl-room-spinner{{width:2.4rem;height:2.4rem;border-radius:50%;border:3px solid {_TINT};border-top-color:var(--sl-accent);animation:sl-room-spin 1s linear infinite}}",
    "    @keyframes sl-room-spin{to{transform:rotate(360deg)}}",
    "    @media (prefers-reduced-motion:reduce){.sl-room-spinner{animation:none}.sl-room-pill.is-live .sl-room-dot{animation:none}}",
    "    .sl-room-screen{width:100%}",
    "    .sl-room-screen video{width:100%;max-height:72vh;border-radius:1.4rem;background:#0f172a;display:block}",
    "    .sl-room-screen .sl-event-screen{border-radius:1.4rem}",
    # WITH THE OFFER UP, the picture gives it room: at 72vh the card was a screen below the player on a
    # phone and on a laptop, so the moment the session was built around arrived where nobody was looking
    # (DEV, plans/WEBINAR_SALES.md §24).
    "    .sl-room.has-offer .sl-room-screen video{max-height:52vh}",
    "    .sl-room-screen .sl-cta{display:flex}",
    "    .sl-room-note{font-size:1.4rem;color:var(--sl-muted)}",
    "    html.sl-watch .sl-event-unregister{margin-top:2rem}",
    "    .sl-room-offer{display:grid;gap:1.2rem;justify-items:center;margin-top:2.4rem;padding:2.4rem;border:2px solid var(--sl-accent);border-radius:1.6rem;text-align:center}",
    "    .sl-room-offer>*{margin:0;max-width:100%}",
    "    .sl-room-offer-name{font-family:var(--sl-font-heading);font-size:clamp(2rem,4vw,2.6rem);font-weight:800;line-height:1.2;color:var(--sl-price-title);text-wrap:balance}",
    "    .sl-room-offer-price{font-size:clamp(2.6rem,6vw,3.6rem);font-weight:800;line-height:1;color:var(--sl-accent);font-variant-numeric:tabular-nums}",
    "    .sl-room-offer-was{font-size:1.8rem;font-weight:600;color:var(--sl-muted,#6b7280);text-decoration:line-through;font-variant-numeric:tabular-nums}",
    "    .sl-room-offer-clock{font-size:1.6rem;font-weight:700;color:var(--sl-price-title);font-variant-numeric:tabular-nums}",
    "    .sl-room-offer .sl-cta[data-busy='true']{opacity:.6;cursor:progress}",
    f"    .sl-room-offer-thanks{{display:flex;align-items:center;justify-content:center;gap:1rem;margin:2.4rem 0 0;padding:1.6rem;border-radius:1.2rem;background:color-mix(in srgb,{_OK} 10%,transparent);color:{_OK};font-size:1.6rem;font-weight:700}}",
    "    .sl-room-offer-thanks svg{width:2.4rem;height:2.4rem;flex:none}",
    # BACK FROM PAYING: the brand, the confirmation and the legal footer, and none of the page that took
    # the registration (plans/WEBINAR_SALES.md §17.11). Same gate as the watch view, for the same reason.
    "    html.sl-purchase main>:not(.sl-brand-label):not(.sl-purchase-confirm):not(.sl-legal){display:none}",
    "    html.sl-purchase main>.sl-purchase-confirm:not(.sl-countdown):not(.sl-checkout-cta){width:min(52rem,calc(100% - 3.2rem));padding:1.6rem 0 4rem}",
    "    .sl-purchase-confirm{margin:0 auto;display:grid;gap:1.6rem;justify-items:center;text-align:center;color:var(--sl-text)}",
    "    .sl-purchase-confirm>*{margin:0;max-width:100%}",
    # `hidden` loses to any `display` an author rule sets; the summary and the actions start hidden.
    "    .sl-purchase-confirm [hidden]{display:none}",
    "    .sl-pc-actions{justify-self:stretch;display:grid;gap:1.2rem;justify-items:center}",
    f"    .sl-pc-mark{{display:grid;place-items:center;width:6.4rem;height:6.4rem;border-radius:50%;background:color-mix(in srgb,{_OK} 14%,transparent);color:{_OK}}}",
    "    .sl-pc-mark svg{width:3.4rem;height:3.4rem}",
    "    .sl-pc-mark.is-quiet{background:color-mix(in srgb,var(--sl-text) 8%,transparent);color:var(--sl-text)}",
    "    .sl-pc-title{font-family:var(--sl-font-heading);font-size:clamp(2.4rem,5vw,3.2rem);font-weight:800;line-height:1.2;text-wrap:balance}",
    "    .sl-pc-text{font-size:1.6rem;line-height:1.5;opacity:.85;text-wrap:pretty}",
    "    .sl-pc-summary{justify-self:stretch;display:grid;gap:1.2rem;padding:2rem;border:1px solid color-mix(in srgb,var(--sl-text) 14%,transparent);border-radius:1.4rem;text-align:left;font-size:1.6rem}",
    "    .sl-pc-summary>*{margin:0}",
    "    .sl-pc-label{font-size:1.2rem;font-weight:700;letter-spacing:.08em;text-transform:uppercase;opacity:.65}",
    "    .sl-pc-row{display:flex;justify-content:space-between;align-items:baseline;gap:1.6rem}",
    "    .sl-pc-row>:last-child{flex:none;font-variant-numeric:tabular-nums}",
    "    .sl-pc-name{font-weight:700}",
    "    .sl-pc-qty{display:block;font-size:1.4rem;font-weight:400;opacity:.7}",
    "    .sl-pc-total{padding-top:1.2rem;border-top:1px solid color-mix(in srgb,var(--sl-text) 14%,transparent);font-weight:800}",
    "    .sl-pc-ref{font-size:1.3rem;opacity:.65}",
    "    .sl-pc-actions .sl-cta{justify-self:stretch;text-align:center;text-decoration:none}",
    "    .sl-pc-link{font-size:1.5rem;font-weight:600;color:var(--sl-accent)}",
    "    .sl-pc-rule{justify-self:stretch;height:1px;border:0;background:color-mix(in srgb,var(--sl-text) 14%,transparent)}",
    "    .sl-pc-next{font-family:var(--sl-font-heading);font-size:2rem;font-weight:800;line-height:1.25}",
]

_PC_CHECK = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>')
PC_MAIL_ICON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true"><path d="M21 12.5V7a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h7"/>'
            '<path d="M3.5 7.5l8.5 5.5 8.5-5.5"/><path d="M15.5 18.5l2 2 3.5-4"/></svg>')
_PC_SCREEN = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
              'stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4.5" width="18" height="12" rx="1.6"/>'
              '<path d="M9 20h6M12 16.5V20"/></svg>')

# BACK FROM PAYING (plans/WEBINAR_SALES.md §17.11). Spliced into the event island where `eventCta`,
# `regParams`, `purchaseWord`, `purchaseTab`, `regTenant` and `regKept` are in scope, and where
# `knownRegistrant` is already false for this tab: a tab opened from the room inherits the room's
# session storage, and without that it would become a second room -- a second player, a second set of
# beacons -- where a receipt was wanted.
#
# The buyer is not put back on the registration page. They get a state of its own: that the payment
# went through, what they bought and what they paid (read from the order, worded by the server), where
# to see the order, and -- when they bought from the room -- that the session is still playing in the
# tab they left. The order is written by a webhook a moment after Stripe sends them back, so the summary
# asks again for a while and says so in the meantime. Nothing here claims a payment the order does not
# show; a cancellation says no payment was taken, in the same frame.
PURCHASE_RETURN_SCRIPT_LINES = [
    # WHICH SITTING IS THEIRS, and where it stands. One rule for the room and for the confirmation after
    # paying: the one the link names; else whatever is running, then the next to start, then the last to
    # have run. `slSessionStatus` is the room's own four-way reading of a sitting, without the player.
    "      const slPickSession = (list, wanted, now) => list.find((s) => s.id && s.id === wanted)",
    "        || list.find((s) => now >= s.start && now < s.end)",
    "        || list.filter((s) => now < s.start).sort((a, b) => a.start - b.start)[0]",
    "        || list.slice().sort((a, b) => b.end - a.end)[0];",
    "      const slSessionStatus = (session, now) => !session ? ''",
    "        : (now < session.start ? 'upcoming' : (now < session.end ? 'running' : (session.replay_until > now ? 'replay' : 'over')));",
    "      if (purchaseTab) {",
    "        const pcMain = document.querySelector('main');",
    "        const pcPaid = purchaseWord === 'done';",
    "        const pcRoom = regParams.get('via') === 'room';",
    "        const pcSession = regParams.get('session_id') || '';",
    "        const pcUrl = eventCta.dataset.purchaseSummaryUrl || '';",
    "        const pcEl = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text) node.textContent = text; return node; };",
    "        const pcBox = pcEl('section', 'sl-purchase-confirm');",
    "        const pcMark = pcEl('div', 'sl-pc-mark' + (pcPaid ? '' : ' is-quiet'));",
    f"        if (pcPaid) pcMark.innerHTML = '{_PC_CHECK}';",
    "        const pcTitle = pcEl('h2', 'sl-pc-title', pcPaid ? 'Thank you for your purchase!' : 'No payment was taken.');",
    "        const pcText = pcEl('p', 'sl-pc-text', pcPaid ? 'We are confirming your payment…' : 'You left checkout before paying, so nothing was charged.');",
    "        pcText.setAttribute('role', 'status');",
    "        if (pcPaid) pcBox.append(pcMark);",
    "        pcBox.append(pcTitle, pcText);",
    "        const pcSummary = pcEl('div', 'sl-pc-summary');",
    "        pcSummary.hidden = true;",
    "        const pcActions = pcEl('div', 'sl-pc-actions');",
    "        pcActions.hidden = true;",
    "        if (pcPaid) pcBox.append(pcSummary, pcActions);",
    # Worded as the card they clicked words its price.
    "        const pcMoney = (amount, currency) => {",
    "          try {",
    "            const format = new Intl.NumberFormat(undefined, { style: 'currency', currency: String(currency || 'usd').toUpperCase() });",
    "            return format.format(amount / Math.pow(10, format.resolvedOptions().maximumFractionDigits));",
    "          } catch (err) { return (amount / 100).toFixed(2) + ' ' + String(currency || '').toUpperCase(); }",
    "        };",
    "        const pcShow = (answer) => {",
    "          const bought = answer.purchase || {};",
    "          const pay = (amount) => pcMoney(amount, bought.currency);",
    "          pcText.textContent = bought.refunded",
    "            ? 'This order has been refunded.'",
    "            : 'Your payment was successful. Your purchase details are on their way to your email.';",
    "          pcSummary.append(pcEl('p', 'sl-pc-label', 'Order summary'));",
    "          (bought.lines || []).forEach((line) => {",
    "            const row = pcEl('div', 'sl-pc-row');",
    "            const name = pcEl('span', 'sl-pc-name', line.name);",
    "            name.append(pcEl('span', 'sl-pc-qty', 'Quantity: ' + line.quantity));",
    "            row.append(name, pcEl('span', '', pay(line.amount)));",
    "            pcSummary.append(row);",
    "          });",
    "          (bought.charges || []).forEach((charge) => {",
    "            const row = pcEl('div', 'sl-pc-row');",
    "            row.append(pcEl('span', '', charge.label), pcEl('span', '', (charge.label === 'Discount' ? '-' : '') + pay(charge.amount)));",
    "            pcSummary.append(row);",
    "          });",
    "          const total = pcEl('div', 'sl-pc-row sl-pc-total');",
    "          total.append(pcEl('span', '', 'Total paid'), pcEl('span', '', pay(bought.total_paid)));",
    "          pcSummary.append(total);",
    "          if (bought.reference) pcSummary.append(pcEl('p', 'sl-pc-ref', 'Order ' + bought.reference));",
    "          pcSummary.hidden = false;",
    "          if (bought.order_url) {",
    "            const view = pcEl('a', 'sl-cta', 'View your order');",
    "            view.href = bought.order_url; view.target = '_blank'; view.rel = 'noopener';",
    "            pcActions.append(view);",
    "          }",
    "          const file = answer.download || {};",
    "          if (file.url && !bought.refunded) {",
    "            const get = pcEl('a', 'sl-pc-link', 'Download ' + (file.filename || 'your purchase'));",
    "            get.href = file.url; get.rel = 'noopener';",
    "            pcActions.append(get);",
    "          }",
    "          pcActions.hidden = !pcActions.childElementCount;",
    "        };",
    # Every two seconds for a minute, then stop asking: the receipt email is the record either way.
    "        let pcTries = 0;",
    "        const pcAsk = () => {",
    "          pcTries += 1;",
    "          fetch(pcUrl + '?view=purchase&clientID=' + encodeURIComponent(regTenant) + '&session_id=' + encodeURIComponent(pcSession))",
    "            .then((response) => response.json())",
    "            .then((answer) => {",
    "              if (answer && answer.purchase && answer.purchase.reference) { pcShow(answer); return; }",
    "              throw new Error('not yet');",
    "            }).catch(() => {",
    "              if (pcTries < 30) { setTimeout(pcAsk, 2000); return; }",
    "              pcText.textContent = 'Your order is being confirmed. Your purchase details will arrive by email.';",
    "            });",
    "        };",
    "        if (pcPaid && pcUrl && pcSession && regTenant) { pcAsk(); }",
    "        else if (pcPaid) { pcText.textContent = 'Your purchase details are on their way to your email.'; }",
    # WHAT IS SAID ABOUT THE WEBINAR depends on where their session stands NOW, not on which button was
    # pressed: a confirmation opened hours later said "still open" about a session long over (§24.8).
    # Read from the sessions this page already carries. `via` only decides the way on: a purchase from
    # the room came from a tab that still holds the session; one made after registering is in the tab
    # that goes there.
    "        let pcSessions = [];",
    "        try { pcSessions = JSON.parse(eventCta.dataset.eventSessions || '[]'); } catch (err) { pcSessions = []; }",
    "        const pcNow = Math.floor(Date.now() / 1000);",
    # A session the tab names that this page no longer carries (cancelled, or long past) is not guessed
    # at: the next one on the page is somebody else's, so nothing is said about the webinar at all.
    "        const pcWanted = regParams.get('o') || regKept.o || '';",
    "        const pcGone = Boolean(pcWanted) && !pcSessions.some((s) => s.id === pcWanted);",
    "        const pcStatus = pcGone ? '' : slSessionStatus(slPickSession(pcSessions, pcWanted, pcNow), pcNow);",
    "        const pcHead = { upcoming: 'Your webinar seat is reserved.', running: 'Your webinar is still open.',",
    # Nobody is thanked for a purchase they did not make: a checkout they left says only that it ended.
    "                         replay: 'Your webinar has ended. You can watch the replay.',",
    "                         over: pcPaid ? 'Thank you for your purchase. This webinar session has ended.' : 'This webinar session has ended.' }[pcStatus];",
    "        if (pcHead) pcBox.append(pcEl('hr', 'sl-pc-rule'));",
    "        if (pcRoom && pcStatus === 'running') {",
    "          const screen = pcEl('div', 'sl-pc-mark is-quiet');",
    f"          screen.innerHTML = '{_PC_SCREEN}';",
    "          pcBox.append(screen);",
    "        }",
    "        if (pcHead) pcBox.append(pcEl('h3', 'sl-pc-next', pcHead));",
    "        if (pcStatus && pcStatus !== 'over') {",
    "          const pcVerb = { upcoming: 'join', running: 'continue watching the presentation', replay: 'watch the replay' }[pcStatus];",
    "          if (pcRoom) {",
    "            pcBox.append(pcEl('p', 'sl-pc-text', 'Return to your original browser tab to ' + pcVerb + '. You may safely close this tab.'));",
    "          } else if (regKept.r && regKept.k) {",
    "            pcBox.append(pcEl('p', 'sl-pc-text', 'The link to ' + (pcStatus === 'replay' ? 'the replay' : 'join') + ' is also in your confirmation email.'));",
    "            const on = pcEl('a', 'sl-pc-link', 'Go to your session');",
    "            on.href = window.location.pathname;",
    "            pcBox.append(on);",
    "          } else {",
    "            pcBox.append(pcEl('p', 'sl-pc-text', 'The link to ' + (pcStatus === 'replay' ? 'the replay' : 'join') + ' is in your confirmation email.'));",
    "          }",
    "        }",
    "        if (pcMain) {",
    "          const pcBrand = pcMain.querySelector(':scope > .sl-brand-label');",
    "          if (pcBrand) { pcBrand.after(pcBox); } else { pcMain.prepend(pcBox); }",
    "          document.documentElement.classList.add('sl-purchase');",
    "          window.scrollTo(0, 0);",
    "        }",
    "      }",
]

# Spliced into the event island, inside `if (eventCta) {` and BEFORE `applyEventState` is defined.
# In scope there: eventCta, sessions, knownRegistrant, regParams, seatGivenBack, and the room-state
# plumbing declared just above the splice: roomState, roomSend, regCheckout, regTenant, regId, regKey.
ROOM_SCRIPT_LINES = [
    "        const room = eventCta.querySelector('[data-room]');",
    "        const roomOn = () => Boolean(room && knownRegistrant && !seatGivenBack && sessions.length);",
    "        const two = (n) => String(Math.max(0, n)).padStart(2, '0');",
    "        let roomWasLive = false;",
    "        let roomReplaying = false;",
    "        let roomSession = null;",
    # WHICH SITTING IS THEIRS. The one the link names; a link sent before it named one falls back to
    # whatever is running, then the next to start, then the last to have run.
    "        const pickSession = (now) => slPickSession(sessions, regParams.get('o'), now);",
    "        const setText = (selector, value) => {",
    "          const el = room.querySelector(selector);",
    "          if (el && el.textContent !== String(value)) el.textContent = value;",
    "        };",
    # THE CALENDAR. The .ics is the server's own (domain/ics.py), baked per sitting; the registrant's
    # personal link is added here because only the page they are standing on knows it. The two web
    # calendars take the same facts as a URL.
    "        const icsText = (value) => String(value).replace(/\\\\/g, '\\\\\\\\').replace(/;/g, '\\\\;').replace(/,/g, '\\\\,');",
    "        const icsFold = (line) => {",
    "          const parts = [];",
    "          let rest = line;",
    "          while (rest.length > 74) { parts.push(rest.slice(0, 74)); rest = ' ' + rest.slice(74); }",
    "          parts.push(rest);",
    "          return parts.join('\\r\\n');",
    "        };",
    "        const stamp = (epoch) => new Date(epoch * 1000).toISOString().replace(/[-:]/g, '').replace(/\\.\\d{3}/, '');",
    "        const fillCalendar = (session) => {",
    "          const here = window.location.href;",
    "          const title = eventCta.dataset.eventTitle || 'Webinar';",
    "          const details = 'Join here: ' + here;",
    "          const link = (name) => room.querySelector('[data-room-cal-link=\"' + name + '\"]');",
    "          const google = link('google');",
    "          if (google) google.href = 'https://calendar.google.com/calendar/render?action=TEMPLATE'",
    "            + '&text=' + encodeURIComponent(title) + '&dates=' + stamp(session.start) + '/' + stamp(session.end)",
    "            + '&details=' + encodeURIComponent(details) + '&location=' + encodeURIComponent(here);",
    "          const outlook = link('outlook');",
    "          if (outlook) outlook.href = 'https://outlook.live.com/calendar/0/deeplink/compose?path=%2Fcalendar%2Faction%2Fcompose&rru=addevent'",
    "            + '&subject=' + encodeURIComponent(title)",
    "            + '&startdt=' + encodeURIComponent(new Date(session.start * 1000).toISOString())",
    "            + '&enddt=' + encodeURIComponent(new Date(session.end * 1000).toISOString())",
    "            + '&body=' + encodeURIComponent(details) + '&location=' + encodeURIComponent(here);",
    # A recurring event's page carries ONE calendar file for all its sessions, with this session's id,
    # start and end left as tokens (runtime/html.py `_ics_template`).
    "          if (!session.ics && eventCta.dataset.eventIcs) {",
    "            session.ics = eventCta.dataset.eventIcs.split('__ID__').join(session.id)",
    "              .split('__START__').join(stamp(session.start)).split('__END__').join(stamp(session.end));",
    "          }",
    "          if (session.ics && window.Blob && window.URL && URL.createObjectURL) {",
    "            const ics = session.ics.replace('STATUS:CONFIRMED', icsFold('LOCATION:' + icsText(here)) + '\\r\\n'",
    "              + icsFold('URL:' + here) + '\\r\\nSTATUS:CONFIRMED');",
    "            const file = URL.createObjectURL(new Blob([ics], { type: 'text/calendar;charset=utf-8' }));",
    "            ['apple', 'ics'].forEach((name) => { const a = link(name); if (a) a.href = file; });",
    "          } else {",
    "            ['apple', 'ics'].forEach((name) => { const a = link(name); if (a) a.hidden = true; });",
    "          }",
    "        };",
    "        if (room) {",
    "          const calToggle = room.querySelector('[data-room-cal-toggle]');",
    "          const calMenu = room.querySelector('[data-room-cal-menu]');",
    "          if (calToggle && calMenu) {",
    "            calToggle.addEventListener('click', () => {",
    "              calMenu.hidden = !calMenu.hidden;",
    "              calToggle.setAttribute('aria-expanded', String(!calMenu.hidden));",
    "            });",
    "            calMenu.addEventListener('click', (event) => {",
    "              if (event.target.closest('a')) { calMenu.hidden = true; calToggle.setAttribute('aria-expanded', 'false'); }",
    "            });",
    "          }",
    "          const replayBtn = room.querySelector('[data-room-replay]');",
    "          if (replayBtn) replayBtn.addEventListener('click', () => {",
    "            const slot = room.querySelector('[data-room-replay-slot]');",
    # The replay's address comes from the server, and only while its window is open. Not held yet (the
    # page was opened after the session and the answer is still on its way): ask, and let them tap again.
    "            const src = (roomState && roomState.recording && roomState.recording.src) || '';",
    "            if (!slot || !src) { roomSend({ action: 'room' }); return; }",
    "            if (!slot.firstChild) {",
    "              const film = document.createElement('video');",
    "              film.controls = true; film.playsInline = true; film.preload = 'metadata';",
    "              film.setAttribute('controlslist', 'nodownload');",
    "              film.src = src;",
    "              slot.appendChild(film);",
    "              const started = film.play();",
    "              if (started && started.catch) started.catch(() => {});",
    "            }",
    "            roomReplaying = true;",
    "            applyRoom(Math.floor(Date.now() / 1000) + roomSkew);",
    "          });",
    # BUYING FROM THE ROOM. The tab is opened in the click itself, before the answer is known, because a
    # browser only lets a click open one -- and the session must keep playing in this one. The request
    # carries the registrant's credential in its BODY; the server decides whether this registration may
    # buy, and at what price. A refusal is shown in the server's own words.
    "          const buy = room.querySelector('[data-room-offer-buy]');",
    "          const buyNote = room.querySelector('[data-room-offer-note]');",
    "          const sayBuy = (text) => { if (buyNote) { buyNote.textContent = text || ''; buyNote.hidden = !text; } };",
    "          if (buy) buy.addEventListener('click', () => {",
    "            const offer = roomState && roomState.offer;",
    "            if (!offer || !regCheckout || buy.dataset.busy === 'true') return;",
    "            buy.dataset.busy = 'true';",
    "            sayBuy('');",
    "            const tab = window.open('', '_blank');",
    "            const fail = (text) => { if (tab) tab.close(); sayBuy(text || 'Something went wrong. Please try again.'); };",
    "            fetch(regCheckout, {",
    "              method: 'POST', headers: { 'Content-Type': 'application/json' },",
    "              body: JSON.stringify({ tenant_id: regTenant, lead_id: regId, attend_token: regKey, source: 'room', mode: regMode || undefined,",
    # WHICH PRICE WAS ON THE CARD when the button was pressed. The server gives the limited-time price
    # only inside its own window; said too late it answers "this offer has ended" and charges nothing.
    "                                     offer_id: offer.offer_id, price_basis: roomFlash(offer) ? 'flash' : 'regular',",
    "                                     return_url: window.location.origin + window.location.pathname }),",
    "            }).then((response) => response.json().catch(() => ({})).then((body) => {",
    "              if (response.ok && body.checkout_url) {",
    "                if (tab) { tab.opener = null; tab.location = body.checkout_url; } else { window.location.href = body.checkout_url; }",
    # They are paying in the other tab. Ask more often for a while, so this one says so by itself.
    "                roomBuyUntil = Math.floor(Date.now() / 1000) + roomSkew + 900;",
    "              } else {",
    "                fail(body.message);",
    "                if (body.error === 'offer_ended' && roomState && roomState.offer) delete roomState.offer.flash;",
    "                roomSend({ action: 'room' });",
    "              }",
    "            })).catch(() => fail('')).then(() => { buy.dataset.busy = 'false'; });",
    "          });",
    "        }",
    # THE CARD, each tick. Shown from the session's own reveal moment while it runs, and from the start
    # once it is over. Someone who already bought is thanked instead of asked again.
    "        let roomOfferShown = false;",
    "        let roomBuyUntil = 0;",
    # SECONDS THE RECORDING HAS REALLY PLAYED in this visit: counted once a second, only while it is
    # running and its position has moved. Opening the page, pausing and scrubbing add nothing.
    "        let roomPlayed = 0;",
    "        let roomPlayedAt = -1;",
    "        let roomPlayedTold = false;",
    "        const money = (amount, currency) => {",
    "          try {",
    "            const format = new Intl.NumberFormat(undefined, { style: 'currency', currency: String(currency || 'usd').toUpperCase() });",
    "            return format.format(amount / Math.pow(10, format.resolvedOptions().maximumFractionDigits));",
    "          } catch (err) { return (amount / 100).toFixed(2) + ' ' + String(currency || '').toUpperCase(); }",
    "        };",
    # THE CLOCK. The limited-time price ends at a moment the SERVER named, and is counted down against the
    # server's clock (`roomSkew` is how far this device's clock is from it), so a refresh does not restart
    # it, a late arrival sees what is left, and a wrong clock on the device shows the right time anyway.
    "        const roomFlash = (offer) => {",
    "          const flash = offer && offer.flash;",
    "          if (!flash || !flash.ends_at) return null;",
    "          const left = flash.ends_at - (Math.floor(Date.now() / 1000) + roomSkew);",
    "          return left > 0 ? { amount: flash.amount, left: left } : null;",
    "        };",
    "        const roomClock = (left) => {",
    "          const h = Math.floor(left / 3600), m = Math.floor((left % 3600) / 60), sec = left % 60;",
    "          const two = (n) => String(n).padStart(2, '0');",
    "          return (h ? h + ':' + two(m) : String(m)) + ':' + two(sec);",
    "        };",
    "        let roomFlashSeen = false;",
    "        const applyOffer = (panel, session, now) => {",
    "          const card = room.querySelector('[data-room-offer]');",
    "          const thanks = room.querySelector('[data-room-offer-thanks]');",
    "          const inSession = panel === 'live' || panel === 'ended' || panel === 'replay';",
    "          const offer = roomState && roomState.offer;",
    # The server gives the offer only once it is on sale, so having it IS the reveal.
    "          const show = Boolean(offer) && inSession;",
    "          if (card) {",
    "            if (show) {",
    "              setText('[data-room-offer-name]', offer.name || '');",
    "              const flash = roomFlash(offer);",
    "              const was = room.querySelector('[data-room-offer-was]');",
    "              const clock = room.querySelector('[data-room-offer-clock]');",
    "              setText('[data-room-offer-price]', money(flash ? flash.amount : (offer.amount || 0), offer.currency));",
    "              if (was) {",
    "                was.hidden = !flash;",
    "                if (flash) { was.textContent = money(offer.amount || 0, offer.currency); was.setAttribute('aria-label', 'Regular price ' + was.textContent); }",
    "              }",
    "              if (clock) { clock.hidden = !flash; if (flash) clock.textContent = 'Limited-time price ends in ' + roomClock(flash.left); }",
    # The moment the clock runs out the card shows the regular price, and the server is asked once.
    "              if (flash) roomFlashSeen = true;",
    "              else if (roomFlashSeen) { roomFlashSeen = false; delete offer.flash; roomSend({ action: 'room' }); }",
    "              setText('[data-room-offer-buy]', offer.button_label || 'Get it now');",
    "            }",
    "            card.hidden = !show;",
    "            room.classList.toggle('has-offer', show);",
    "          }",
    "          if (thanks) thanks.hidden = !(inSession && roomState && roomState.bought);",
    # Told to the server once, when the card is first actually on screen.
    # ...and brought into view that once, by the least scrolling that shows it, unless the card is already
    # on screen. A viewer with the picture FULL SCREEN cannot see the card at all, so full screen is left
    # that once (author's decision, plans/WEBINAR_SALES.md §24.8); the recording keeps playing, and they
    # may go back to full screen -- it is not left a second time. A phone's own video full screen is not
    # a document full screen, so the film is asked as well.
    "          if (show && !roomOfferShown) {",
    "            roomOfferShown = true; roomBeat();",
    "            try {",
    "              const reveal = () => { if (card && card.getBoundingClientRect().bottom > window.innerHeight) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); };",
    "              const film = room.querySelector('[data-room-live-slot] video, [data-room-replay-slot] video');",
    "              const full = document.fullscreenElement || document.webkitFullscreenElement;",
    "              if (full) {",
    "                const left = document.exitFullscreen ? document.exitFullscreen() : (document.webkitExitFullscreen ? document.webkitExitFullscreen() : null);",
    "                if (left && left.then) { left.then(reveal, reveal); } else { setTimeout(reveal, 300); }",
    "              } else if (film && film.webkitDisplayingFullscreen && film.webkitExitFullscreen) {",
    "                film.webkitExitFullscreen(); setTimeout(reveal, 300);",
    "              } else { reveal(); }",
    "            } catch (err) { /* the card is there either way */ }",
    "          }",
    "        };",
    # WHAT THE ROOM REPORTS. Where the registrant is in the recording, and whether the offer has been in
    # front of them. During the session this is the watch beacon; afterwards it only asks for the state.
    "        const roomBeat = (keep) => {",
    "          const live = eventCta.querySelector('[data-room-live-slot] video');",
    "          const replay = eventCta.querySelector('[data-room-replay-slot] video');",
    "          const seen = Object.assign({ played: Math.floor(roomPlayed) }, roomOfferShown ? { offer_seen: true } : {});",
    "          if (live && !live.paused) {",
    "            roomSend(Object.assign({ position: Math.floor(live.currentTime || 0) }, seen), keep);",
    "          } else if (replay && !replay.paused) {",
    "            roomSend(Object.assign({ action: 'room', position: Math.floor(replay.currentTime || 0) }, seen), keep);",
    "          } else {",
    "            roomSend(Object.assign({ action: 'room' }, seen), keep);",
    "          }",
    "        };",
    "        let roomAskedAt = 0;",
    "        let roomPanel = '';",
    # Coming back to this tab -- from the one they paid in -- asks at once.
    "        document.addEventListener('visibilitychange', () => { if (!document.hidden && roomPanel && roomPanel !== 'registered') roomBeat(); });",
    "        const applyRoom = (now) => {",
    "          const session = pickSession(now);",
    "          if (!session) return;",
    "          if (session !== roomSession) {",
    "            roomSession = session;",
    "            setText('[data-room-date]', session.date || session.when || '');",
    # The host's zone is what was announced, so it leads. The viewer's own is added when it reads
    # differently -- the one conversion a registrant would otherwise do in their head, and get wrong.
    "            let local = '';",
    "            try {",
    "              local = new Date(session.start * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', timeZoneName: 'short' });",
    "            } catch (err) { local = ''; }",
    "            setText('[data-room-time]', (session.time || '') + (local && local !== session.time ? ' · ' + local : ''));",
    "            fillCalendar(session);",
    "          }",
    "          const left = session.start - now;",
    # Somebody already inside stays inside past the late-join cut-off; somebody ARRIVING after it is
    # told it has ended, exactly as the public page tells them.
    "          const running = now >= session.start && now < session.end",
    "            && (roomWasLive || now < (session.join_until || session.end));",
    "          if (running) roomWasLive = true;",
    "          const panel = running ? 'live'",
    "            : (left > " + str(STARTING_SOON_SECONDS) + " ? 'registered' : (left > 0 ? 'soon' : (roomReplaying ? 'replay' : 'ended')));",
    "          if (panel === 'registered') {",
    "            setText('[data-room-d]', Math.floor(left / 86400));",
    "            setText('[data-room-h]', two(Math.floor((left % 86400) / 3600)));",
    "            setText('[data-room-m]', two(Math.floor((left % 3600) / 60)));",
    "            setText('[data-room-s]', two(left % 60));",
    "          } else if (panel === 'soon') {",
    "            setText('[data-room-clock]', two(Math.floor(left / 60)) + ' : ' + two(left % 60));",
    "          } else if (panel === 'live') {",
    "            const slot = room.querySelector('[data-room-live-slot]');",
    "            if (slot && !slot.firstChild) {",
    "              const source = eventCta.querySelector('[data-event-block=\"live\"]');",
    "              const screen = source && source.querySelector('[data-event-screen], [data-event-player], .sl-event-join, .sl-lead-description');",
    "              if (screen) {",
    "                slot.appendChild(screen);",
    # The player starts and seats itself once it is on screen with the right window (see the player
    # script in runtime/html.py); the room's part is to hand it that window.
    "                const film = screen.matches('video') ? screen : screen.querySelector('video');",
    "                if (film) { film.dataset.startsAt = session.start; film.dataset.endsAt = session.end; }",
    "              }",
    "            }",
    "          } else if (panel === 'ended') {",
    "            const film = room.querySelector('[data-room-live-slot] video');",
    "            if (film && !film.paused) film.pause();",
    "            const open = session.replay_until > now;",
    "            const button = room.querySelector('[data-room-replay]');",
    "            const note = room.querySelector('[data-room-replay-note]');",
    "            if (button) button.hidden = !open;",
    "            if (note) {",
    "              note.hidden = !open;",
    "              if (open) {",
    "                let until = '';",
    "                try { until = new Date(session.replay_until * 1000).toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' }); } catch (err) { until = ''; }",
    "                setText('[data-room-replay-note]', until ? 'Replay available until ' + until + '.' : '');",
    "              }",
    "            }",
    "          }",
    # ASKING THE SERVER. At once when the panel changes -- the start of the session is when the
    # recording's address is first given out, and it is wanted that second -- then every thirty seconds
    # while there is something to watch or buy, and every five while a running session has no recording
    # yet. Nothing is asked while the registrant is only waiting for a date.
    # More often while something is expected: the offer's moment has come and it has not arrived yet, or
    # the registrant has gone to pay in another tab and this one is waiting to say so.
    "          const film = eventCta.querySelector('[data-room-live-slot] video') || eventCta.querySelector('[data-room-replay-slot] video');",
    "          const playhead = film && !film.paused && !film.seeking ? film.currentTime : -1;",
    # SECONDS THE RECORDING ACTUALLY ADVANCED, not the number of times this ran while it was moving: this
    # runs on more than the clock, and counting runs called a replay watched after three seconds of it
    # (DEV, 2026-12-15). A jump is not viewing, so one step counts for at most a second and a half.
    "          if (playhead > roomPlayedAt && roomPlayedAt >= 0) roomPlayed += Math.min(playhead - roomPlayedAt, 1.5);",
    "          roomPlayedAt = playhead;",
    "          const waiting = panel === 'live' && !(roomState && roomState.recording);",
    "          const due = Boolean(roomState && !roomState.offer && roomState.offer_due_at && now >= roomState.offer_due_at);",
    "          const paying = now < roomBuyUntil && !(roomState && roomState.bought);",
    "          const every = panel === 'registered' ? 0 : (waiting || due ? 5 : (paying ? 10 : 30));",
    "          if (!roomPlayedTold && roomPlayed >= 5) { roomPlayedTold = true; roomAskedAt = 0; }",
    "          if (panel !== roomPanel || (every && Math.abs(now - roomAskedAt) >= every)) {",
    "            roomPanel = panel;",
    "            roomAskedAt = now;",
    "            roomBeat();",
    "          }",
    "          if (panel === 'live' && roomState && roomState.recording) {",
    "            const film = room.querySelector('[data-room-live-slot] video');",
    "            if (film && !film.getAttribute('src')) film.src = roomState.recording.src;",
    "          }",
    "          applyOffer(panel, session, now);",
    "          room.querySelectorAll('[data-room-panel]').forEach((el) => { el.hidden = el.dataset.roomPanel !== panel; });",
    # The cancel control has nothing left to cancel once the session has run.
    "          const give = eventCta.querySelector('.sl-event-unregister');",
    "          if (give && !give.disabled) give.hidden = (panel === 'ended' || panel === 'replay');",
    "        };",
]


def room_sessions_extra(*, date: str, time: str, ics: str, replay_until: int) -> dict[str, Any]:
    """The per-sitting facts only the room reads, named in one place so the renderer and the script agree."""
    return {"date": date, "time": time, "ics": ics, "replay_until": int(replay_until or 0)}
