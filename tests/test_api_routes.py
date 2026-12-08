"""The API's routes and invoke permissions (plans/TRANSFORM_BUDGET.md Phase 5).

Routes are declared as `Metadata: Routes` on their function and rendered by scripts/render_routes.py into the
RestApi's definition and the functions' `AWS::Lambda::Permission`s. This file checks the RESULT, without
using the generator's own matching, so a bug in the generator cannot pass its own test:

* every route is in the API definition, integrated with its own function, with the right auth;
* every route can invoke its function (a missing permission is a 500 for that route, not a deploy error);
* no permission admits a route its function's per-route permission would not have admitted. SAM's own
  per-route permission is `<api>/*/<METHOD><path>` with each `{param}` as `*`, and in an ARN pattern `*`
  also matches `/`, so `GET /pages/{page_id}` already admitted `GET /pages/{page_id}/post-checkout/next`.
  That is the ceiling; a consolidated pattern may reach no further among the template's routes;
* nothing declares a SAM `Api` event again, which would bring back a permission per route.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

import pytest

import template_routes
from template_routes import Route

ROOT = pathlib.Path(__file__).resolve().parents[1]
VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")


def _strings(route: Route) -> set[str]:
    path = re.sub(r"\{[^}]*\}", "*", route.path)
    return {f"{v}{path}" for v in (VERBS if route.method == "ANY" else (route.method,))}


def _like(pattern: str, value: str) -> bool:
    """ArnLike within one ARN component: `*` is any run of characters, `/` included; `?` is one character."""
    rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return re.fullmatch(rx, value) is not None


def api_permissions(template: str) -> list[tuple[str, str, str]]:
    """(logical id, function, pattern after `<api>/<stage>/`) for every permission whose source is the API."""
    out = []
    for logical_id, body in re.findall(r"^  ([A-Za-z0-9]+):\n    Type: AWS::Lambda::Permission\n(.*?)(?=^  \S|^\S|\Z)",
                                       template, re.M | re.S):
        source = re.search(r"SourceArn: (.*)", body)
        if not source or "RestApi" not in source.group(1):
            continue
        function = re.search(r"FunctionName: !Ref (\S+)", body).group(1)
        match = re.search(r"\$\{RestApi\}/([^/]+)/(\S+?)\"", source.group(1))
        assert match, f"{logical_id}: unreadable SourceArn {source.group(1)}"
        assert match.group(1) == "*", f"{logical_id}: stage {match.group(1)!r}, SAM used `*`"
        assert "Principal: apigateway.amazonaws.com" in body, logical_id
        out.append((logical_id, function, match.group(2)))
    return out


def problems(template: str) -> list[str]:
    routes = template_routes.routes(template)
    perms = api_permissions(template)
    found = []
    if re.search(r"^ {10}Type: Api$", template, re.M):
        found.append("a SAM `Api` event is back: SAM writes a permission per event; declare it in `Metadata: Routes`")
    every = {s: r for r in routes for s in _strings(r)}
    by_function: dict[str, list[str]] = {}
    for _, function, pattern in perms:
        by_function.setdefault(function, []).append(pattern)
    routed = {r.function for r in routes}
    for function in sorted(set(by_function) - routed):
        found.append(f"{function} has an API invoke permission but no route")
    ceiling: dict[str, set[str]] = {}
    for r in routes:
        own = f"{'*' if r.method == 'ANY' else r.method}{re.sub(r'{[^}]*}', '*', r.path)}"
        ceiling.setdefault(r.function, set()).update(s for s in every if _like(own, s))
    for r in routes:
        for s in sorted(_strings(r)):
            if not any(_like(p, s) for p in by_function.get(r.function, ())):
                found.append(f"{r.method} {r.path}: no permission lets the API invoke {r.function}")
    for function, patterns in sorted(by_function.items()):
        for p in patterns:
            beyond = sorted(s for s in every if _like(p, s) and s not in ceiling.get(function, set()))
            if beyond:
                found.append(f"{function} permission {p!r} admits {beyond[:3]}, beyond its own routes' reach")
    for r in routes:
        key = "x-amazon-apigateway-any-method" if r.method == "ANY" else r.method.lower()
        line = re.search(rf"^          {re.escape(r.path)}:\n(?: {{12}}.*\n)*? {{12}}{key}: (.*)$", template, re.M)
        if not line:
            found.append(f"{r.method} {r.path}: not in the API definition")
            continue
        if f"${{{r.function}.Arn}}" not in line.group(1):
            found.append(f"{r.method} {r.path}: the API integrates it with another function")
        wanted = "NONE" if r.public else "CognitoAuthorizer"
        if f"security: [{{{wanted}: []}}]" not in line.group(1):
            found.append(f"{r.method} {r.path}: auth is not {wanted}")
    return found


@pytest.fixture(scope="module")
def template() -> str:
    return template_routes.TEMPLATE.read_text(encoding="utf-8")


def test_the_parse_sees_the_routes_and_permissions(template):
    routes = template_routes.routes(template)
    assert len(routes) >= 200
    assert sum(r.public for r in routes) >= 50
    assert sum(r.method == "ANY" for r in routes) >= 9
    assert len(api_permissions(template)) >= 70
    assert len({(r.method, r.path) for r in routes}) == len(routes), "a route is declared twice"


def test_routes_and_permissions_are_exact(template):
    assert problems(template) == []


def test_the_generated_blocks_are_current():
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "render_routes.py"), "--check"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


# --- the guard fails when it should -------------------------------------------------------------------

def _mutated(template: str, old: str, new: str) -> str:
    assert old in template, old
    return template.replace(old, new, 1)


def test_a_widened_permission_is_reported(template):
    t = _mutated(template, '${RestApi}/*/*/shipping/*"', '${RestApi}/*/*/*"')
    assert any("ShippingFunction permission" in p and "beyond" in p for p in problems(t))


def test_a_missing_permission_is_reported(template):
    t = _mutated(template, '${RestApi}/*/*/shipping/*"', '${RestApi}/*/*/shipping/nothing"')
    assert any("POST /shipping/labels: no permission" in p for p in problems(t))


def test_a_route_with_the_wrong_auth_is_reported(template):
    t = _mutated(template, "        - POST /auth/refresh public\n", "        - POST /auth/refresh\n")
    assert any("POST /auth/refresh: auth is not CognitoAuthorizer" in p for p in problems(t))


def test_a_route_missing_from_the_api_is_reported(template):
    t = _mutated(template, "        - POST /shipping/labels\n", "        - POST /shipping/labels\n        - POST /shipping/brand-new\n")
    assert any("POST /shipping/brand-new: not in the API definition" in p for p in problems(t))


def test_a_sam_api_event_is_reported(template):
    t = _mutated(template, "      Events:\n", "      Events:\n        Sneaky:\n          Type: Api\n", )
    assert any("SAM `Api` event" in p for p in problems(t))


def test_an_unreadable_route_line_raises(template):
    t = _mutated(template, "        - POST /shipping/labels\n", "        - POTS /shipping/labels\n")
    with pytest.raises(ValueError, match="unreadable route"):
        template_routes.routes(t)
