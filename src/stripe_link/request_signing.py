"""Sign a request to an API Gateway endpoint with the caller's own AWS identity (Signature Version 4).

The media service's API is called server to server. A signed request says WHICH role is calling, so the
service can require that identity instead of accepting anyone who knows the address. An endpoint that
does not require a signature ignores one, so signing is safe to ship ahead of the requirement.

Only `*.execute-api.<region>.amazonaws.com` is signed. Every other address is returned untouched, which
matters for the upload itself: that goes to a PRESIGNED storage address, and adding a second signature to
a presigned request makes storage refuse it.

The identity is read from the three variables every Lambda runtime sets. Reading them directly, and not
through the SDK's credential chain, means a process that has none (a unit test, a laptop without a
session) is never sent looking for an instance profile on the network; it sends the request unsigned.
"""
from __future__ import annotations

import os
import re
from urllib.parse import parse_qsl, urlsplit, urlunsplit

_API_HOST = re.compile(r"^[a-z0-9]+\.execute-api\.([a-z0-9-]+)\.amazonaws\.com$")


def signed_headers(method: str, url: str, body: bytes | None = None, headers: dict | None = None, *,
                   environ=None) -> dict:
    """The headers to send: `headers` plus a signature when `url` is an API Gateway address.

    `body` must be the exact bytes that will be sent, because their hash is part of what is signed.
    """
    out = dict(headers or {})
    environ = os.environ if environ is None else environ
    match = _API_HOST.match((urlsplit(url).hostname or "").lower())
    key, secret = environ.get("AWS_ACCESS_KEY_ID"), environ.get("AWS_SECRET_ACCESS_KEY")
    if not match or not key or not secret:
        return out
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest
    from botocore.credentials import Credentials

    # The query is handed over as decoded pairs, not left in the address. Given an address, the SDK signs
    # the query exactly as written; the specification (and so the gateway) signs each value percent-encoded.
    # They differ on a comma, which a crop request carries (`crop=0.1,0.1,0.5,0.5`): signed as written,
    # that request would be refused the day a signature is required, and only that request.
    parts = urlsplit(url)
    request = AWSRequest(method=method.upper(), url=urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
                         params=parse_qsl(parts.query, keep_blank_values=True), data=body, headers=out)
    SigV4Auth(Credentials(key, secret, environ.get("AWS_SESSION_TOKEN") or None), "execute-api", match.group(1)).add_auth(request)
    return {name: value for name, value in request.headers.items()}
