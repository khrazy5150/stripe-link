"""CORS preflight is answered ONCE, by `OPTIONS /{proxy+}` (plans/TRANSFORM_BUDGET.md Phase 4).

SAM's `Cors:` wrote an identical 885-byte OPTIONS mock onto every path (174 of them, 154 KB). API Gateway
answers an OPTIONS on a path with no OPTIONS method of its own from the greedy `/{proxy+}`, so one mock in
the RestApi's DefinitionBody does the same job. Two things make that safe, and this file pins both:

* A `Method: ANY` route matches OPTIONS too, so its preflight would reach the Lambda through the Cognito
  authorizer and 401. Each ANY path keeps its own mock.
* With `MergeDefinitions`, SAM files an ANY event under the key `any` (a SAM bug, still in samtranslator
  1.118), which API Gateway drops WITHOUT an error. Each ANY path therefore declares its
  `x-amazon-apigateway-any-method` integration in the body by hand, and it must name the event's own
  function and auth, or the route silently goes to the wrong place or vanishes.

Parsed as text, like the other template guards (no YAML library in the test environment).
"""
from __future__ import annotations

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template.yaml"


def _resource_block(template: str, logical_id: str) -> str:
    match = re.search(rf"^  {logical_id}:\n(.*?)(?=^  [A-Za-z0-9]+:\n|^[A-Za-z])", template, re.M | re.S)
    if not match:
        raise AssertionError(f"{logical_id} not found in the template")
    return match.group(1)


def _definition_paths(api_block: str) -> dict[str, dict[str, str]]:
    """{path: {method key: the method's text}}; a `*Anchor` value is resolved to the anchored text."""
    body = re.search(r"^      DefinitionBody:\n(.*?)(?=^      \S)", api_block, re.M | re.S)
    if not body:
        return {}
    paths_text = re.search(r"^        paths:\n(.*)", body.group(1), re.M | re.S).group(1)
    anchors: dict[str, str] = {}
    out: dict[str, dict[str, str]] = {}
    path = None
    for chunk in re.split(r"^(?=          \S|            \S)", paths_text, flags=re.M):
        if not chunk.strip():
            continue
        if re.match(r"^          \S", chunk):
            path = chunk.strip().rstrip(":")
            out[path] = {}
            continue
        head, _, rest = chunk.strip().partition(":")
        value = rest.strip()
        if value.startswith("&"):
            name, _, tail = value.partition("\n")
            anchors[name[1:].strip()] = tail
            value = tail
        elif value.startswith("*"):
            value = anchors.get(value[1:].strip(), f"<unknown anchor {value}>")
        out[path][head] = value
    return out


def _api_events(template: str) -> list[dict[str, str]]:
    events = []
    for fn, block in re.findall(r"^  ([A-Za-z0-9]+Function):\n(.*?)(?=^  [A-Za-z0-9]+:\n|^[A-Za-z])", template, re.M | re.S):
        for event in re.findall(r"^ {8}[A-Za-z0-9]+:\n {10}Type: Api\n(.*?)(?=^ {8}[A-Za-z0-9]+:\n|\Z)", block, re.M | re.S):
            path = re.search(r"^ {12}Path: (\S+)", event, re.M)
            method = re.search(r"^ {12}Method: (\S+)", event, re.M)
            if path and method:
                events.append({"function": fn, "path": path.group(1), "method": method.group(1).upper(),
                               "auth": "Auth:" in event})
    return events


def preflight_problems(template: str) -> list[str]:
    api = _resource_block(template, "RestApi")
    problems = []
    if re.search(r"^      Cors:", api, re.M):
        problems.append("RestApi has `Cors:` again: SAM would write a mock onto every path")
    if not re.search(r"^      MergeDefinitions: true$", api, re.M):
        problems.append("RestApi lacks `MergeDefinitions: true`: SAM would drop every route event")
    paths = _definition_paths(api)
    catch_all = paths.get("/{proxy+}", {}).get("options", "")
    if "type: mock" not in catch_all:
        problems.append("no `OPTIONS /{proxy+}` mock: no path would answer a preflight")
    events = _api_events(template)
    any_paths = {e["path"]: e for e in events if e["method"] == "ANY"}
    for path, event in sorted(any_paths.items()):
        declared = paths.get(path, {})
        if "type: mock" not in declared.get("options", ""):
            problems.append(f"ANY {path}: no OPTIONS mock of its own, so its preflight reaches the authorizer")
        route = declared.get("x-amazon-apigateway-any-method", "")
        if f"${{{event['function']}.Arn}}" not in route:
            problems.append(f"ANY {path}: the body's ANY integration does not name {event['function']}")
        if event["auth"]:
            problems.append(f"ANY {path}: the event overrides Auth; mirror it in the body and teach this test")
        elif "CognitoAuthorizer" not in route:
            problems.append(f"ANY {path}: the body's ANY integration lacks the Cognito authorizer")
    for path in sorted(set(paths) - set(any_paths) - {"/{proxy+}"}):
        problems.append(f"the body declares {path}, which is not an ANY route: routes belong on their function")
    for event in events:
        if event["method"] == "OPTIONS":
            problems.append(f"{event['function']} routes OPTIONS {event['path']}: preflight is the gateway's")
    gateway = re.search(r"UNAUTHORIZED:.*?Headers:\n(.*?)\n        [A-Z_]+:", api, re.S)
    for header, value in re.findall(r"(Access-Control-Allow-\w+): (\"'[^']*'\")", gateway.group(1) if gateway else ""):
        if f"method.response.header.{header}: {value}" not in catch_all:
            problems.append(f"preflight {header} differs from the gateway's 401 ({value})")
    return problems


@pytest.fixture(scope="module")
def template() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


def test_the_template_answers_every_preflight(template):
    assert preflight_problems(template) == []


def test_the_parse_sees_the_routes(template):
    events = _api_events(template)
    assert len(events) >= 200
    assert sum(e["method"] == "ANY" for e in events) >= 9
    paths = _definition_paths(_resource_block(template, "RestApi"))
    assert "/{proxy+}" in paths and "/services/{service_id}" in paths
    assert "ServicesFunction.Arn" in paths["/services/{service_id}"]["x-amazon-apigateway-any-method"]


# --- the guard fails when it should -------------------------------------------------------------------

def _mutated(template: str, old: str, new: str) -> str:
    assert old in template, old
    return template.replace(old, new, 1)


def test_restoring_cors_is_reported(template):
    t = _mutated(template, "      MergeDefinitions: true\n",
                 "      MergeDefinitions: true\n      Cors:\n        AllowOrigin: \"'*'\"\n")
    assert any("`Cors:`" in p for p in preflight_problems(t))


def test_a_new_any_route_without_its_body_entry_is_reported(template):
    t = _mutated(template, "            Path: /services/{service_id}\n            Method: ANY\n",
                 "            Path: /services/{service_id}\n            Method: ANY\n"
                 "        Brand:\n          Type: Api\n          Properties:\n            RestApiId: !Ref RestApi\n"
                 "            Path: /services/brand-new\n            Method: ANY\n")
    problems = preflight_problems(t)
    assert any("ANY /services/brand-new: no OPTIONS mock" in p for p in problems)
    assert any("ANY /services/brand-new: the body's ANY integration does not name" in p for p in problems)


def test_an_any_integration_naming_the_wrong_function_is_reported(template):
    t = _mutated(template, "functions/${AiVideoFunction.Arn}/invocations", "functions/${ServicesFunction.Arn}/invocations")
    assert any("ANY /ai/video/{proxy+}" in p and "AiVideoFunction" in p for p in preflight_problems(t))


def test_a_preflight_header_drifting_from_the_gateway_is_reported(template):
    t = _mutated(template, "method.response.header.Access-Control-Allow-Origin: \"'*'\"",
                 "method.response.header.Access-Control-Allow-Origin: \"'https://example.com'\"")
    assert any("Access-Control-Allow-Origin" in p for p in preflight_problems(t))


def test_dropping_merge_definitions_is_reported(template):
    t = _mutated(template, "      MergeDefinitions: true\n", "")
    assert any("MergeDefinitions" in p for p in preflight_problems(t))
