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
    "    @media (prefers-reduced-motion:reduce){.sl-room-spinner{animation:none}}",
    "    .sl-room-screen{width:100%}",
    "    .sl-room-screen video{width:100%;max-height:72vh;border-radius:1.4rem;background:#0f172a;display:block}",
    "    .sl-room-screen .sl-cta{display:flex}",
    "    .sl-room-note{font-size:1.4rem;color:var(--sl-muted)}",
    "    html.sl-watch .sl-event-unregister{margin-top:2rem}",
]

# Spliced into the event island, inside `if (eventCta) {` and BEFORE `applyEventState` is defined.
# In scope there: eventCta, sessions, knownRegistrant, regParams, seatGivenBack.
ROOM_SCRIPT_LINES = [
    "        const room = eventCta.querySelector('[data-room]');",
    "        const roomOn = () => Boolean(room && knownRegistrant && !seatGivenBack && sessions.length);",
    "        const two = (n) => String(Math.max(0, n)).padStart(2, '0');",
    "        let roomWasLive = false;",
    "        let roomReplaying = false;",
    "        let roomSession = null;",
    # WHICH SITTING IS THEIRS. The one the link names; a link sent before it named one falls back to
    # whatever is running, then the next to start, then the last to have run.
    "        const pickSession = (now) => sessions.find((s) => s.id && s.id === regParams.get('o'))",
    "          || sessions.find((s) => now >= s.start && now < s.end)",
    "          || sessions.filter((s) => now < s.start).sort((a, b) => a.start - b.start)[0]",
    "          || sessions.slice().sort((a, b) => b.end - a.end)[0];",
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
    "            const src = eventCta.dataset.replaySrc || '';",
    "            if (!slot || !src) return;",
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
    "            applyRoom(Math.floor(Date.now() / 1000));",
    "          });",
    "        }",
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
    "              const screen = source && source.querySelector('[data-event-player], .sl-event-join, .sl-lead-description');",
    "              if (screen) {",
    "                slot.appendChild(screen);",
    "                if (screen.matches('[data-event-player]')) {",
    "                  screen.dataset.startsAt = session.start; screen.dataset.endsAt = session.end;",
    # Tried, not insisted on: a browser refuses sound without a gesture, and then the registrant
    # presses play on a player that is already at the right place.
    "                  const started = screen.play();",
    "                  if (started && started.catch) started.catch(() => {});",
    "                }",
    "              }",
    "            }",
    "          } else if (panel === 'ended') {",
    "            const film = room.querySelector('[data-room-live-slot] video');",
    "            if (film && !film.paused) film.pause();",
    "            const open = Boolean(eventCta.dataset.replaySrc) && session.replay_until > now;",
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
    "          room.querySelectorAll('[data-room-panel]').forEach((el) => { el.hidden = el.dataset.roomPanel !== panel; });",
    # The cancel control has nothing left to cancel once the session has run.
    "          const give = eventCta.querySelector('.sl-event-unregister');",
    "          if (give && !give.disabled) give.hidden = (panel === 'ended' || panel === 'replay');",
    "        };",
]


def room_sessions_extra(*, date: str, time: str, ics: str, replay_until: int) -> dict[str, Any]:
    """The per-sitting facts only the room reads, named in one place so the renderer and the script agree."""
    return {"date": date, "time": time, "ics": ics, "replay_until": int(replay_until or 0)}
