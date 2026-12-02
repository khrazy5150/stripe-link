"""Import a video from a link: the signed-in proxy to image-processing's (non-public) video importer."""
import json
import unittest

from handlers import upload


def event(body, tenant="t1"):
    claims = {"custom:client_id": tenant} if tenant else {}
    return {"httpMethod": "POST", "path": "/upload/multiple", "body": json.dumps(body),
            "requestContext": {"authorizer": {"claims": claims}}}


class VideoImportProxyTests(unittest.TestCase):
    def setUp(self):
        self.sent = []

    def invoker(self, result):
        def call(payload):
            self.sent.append(payload)
            return result
        return call

    def test_it_starts_an_import_for_the_signed_in_tenant(self):
        body = {"action": "import_video", "url": "https://cdn.example.com/a.mp4", "rights_confirmed": True,
                "basePrefix": "offers"}
        response = upload.create_upload(event(body), invoker=self.invoker({"id": "v1", "status": "pending"}))
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"])["id"], "v1")
        self.assertEqual(self.sent, [{"action": "start", "url": "https://cdn.example.com/a.mp4",
                                      "rights_confirmed": True, "tenant_id": "t1", "base_prefix": "offers"}])

    def test_rights_must_be_confirmed_before_anything_is_fetched(self):
        response = upload.create_upload(event({"action": "import_video", "url": "https://x/a.mp4"}),
                                        invoker=self.invoker({}))
        self.assertEqual(json.loads(response["body"])["error"], "rights_required")
        self.assertEqual(self.sent, [])

    def test_the_importers_refusal_reaches_the_tenant_as_written(self):
        refusal = {"error": "import_refused", "message": "That's a video page, not a video file."}
        response = upload.create_upload(event({"action": "import_video", "url": "https://youtu.be/x",
                                               "rights_confirmed": True}), invoker=self.invoker(refusal))
        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(json.loads(response["body"])["message"], "That's a video page, not a video file.")

    def test_an_unavailable_importer_is_a_retryable_502_not_a_crash(self):
        def broken(payload):
            raise RuntimeError("throttled")
        response = upload.create_upload(event({"action": "import_video", "url": "https://x/a.mp4",
                                               "rights_confirmed": True}), invoker=broken)
        self.assertEqual(response["statusCode"], 502)
