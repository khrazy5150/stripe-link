// Media Poster: connecting social accounts through the Attention service (plans/ATTENTION_PRIMITIVE.md §6.5–6.6).
//
// A thin adapter. Every rule -- the allowance, TikTok's capacity, confirming a return with the vendor, which
// Sites are the tenant's -- is enforced server-side; this names the routes and keeps the service's own error
// code on a refusal so the wizard can say the right next step.
import { apiRequest, getAttentionApiBase } from "./client";

async function call(path, { method = "GET", body, params } = {}) {
  const base = getAttentionApiBase();
  if (!base) {
    const error = new Error("Media Poster is not configured for this environment.");
    error.code = "not_configured";
    throw error;
  }
  try {
    return await apiRequest(path, { base, method, ...(body ? { body } : {}), ...(params ? { params } : {}) });
  } catch (err) {
    err.code = err.payload?.error || err.code || "";
    throw err;
  }
}

export function fetchSocialAccounts(siteId) {
  return call("/me/social/accounts", { params: siteId ? { site_id: siteId } : undefined });
}

export function startSocialConnect({ network, siteId, reconnect }) {
  return call("/me/social/connect", {
    method: "POST", body: { network, site_id: siteId || "", ...(reconnect ? { reconnect } : {}) },
  });
}

export function finishSocialConnect({ state, accountId, session }) {
  return call("/me/social/finish", {
    method: "POST", body: { state, account_id: accountId || "", session: session || "" },
  });
}

export function chooseSocialPages({ state, session, pageIds }) {
  return call("/me/social/pages", { method: "POST", body: { state, session, page_ids: pageIds } });
}

export function connectBluesky({ handle, appPassword, siteId }) {
  return call("/me/social/bluesky", {
    method: "POST", body: { handle, app_password: appPassword, site_id: siteId || "" },
  });
}

function accountAction(accountId, action, body) {
  return call(`/me/social/accounts/${encodeURIComponent(accountId)}/${action}`, { method: "POST", body: body || {} });
}

export function linkAccountSites(accountId, siteIds) {
  return accountAction(accountId, "sites", { site_ids: siteIds });
}

export function checkAccountHealth(accountId) {
  return accountAction(accountId, "health");
}

export function disconnectAccount(accountId) {
  return accountAction(accountId, "disconnect");
}

export function fetchPinterestBoards(accountId) {
  return accountAction(accountId, "boards");
}

// --- Posts (§6.6, §7). One post, many destinations; the service checks every platform rule. -------------

export function createSocialPost(post) {
  return call("/me/social/posts", { method: "POST", body: post });
}

function postAction(post, action) {
  return call(`/me/social/posts/${encodeURIComponent(post.post_id)}/${action}`, {
    method: "POST", body: { due_at: post.due_at },
  });
}

export function cancelSocialPost(post) {
  return postAction(post, "cancel");
}

export function refreshSocialPost(post) {
  return postAction(post, "refresh");
}

// The calendar: every post in a window (epoch seconds), Media Poster's and generated campaigns' alike.
export function fetchSocialPosts({ from, to }) {
  return call("/me/posts", { params: { from: String(from), to: String(to) } });
}

export function moveSocialPost(post, to) {
  return call("/me/posts/schedule", { method: "POST", body: { post_id: post.post_id, due_at: post.due_at, to } });
}

// ---------------------------------------------------------------------------------------------------
// The return from a platform's sign-in. The service sends the tenant back to the dashboard with
// `?social_state=`, plus whatever the vendor appends: `account_id` when the account exists, `session`
// when Facebook or LinkedIn still need a page chosen, `success=false` with an error when it failed.
// ---------------------------------------------------------------------------------------------------
const RETURN_KEYS = ["social_state", "success", "account_id", "network_unique_id", "username", "session",
  "error", "message", "network"];

export function readSocialReturn(search = window.location.search) {
  const params = new URLSearchParams(search);
  const state = params.get("social_state");
  if (!state) return null;
  return {
    state,
    failed: params.get("success") === "false" || Boolean(params.get("error")),
    accountId: params.get("account_id") || "",
    session: params.get("session") || "",
    message: params.get("message") || params.get("error") || "",
  };
}

// The return must SURVIVE the app's start-up: once the login session resolves, App.vue resets the view to the
// Dashboard and remounts screens, so reading the address bar once from Media Poster would lose it. It is moved
// out of the URL into this tab's sessionStorage at start-up (the vendor's `session` must not linger in history,
// logs or a Referer header, §6.2i) and taken by Media Poster only once it can actually finish the connection.
const RETURN_STORAGE_KEY = "jb.socialReturn";

function clearSocialReturnFromUrl() {
  const url = new URL(window.location.href);
  RETURN_KEYS.forEach((key) => url.searchParams.delete(key));
  window.history.replaceState({}, document.title, `${url.pathname}${url.search}${url.hash}`);
}

export function captureSocialReturn() {
  const found = readSocialReturn();
  if (found) {
    try { sessionStorage.setItem(RETURN_STORAGE_KEY, JSON.stringify(found)); } catch { /* private mode */ }
    clearSocialReturnFromUrl();
    return found;
  }
  return pendingSocialReturn();
}

export function pendingSocialReturn() {
  try {
    return JSON.parse(sessionStorage.getItem(RETURN_STORAGE_KEY) || "null");
  } catch {
    return null;
  }
}

export function takeSocialReturn() {
  const found = pendingSocialReturn();
  try { sessionStorage.removeItem(RETURN_STORAGE_KEY); } catch { /* nothing to remove */ }
  return found;
}

// --- New-tab sign-in ------------------------------------------------------------------------------------
// The platform's sign-in opens in a NEW TAB so the wizard stays where the tenant left it. When the sign-in
// returns, that tab hands the result to the waiting wizard and closes itself. It hands over only a return
// the wizard said it is waiting for (same `state`), and only once the wizard ACKNOWLEDGES it -- otherwise
// (wizard closed, popup blocked, other browser) the returning tab finishes the connection itself, as before.
const WAITING_KEY = "jb.socialWaiting";
const CHANNEL = "jb-social-connect";
const WAITING_MS = 30 * 60 * 1000;    // the service's own sign-in window (PENDING_SECONDS)

export function markSocialWaiting(state) {
  try { localStorage.setItem(WAITING_KEY, JSON.stringify({ state, at: Date.now() })); } catch { /* private mode */ }
}

export function clearSocialWaiting() {
  try { localStorage.removeItem(WAITING_KEY); } catch { /* nothing to clear */ }
}

function waitingState() {
  try {
    const found = JSON.parse(localStorage.getItem(WAITING_KEY) || "null");
    return found && Date.now() - found.at < WAITING_MS ? found.state : "";
  } catch {
    return "";
  }
}

export function relaySocialReturn(found, timeoutMs = 1500) {
  if (!found?.state || typeof BroadcastChannel === "undefined" || waitingState() !== found.state) {
    return Promise.resolve(false);
  }
  return new Promise((resolve) => {
    const channel = new BroadcastChannel(CHANNEL);
    const timer = window.setTimeout(() => { channel.close(); resolve(false); }, timeoutMs);
    channel.onmessage = (event) => {
      if (event.data?.type === "ack" && event.data.state === found.state) {
        window.clearTimeout(timer);
        channel.close();
        resolve(true);
      }
    };
    channel.postMessage({ type: "return", payload: found });
  });
}

// The waiting wizard's side. Returns a function that stops listening.
export function listenForSocialReturn(onReturn) {
  if (typeof BroadcastChannel === "undefined") return () => {};
  const channel = new BroadcastChannel(CHANNEL);
  channel.onmessage = (event) => {
    if (event.data?.type !== "return" || !event.data.payload?.state) return;
    if (onReturn(event.data.payload)) channel.postMessage({ type: "ack", state: event.data.payload.state });
  };
  return () => channel.close();
}

export const NETWORK_COLORS = {
  instagram: "#E1306C", facebook: "#1877F2", linkedin: "#0A66C2", tiktok: "#111111", youtube: "#FF0000",
  pinterest: "#E60023", threads: "#111111", bluesky: "#0085FF",
};

export const NETWORK_LABELS = {
  instagram: "Instagram", facebook: "Facebook", linkedin: "LinkedIn", tiktok: "TikTok", youtube: "YouTube",
  pinterest: "Pinterest", threads: "Threads", bluesky: "Bluesky",
};

export function networkLabel(network) {
  return NETWORK_LABELS[network] || String(network || "");
}
