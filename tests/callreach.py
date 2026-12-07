"""Which tables can each Lambda ENTRY POINT actually reach? A static call graph, for IAM.

`plans/TRANSFORM_BUDGET.md` Phase 1. `envreach` answers "what can this MODULE reach", deliberately
over-approximating, which is right for env vars (a spare variable costs bytes) and wrong for IAM (a spare
grant is a least-privilege regression). Module reach handed UpsellFunction every table the Stripe webhook
touches, because upsell imports the webhook module for one helper, `true_up_fees`.

This walks FUNCTIONS instead, starting at the template's `Handler:` entry point:

* an edge for every call it can resolve: a function in the same module, a name imported `from x import f`,
  `module.f` through an imported module alias, and `self.m`/`cls.m` to a method of a class in the module;
* an edge for every imported function mentioned as a VALUE, not only called -- a factory in a list, a
  `mailer_send=send_email` default -- because a callback is reached when it is passed;
* a call it cannot resolve (`obj.method()` on an unknown object) is NOT followed. That is the one place
  this under-approximates, and why `envwatch.py` checks this graph against real reads: on every tested path
  an entry point's observed table reads must be a subset of what this graph says it reaches;
* a function's table reads are the env vars it names plus those of the repository factories it calls
  (`envreach.factory_envs`, which already follows factory-calls-factory).

Nested functions and lambdas belong to the function that contains them (over-approximation).
"""
from __future__ import annotations

import ast
import functools
import pathlib

import envreach


class _Module:
    def __init__(self, name: str, path: pathlib.Path):
        self.name = name
        self.tree = ast.parse(path.read_text(encoding="utf-8"))
        self.functions: dict[str, ast.AST] = {}   # "f" or "Class.m"
        self.methods: dict[str, set[str]] = {}    # "m" -> {"Class.m", ...}
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions[node.name] = node
            elif isinstance(node, ast.ClassDef):
                self.functions[node.name] = node  # instantiating a class runs its methods' reads (over-approx)
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        qual = f"{node.name}.{item.name}"
                        self.functions[qual] = item
                        self.methods.setdefault(item.name, set()).add(qual)
        # name bound by an import ANYWHERE in the module (deferred imports are the norm here) ->
        # (module, attribute or None for a whole module)
        self.imports: dict[str, tuple[str, str | None]] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.imports[alias.asname or alias.name.split(".")[0]] = (alias.name, None)
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                for alias in node.names:
                    self.imports[alias.asname or alias.name] = (node.module, alias.name)


def _modules() -> dict[str, _Module]:
    return _modules_for(str(envreach.SRC))


@functools.lru_cache(maxsize=4)
def _modules_for(_src: str) -> dict[str, _Module]:
    out = {}
    for name, path in envreach._source_modules().items():
        try:
            out[name] = _Module(name, path)
        except SyntaxError:  # pragma: no cover
            continue
    return out


def _factories() -> dict[str, set[str]]:
    return _factories_for(str(envreach.REPOSITORIES))


@functools.lru_cache(maxsize=4)
def _factories_for(_repositories: str) -> dict[str, set[str]]:
    return envreach.factory_envs()


def _resolve_import(module: str, attr: str | None, modules: dict[str, _Module]) -> list[tuple[str, str]]:
    """An imported binding -> the (module, function) nodes it names, if any are project code."""
    if attr is None:
        return []
    out = []
    if module in modules and attr in modules[module].functions:
        out.append((module, attr))
    sub = f"{module}.{attr}"  # `from stripe_link.domain import cogs` binds a MODULE
    if sub in modules:
        out.append((sub, "<module>"))
    return out


def _edges(mod: _Module, node: ast.AST, modules: dict[str, _Module]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            # called or mentioned as a value: same-module function, or an imported binding
            if sub.id in mod.functions and sub.id != getattr(node, "name", None):
                out.add((mod.name, sub.id))
            elif sub.id in mod.imports:
                out.update(_resolve_import(*mod.imports[sub.id], modules))
        elif isinstance(sub, ast.Attribute):
            base = sub.value
            if isinstance(base, ast.Name):
                if base.id in mod.imports:
                    target_mod, target_attr = mod.imports[base.id]
                    full = target_mod if target_attr is None else f"{target_mod}.{target_attr}"
                    if full in modules and sub.attr in modules[full].functions:
                        out.add((full, sub.attr))
                    continue
                if base.id in ("self", "cls"):
                    out.update((mod.name, q) for q in mod.methods.get(sub.attr, ()))
                    continue
                if base.id in mod.functions:  # Class.method
                    qual = f"{base.id}.{sub.attr}"
                    if qual in mod.functions:
                        out.add((mod.name, qual))
    return out


CLIENT_MARKER = "@"  # `@s3` in a read set: this code constructs an AWS client for that service


def _client_markers(node: ast.AST) -> set[str]:
    """`boto3.client("svc")` / `boto3.resource("svc")`, and a SigV4 signer for a service (a signed HTTP call
    to a Lambda function URL is `SigV4Auth(creds, "lambda", region)`), as `@svc` pseudo-reads."""
    out = set()
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call) or not sub.args:
            continue
        func = sub.func
        if (isinstance(func, ast.Attribute) and func.attr in ("client", "resource")
                and isinstance(func.value, ast.Name) and func.value.id == "boto3"):
            arg = sub.args[0]
        elif isinstance(func, ast.Name) and func.id == "SigV4Auth" and len(sub.args) >= 2:
            arg = sub.args[1]
        else:
            continue
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            out.add(CLIENT_MARKER + arg.value)
    return out


def _reads(node: ast.AST) -> set[str]:
    """Env vars this function names, plus those of the repository factories it calls or mentions, plus a
    `@service` marker for every AWS client it constructs."""
    found = envreach._env_reads(node) | _client_markers(node)
    factories = _factories()
    for sub in ast.walk(node):
        name = sub.id if isinstance(sub, ast.Name) else sub.attr if isinstance(sub, ast.Attribute) else None
        if name in factories:
            found |= factories[name]
    return found


def _node_info(module: str, function: str) -> tuple[frozenset, frozenset]:
    return _node_info_for(str(envreach.SRC), module, function)


@functools.lru_cache(maxsize=None)
def _node_info_for(_src: str, module: str, function: str) -> tuple[frozenset, frozenset]:
    modules = _modules()
    mod = modules[module]
    node = mod.tree if function == "<module>" else mod.functions[function]
    if function == "<module>":
        # A module "function" stands for its import-time code only; its defs are reached by name.
        body = [n for n in mod.tree.body
                if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        node = ast.Module(body=body, type_ignores=[])
    return frozenset(_reads(node)), frozenset(_edges(mod, node, modules))


def entry_reach(module: str, function: str) -> set[str]:
    """Every env var (table names included) the entry point `module.function` can reach by calls, plus an
    `@service` marker for every AWS client it can construct."""
    modules = _modules()
    if module not in modules or function not in modules[module].functions:
        raise KeyError(f"{module}.{function} is not a function in src/")
    seen = {(module, function), (module, "<module>")}
    stack = list(seen)
    reads: set[str] = set()
    while stack:
        current = stack.pop()
        if current[0] not in modules:
            continue
        found, edges = _node_info(*current)
        reads |= found
        for edge in edges:
            # importing a module runs its import-time code
            for nxt in (edge, (edge[0], "<module>")):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
    return reads
