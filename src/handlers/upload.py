import json
import os
from urllib import error, request
from urllib.parse import quote

from stripe_link.common import error_response, json_response, parse_json_body, path_params, tenant_id_from_event
from stripe_link.request_signing import signed_headers


DEFAULT_IMAGE_UPLOAD_API_BASE = "https://dph4d1c6p8.execute-api.us-west-2.amazonaws.com/v3"


def handler(event, context, opener=None):
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    if method == "POST":
        if str((event or {}).get("path") or "").rstrip("/").endswith("/crop"):
            return create_crop(event, opener=opener)
        return create_upload(event, opener=opener)
    if method == "GET":
        image_id = path_params(event).get("image_id")
        if image_id:
            return get_upload_status(image_id, opener=opener)
        return error_response("image_id is required.", code="missing_image_id")
    return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")


def create_upload(event, opener=None, invoker=None):
    try:
        body = parse_json_body(event)
        if body.get("action") == "import_video":
            # Folded onto this route rather than given its own: the API is near its route-count limit, and an
            # import is this route's question ("make me a media id") answered from a link instead of a file.
            return import_video(event, body, invoker=invoker)
        upstream = call_image_service("/upload/multiple", method="POST", body=body, opener=opener)
        return json_response(upstream)
    except (ValueError, UpstreamUploadError) as exc:
        return error_response(str(exc), status_code=getattr(exc, "status_code", 400), code="upload_failed")


VIDEO_IMPORT_FUNCTION_DEFAULT = "image-processing-video-import"


def import_video(event, body, invoker=None):
    """Import a video from a direct file link (image-processing `video_import/handler.py`).

    That function is NOT on the image service's public API, because it makes the service fetch any URL it is
    given; only this signed-in proxy holds the IAM grant to invoke it, so every import belongs to a tenant.
    It answers at once with an id, and the dashboard polls GET /upload/status/{id} as for an upload. The
    link checks (video pages, private addresses, file type, size) and their messages live there.
    """
    tenant_id = tenant_id_from_event(event, body)
    if not tenant_id:
        return error_response("Sign in again to import a video.", status_code=401, code="missing_tenant")
    url = str(body.get("url") or "").strip()
    if not url:
        return error_response("Paste a link to a video file.", code="missing_url")
    if body.get("rights_confirmed") is not True:
        return error_response("Confirm you own this video or have permission to use it.", code="rights_required")
    payload = {"action": "start", "url": url, "rights_confirmed": True, "tenant_id": tenant_id,
               "base_prefix": str(body.get("basePrefix") or "videos")}
    try:
        result = (invoker or _invoke_video_import)(payload)
    except Exception as exc:  # noqa: BLE001 - logged with its type; the tenant gets a retryable message
        print(f"video import invoke failed for {tenant_id}: {type(exc).__name__}: {exc}")
        return error_response("Video import is unavailable right now. Try again shortly.", status_code=502,
                              code="import_unavailable")
    if result.get("error"):
        return error_response(str(result.get("message") or "That link can't be imported."), code="import_refused")
    return json_response(result)


def _invoke_video_import(payload: dict) -> dict:
    import boto3

    response = boto3.client("lambda").invoke(
        FunctionName=os.environ.get("VIDEO_IMPORT_FUNCTION", VIDEO_IMPORT_FUNCTION_DEFAULT),
        InvocationType="RequestResponse", Payload=json.dumps(payload).encode())
    if response.get("FunctionError"):
        raise RuntimeError(response["Payload"].read()[:300])
    return json.loads(response["Payload"].read() or b"{}")


# Output box for a baked crop. Large enough that no surface has to upscale it, and capped so a tenant
# cannot ask the service to render something enormous.
CROP_MAX_EDGE = 2048
CROP_MIN_EDGE = 16

# How long this proxy waits for the image service. Above it sit the API's 29 seconds and this function's
# 30, so 25 is the most a crop can be given and still be ANSWERED rather than cut off by the gateway.
UPSTREAM_TIMEOUT_SECS = 15
CROP_TIMEOUT_SECS = 25

# WebP only. Asked for no format, the service makes AVIF, then WebP, then JPEG, one after another, and the
# AVIF took nearly the whole of the 15 to 21 seconds an ordinary 4000x3000 photograph needed -- longer than
# this proxy waited, so the tenant saw "Failed to fetch" for a crop that was then made (plans/
# WEBINAR_SALES.md 26.69). Nothing reads a crop's AVIF or JPEG: the dashboard stores the WebP address.
CROP_FORMAT = "webp"

# The words for a crop whose answer never came. The crop may well have been made, so this says neither
# "failed" nor "done"; applying it again is safe, because the same crop is written to the same address.
CROP_OUTCOME_UNKNOWN = "The image is taking longer than expected to process. Please try applying the crop again."
CROP_UNREACHABLE = "The image service could not be reached. Please try applying the crop again."


def create_crop(event, opener=None):
    """Bake a tenant's crop into a derivative and hand back its URL.

    ASSET images -- product, service, hero -- appear on many surfaces AND in og:image and Product JSON-LD,
    which are URLs in meta tags that CSS can never touch. A CSS crop would leave the uncropped image going
    to Facebook and Google, so for these the crop has to live in the file (plans/IMAGE_CROPPER.md).

    Proxied rather than called from the browser: the resize function's ALLOWED_ORIGINS does not include the
    dashboard, and widening CORS on a public endpoint to save a proxy is the wrong trade.
    """
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_request")

    image_id = str(body.get("image_id") or "").strip()
    if not image_id:
        return error_response("image_id is required.", code="missing_image_id")

    crop = body.get("crop") or {}
    try:
        rect = [float(crop[key]) for key in ("x", "y", "w", "h")]
    except (KeyError, TypeError, ValueError):
        return error_response("crop must supply x, y, w and h.", code="invalid_crop")
    if rect[2] <= 0 or rect[3] <= 0:
        return error_response("crop width and height must be greater than zero.", code="invalid_crop")

    try:
        width = int(body.get("width") or 0)
        height = int(body.get("height") or 0)
    except (TypeError, ValueError):
        return error_response("width and height must be whole numbers.", code="invalid_size")
    if not (CROP_MIN_EDGE <= width <= CROP_MAX_EDGE and CROP_MIN_EDGE <= height <= CROP_MAX_EDGE):
        return error_response(
            f"width and height must be between {CROP_MIN_EDGE} and {CROP_MAX_EDGE}.", code="invalid_size")

    query = f"?fit=cover&format={CROP_FORMAT}&crop={','.join(f'{value:g}' for value in rect)}"
    path = f"/resize/{quote(image_id, safe='')}/{width}x{height}{query}"
    try:
        upstream = call_image_service(path, method="GET", opener=opener, timeout=CROP_TIMEOUT_SECS)
        return json_response(upstream)
    except UpstreamUploadError as exc:
        # Two different facts. `crop_failed`: the service answered and refused, or was never reached, so
        # there is no crop. `crop_outcome_unknown`: the request went and no answer came back, so there may
        # be one. The service's own refusal keeps its status and its words; nothing else of ours is shown.
        if exc.outcome == OUTCOME_UNKNOWN:
            return error_response(CROP_OUTCOME_UNKNOWN, status_code=504, code="crop_outcome_unknown")
        if exc.outcome == NOT_REACHED:
            return error_response(CROP_UNREACHABLE, status_code=502, code="crop_failed")
        return error_response(str(exc), status_code=exc.status_code, code="crop_failed")


def get_upload_status(image_id: str, opener=None):
    try:
        upstream = call_image_service(f"/upload/status/{image_id}", method="GET", opener=opener)
        return json_response(upstream)
    except UpstreamUploadError as exc:
        return error_response(str(exc), status_code=exc.status_code, code="upload_status_failed")


def call_image_service(path: str, *, method: str, body: dict | None = None, opener=None,
                       timeout: int = UPSTREAM_TIMEOUT_SECS) -> dict:
    opener = opener or request.urlopen
    url = f"{image_upload_api_base()}{path}"
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    # Signed as this function's own role (stripe_link/request_signing.py), so the media service can tell
    # who is calling. Signed last: the body's hash and the content type are part of the signature.
    headers = signed_headers(method, url, data, headers)
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener(req, timeout=timeout) as response:
            raw_body = response.read().decode("utf-8")
    except error.HTTPError as exc:
        raw_body = exc.read().decode("utf-8")
        raise UpstreamUploadError(message_from_body(raw_body) or exc.reason, status_code=exc.code) from exc
    except error.URLError as exc:
        # A timeout while CONNECTING arrives wrapped in a URLError; one while READING the answer arrives
        # bare (below). Either way the request may have been received, so the outcome is unknown.
        if isinstance(exc.reason, TimeoutError):
            raise UpstreamUploadError(UPSTREAM_TIMED_OUT, status_code=504, outcome=OUTCOME_UNKNOWN) from exc
        raise UpstreamUploadError(str(exc.reason), status_code=502, outcome=NOT_REACHED) from exc
    except OSError as exc:
        # The request was sent and the answer never arrived whole: a read timeout, or a connection lost
        # while reading. This used to escape as an unhandled exception, which the gateway turns into a 502
        # with no CORS headers and the browser into "Failed to fetch".
        print(f"image service gave no answer to {method} {path.split('?')[0]}: {type(exc).__name__}")
        raise UpstreamUploadError(UPSTREAM_TIMED_OUT, status_code=504, outcome=OUTCOME_UNKNOWN) from exc
    try:
        parsed = json.loads(raw_body or "{}")
    except json.JSONDecodeError as exc:
        raise UpstreamUploadError("Image service returned invalid JSON.", status_code=502) from exc
    if not isinstance(parsed, dict):
        raise UpstreamUploadError("Image service returned an invalid response.", status_code=502)
    return parsed


def image_upload_api_base() -> str:
    return os.environ.get("IMAGE_UPLOAD_API_BASE", DEFAULT_IMAGE_UPLOAD_API_BASE).rstrip("/")


def message_from_body(raw_body: str) -> str:
    try:
        parsed = json.loads(raw_body or "{}")
    except json.JSONDecodeError:
        return raw_body
    return str(parsed.get("message") or parsed.get("error") or "").strip()


# What is known about a request that did not succeed.
REFUSED = "refused"            # the service answered, and its answer was no
NOT_REACHED = "not_reached"    # the request never got there
OUTCOME_UNKNOWN = "unknown"    # it was sent and no answer came back: the work may have been done

UPSTREAM_TIMED_OUT = "The image service is taking longer than expected. Please try again."


class UpstreamUploadError(Exception):
    def __init__(self, message: str, *, status_code: int = 502, outcome: str = REFUSED):
        super().__init__(message)
        self.status_code = status_code
        self.outcome = outcome
