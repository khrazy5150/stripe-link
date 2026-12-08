"""CORS preflight is answered ONCE, by `OPTIONS /{proxy+}` (plans/TRANSFORM_BUDGET.md Phase 4).

SAM's `Cors:` wrote an identical 885-byte OPTIONS mock onto every path (174 of them, 154 KB). API Gateway
answers an OPTIONS on a path with no OPTIONS method of its own from the greedy `/{proxy+}`, so one mock in
the RestApi's DefinitionBody does the same job. The exception is a path with an ANY route: ANY matches
OPTIONS too, so its preflight would reach the Lambda through the Cognito authorizer and 401. Each such path
carries its own mock, which scripts/render_routes.py writes (Phase 5); this file pins that it does.

Parsed as text, like the other template guards (no YAML library in the test environment).
"""
from __future__ import annotations

import re

import pytest

import template_routes


def _resource_block(template: str, logical_id: str) -> str:
    match = re.search(rf"^  {logical_id}:\n(.*?)(?=^  [A-Za-z0-9]+:\n|^[A-Za-z])", template, re.M | re.S)
    if not match:
        raise AssertionError(f"{logical_id} not found in the template")
    return match.group(1)


def _path_entry(api_block: str, path: str) -> str:
    match = re.search(rf"^          {re.escape(path)}:\n((?: {{12}}.*\n)*)", api_block, re.M)
    return match.group(1) if match else ""


def preflight_problems(template: str) -> list[str]:
    api = _resource_block(template, "RestApi")
    problems = []
    if re.search(r"^      Cors:", api, re.M):
        problems.append("RestApi has `Cors:` again: SAM would write a mock onto every path")
    catch_all = _path_entry(api, "/{proxy+}")
    if "options: &CorsPreflight" not in catch_all or "type: mock" not in catch_all:
        problems.append("no `OPTIONS /{proxy+}` mock: no path would answer a preflight")
    routes = template_routes.routes(template)
    for path in sorted({r.path for r in routes if r.method == "ANY"}):
        if "options: *CorsPreflight" not in _path_entry(api, path):
            problems.append(f"ANY {path}: no OPTIONS mock of its own, so its preflight reaches the authorizer")
    for r in routes:
        if r.method == "OPTIONS":
            problems.append(f"{r.function} routes OPTIONS {r.path}: preflight is the gateway's")
    gateway = re.search(r"UNAUTHORIZED:.*?Headers:\n(.*?)\n        [A-Z_]+:", api, re.S)
    for header, value in re.findall(r"(Access-Control-Allow-\w+): (\"'[^']*'\")", gateway.group(1) if gateway else ""):
        if f"method.response.header.{header}: {value}" not in catch_all:
            problems.append(f"preflight {header} differs from the gateway's 401 ({value})")
    return problems


@pytest.fixture(scope="module")
def template() -> str:
    return template_routes.TEMPLATE.read_text(encoding="utf-8")


def test_the_template_answers_every_preflight(template):
    assert preflight_problems(template) == []


def test_the_parse_sees_the_any_paths(template):
    api = _resource_block(template, "RestApi")
    any_paths = {r.path for r in template_routes.routes(template) if r.method == "ANY"}
    assert len(any_paths) >= 9
    assert "options: *CorsPreflight" in _path_entry(api, "/services/{service_id}")


# --- the guard fails when it should -------------------------------------------------------------------

def _mutated(template: str, old: str, new: str) -> str:
    assert old in template, old
    return template.replace(old, new, 1)


def test_restoring_cors_is_reported(template):
    t = _mutated(template, "      DefinitionBody:\n", "      Cors:\n        AllowOrigin: \"'*'\"\n      DefinitionBody:\n")
    assert any("`Cors:`" in p for p in preflight_problems(t))


def test_an_any_path_without_its_mock_is_reported(template):
    t = _mutated(template, "          /services/{service_id}:\n            options: *CorsPreflight\n",
                 "          /services/{service_id}:\n")
    assert any("ANY /services/{service_id}: no OPTIONS mock" in p for p in preflight_problems(t))


def test_an_options_route_is_reported(template):
    t = _mutated(template, "        - POST /shipping/labels\n", "        - POST /shipping/labels\n        - OPTIONS /shipping/labels\n")
    assert any("routes OPTIONS /shipping/labels" in p for p in preflight_problems(t))


def test_a_preflight_header_drifting_from_the_gateway_is_reported(template):
    t = _mutated(template, "method.response.header.Access-Control-Allow-Origin: \"'*'\"",
                 "method.response.header.Access-Control-Allow-Origin: \"'https://example.com'\"")
    assert any("Access-Control-Allow-Origin" in p for p in preflight_problems(t))


def test_dropping_the_catch_all_is_reported(template):
    t = _mutated(template, "            options: &CorsPreflight\n", "            put: &CorsPreflight\n")
    assert any("no `OPTIONS /{proxy+}` mock" in p for p in preflight_problems(t))
