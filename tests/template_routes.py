"""Every API route in template.yaml, read from the functions' `Metadata: Routes` (plans/TRANSFORM_BUDGET.md Phase 5).

A route is declared beside the function that serves it:

    Metadata:
      Routes:
        - GET /shipping
        - POST /auth/refresh public

`public` means no authorizer; every other route is behind the Cognito authorizer, which is the API's default.
`scripts/render_routes.py` renders these into the RestApi's definition and the functions' invoke permissions.
They are not SAM `Api` events because SAM writes one `AWS::Lambda::Permission` per event and cannot be told
not to: 230 of the stack's 500 resources.

Parsed as text, like every other template guard (no YAML library in the test environment).
"""
from __future__ import annotations

import pathlib
import re
from typing import NamedTuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template.yaml"

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "ANY")
_ROUTE = re.compile(r"^ {8}- ([A-Z]+) (/\S*)( public)?$")


class Route(NamedTuple):
    function: str
    method: str  # upper case; ANY is every verb
    path: str
    public: bool


def function_blocks(template: str) -> dict[str, str]:
    """{logical id: block text} for every AWS::Serverless::Function."""
    return dict(re.findall(r"^  ([A-Za-z0-9]+):\n(    Type: AWS::Serverless::Function\n.*?)(?=^  \S|^\S|\Z)",
                           template, re.M | re.S))


def _routes_block(block: str) -> str:
    match = re.search(r"^    Metadata:\n(?: {6}#.*\n)*      Routes:\n((?: {8}.*\n|\s*\n)*)", block, re.M)
    return match.group(1) if match else ""


def routes(template: str | None = None) -> list[Route]:
    """Every declared route, in template order. Raises on a line under `Routes:` it cannot read, so a typo
    fails loudly rather than becoming a route that silently does not exist."""
    text = TEMPLATE.read_text(encoding="utf-8") if template is None else template
    out: list[Route] = []
    for function, block in function_blocks(text).items():
        for line in _routes_block(block).splitlines():
            if not line.strip() or line.strip().startswith("#"):
                continue
            match = _ROUTE.match(line)
            if not match or match.group(1) not in METHODS:
                raise ValueError(f"{function}: unreadable route line {line.strip()!r} "
                                 "(expected `- METHOD /path` or `- METHOD /path public`)")
            out.append(Route(function, match.group(1), match.group(2), bool(match.group(3))))
    return out
