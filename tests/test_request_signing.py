"""A request to the media service's API is signed as the calling function's own role."""
import hashlib
import hmac
import io
import json
import os
import re
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl, quote, urlsplit

from handlers import upload
from stripe_link.request_signing import signed_headers

ENV = {"AWS_ACCESS_KEY_ID": "AKIDEXAMPLE", "AWS_SECRET_ACCESS_KEY": "secret-example", "AWS_SESSION_TOKEN": "token-example"}
API = "https://abc123.execute-api.us-west-2.amazonaws.com/v3"


def by_hand(method, url, body, headers, secret):
    """Signature Version 4, written out from the specification, independent of the SDK."""
    parts = urlsplit(url)
    names = [n for n in re.search(r"SignedHeaders=([^,]+)", headers["Authorization"]).group(1).split(";")]
    lower = {k.lower(): " ".join(str(v).split()) for k, v in headers.items()}
    lower.setdefault("host", parts.netloc)
    query = "&".join(sorted(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in parse_qsl(parts.query, keep_blank_values=True)))
    canonical = "\n".join([method, quote(parts.path, safe="/-_.~"), query, "".join(f"{n}:{lower[n]}\n" for n in names),
                           ";".join(names), hashlib.sha256(body or b"").hexdigest()])
    date = lower["x-amz-date"]; scope = f"{date[:8]}/us-west-2/execute-api/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = ("AWS4" + secret).encode()
    for piece in (date[:8], "us-west-2", "execute-api", "aws4_request"):
        key = hmac.new(key, piece.encode(), hashlib.sha256).digest()
    return hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()


class SigningTests(unittest.TestCase):
    def test_an_api_address_is_signed_for_execute_api_in_its_own_region(self):
        out = signed_headers("GET", API + "/upload/status/0cTApNAsa2a", environ=ENV)
        self.assertRegex(out["Authorization"], r"^AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/\d{8}/us-west-2/execute-api/aws4_request, ")
        self.assertEqual(out["X-Amz-Security-Token"], "token-example")
        self.assertIn("X-Amz-Date", out)

    def test_the_signature_is_the_one_the_specification_gives(self):
        cases = [("GET", API + "/upload/status/0cTApNAsa2a", None, {}),
                 ("GET", API + "/resize/0cTApNAsa2a/400x300?fit=cover&crop=0.1,0.25,0.5,0.5", None, {}),
                 ("POST", API + "/upload/multiple", b'{"fileName":"a b.png","contentType":"image/png"}', {"Content-Type": "application/json"}),
                 ("DELETE", API + "/delete/0cTApNAsa2a", None, {})]
        for method, url, body, headers in cases:
            with self.subTest(method=method, url=url):
                out = signed_headers(method, url, body, headers, environ=ENV)
                self.assertEqual(re.search(r"Signature=([0-9a-f]{64})", out["Authorization"]).group(1),
                                 by_hand(method, url, body, out, ENV["AWS_SECRET_ACCESS_KEY"]))

    def test_the_body_is_part_of_the_signature(self):
        one = signed_headers("POST", API + "/upload", b'{"a":1}', {"content-type": "application/json"}, environ=ENV)
        self.assertNotEqual(by_hand("POST", API + "/upload", b'{"a":2}', one, ENV["AWS_SECRET_ACCESS_KEY"]),
                            re.search(r"Signature=([0-9a-f]{64})", one["Authorization"]).group(1))

    def test_the_content_type_is_kept_and_signed(self):
        out = signed_headers("POST", API + "/upload", b"{}", {"content-type": "application/json"}, environ=ENV)
        self.assertEqual({k.lower(): v for k, v in out.items()}["content-type"], "application/json")
        self.assertIn("content-type", out["Authorization"])

    def test_a_presigned_storage_address_is_left_alone(self):
        # A second signature on a presigned request makes storage refuse the upload.
        for url in ("https://bucket.s3.us-west-2.amazonaws.com/offers/x/original.png?X-Amz-Signature=abc",
                    "https://images.juniorbay.com/offers/x/medium.webp", "https://img.example/v3/upload"):
            self.assertEqual(signed_headers("PUT", url, b"x", {"content-type": "image/png"}, environ=ENV), {"content-type": "image/png"})

    def test_no_identity_means_unsigned_and_no_lookup(self):
        for env in ({}, {"AWS_ACCESS_KEY_ID": "AKIDEXAMPLE"}, {"AWS_SECRET_ACCESS_KEY": "s"}):
            self.assertEqual(signed_headers("GET", API + "/upload/status/x", environ=env), {})

    def test_the_callers_headers_are_not_changed(self):
        mine = {"content-type": "application/json"}
        signed_headers("POST", API + "/upload", b"{}", mine, environ=ENV)
        self.assertEqual(mine, {"content-type": "application/json"})

    def test_a_long_lived_key_without_a_token_is_signed_without_one(self):
        out = signed_headers("GET", API + "/upload/status/x", environ={k: v for k, v in ENV.items() if "TOKEN" not in k})
        self.assertIn("Authorization", out)
        self.assertNotIn("X-Amz-Security-Token", out)


class ProxyTests(unittest.TestCase):
    """handlers/upload.py: every call to the media service carries the signature."""

    def sent(self, method, path, body=None):
        seen = []

        class Reply(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def opener(req, timeout=0):
            seen.append(req)
            return Reply(b"{}")

        with patch.dict(os.environ, {**ENV, "IMAGE_UPLOAD_API_BASE": API}):
            upload.call_image_service(path, method=method, body=body, opener=opener)
        return seen[0]

    def test_presign_status_and_crop_are_signed(self):
        for method, path, body in (("POST", "/upload/multiple", {"fileName": "a.png"}), ("GET", "/upload/status/0cTApNAsa2a", None),
                                   ("GET", "/resize/0cTApNAsa2a/400x300?fit=cover&crop=0.1,0.1,0.5,0.5", None)):
            with self.subTest(path=path):
                req = self.sent(method, path, body)
                headers = {k.lower(): v for k, v in req.header_items()}
                self.assertIn("authorization", headers)
                sent = {"Authorization": headers["authorization"], **{k: v for k, v in headers.items() if k != "authorization"}}
                self.assertEqual(re.search(r"Signature=([0-9a-f]{64})", headers["authorization"]).group(1),
                                 by_hand(method, req.full_url, req.data, sent, ENV["AWS_SECRET_ACCESS_KEY"]))

    def test_the_bytes_sent_are_the_bytes_signed(self):
        req = self.sent("POST", "/upload/multiple", {"fileName": "a.png", "basePrefix": "offers"})
        self.assertEqual(json.loads(req.data), {"fileName": "a.png", "basePrefix": "offers"})

    def test_the_role_may_call_exactly_the_three_routes_the_proxy_uses(self):
        text = open(os.path.join(os.path.dirname(__file__), "..", "template.yaml")).read()
        block = text[text.index("  UploadFunction:"):]
        block = block[:block.index("    Metadata:")]
        self.assertEqual(sorted(re.findall(r"execute-api:\$\{AWS::Region\}:\$\{AWS::AccountId\}:(\S+?)\"", block)),
                         ["dph4d1c6p8/v3/GET/resize/*/*", "dph4d1c6p8/v3/GET/upload/status/*", "dph4d1c6p8/v3/POST/upload/multiple"])
        self.assertIn("dph4d1c6p8.execute-api.us-west-2.amazonaws.com/v3", block)


if __name__ == "__main__":
    unittest.main()
