// Arriving on Landing Pages FOR a page: open that page's editor rather than a list to find it in.
//
// Three screens send a tenant here with `navigateTo("landingPages", { pageId })`: the webinar builder's
// landing page step, the webinar overview, and the product screen once "Build with AI" has made a page.
// Until 2026-12-21 the Landing Pages screen never read what it was sent, so all three landed on the list
// (plans/WEBINAR_SALES.md §26.95). This is the reading of it, kept out of the component so it runs in Node.
//
// The page is looked for in the list the screen ALREADY loads -- the signed-in tenant's pages in the active
// mode, all of them (GET /pages is not paged, and the screen's search and Site filter only narrow what is
// shown). So nothing is fetched by id, and a page of another tenant or of the other mode is simply not there.

export const OPENED = "opened";
export const NOT_ASKED = "not_asked";
export const LOAD_FAILED = "load_failed";
export const NOT_FOUND = "not_found";
export const SUPERSEDED = "superseded";

// The page a hand-off asks for, or "". Another screen's reason for opening (`{ edit }`, a registrants
// filter) is not a request for a page, and neither is a page step that has no page yet.
export function requestedPageId(intent) {
  const id = intent && typeof intent === "object" ? intent.pageId : "";
  return typeof id === "string" ? id.trim() : "";
}

export function findPage(pages, pageId) {
  if (!pageId) return null;
  return (Array.isArray(pages) ? pages : []).find((page) => String(page?.page_id || "") === pageId) || null;
}

// The words are here, not in the template, so they can be tested.
export function loadFailedNote() {
  return "The landing page you were sent to could not be opened, because your landing pages and offers could "
    + "not all be loaded. Press Load Pages to try again, then open it from the list.";
}

export function notFoundNote(mode) {
  const name = mode === "live" ? "Live" : "Test";
  return `The landing page you were sent to could not be found in ${name} mode. It may have been deleted, or `
    + "it may belong to the other mode.";
}

// deps: take()   -> the shell's intent, read ONCE and cleared (App.vue `takeViewIntent`)
//       load()   -> resolves true when the screen's pages (and the catalogue the editor reads) are loaded
//       pages()  -> the loaded pages
//       busy()   -> true when the tenant has already started something else, or has left the screen
//       open(page), say(text), mode()
//
// `take` is called before anything is awaited: the intent is spent the moment the screen opens, so going
// elsewhere while the list loads cannot leave it behind for a later visit to act on.
export async function openRequestedPage({ take, load, pages, busy, open, say, mode }) {
  const pageId = requestedPageId(take?.());
  if (!pageId) return NOT_ASKED;
  let loaded = false;
  try { loaded = (await load()) === true; } catch { loaded = false; }
  if (busy?.()) return SUPERSEDED;
  // A list that did not load says nothing about whether the page exists. Not the same message.
  if (!loaded) { say(loadFailedNote()); return LOAD_FAILED; }
  const page = findPage(pages(), pageId);
  if (!page) { say(notFoundNote(mode?.())); return NOT_FOUND; }
  open(page);
  return OPENED;
}
