"""The tables live in the data stack, and the app reaches them only through its exports (Phase 6).

`template-data.yaml` is its own CloudFormation stack (`jb-stripe-link-data-<env>`), deployed before the app.
The split is only worth anything if it holds, so this pins it:

* the app template declares no table (a table there is back in the stack that can take it down, and back in
  the 500-resource budget the split was made to protect);
* every table exports its name, as `${ProjectPrefix}-data-${Environment}:<LogicalId>`;
* every export the app imports exists -- a misspelt import is a failed deploy, or worse, in a template that
  only ever renders the name into a string, a runtime ResourceNotFound;
* the data stack is plain CloudFormation, with nothing in it the app stack's parameters decide -- and no YAML
  anchors: SAM resolved those for the app, but CloudFormation itself rejects the template outright
  ("YAML aliases are not allowed", found on the first import, 2026-12-07).
"""
from __future__ import annotations

import re

import pytest

import template_tables

APP = template_tables.ROOT / "template.yaml"
CATALOG = template_tables.ROOT / "template-env.yaml"


def exports(data: str) -> dict[str, str]:
    """{export suffix after `<prefix>-data-<env>:`: the output's value}."""
    out = {}
    for value, name in re.findall(
            r"^  \w+:\n    Value: (.+)\n    Export: \{Name: !Sub \"\$\{ProjectPrefix\}-data-\$\{Environment\}:([\w:]+)\"\}",
            data, re.M):
        out[name] = value
    return out


def problems(app: str, data: str, catalog: str = "") -> list[str]:
    found = []
    if re.search(r"^    Type: AWS::DynamoDB::Table\s*$", app, re.M):
        found.append("template.yaml declares a DynamoDB table: tables belong in template-data.yaml")
    if re.search(r"^Transform:", data, re.M):
        found.append("template-data.yaml has a Transform: keep the data stack plain CloudFormation")
    for alias in re.findall(r"^\s*[\w-]+: ([&*]\w+)\s*$|^\s*(<<):", data, re.M):
        found.append(f"template-data.yaml uses a YAML anchor/alias `{''.join(alias)}`: CloudFormation rejects it")
    tables = template_tables.tables(data)
    declared = exports(data)
    for table in sorted(tables):
        if declared.get(table) != f"!Ref {table}":
            found.append(f"{table} does not export its name as `<prefix>-data-<env>:{table}`")
    for text, where in ((app, "template.yaml"), (catalog, "template-env.yaml")):
        for m in template_tables.IMPORT_RE.finditer(text):
            key = m.group(1) + (f":{m.group(2)}" if m.group(2) else "")
            if key not in declared:
                found.append(f"{where} imports `{key}`, which the data stack does not export")
        for table in sorted(tables):
            if re.search(rf"(?<!\w)(?:!Ref |!GetAtt |\$\{{){table}\b", text):
                found.append(f"{where} references {table} directly; use its export")
    return found


@pytest.fixture(scope="module")
def texts() -> tuple[str, str, str]:
    return (APP.read_text(encoding="utf-8"), template_tables.data_template(),
            CATALOG.read_text(encoding="utf-8"))


def test_the_split_holds(texts):
    app, data, catalog = texts
    # A Sub variable named after a table (`{OrdersTable: !ImportValue ...}`) is a binding, not a reference.
    app = re.sub(r"\$\{(\w+Table)\}(?=[^\"]*\", \{\1: !ImportValue)", "<bound>", app)
    assert problems(app, data, catalog) == []


def test_the_parse_sees_the_tables_and_imports(texts):
    app, data, catalog = texts
    assert len(template_tables.tables(data)) >= 45
    assert len(exports(data)) >= 47
    assert len(template_tables.referenced(app)) >= 40
    assert {"AppConfigTable:Arn", "PagesTable:StreamArn"} <= set(exports(data))


# --- the guard fails when it should -------------------------------------------------------------------

def _mutated(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new, 1)


def test_a_table_back_in_the_app_is_reported(texts):
    app, data, catalog = texts
    app = _mutated(app, "Resources:\n", "Resources:\n  StrayTable:\n    Type: AWS::DynamoDB::Table\n")
    assert any("declares a DynamoDB table" in p for p in problems(app, data, catalog))


def test_a_misspelt_import_is_reported(texts):
    app, data, catalog = texts
    app = _mutated(app, ':OrdersTable"}', ':OrderTable"}')
    assert any("imports `OrderTable`" in p for p in problems(app, data, catalog))


def test_a_table_without_its_export_is_reported(texts):
    app, data, catalog = texts
    data = re.sub(r"^  LedgerTable:\n    Value: !Ref LedgerTable\n    Export: .*\n", "", data, flags=re.M)
    found = problems(app, data, catalog)
    assert any("LedgerTable does not export" in p for p in found)
    assert any("imports `LedgerTable`" in p for p in found)


def test_a_yaml_alias_is_reported(texts):
    app, data, catalog = texts
    data = _mutated(data, "      KeySchema:\n", "      KeySchema: &Keys\n")
    assert any("anchor/alias `&Keys`" in p for p in problems(app, data, catalog))


def test_a_direct_reference_is_reported(texts):
    app, data, catalog = texts
    catalog = _mutated(catalog, template_tables.ref("OrdersTable"), "!Ref OrdersTable")
    assert any("template-env.yaml references OrdersTable directly" in p for p in problems(app, data, catalog))
