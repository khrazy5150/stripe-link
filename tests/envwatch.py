"""Runtime evidence for the env-var and table-grant guards, independent of the static analysis.

`plans/TRANSFORM_BUDGET.md` Phase 1. The static guards (`capacity_guards.py`) compare the template against
`envreach`, so if `envreach` is wrong both agree and both are wrong: the analysis omits a variable, the
template omits it, the guard passes, and the first buyer down that path finds out. This module is the
second witness. **It watches what the code actually reads while the whole test suite runs.**

Every read of `os.environ` -- `os.environ[...]`, `.get`, `os.getenv`, `in` -- is recorded together with
each `handlers.*` module on the call stack and, where one is on the stack, the template entry point
(`handlers.offers.resolve_handler`) that led there. Recording happens at import time too, so a read at
module level is attributed to whichever handler's import pulled it in. A test that injects its own value
(`patch.dict(os.environ, {"ORDERS_TABLE": "t"})`) is still caught: the read is what is recorded, not the
value.

At the end of the session every recorded read of a variable the template DECLARES is checked three ways:

1. **completeness**: the static analysis says that handler module can reach it. A miss means `envreach`
   under-reports, which is the failure the whole Phase 2 conversion depends on never happening;
2. **declared**: the function that ran it receives it (`Globals` + its own block);
3. **granted**: for a `*_TABLE` variable, that function's role is granted the table.

AWS clients are witnessed the same way (Phase 3): constructing `boto3.client("s3")`, or signing a request for
a service with `SigV4Auth`, records an `@s3` pseudo-read, which must be in the call graph (1) and for which
the function's role must hold SOME grant of that service (3).

2 and 3 need to know WHICH function ran the code. A module with one entry point is unambiguous; in a module
with several, a read is attributed only when the entry point is on the stack, and otherwise counted as
unattributed rather than guessed. Completeness (1) needs only the module and always runs.

It can only see code the tests execute, so it complements the static guards rather than replacing them:
the static guard covers every path but trusts the analysis, this covers the tested paths and trusts
nothing.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPORT = ROOT / ".pytest_cache" / "envwatch.json"

# (handler module, entry point or None, variable)
_READS: set[tuple[str, str | None, str]] = set()
_ENTRIES: dict[str, set[str]] = {}   # handler module -> entry point function names in the template
_DECLARED: set[str] = set()          # only these are worth a stack walk; everything else is AWS_* and noise
_SITES: dict[tuple[str, str | None, str], str] = {}  # first place each read was seen, for the report
_TRACED: set[str] = set()
_ORIGINAL = os._Environ.__getitem__  # type: ignore[attr-defined]


def _load_entries() -> None:
    template = (ROOT / "template.yaml").read_text(encoding="utf-8")
    for module, entry in re.findall(r"Handler:\s*(handlers\.\w+)\.(\w+)", template):
        _ENTRIES.setdefault(module, set()).add(entry)
    # Every SCREAMING_SNAKE key the template mentions -- a superset of the declared variables, which is
    # all this filter needs to be (findings() does the exact intersection).
    _DECLARED.update(re.findall(r"^\s+([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+):", template, re.M))


def _record(key: str) -> None:
    if key not in _DECLARED and not key.startswith("@"):
        return
    seen: dict[str, str | None] = {}
    frame = sys._getframe(2)
    caller = frame
    while caller is not None and (caller.f_code.co_filename.startswith("<frozen")
                                  or caller.f_code.co_filename.endswith(("/os.py", "/_collections_abc.py"))):
        caller = caller.f_back
    site = f"{caller.f_code.co_filename.split('/src/')[-1]}:{caller.f_lineno}" if caller else "?"
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module.startswith("handlers."):
            entry = frame.f_code.co_name if frame.f_code.co_name in _ENTRIES.get(module, ()) else None
            if module not in seen or (seen[module] is None and entry):
                seen[module] = entry
        frame = frame.f_back
    trace = os.environ.get("ENVWATCH_TRACE", "")  # "handlers.checkout:USER_PROFILES_TABLE" -> print the stack once
    if trace and any(f"{module}:{key}" == trace for module in seen) and trace not in _TRACED:
        import traceback
        _TRACED.add(trace)
        print(f"\n[envwatch] {trace}\n" + "".join(traceback.format_stack(sys._getframe(2))[-14:]))
    for module, entry in seen.items():
        _READS.add((module, entry, key))
        _SITES.setdefault((module, entry, key), site)


def _watched_getitem(self, key):
    if self is os.environ and isinstance(key, str):
        _record(key)
    return _ORIGINAL(self, key)


def _watch_clients() -> None:
    """Record `@service` for every AWS client constructed and every SigV4 signer created."""
    import boto3
    from botocore import auth

    for attr in ("client", "resource"):
        original = getattr(boto3, attr)

        def watched(service_name, *args, _original=original, **kwargs):
            if isinstance(service_name, str):
                _record("@" + service_name)
            return _original(service_name, *args, **kwargs)
        setattr(boto3, attr, watched)
    original_init = auth.SigV4Auth.__init__

    def watched_init(self, credentials, service_name, *args, **kwargs):
        if isinstance(service_name, str) and type(self) is auth.SigV4Auth:
            _record("@" + service_name)
        return original_init(self, credentials, service_name, *args, **kwargs)
    auth.SigV4Auth.__init__ = watched_init


def install() -> None:
    """Patch `os._Environ.__getitem__`; `.get`, `in` and `os.getenv` all go through it. And AWS client
    construction (`_watch_clients`)."""
    if os.environ.get("ENVWATCH") == "off" or os._Environ.__getitem__ is _watched_getitem:  # type: ignore[attr-defined]
        return
    _load_entries()
    os._Environ.__getitem__ = _watched_getitem  # type: ignore[attr-defined]
    _watch_clients()


def reads() -> set[tuple[str, str | None, str]]:
    return set(_READS)


def findings(observed: set[tuple[str, str | None, str]]) -> dict:
    """Check observed reads against the template and the static analysis. Pure; tested directly."""
    import callreach
    import capacity_guards
    import envreach

    template = (ROOT / "template.yaml").read_text(encoding="utf-8")
    model = capacity_guards.TemplateModel(template)
    reachable = envreach.reach()
    by_entry = {(module, entry): fn for fn, (module, entry) in model.entries.items()}
    functions_of = {}
    for fn, (module, _entry) in model.entries.items():
        functions_of.setdefault(module, []).append(fn)

    incomplete, undeclared, ungranted, unattributed, graph_misses = set(), set(), set(), set(), set()
    known = set()  # ungranted reads already recorded in capacity_guards.KNOWN_MISSING_GRANTS
    for module, entry, name in observed:
        if name.startswith("@"):
            _client_finding(model, by_entry, functions_of, module, entry, name, graph_misses, ungranted,
                            unattributed)
            continue
        if name not in model.declared:
            continue
        reached = envreach.required(module, reachable, model.declared)
        if name not in reached:
            incomplete.add(f"{module} read {name} at runtime but the static analysis says it cannot")
        if entry is not None and (module, entry) in by_entry:
            functions = [by_entry[(module, entry)]]
        elif len(functions_of.get(module, [])) == 1:
            functions = functions_of[module]
        else:
            if module in functions_of:
                unattributed.add(f"{module}:{name}")
            continue
        for fn in functions:
            fn_module, fn_entry = model.entries[fn]
            if entry is not None and name not in callreach.entry_reach(fn_module, fn_entry):
                graph_misses.add(f"{fn} ({module}.{entry}) read {name} at runtime but the call graph says "
                                 f"it cannot [{_SITES.get((module, entry, name), '?')}]")
            if name not in model.available_env(fn):
                undeclared.add(f"{fn} ({module}) read {name} at runtime but is not given it")
            table = model.env_to_table.get(name)
            if table and table not in model.granted_tables(fn):
                where = _SITES.get((module, entry, name), "?")
                line = f"{fn} ({module}) read {name} at runtime but is not granted {table} [{where}]"
                (known if (fn, table) in capacity_guards.KNOWN_MISSING_GRANTS else ungranted).add(line)
    return {"incomplete": sorted(incomplete), "graph_misses": sorted(graph_misses),
            "undeclared": sorted(undeclared),
            "ungranted": sorted(ungranted), "known_ungranted": sorted(known),
            "unattributed": sorted(unattributed),
            "reads": len(observed),
            # How much of the call-graph check had real evidence behind it: reads made under a known entry
            # point, and how many distinct functions those cover.
            "entry_reads": sum(1 for _m, e, n in observed if e and n in model.declared),
            "entry_functions": len({by_entry[(m, e)] for m, e, _n in observed if (m, e) in by_entry}),
            # AWS clients actually constructed. Near zero is expected -- the suite injects fakes, and conftest
            # forbids a real SES client -- so the client half of this witness is weak evidence; CloudTrail
            # (scripts/deployed_config_check.py --cloudtrail) is the strong one for SSM and KMS.
            "client_reads": sum(1 for _m, _e, n in observed if n.startswith("@"))}


def _client_finding(model, by_entry, functions_of, module, entry, name, graph_misses, ungranted,
                    unattributed) -> None:
    """An observed `@service` client: on the call graph, and the role holds some grant of the service."""
    import callreach
    import capacity_guards

    service = capacity_guards.CLIENT_SERVICES.get(name[1:])
    if service is None:  # dynamodb (the table guard) or a service the guards do not track
        return
    if entry is not None and (module, entry) in by_entry:
        functions = [by_entry[(module, entry)]]
    elif len(functions_of.get(module, [])) == 1:
        functions = functions_of[module]
    else:
        if module in functions_of:
            unattributed.add(f"{module}:{name}")
        return
    where = _SITES.get((module, entry, name), "?")
    for fn in functions:
        fn_module, fn_entry = model.entries[fn]
        if entry is not None and name not in callreach.entry_reach(fn_module, fn_entry):
            graph_misses.add(f"{fn} ({module}.{entry}) built a {name[1:]} client at runtime but the call graph "
                             f"says it cannot [{where}]")
        if not any(s == service for s, _ in capacity_guards.service_grants(model, fn)):
            ungranted.add(f"{fn} ({module}) built a {name[1:]} client at runtime but holds no {service} grant "
                          f"[{where}]")


def session_report(session) -> None:
    """pytest_sessionfinish body: write the report, fail the run on any finding."""
    observed = reads()
    if not observed:
        return
    result = findings(observed)
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(result, indent=2))
    problems = result["incomplete"] + result["graph_misses"] + result["undeclared"] + result["ungranted"]
    if problems and os.environ.get("ENVWATCH", "enforce") != "report":
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        lines = ["", "envwatch: runtime env reads the template or the analysis does not cover "
                 f"(full report: {REPORT.relative_to(ROOT)})", *("  " + p for p in problems)]
        if reporter:
            reporter.write_line("\n".join(lines), red=True)
        session.exitstatus = 1
