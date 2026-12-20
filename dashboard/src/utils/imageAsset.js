// Which uploaded image a stored URL belongs to.
//
// The image service files everything it makes for one upload in one folder named after the upload's id:
// `<prefix>/<id>/original.png`, `<prefix>/<id>/large.webp`, `<prefix>/<id>/custom_1600x900_<hash>.webp`.
// So the id is in every URL the service has ever handed out -- including a baked crop's -- and a document
// does not have to store it for the image to be cropped again from its original (verified against the
// service's own status answer, 2026-12-20; plans/WEBINAR_SALES.md §26.34).
//
// A screen that kept the id only in memory lost it on the next reload, and the tenant was told the image
// "was added before cropping existed". The id was never missing. It was not being read.
//
// No imports: this is exercised in Node by tests/image_field_harness.mjs.

const IMAGE_ID = /^[0-9A-Za-z]{11}$/;
// Only files the service itself names. A tenant's own file in a folder that happens to look like an id is
// not an upload we hold an original for.
const SERVICE_FILE = /^(original|full|large|medium|small|thumb|custom_\d+x\d+_[0-9a-f]+)\.[a-z0-9]+$/i;

function parts(url) {
  try {
    const parsed = new URL(String(url || ""));
    return { host: parsed.hostname.toLowerCase(), path: parsed.pathname.split("/").filter(Boolean) };
  } catch (err) {
    return null;
  }
}

// "" unless the URL is one of ours, on one of the hosts the service's images are served from.
export function imageIdFromUrl(url, hosts = []) {
  const found = parts(url);
  if (!found || found.path.length < 2) return "";
  const allowed = hosts.map((host) => String(host || "").replace(/^https?:\/\//, "").replace(/\/.*$/, "").toLowerCase())
    .filter(Boolean);
  if (!allowed.includes(found.host)) return "";
  const id = found.path[found.path.length - 2];
  const file = found.path[found.path.length - 1];
  return IMAGE_ID.test(id) && SERVICE_FILE.test(file) ? id : "";
}

// The folder a URL sits in, as the service spells a base key: "products/0cTApNAsa2a/".
export function imageFolder(url) {
  const found = parts(url);
  return found && found.path.length >= 2 ? `${found.path.slice(0, -1).join("/")}/` : "";
}

// What the service says about that id, checked against the URL before it is believed. The id is only a
// reading of the URL; the service's record is the authority. A record filed somewhere else is a different
// image, and cropping it would replace the tenant's photo with a stranger's.
export function assetFromStatus(url, id, status, toCdn = (value) => value) {
  if (!id || !status || status.status !== "complete") return null;
  if (String(status.baseKey || "") !== imageFolder(url)) return null;
  const urls = status.urls || {};
  // The largest rendition there is: the cropper shows the whole photo, and the tenant frames against it.
  const source = [urls.large?.webp, urls.large?.jpg, urls.medium?.webp, urls.medium?.jpg, urls.small?.webp,
    urls.small?.jpg, urls.original].find((value) => typeof value === "string" && value);
  if (!source) return null;
  return { id, originalUrl: toCdn(source) };
}
