"""The DynamoDB tables: defined in template-data.yaml, referenced from template.yaml by export.

plans/TRANSFORM_BUDGET.md Phase 6. The tables live in their own stack (`jb-stripe-link-data-<env>`) so the app
stack stays inside CloudFormation's resource budget and can never take a table down with it. The app names a
table ONLY as

    !ImportValue {Fn::Sub: "${ProjectPrefix}-data-${Environment}:OrdersTable"}

(`:Arn` / `:StreamArn` appended for those two attributes). This module is the one place that spelling is
known, so a guard that asks "which table does this function reach" asks here.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA_TEMPLATE = ROOT / "template-data.yaml"

_EXPORT = '${ProjectPrefix}-data-${Environment}:'
IMPORT_RE = re.compile(r'!ImportValue \{Fn::Sub: "\$\{ProjectPrefix\}-data-\$\{Environment\}:(\w+?)(?::(\w+))?"\}')

TABLE_BLOCKS = re.compile(
    r"^  ([A-Za-z0-9]+):\n    Type: AWS::DynamoDB::Table\n(.*?)(?=^  \S|^\S|\Z)", re.M | re.S)


def data_template() -> str:
    return DATA_TEMPLATE.read_text(encoding="utf-8")


def tables(text: str | None = None) -> dict[str, str]:
    """{logical id: definition block} for every table in the data template."""
    return dict(TABLE_BLOCKS.findall(data_template() if text is None else text))


def ref(table: str, attribute: str | None = None) -> str:
    """How template.yaml spells a reference to `table` (its name, or `Arn`/`StreamArn`)."""
    suffix = f":{attribute}" if attribute else ""
    return f'!ImportValue {{Fn::Sub: "{_EXPORT}{table}{suffix}"}}'


def referenced(text: str) -> set[str]:
    """Every table `text` references by name (attribute references excluded)."""
    return {m.group(1) for m in IMPORT_RE.finditer(text) if not m.group(2)}
