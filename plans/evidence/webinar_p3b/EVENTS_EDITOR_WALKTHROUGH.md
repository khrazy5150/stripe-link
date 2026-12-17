# Events editor walkthrough (P3B, DEV, signed in)

A manual check of the recurring-session controls from a signed-in dashboard session. About 15 minutes.
Everything here is on DEV, in test mode, on resources made only for this walkthrough.

**Do it before Saturday 19 December 2026, 10:00 AM Pacific.** One of the two booked sessions starts then;
after that it can no longer be cancelled or shown as "kept". If you start later, ask for the bookings to be
made again on later sessions first.

## What was prepared

| | |
|---|---|
| Dashboard | `https://sandbox.juniorbay.com`, mode switch on **Test** |
| Event | **Walkthrough class (DEV TEST P3B)** (`ev_P3BwalkDev1`) |
| Public page | `https://dev-test.juniorbay.com/published/0cIBTIGXQbg` |
| Schedule as prepared | Every 2 hours, first start 08:00, last start 20:00, America/Los_Angeles, every day |
| Recording length | 30 minutes |
| Sessions offered on the page | The next 3 |
| Seats in each session | 5 |
| Booked, test mode | Sat 19 Dec 10:00 AM PST: 2 registered. Sun 20 Dec 2:00 PM PST: 1 registered |
| Booked, live mode | nothing |

The three registrants are Amazon SES simulator addresses. Mail to them reaches nobody.

**Leave these alone.** They hold the evidence already reported in §23 of the plan:
"Recurring class (DEV TEST P3B)", the "ended" P3B event, "Expiry recovery class (DEV TEST P3B)", the
original webinar event, and the draft page "P3B alarm".

## Steps

Each step says what to do and what you should see. Note anything that differs.

### 1. Open the event

Events, then **Walkthrough class (DEV TEST P3B)**.

- "When it runs" reads **Every few hours, through the day**; "A session starts every" reads **2 hours**.
- **Next sessions** lists five upcoming starts, two hours apart, none before 8:00 AM or after 8:00 PM.
- **Booked and upcoming sessions (test mode)** lists the coming sessions. Sat 19 Dec 10:00 AM reads
  "2 registered of 5"; Sun 20 Dec 2:00 PM reads "1 registered of 5". The others read "0 registered of 5".

### 2. Counts are per mode

Switch the dashboard to **Live** and open the same event.

- The heading reads **Booked and upcoming sessions (live mode)**.
- The Saturday and Sunday sessions are not booked here: no row reads anything but "0 registered of 5".

Switch back to **Test** and reopen the event. The 2 and the 1 are back.

### 3. Every few hours, and the preview

Without saving:

- Change "A session starts every" to **3 hours**. Within a second or two **Next sessions** changes to
  starts three hours apart (8:00, 11:00, 2:00, 5:00, 8:00).
- Tick only **Mon** and **Wed** under Days. The preview now lists Mondays and Wednesdays only.
- Untick them again (none ticked means every day) and put the interval back to **2 hours**.

Nothing was saved, so the booked list did not change.

### 4. Overlap is refused

Without saving:

- Change "How long" (near the top) from 30 to **150**. **Next sessions** shows, in red:
  "Sessions would overlap: they start 120 minutes apart and the recording runs 150 minutes. Space them
  out or shorten the recording."
- Put "How long" back to **30**. The preview returns.

### 5. Weekly scheduling

- Change "When it runs" to **Every week, on set days and times**.
- Tick **Tue** and **Thu**. Set the start time to **09:00**. Press **+ Add a time** and enter **09:30**.
  The preview shows: "Sessions can start at most once an hour."
- Change the second time to **13:00**. The preview lists Tuesdays and Thursdays at 9:00 AM and 1:00 PM.
- Set "Sessions offered on the page" to **The next 2**.
- **Save.**

### 6. Booked sessions survive the change

Still in the editor, after the save:

- Sat 19 Dec 10:00 AM (2 registered) and Sun 20 Dec 2:00 PM (1 registered) are still listed, each marked
  "kept from an earlier schedule, closed to new sign-ups". Neither is on a Tuesday or Thursday; they are
  kept because people are registered.
- The other rows are now Tuesday and Thursday sessions.

Open the public page (allow about a minute, then reload):

- The session picker offers **two** sessions, both on a Tuesday or Thursday.
- Saturday 10:00 AM is not offered.

### 7. Sessions shown

- Set "Sessions offered on the page" to **The next 4** and **Save**.
- Reload the public page after about a minute: the picker offers four sessions.

### 8. Cancel a booked session

In the booked list, on **Sun 20 Dec 2:00 PM** (1 registered), press **Cancel session**.

- A confirmation asks: "Cancel the session on …? The 1 person registered will be emailed and their
  calendar entry removed. Any checkout they have open is closed. A cancelled session cannot be
  reopened." Accept it.
- The row then reads as cancelled and has no Cancel button. No red line appears under it. (A red line
  would mean a notice did not go out or a checkout could not be closed.)
- Sat 19 Dec 10:00 AM is untouched: still 2 registered, still has its **Cancel session** button.

Leave the Saturday session booked.

### 9. Optional: a stale save

Open the event in two browser tabs. In the first, change "Seats in each session" to 6 and save. In the
second, change it to 7 and save.

- The second save is refused with a message that the event changed, and a **Reload this event** button.
  Reloading shows 6.

## When you are done

Nothing needs cleaning up. Report which steps matched and which did not; the result is recorded in
`plans/WEBINAR_SALES.md` §23.16.
