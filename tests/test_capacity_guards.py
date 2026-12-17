"""The env-var and table-grant guards, and the proof that each of them can FAIL.

`plans/TRANSFORM_BUDGET.md` Phase 1. Phases 2 and 3 delete environment variables and rewrite IAM across 81
functions, and a missing variable or grant is a RUNTIME failure, not a deploy failure. The guards here are
what stand between those phases and an outage, so a guard that passes is not enough: each one is fed a
deliberately broken input below and must report it. Twice in October a guard went green because its own
input had silently emptied; the premise tests are for that.

Layout:
* `RealTemplate*`: the guards on the real template, strict except for the recorded baselines in
  `capacity_guards`, which may only shrink.
* `Mutations`: the plan's deliberate-defect table, one test per row, against the real template text.
* `Attribution`: a synthetic source tree proving a read through a shared helper, and a read at module
  import time, are attributed to the handler that reaches them, by both analyses.
"""
from __future__ import annotations

import functools
import pathlib
import re
import sys
import textwrap

import pytest

import callreach
import capacity_guards as cg
import envreach

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
TEMPLATE = (ROOT / "template.yaml").read_text(encoding="utf-8")


@functools.lru_cache(maxsize=1)
def _model() -> cg.TemplateModel:
    return cg.TemplateModel(TEMPLATE)


@functools.lru_cache(maxsize=1)
def _needs() -> dict[str, frozenset[str]]:
    return {fn: frozenset(t) for fn, t in cg.table_needs(_model()).items()}


def _grants(template: str) -> dict:
    return cg.grant_findings(cg.TemplateModel(template), {k: set(v) for k, v in _needs().items()})


def _graded(pairs) -> set:
    return {(fn, t) for fn, t in pairs if fn not in cg.GRANT_EXEMPT_FUNCTIONS}


# --- the real template ------------------------------------------------------------------------------

class TestRealTemplateEnv:
    def test_no_function_is_short_a_variable_it_can_reach(self):
        assert cg.env_findings(_model(), envreach.reach(), min_functions=70)["missing"] == []

    def test_nothing_the_code_reads_is_declared_nowhere(self):
        assert cg.env_findings(_model(), envreach.reach(), min_functions=70)["orphaned"] == []

    def test_every_optional_variable_is_still_read_and_still_undeclared(self):
        reads = cg.literal_reads()
        assert {n for n in cg.OPTIONAL_ENV if n not in reads} == set(), "no longer read: drop from OPTIONAL_ENV"
        assert set(cg.OPTIONAL_ENV) & _model().declared == set(), "now declared: drop from OPTIONAL_ENV"

    def test_no_function_declares_a_variable_it_cannot_reach_beyond_the_baseline(self):
        unread = set(cg.env_findings(_model(), envreach.reach(), min_functions=70)["unread"])
        assert unread - cg.KNOWN_UNREAD_OWN == set(), "new unread declarations"
        assert cg.KNOWN_UNREAD_OWN - unread == set(), "fixed: remove these from KNOWN_UNREAD_OWN"

    def test_globals_are_universal_or_on_the_phase_2_list(self):
        globals_now = envreach.global_env_names(TEMPLATE)
        assert globals_now - set(cg.UNIVERSAL_GLOBALS) - cg.PHASE2_PENDING_GLOBALS == set(), \
            "a new Globals variable: declare it on the functions that read it instead"
        assert cg.PHASE2_PENDING_GLOBALS - globals_now == set(), \
            "scoped already: remove these from PHASE2_PENDING_GLOBALS"

    def test_a_universal_global_really_is_read_by_every_function(self):
        unread = cg.env_findings(_model(), envreach.reach(), min_functions=70)["global_unread"]
        assert {name: unread[name] for name in cg.UNIVERSAL_GLOBALS if name in unread} == {}


class TestGeneratedEnvironment:
    """Phase 2: every Environment block is rendered from template-env.yaml by scripts/scope_env_vars.py."""

    def test_the_template_is_what_the_generator_writes(self):
        import scope_env_vars
        catalog = scope_env_vars.parse_catalog((ROOT / "template-env.yaml").read_text(encoding="utf-8"))
        assert scope_env_vars.generate(TEMPLATE, catalog, envreach.reach()) == TEMPLATE, \
            "template.yaml is out of date with template-env.yaml or the code: run scripts/scope_env_vars.py"

    def test_every_catalog_entry_is_used_and_every_declaration_is_catalogued(self):
        import scope_env_vars
        catalog = set(scope_env_vars.parse_catalog((ROOT / "template-env.yaml").read_text(encoding="utf-8")))
        assert catalog - _model().declared == set(), "no function reaches these: delete them from the catalog"
        assert _model().declared - catalog == set()

    def test_the_text_parser_agrees_with_sam(self):
        """The guards read template.yaml as TEXT. Phase 2's first run showed what happens when that parse is
        wrong: a multi-line value ended the block early and 150 variables looked missing. Ground truth is
        SAM's own transform, so compare every function against it."""
        import capacity_report
        try:
            capacity_report._sam_python()
        except SystemExit:
            pytest.skip("SAM CLI not installed: cannot compare the text parser with SAM's transform")
        processed, _ = capacity_report.local_transform(ROOT / "template.yaml")
        model = _model()
        disagree = [fn for fn in model.entries
                    if set(processed["Resources"][fn]["Properties"].get("Environment", {}).get("Variables", {}))
                    != model.available_env(fn)]
        assert disagree == []


class TestRealTemplateGrants:
    def test_every_missing_grant_is_a_recorded_defect(self):
        missing = _graded(_grants(TEMPLATE)["missing"])
        assert missing - set(cg.KNOWN_MISSING_GRANTS) == set(), "new missing grants"
        assert set(cg.KNOWN_MISSING_GRANTS) - missing == set(), "fixed: remove these from KNOWN_MISSING_GRANTS"

    def test_every_excess_grant_is_recorded_for_phase_3(self):
        excess = _graded(_grants(TEMPLATE)["excess"])
        assert excess - cg.KNOWN_EXCESS_GRANTS == set(), "new grants no call path uses"
        assert cg.KNOWN_EXCESS_GRANTS - excess == set(), "resolved: remove these from KNOWN_EXCESS_GRANTS"

    def test_the_manifest_exemption_is_still_true(self):
        """It is exempt because it names tables and reads none. If it starts calling a repository factory,
        that is a real read and the exemption is a lie."""
        source = (ROOT / "src" / "stripe_link" / "runtime_manifest.py").read_text(encoding="utf-8")
        factories = envreach.factory_envs()
        called = {name for name in re.findall(r"\b(\w+)\s*\(", source) if name in factories}
        assert called == set()

    def test_every_sabbath_gated_seller_can_read_the_gate(self):
        """The worst of the 17 grants Phase 1 found missing: the Sabbath gate reads the tenant's settings
        inside a fail-OPEN except, so without the grant Checkout sold while the store was closed. Checked
        against the source as well as the graph, so the guard is not trusting itself."""
        gate = (ROOT / "src" / "stripe_link" / "sabbath_site.py").read_text(encoding="utf-8")
        assert "platform_config_repository().get(tenant_id)" in gate
        model = _model()
        for fn in ("CheckoutFunction", "CartCheckoutFunction", "UpsellFunction", "BookingFunction"):
            module, entry = model.entries[fn]
            assert "PLATFORM_CONFIG_TABLE" in callreach.entry_reach(module, entry), fn
            assert "PlatformConfigTable" in model.granted_tables(fn), fn


class TestPremises:
    def test_the_template_parse_found_the_stack(self):
        model = _model()
        assert len(model.entries) >= 70
        assert model.entries["CheckoutFunction"] == ("handlers.checkout", "handler")
        assert model.entries["OfferResolveFunction"] == ("handlers.offers", "resolve_handler")
        assert len(model.env_to_table) > 30 and len(model.tables) > 30
        assert "OrdersTable" in model.granted_tables("OrdersFunction")
        assert "AppConfigTable" in model.granted_tables("OrdersFunction"), "managed-policy form not parsed"

    def test_the_call_graph_found_real_reach(self):
        needs = _needs()
        assert "OrdersTable" in needs["OrdersFunction"]
        # through a factory the handler calls without naming the variable (the refunds.py hole)
        assert "ProductsTable" in needs["RefundsFunction"]
        # through an imported domain module (the ai_generate hole)
        assert "PlatformPlansTable" in needs["AiGenerateFunction"]
        # and NOT through a module import alone: upsell imports the webhook module for one helper
        assert "ReviewsTable" not in needs["UpsellFunction"]


# --- the deliberate-defect table -----------------------------------------------------------------------

def _block_span(template: str, function: str) -> tuple[int, int]:
    match = re.search(r"^  " + function + r":\n((?:    .*\n|\n)*)", template, re.M)
    assert match, function
    return match.start(1), match.end(1)


def _edit_block(template: str, function: str, edit) -> str:
    start, end = _block_span(template, function)
    new = edit(template[start:end])
    assert new != template[start:end], f"mutation did not apply to {function}"
    return template[:start] + new + template[end:]


def _drop_line(pattern: str):
    return lambda block: re.sub(pattern + r".*\n", "", block, count=1, flags=re.M)


def _insert_after(anchor: str, text: str):
    return lambda block: block.replace(anchor, anchor + text, 1)


def _function_without(need_table: str) -> str:
    """A function with its own Variables block and Policies list, whose call graph never reaches the table."""
    model = _model()
    for fn in sorted(model.entries):
        block = model.blocks[fn]
        if (need_table not in _needs()[fn] and "        Variables:\n" in block and "      Policies:\n" in block
                and need_table not in model.granted_tables(fn)):
            return fn
    raise AssertionError("no candidate function")


class TestMutations:
    """plans/TRANSFORM_BUDGET.md Phase 1: every row must make its guard fail."""

    def test_removing_a_required_variable_fails(self):
        assert "ORDERS_TABLE" in _model().own["CheckoutFunction"]
        broken = _edit_block(TEMPLATE, "CheckoutFunction", _drop_line(r"^          ORDERS_TABLE:"))
        found = cg.env_findings(cg.TemplateModel(broken), envreach.reach())
        assert ("CheckoutFunction", "ORDERS_TABLE") in found["missing"]

    def test_removing_a_variable_from_everywhere_fails(self):
        """The hole the synthetic test below found: drop a variable from every function, as a botched edit
        of the catalog would, and the 'missing' check goes silent because the name is declared nowhere."""
        assert "PUBLIC_CHECKOUT_BASE_URL" in _model().declared
        broken = re.sub(r"^    \s*PUBLIC_CHECKOUT_BASE_URL:.*\n", "", TEMPLATE, flags=re.M)
        assert "PUBLIC_CHECKOUT_BASE_URL:" not in broken
        found = cg.env_findings(cg.TemplateModel(broken), envreach.reach())
        assert found["missing"] == [], "this is the silent half -- the reason `orphaned` exists"
        assert any(name == "PUBLIC_CHECKOUT_BASE_URL" for _m, name in found["orphaned"])

    def test_adding_an_unread_variable_fails(self):
        fn = _function_without("LeadsTable")
        broken = _edit_block(TEMPLATE, fn, _insert_after("        Variables:\n", '          LEADS_TABLE: !ImportValue {Fn::Sub: "${ProjectPrefix}-data-${Environment}:LeadsTable"}\n'))
        found = cg.env_findings(cg.TemplateModel(broken), envreach.reach())
        assert (fn, "LEADS_TABLE") in found["unread"]

    def test_removing_a_required_grant_fails(self):
        broken = _edit_block(TEMPLATE, "OrdersFunction", _drop_line(r"^            TableName: !ImportValue \{Fn::Sub: \"\$\{ProjectPrefix\}-data-\$\{Environment\}:OrdersTable\"\}"))
        assert ("OrdersFunction", "OrdersTable") in _grants(broken)["missing"]

    def test_adding_an_ungranted_table_fails(self):
        fn = _function_without("LedgerTable")
        broken = _edit_block(TEMPLATE, fn, _insert_after(
            "      Policies:\n", '        - DynamoDBCrudPolicy:\n            TableName: !ImportValue {Fn::Sub: "${ProjectPrefix}-data-${Environment}:LedgerTable"}\n'))
        assert (fn, "LedgerTable") in _grants(broken)["excess"]

    def test_attaching_an_unneeded_managed_policy_fails(self):
        """The shared-policy form is the one Phase 3 will use most; it must be judged like the others."""
        fn = _function_without("AppConfigTable")
        broken = _edit_block(TEMPLATE, fn, _insert_after("      Policies:\n", "        - !Ref AppConfigReadPolicy\n"))
        assert (fn, "AppConfigTable") in _grants(broken)["excess"]

    @pytest.mark.parametrize("reach", [{}, {"handlers.x": set()}])
    def test_an_empty_analysis_fails_rather_than_passing(self, reach):
        with pytest.raises(cg.GuardPremiseError):
            cg.env_findings(_model(), reach)

    def test_an_analysis_missing_a_handler_fails_rather_than_needing_nothing(self):
        reach = envreach.reach()
        reach.pop("handlers.checkout")
        with pytest.raises(cg.GuardPremiseError, match="handlers.checkout"):
            cg.env_findings(_model(), reach)

    @pytest.mark.parametrize("needs", [{}, {"CheckoutFunction": set()}])
    def test_an_empty_or_partial_call_graph_fails(self, needs):
        with pytest.raises(cg.GuardPremiseError):
            cg.grant_findings(_model(), needs)

    def test_an_empty_template_fails(self):
        with pytest.raises(cg.GuardPremiseError):
            cg.env_findings(cg.TemplateModel(""), envreach.reach())
        with pytest.raises(cg.GuardPremiseError):
            cg.env_findings(_model(), envreach.reach(), min_functions=10_000)


# --- attribution through helpers and module initialisation ----------------------------------------------

_TREE = {
    "stripe_link/__init__.py": "",
    "stripe_link/repositories/__init__.py": "",
    "stripe_link/repositories/documents.py": '''
        import os
        def widgets_repository():
            return os.environ.get("WIDGETS_TABLE", "")
        def all_widget_repositories():
            return [widgets_repository()]
    ''',
    # a SHARED HELPER: the handler never names the variable
    "stripe_link/links.py": '''
        import os
        def base_url():
            return os.environ["PUBLIC_BASE_URL"].rstrip("/")
    ''',
    # read at MODULE IMPORT time, not inside any function
    "stripe_link/settings.py": '''
        import os
        FEATURE_FLAG = os.environ.get("FEATURE_FLAG") == "1"
    ''',
    "handlers/__init__.py": "",
    "handlers/shop.py": '''
        from stripe_link.links import base_url
        from stripe_link import settings
        from stripe_link.repositories.documents import all_widget_repositories
        def handler(event, context):
            return base_url(), settings.FEATURE_FLAG, all_widget_repositories()
    ''',
    "handlers/health.py": '''
        def handler(event, context):
            return {"ok": True}
    ''',
}


@pytest.fixture
def synthetic_src(tmp_path, monkeypatch):
    src = tmp_path / "src"
    for rel, body in _TREE.items():
        path = src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
    monkeypatch.setattr(envreach, "SRC", src)
    monkeypatch.setattr(envreach, "REPOSITORIES", src / "stripe_link" / "repositories")
    return src


class TestAttribution:
    EXPECTED = {"PUBLIC_BASE_URL", "FEATURE_FLAG", "WIDGETS_TABLE"}

    def test_module_reach_attributes_helper_init_and_nested_factory_reads(self, synthetic_src):
        reach = envreach.reach()
        assert self.EXPECTED <= reach["handlers.shop"]
        assert not (self.EXPECTED & reach["handlers.health"])

    def test_call_graph_attributes_them_too(self, synthetic_src):
        assert self.EXPECTED <= callreach.entry_reach("handlers.shop", "handler")
        assert not (self.EXPECTED & callreach.entry_reach("handlers.health", "handler"))

    def test_a_nested_factory_call_is_not_credited_to_every_importer(self, synthetic_src):
        """The documents.py defect: `all_widget_repositories` calling `widgets_repository` inside the
        repositories module used to hand WIDGETS_TABLE to anything that merely imported the module."""
        (synthetic_src / "handlers" / "importer.py").write_text(
            "from stripe_link.repositories import documents\n"
            "def handler(event, context):\n    return documents\n", encoding="utf-8")
        assert "WIDGETS_TABLE" not in envreach.reach()["handlers.importer"]

    def test_the_guard_reports_a_helper_read_the_template_forgot(self, synthetic_src):
        template = textwrap.dedent('''
            Resources:
              ShopFunction:
                Type: AWS::Serverless::Function
                Properties:
                  Handler: handlers.shop.handler
                  Environment:
                    Variables:
                      WIDGETS_TABLE: !ImportValue {Fn::Sub: "${ProjectPrefix}-data-${Environment}:WidgetsTable"}
                      FEATURE_FLAG: "1"
                      PUBLIC_BASE_URL: https://x
              WidgetsTable:
                Type: AWS::DynamoDB::Table
              HealthFunction:
                Type: AWS::Serverless::Function
                Properties:
                  Handler: handlers.health.handler
            ''')
        model = cg.TemplateModel(template)
        assert cg.env_findings(model, envreach.reach())["missing"] == []
        stripped = re.sub(r"^ *PUBLIC_BASE_URL: https://x\n", "", template, flags=re.M)
        assert stripped != template, "the mutation must apply, or this test proves nothing"
        forgot = cg.TemplateModel(stripped)
        found = cg.env_findings(forgot, envreach.reach())
        # Declared nowhere now, so it is not "missing" from ShopFunction -- it is ORPHANED, which fails just
        # the same. This test first failed on exactly that gap.
        assert ("stripe_link.links", "PUBLIC_BASE_URL") in found["orphaned"]


@functools.lru_cache(maxsize=1)
def _service_needs() -> dict[str, frozenset]:
    return {fn: frozenset(v) for fn, v in cg.service_needs(_model()).items()}


def _services(template: str) -> dict:
    return cg.service_findings(cg.TemplateModel(template), {k: set(v) for k, v in _service_needs().items()})


class TestServiceGrants:
    """Phase 3, step 1: the table guard, for every other service a function touches."""

    def test_no_function_is_missing_a_service_grant(self):
        assert _services(TEMPLATE)["missing"] == cg.KNOWN_MISSING_SERVICE_GRANTS == set()

    def test_excess_matches_the_baseline_exactly(self):
        excess = _services(TEMPLATE)["excess"]
        assert excess - set(cg.KNOWN_EXCESS_SERVICE_GRANTS) == set(), "new excess service grants"
        assert set(cg.KNOWN_EXCESS_SERVICE_GRANTS) - excess == set(), "fixed: remove from KNOWN_EXCESS_SERVICE_GRANTS"

    def test_overbroad_matches_the_baseline_exactly(self):
        broad = _services(TEMPLATE)["overbroad"]
        assert broad - set(cg.KNOWN_OVERBROAD_SERVICE_GRANTS) == set(), "new wildcard grant: name the resource"
        assert set(cg.KNOWN_OVERBROAD_SERVICE_GRANTS) - broad == set(), "fixed: remove from KNOWN_OVERBROAD"

    def test_every_resource_variable_is_classified(self):
        """A resource variable whose value the parser cannot read drops out of the needs silently."""
        resources = cg.resource_env(_model())
        suffixes = tuple(suffix for suffix, _ in cg.RESOURCE_SUFFIXES)
        unread = sorted(n for n in _model().declared if n.endswith(suffixes) and n not in resources)
        assert unread == []
        assert len(resources) >= 20

    def test_every_tracked_action_in_the_template_is_parsed_into_a_grant(self):
        """The parser's premise: a statement it cannot read would make a needed grant look absent and an
        excess grant invisible."""
        model = _model()
        for fn in model.entries:
            policies = re.search(r"^      Policies:\n((?:        .*\n|\s*\n)*)", model.blocks[fn], re.M)
            text = policies.group(1) if policies else ""
            in_text = set(re.findall(r"\b(s3|ssm|kms|lambda|cloudfront|sesv2|ses|sms-voice|bedrock|cognito-idp)"
                                     r":[A-Z]", text)) | ({"s3"} if re.search(r"S3(Read|Crud)Policy", text) else set())
            parsed = {s for s, _ in cg.service_grants(model, fn)}
            assert {"ses" if x == "sesv2" else x for x in in_text} == parsed, fn

    def test_the_call_graph_sees_clients_through_helpers_and_signers(self):
        model = _model()
        def reach(fn):
            return callreach.entry_reach(*model.entries[fn])
        assert "@s3" in reach("DownloadServeFunction")
        assert "@sesv2" in reach("EventsFunction"), "SES client built in mailer, two calls away"
        assert "@lambda" in reach("AiVideoFunction"), "SigV4-signed call to a function URL"
        assert "@ssm" in reach("ShippingTrackingFunction")
        assert ("lambda", "MediaEngineFunctionArn") in _service_needs()["AiVideoFunction"]
        assert ("lambda", "MediaEngineFunctionArn") in cg.service_grants(model, "AiVideoFunction")

    def test_a_grant_on_one_line_list_with_a_condition_is_parsed(self):
        """`Action: [a, b]` and a `Condition:` after `Resource:` (AiVideo's function-URL grant)."""
        grants = cg.service_grants(_model(), "AiVideoFunction")
        assert not any("FunctionUrlAuthType" in g for _s, g in grants)


class TestServiceMutations:
    def test_removing_a_bucket_grant_fails(self):
        broken = _edit_block(TEMPLATE, "PagePublishFunction", lambda b: b.replace(
            "        - S3CrudPolicy:\n            BucketName: !Ref PagesBucket\n", ""))
        assert ("PagePublishFunction", "s3", "PagesBucket") in _services(broken)["missing"]

    def test_removing_a_secret_grant_fails(self):
        broken = _edit_block(TEMPLATE, "ShippingTrackingFunction", lambda b: re.sub(
            r"parameter/jb/shippo-webhook/\$\{Environment\}", "parameter/jb/other/${Environment}", b))
        assert broken != TEMPLATE
        missing = _services(broken)["missing"]
        assert ("ShippingTrackingFunction", "ssm", "/jb/shippo-webhook/${Environment}") in missing

    def test_removing_the_only_ses_grant_fails(self):
        broken = _edit_block(TEMPLATE, "EventsFunction", lambda b: re.sub(r"\n\s+- ses:SendEmail\n\s+- ses:SendRawEmail\n\s+- sesv2:SendEmail", "\n                - sqs:SendMessage", b))
        assert broken != TEMPLATE
        assert ("EventsFunction", "ses", "*") in _services(broken)["missing"]

    def test_adding_an_unneeded_service_grant_fails(self):
        fn = next(f for f, (m, _e) in _model().entries.items() if m == "handlers.health")
        broken = _edit_block(TEMPLATE, fn, _insert_after("      Policies:\n", (
            "        - Statement:\n            Effect: Allow\n            Action: ses:SendEmail\n"
            "            Resource: \"*\"\n")) if "      Policies:\n" in _model().blocks[fn] else
            lambda b: b.replace("      Handler:", "      Policies:\n        - Statement:\n            Effect: Allow\n"
                                "            Action: ses:SendEmail\n            Resource: \"*\"\n      Handler:", 1))
        assert (fn, "ses", "*") in _services(broken)["excess"]

    def test_widening_a_named_secret_to_a_wildcard_is_overbroad(self):
        broken = _edit_block(TEMPLATE, "ShippingTrackingFunction", lambda b: re.sub(
            r"parameter/jb/shippo-webhook/\$\{Environment\}", "parameter/jb/*/${Environment}", b))
        assert ("ShippingTrackingFunction", "ssm", "/jb/*/${Environment}") in _services(broken)["overbroad"]

    def test_an_empty_service_reach_fails_rather_than_passing(self):
        with pytest.raises(cg.GuardPremiseError):
            cg.service_findings(_model(), {fn: set() for fn in _model().entries})


class TestRuntimeWitnessCanFail:
    """`envwatch.findings` is the independent check; it must fail on a read nothing accounts for."""

    def test_an_unaccounted_runtime_read_is_reported_four_ways(self):
        import envwatch
        fn = next(f for f, (m, e) in _model().entries.items() if m == "handlers.health")
        found = envwatch.findings({("handlers.health", "lambda_handler", "ORDERS_TABLE")})
        assert any("handlers.health read ORDERS_TABLE" in line for line in found["incomplete"])
        assert any(line.startswith(fn) for line in found["graph_misses"])
        assert any(line.startswith(fn) for line in found["undeclared"])
        assert any(line.startswith(fn) for line in found["ungranted"])

    def test_a_known_missing_grant_is_reported_but_not_failed(self, monkeypatch):
        """The baseline is empty today; the mechanism still has to separate a recorded gap from a new one."""
        import envwatch
        fn = next(f for f, (m, e) in _model().entries.items() if m == "handlers.health")
        observed = {("handlers.health", "lambda_handler", "ORDERS_TABLE")}
        assert envwatch.findings(observed)["ungranted"]
        monkeypatch.setattr(cg, "KNOWN_MISSING_GRANTS", {(fn, "OrdersTable"): "test"})
        found = envwatch.findings(observed)
        assert found["ungranted"] == [] and len(found["known_ungranted"]) == 1

    def test_an_unaccounted_client_is_reported(self):
        """A client the call graph cannot see, built by a function holding no grant of the service."""
        import envwatch
        fn = next(f for f, (m, e) in _model().entries.items() if m == "handlers.health")
        found = envwatch.findings({("handlers.health", "lambda_handler", "@s3")})
        assert any(line.startswith(fn) and "s3 client" in line for line in found["graph_misses"])
        assert any(line.startswith(fn) and "no s3 grant" in line for line in found["ungranted"])

    def test_a_granted_read_is_not_reported(self):
        import envwatch
        found = envwatch.findings({("handlers.checkout", "handler", "PLATFORM_CONFIG_TABLE")})
        assert found["ungranted"] == [] and found["known_ungranted"] == []
