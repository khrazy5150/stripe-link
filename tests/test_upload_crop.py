"""Baking a tenant's crop into a derivative.

ASSET images -- product, service, landing hero -- differ from decorative ones in a way that decides the
mechanism: the same photo appears on several surfaces AND in `og:image` and Product JSON-LD, which are URLs
in meta tags. CSS cannot reach a meta tag, so a CSS-cropped product would still send the uncropped image to
Facebook and Google. For these the crop has to live in the file (plans/IMAGE_CROPPER.md).
"""

import io
import json
import unittest
from urllib import error

from handlers import upload
from handlers.upload import CROP_MAX_EDGE, CROP_MIN_EDGE, create_crop


class FakeUpstream:
    def __init__(self, payload=None, status=200):
        self.payload = payload if payload is not None else {"urls": {"webp": "https://cdn/x/custom.webp"}}
        self.status = status
        self.requests = []
        self.timeouts = []

    def __call__(self, req, *args, **kwargs):
        self.requests.append(req.full_url)
        self.timeouts.append(kwargs.get("timeout"))
        upstream = self

        class Response:
            status = upstream.status

            def read(self):
                return json.dumps(upstream.payload).encode()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return Response()


def call(payload, upstream=None):
    upstream = upstream or FakeUpstream()
    event = {"httpMethod": "POST", "path": "/upload/crop", "body": json.dumps(payload)}
    return create_crop(event, opener=upstream), upstream


GOOD = {"image_id": "img_123", "width": 1600, "height": 900,
        "crop": {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.25}}


class RequestShapeTests(unittest.TestCase):
    def test_it_asks_the_service_for_exactly_the_tenants_rect(self):
        response, upstream = call(GOOD)
        self.assertEqual(response["statusCode"], 200)
        self.assertIn("/resize/img_123/1600x900", upstream.requests[0])
        self.assertIn("crop=0.1,0.2,0.5,0.25", upstream.requests[0])

    def test_it_asks_for_cover_so_the_box_is_filled(self):
        # The rect already decides what is kept; `inside` would letterbox it and reintroduce dead space.
        _, upstream = call(GOOD)
        self.assertIn("fit=cover", upstream.requests[0])

    def test_the_image_id_is_escaped_into_the_path(self):
        # It is client-supplied, so it must not be able to reshape the upstream URL.
        _, upstream = call({**GOOD, "image_id": "../../admin"})
        self.assertNotIn("/resize/../../admin", upstream.requests[0])

    def test_it_returns_what_the_service_returned(self):
        response, _ = call(GOOD)
        self.assertIn("custom.webp", response["body"])


class Failing:
    """An image service that does not answer: `at` says whether opening the connection or reading the
    answer is what fails, and `exc` with what."""

    def __init__(self, exc, at="read"):
        self.exc, self.at, self.requests, self.timeouts = exc, at, [], []

    def __call__(self, req, *args, **kwargs):
        self.requests.append(req.full_url)
        self.timeouts.append(kwargs.get("timeout"))
        if self.at == "connect":
            raise self.exc
        failing = self

        class Response:
            def read(self):
                raise failing.exc

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return Response()


def refusal(status, payload):
    def opener(req, *args, **kwargs):
        raise error.HTTPError(req.full_url, status, "upstream said no", {}, io.BytesIO(json.dumps(payload).encode()))
    return opener


def body_of(response):
    return json.loads(response["body"])


class OneFormatTests(unittest.TestCase):
    """Asked for no format, the service encodes AVIF, WebP and JPEG in turn, and the AVIF alone outlasted
    this proxy on an ordinary 4000x3000 photograph (plans/WEBINAR_SALES.md 26.69). Nothing reads a crop's
    AVIF or JPEG, so the crop asks for the one file the dashboard stores."""

    def test_a_crop_asks_for_webp_and_nothing_else(self):
        _, upstream = call(GOOD)
        self.assertIn("format=webp", upstream.requests[0])
        self.assertEqual(upstream.requests[0].count("format="), 1)

    def test_the_webp_address_the_service_made_is_what_comes_back(self):
        made = {"urls": {"webp": "https://cdn/products/a/custom_1600x900_abc.webp"}, "formats": ["webp"]}
        response, _ = call(GOOD, FakeUpstream(made))
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body_of(response), made)

    def test_the_same_crop_asked_twice_is_the_same_request(self):
        # The service names a derivative after the request (size + the rect in pixels), so an identical
        # request is what makes a retry land on the same address instead of leaving a second file.
        upstream = FakeUpstream()
        call(GOOD, upstream)
        call(json.loads(json.dumps(GOOD)), upstream)
        self.assertEqual(upstream.requests[0], upstream.requests[1])

    def test_a_different_framing_is_a_different_request(self):
        upstream = FakeUpstream()
        call(GOOD, upstream)
        call({**GOOD, "crop": {**GOOD["crop"], "x": 0.2}}, upstream)
        self.assertNotEqual(upstream.requests[0], upstream.requests[1])


class TheWaitTests(unittest.TestCase):
    def test_a_crop_is_given_25_seconds(self):
        # Under the API's 29 and this function's 30, so a slow crop is answered by us, never cut off.
        _, upstream = call(GOOD)
        self.assertEqual(upstream.timeouts, [25])
        self.assertLess(upload.CROP_TIMEOUT_SECS, 29)

    def test_a_slow_crop_that_answers_inside_the_wait_succeeds(self):
        class Slow(FakeUpstream):
            def __call__(self, req, *args, **kwargs):
                # The service took 20.9 seconds on 2026-12-21: longer than the old 15, inside the new 25.
                assert kwargs["timeout"] > 20.9, "the proxy would have given up on this crop"
                return super().__call__(req, *args, **kwargs)

        response, _ = call(GOOD, Slow())
        self.assertEqual(response["statusCode"], 200)

    def test_upload_and_status_still_wait_15_seconds(self):
        upstream = FakeUpstream({"id": "img_1", "status": "complete"})
        upload.create_upload({"httpMethod": "POST", "path": "/upload/multiple",
                              "body": json.dumps({"fileName": "a.jpg", "contentType": "image/jpeg"})},
                             opener=upstream)
        upload.get_upload_status("img_1", opener=upstream)
        self.assertEqual(upstream.timeouts, [15, 15])


class NoAnswerTests(unittest.TestCase):
    """The request went and nothing came back. The crop may have been made -- on 2026-12-21 it was, three
    times -- so this is neither a failure nor a success, and it must be ANSWERED: an exception here becomes
    a gateway 502 without CORS headers, which a browser reports only as "Failed to fetch"."""

    WORDS = "The image is taking longer than expected to process. Please try applying the crop again."

    def _unknown(self, upstream):
        response, _ = call(GOOD, upstream)
        self.assertEqual(response["statusCode"], 504)
        self.assertEqual(body_of(response)["error"], "crop_outcome_unknown")
        self.assertEqual(body_of(response)["message"], self.WORDS)
        self.assertEqual(response["headers"]["Access-Control-Allow-Origin"], "*")
        return response

    def test_a_read_timeout_is_an_unknown_outcome(self):
        self._unknown(Failing(TimeoutError("The read operation timed out")))

    def test_a_connection_timeout_is_an_unknown_outcome(self):
        self._unknown(Failing(error.URLError(TimeoutError("timed out")), at="connect"))

    def test_a_connection_lost_while_reading_is_an_unknown_outcome(self):
        self._unknown(Failing(ConnectionResetError(104, "Connection reset by peer")))

    def test_the_tenant_is_never_shown_the_exception(self):
        for upstream in (Failing(TimeoutError("The read operation timed out")),
                         Failing(error.URLError(TimeoutError("timed out")), at="connect"),
                         Failing(error.URLError(ConnectionRefusedError(111, "Connection refused")), at="connect")):
            response, _ = call(GOOD, upstream)
            for leak in ("timed out", "Errno", "refused", "Traceback", "urlopen"):
                self.assertNotIn(leak, response["body"])

    def test_it_is_not_asked_a_second_time(self):
        # Two waits do not fit under the gateway; the retry is the tenant's, with the dialog still open.
        upstream = Failing(TimeoutError("The read operation timed out"))
        call(GOOD, upstream)
        self.assertEqual(len(upstream.requests), 1)


class ConfirmedFailureTests(unittest.TestCase):
    def test_a_service_that_was_never_reached_is_a_failure_not_an_unknown(self):
        response, _ = call(GOOD, Failing(error.URLError(ConnectionRefusedError(111, "Connection refused")),
                                         at="connect"))
        self.assertEqual(response["statusCode"], 502)
        self.assertEqual(body_of(response)["error"], "crop_failed")
        self.assertEqual(response["headers"]["Access-Control-Allow-Origin"], "*")

    def test_the_services_refusal_keeps_its_status_and_its_words(self):
        for status, payload, words in (
                (400, {"error": "Invalid crop", "message": "Crop must lie within 0..1"}, "Crop must lie within 0..1"),
                (404, {"error": "Image not found", "message": "No record exists for this ID"},
                 "No record exists for this ID"),
                (500, {"error": "internal_error", "message": "extract_area: bad extract area"},
                 "extract_area: bad extract area")):
            with self.subTest(status=status):
                response, _ = call(GOOD, refusal(status, payload))
                self.assertEqual(response["statusCode"], status)
                self.assertEqual(body_of(response)["error"], "crop_failed")
                self.assertEqual(body_of(response)["message"], words)
                self.assertEqual(response["headers"]["Access-Control-Allow-Origin"], "*")

    def test_an_answer_that_is_not_json_is_a_failure(self):
        class Garbage(FakeUpstream):
            def __call__(self, req, *args, **kwargs):
                response = super().__call__(req, *args, **kwargs)
                response.read = lambda: b"<html>"
                return response

        response, _ = call(GOOD, Garbage())
        self.assertEqual(response["statusCode"], 502)
        self.assertEqual(body_of(response)["error"], "crop_failed")


class UploadAndStatusTests(unittest.TestCase):
    """The same helper serves the upload and its status. Their requests and their refusals are as they
    were; the one change is that a timeout is answered instead of raised."""

    UPLOAD = {"httpMethod": "POST", "path": "/upload/multiple",
              "body": json.dumps({"fileName": "a.jpg", "contentType": "image/jpeg"})}

    def test_their_requests_carry_no_format(self):
        upstream = FakeUpstream({"id": "img_1"})
        upload.create_upload(self.UPLOAD, opener=upstream)
        upload.get_upload_status("img_1", opener=upstream)
        self.assertTrue(upstream.requests[0].endswith("/upload/multiple"))
        self.assertTrue(upstream.requests[1].endswith("/upload/status/img_1"))

    def test_their_refusals_keep_status_words_and_code(self):
        said = refusal(404, {"message": "No record exists for this ID"})
        response = upload.get_upload_status("img_1", opener=said)
        self.assertEqual((response["statusCode"], body_of(response)["error"], body_of(response)["message"]),
                         (404, "upload_status_failed", "No record exists for this ID"))
        response = upload.create_upload(self.UPLOAD, opener=refusal(400, {"message": "Unsupported type"}))
        self.assertEqual((response["statusCode"], body_of(response)["error"], body_of(response)["message"]),
                         (400, "upload_failed", "Unsupported type"))

    def test_an_unreachable_service_is_reported_as_before(self):
        response = upload.get_upload_status(
            "img_1", opener=Failing(error.URLError("Name or service not known"), at="connect"))
        self.assertEqual((response["statusCode"], body_of(response)["error"], body_of(response)["message"]),
                         (502, "upload_status_failed", "Name or service not known"))

    def test_a_timeout_is_answered_not_raised(self):
        for run, code in ((lambda o: upload.create_upload(self.UPLOAD, opener=o), "upload_failed"),
                          (lambda o: upload.get_upload_status("img_1", opener=o), "upload_status_failed")):
            response = run(Failing(TimeoutError("The read operation timed out")))
            self.assertEqual((response["statusCode"], body_of(response)["error"]), (504, code))
            self.assertNotIn("read operation", response["body"])
            self.assertEqual(response["headers"]["Access-Control-Allow-Origin"], "*")


class ValidationTests(unittest.TestCase):
    """Everything here reaches the service as a URL, so a bad value becomes a 500 from a system that had
    no way to know better. Refuse it at the edge instead."""

    def _refused(self, payload):
        response, upstream = call(payload)
        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(upstream.requests, [], "a refused request must not reach the service")

    def test_an_image_id_is_required(self):
        self._refused({k: v for k, v in GOOD.items() if k != "image_id"})

    def test_a_crop_needs_all_four_numbers(self):
        for missing in ("x", "y", "w", "h"):
            with self.subTest(missing=missing):
                crop = {k: v for k, v in GOOD["crop"].items() if k != missing}
                self._refused({**GOOD, "crop": crop})

    def test_a_zero_area_crop_is_refused(self):
        for crop in ({"x": 0, "y": 0, "w": 0, "h": 1}, {"x": 0, "y": 0, "w": 1, "h": 0}):
            with self.subTest(crop=crop):
                self._refused({**GOOD, "crop": crop})

    def test_the_output_box_is_bounded(self):
        # Unbounded, a tenant could ask the service to render something enormous on the platform's dime.
        for size in (CROP_MIN_EDGE - 1, CROP_MAX_EDGE + 1, 0, -100):
            with self.subTest(size=size):
                self._refused({**GOOD, "width": size})
                self._refused({**GOOD, "height": size})

    def test_non_numeric_values_are_refused(self):
        self._refused({**GOOD, "width": "big"})
        self._refused({**GOOD, "crop": {"x": "a", "y": 0, "w": 1, "h": 1}})

    def test_a_malformed_body_is_refused(self):
        event = {"httpMethod": "POST", "path": "/upload/crop", "body": "not json"}
        self.assertEqual(create_crop(event, opener=FakeUpstream())["statusCode"], 400)


class RoutingTests(unittest.TestCase):
    def test_the_route_exists_in_the_template(self):
        import pathlib
        import re

        tmpl = (pathlib.Path(__file__).resolve().parents[1] / "template.yaml").read_text()
        block = re.search(r"^  UploadFunction:\n((?:    .*\n|\n)*)", tmpl, re.M)
        self.assertIsNotNone(block)
        self.assertIn("/upload/crop", block.group(1),
                      "the handler answers /upload/crop but nothing routes to it")

    def test_the_handler_dispatches_crop_separately_from_upload(self):
        from handlers import upload

        event = {"httpMethod": "POST", "path": "/upload/crop", "body": json.dumps(GOOD)}
        upstream = FakeUpstream()
        response = upload.handler(event, None, opener=upstream)
        self.assertEqual(response["statusCode"], 200)
        self.assertIn("/resize/", upstream.requests[0], "a crop must not be sent to /upload/multiple")


if __name__ == "__main__":
    unittest.main()
