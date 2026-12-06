"""Every handler that names a table env var must be GRANTED that table.

The `*_TABLE` env vars live in template.yaml's `Globals`, so every function receives every table name and
therefore believes every table is available to it. The IAM grant is per-function. When the two disagree the
code still takes the branch -- `os.environ.get("BOOKING_CREDITS_TABLE")` is truthy, so the repository is
built and called -- and DynamoDB answers AccessDeniedException at the point of use, not at deploy.

This is the same shape as the missing app_config grant (see test_app_config_grants.py), but louder: these
reads are not wrapped in a swallow, so the handler 500s. It shipped twice. `jb-offers-api-dev` was already
throwing AccessDeniedException on `jb-services-dev` for every service-backed offer, and the booking-credit
grant and spend would both have failed on the first service subscription ever sold.

Detection is per-module, so an entry point that happens to share a module with a reader is over-reported.
PURE_ENTRY_POINTS carries those, and each one is re-checked below so an exemption cannot outlive its reason.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HANDLERS = ROOT / "src" / "handlers"


def _managed_table_policies() -> dict[str, tuple[str, ...]]:
    """table -> the AWS::IAM::ManagedPolicy resources whose statements name it (`!GetAtt <Table>.Arn`)."""
    template = (ROOT / "template.yaml").read_text(encoding="utf-8")
    found: dict[str, list[str]] = {}
    for match in re.finditer(r"^  (\w+):\n    Type: AWS::IAM::ManagedPolicy\n((?:    .*\n|\n)*)", template, re.M):
        for table in re.findall(r"!GetAtt (\w+)\.Arn", match.group(2)):
            found.setdefault(table, []).append(match.group(1))
    return {table: tuple(names) for table, names in found.items()}


MANAGED_TABLE_POLICIES = _managed_table_policies()

# Entry points whose module mentions a table env var -- or calls the repository factory for one -- that the
# entry point ITSELF never reaches. Several handlers hold more than one entry point in one module, so this
# is keyed by the pair.
# (function name, table env var) -> (handler module, why)
PURE_ENTRY_POINTS = {
    ("OfferResolveFunction", "SERVICES_TABLE"): (
        "offers", "resolve_handler takes offer/products/services from the request body and reads no table"),
}


class StripeCredentialGrantTests(unittest.TestCase):
    """A handler that resolves Stripe credentials needs BOTH grants, not just the keys table.

    Found on dev 2026-09-22: CouponsFunction had DynamoDBReadPolicy on StripeKeysTable and still failed
    with AccessDeniedException on GetSecretValue — because a CONNECT tenant's key is the platform secret in
    Secrets Manager, and a non-Connect tenant's is KMS-wrapped. The table grant alone covers neither. The
    browser saw only "Failed to fetch", because an unhandled 502 carries no CORS headers.
    """

    import pathlib as _pathlib
    import re as _re
    TEMPLATE = (_pathlib.Path(__file__).resolve().parents[1] / "template.yaml").read_text(encoding="utf-8")

    def _block(self, function):
        return self._re.search(
            r"^  " + function + r":\n((?:    .*\n|\n)*)", self.TEMPLATE, self._re.M).group(1)

    def test_every_caller_of_checkout_credentials_has_both_grants(self):
        root = self._pathlib.Path(__file__).resolve().parents[1] / "src" / "handlers"
        callers = sorted(
            path.stem for path in root.glob("*.py")
            if "checkout_credentials" in path.read_text(encoding="utf-8"))
        self.assertTrue(callers, "the import walk found nothing — the check is broken, not the template")

        by_handler = {}
        for match in self._re.finditer(r"^  (\w+):\n((?:    .*\n|\n)*)", self.TEMPLATE, self._re.M):
            handler = self._re.search(r"Handler: handlers\.(\w+)\.", match.group(2))
            if handler:
                by_handler.setdefault(handler.group(1), []).append(match.group(1))

        for module in callers:
            for function in by_handler.get(module, []):
                with self.subTest(function=function, handler=module):
                    block = self._block(function)
                    # The PLATFORM secret specifically (SSM /jb/platform-stripe/<env>, or the env-wide jb/*
                    # grant). Checking only for the action let BookingFunction pass on its Google OAuth
                    # grant while it could never read the platform key (found 2026-12-03).
                    self.assertIn("ssm:GetParameter", block,
                                  f"{function} resolves Stripe credentials but cannot read the platform secret")
                    self.assertTrue("parameter/jb/platform-stripe/" in block or "parameter/jb/*/" in block,
                                    f"{function} resolves Stripe credentials but cannot read the platform secret")
                    self.assertIn("kms:Decrypt", block,
                                  f"{function} resolves Stripe credentials but cannot unwrap a tenant key")


class TableGrantTests(unittest.TestCase):
    def setUp(self):
        self.template = (ROOT / "template.yaml").read_text(encoding="utf-8")
        self.blocks = dict(re.findall(r"^  (\w+):\n((?:    .*\n|\n)*)", self.template, re.M))
        # EVERY table env var the template declares, wherever it is declared. This used to read only
        # `Globals`, which was right until Phase 2 of plans/TRANSFORM_BUDGET.md moved all 42 table names
        # onto the functions that reach them -- at which point the map went EMPTY and the grant check
        # below silently had nothing to check. A guard that passes because it lost its input is worse
        # than one that fails.
        self.env_to_table = dict(
            re.findall(r"^\s+(\w+_TABLE):\s*!Ref\s+(\w+)\s*$", self.template, re.M)
        )
        self.functions_by_module = {}
        for name, body in self.blocks.items():
            match = re.search(r"Handler:\s*handlers\.(\w+)\.", body)
            if match:
                self.functions_by_module.setdefault(match.group(1), []).append(name)

    def test_the_table_map_is_not_empty(self):
        """The input to every check in this class. It silently emptied once already, when Phase 2 moved
        the table names out of `Globals` and this map was still reading only that section."""
        self.assertGreater(len(self.env_to_table), 30,
                           "table env vars not found — the parse is broken and the grant check is vacuous")

    def test_a_function_can_no_longer_assume_it_reaches_every_table(self):
        """The ORIGINAL risk, now narrowed rather than gone.

        While the names lived in `Globals`, every function received every name and so BELIEVED every
        table was available: the code took the branch, built the repository, and DynamoDB answered
        AccessDenied at the point of use rather than at deploy. Per-function names mean an ungranted
        table is usually an absent name instead — a cheaper failure — but the grant check stays, because
        a function that declares a table it was never granted still fails exactly the old way.
        """
        globals_block = re.search(r"^Globals:\n((?:  .*\n|\n)*)", self.template, re.M)
        self.assertIsNotNone(globals_block, "template has no Globals section")
        still_global = re.findall(r"^\s+(\w+_TABLE):", globals_block.group(1), re.M)
        self.assertEqual([], still_global,
                         "a table name back in Globals is paid by all 74 functions (TRANSFORM_BUDGET.md)")

    def test_every_handler_that_names_a_table_is_granted_it(self):
        missing = []
        repo_factories = self._repository_factories()
        domain_readers = self._domain_readers(repo_factories)
        for path in sorted(HANDLERS.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            for env, table in sorted(self.env_to_table.items()):
                # A handler reaches a table two ways: by naming the env var, or by calling the repository
                # factory that names it. Only the first was checked, and handlers/refunds.py slipped
                # through by calling products_repository() -- where a missing grant would have been
                # SILENT, because the read is wrapped in a swallow and the refund would simply have
                # skipped its return gate.
                names_env = bool(re.search(rf"\b{env}\b", source))
                # The factory check applies only where the module has ONE entry point. In a module with
                # several, `products_repository()` appearing somewhere says nothing about which function
                # reaches it -- that ambiguity is what PURE_ENTRY_POINTS exists for, and inferring from it
                # would mean exempting half the codebase by hand. With a single entry point there is no
                # ambiguity: whatever the module reaches, that function reaches.
                sole_entry_point = len(self.functions_by_module.get(path.stem, [])) == 1
                calls_factory = sole_entry_point and any(
                    re.search(rf"\b{factory}\s*\(", source) for factory in repo_factories.get(env, ()))
                # A THIRD way, and the one that shipped ungranted twice over: the handler imports a domain
                # module which reads the table on its behalf. `ai_generate` never names PLATFORM_PLANS_TABLE
                # and never calls its factory -- it imports domain/platform_billing, which does both. The
                # read then raised AccessDenied, the caller swallowed it, and every tenant silently got the
                # code defaults instead of the numbers the Admin Site had edited (author, 2026-09-30).
                reaches_via_domain = sole_entry_point and any(
                    re.search(rf"\b{module}\b", source) for module in domain_readers.get(env, ()))
                if not (names_env or calls_factory or reaches_via_domain):
                    continue
                for function in self.functions_by_module.get(path.stem, []):
                    exemption = PURE_ENTRY_POINTS.get((function, env))
                    if exemption and exemption[0] == path.stem:
                        continue
                    if not self._granted(self.blocks[function], table):
                        missing.append(f"{function} (handlers.{path.stem}) reads {env} but is not granted {table}")
        self.assertEqual([], missing, "\n".join(missing))

    @staticmethod
    def _granted(block: str, table: str) -> bool:
        """Whether this function's policy block grants `table`, in EITHER form it can be written.

        SAM's `DynamoDBCrudPolicy`/`DynamoDBReadPolicy` is the usual one. It emits a separate statement
        per table with the whole action list repeated, which at 24 tables overran IAM's hard 10,240-byte
        limit on a role's inline policy and had a deploy refused outright (2026-10-06). A function past
        that point writes the actions once and the tables as resource ARNs instead; the grant is the same
        and this guard has to see both, or the cheaper form would read as no grant at all.
        """
        if re.search(rf"TableName: !Ref {table}\b", block):
            return True
        if re.search(rf":table/\$\{{{table}\}}\"", block):
            return True
        # A THIRD form: one shared AWS::IAM::ManagedPolicy attached by `- !Ref`. The cheapest of all in
        # template bytes, which is why the app_config read went this way when the 1MB transform limit was
        # reached again (2026-12-06).
        return any(re.search(rf"^\s+- !Ref {policy}\s*$", block, re.M)
                   for policy in MANAGED_TABLE_POLICIES.get(table, ()))

    @staticmethod
    def _repository_factories() -> dict[str, tuple[str, ...]]:
        """env var -> the repository factories that read it, across EVERY repositories module.

        `documents.py` alone was not enough: `platform_plans_repository` lives in its own module, so the
        factory for PLATFORM_PLANS_TABLE was invisible here and the indirect check below found nothing to
        follow. A directory glob rather than a list, so a new repositories module is covered on arrival.
        """
        factories: dict[str, list[str]] = {}
        for path in sorted((ROOT / "src" / "stripe_link" / "repositories").glob("*.py")):
            source = path.read_text(encoding="utf-8")
            # Sliced at the next top-level def/class OR end of file. The old pattern terminated on a blank
            # line, so a factory that happened to be LAST in its module was invisible -- which is exactly
            # what hid platform_plans_repository and, with it, the missing grant.
            starts = [(m.group(1), m.start()) for m in re.finditer(r"^def (\w*repository)\(", source, re.M)]
            boundaries = [m.start() for m in re.finditer(r"^(?:def|class)\s", source, re.M)] + [len(source)]
            for name, start in starts:
                end = next(b for b in boundaries if b > start)
                for env in re.findall(r'os\.environ\.get\("(\w+_TABLE)"', source[start:end]):
                    factories.setdefault(env, []).append(name)
        return {env: tuple(names) for env, names in factories.items()}

    @staticmethod
    def _domain_readers(repo_factories) -> dict[str, tuple[str, ...]]:
        """env var -> the domain modules that reach it, so an INDIRECT read is still checked.

        A handler that imports `domain/platform_billing` reaches PlatformPlansTable as surely as one that
        names the env var, and the grant is just as required. Parsed rather than listed, so a domain module
        that starts reading a new table is covered without anyone remembering to update a list.
        """
        readers: dict[str, list[str]] = {}
        domain = ROOT / "src" / "stripe_link" / "domain"
        for path in sorted(domain.glob("*.py")):
            body = path.read_text(encoding="utf-8")
            envs = set(re.findall(r'os\.environ\.get\("(\w+_TABLE)"', body))
            for env, factories in repo_factories.items():
                if any(re.search(rf"\b{factory}\s*\(", body) for factory in factories):
                    envs.add(env)
            for env in envs:
                readers.setdefault(env, []).append(path.stem)
        return {env: tuple(names) for env, names in readers.items()}

    def test_the_domain_reader_map_actually_parsed(self):
        """Empty would turn the indirect check back into the one that missed the AI functions."""
        readers = self._domain_readers(self._repository_factories())
        self.assertIn("PLATFORM_PLANS_TABLE", readers)
        self.assertIn("platform_billing", readers["PLATFORM_PLANS_TABLE"])

    def test_the_factory_map_actually_parsed(self):
        """A silently empty map would turn the check above back into the one that missed refunds.py."""
        factories = self._repository_factories()
        self.assertIn("PRODUCTS_TABLE", factories)
        self.assertIn("products_repository", factories["PRODUCTS_TABLE"])

    def test_a_handler_reaching_a_table_only_through_a_factory_is_still_checked(self):
        """The hole this closes: handlers/refunds.py reads every product's refund_policy by calling
        products_repository(), never naming PRODUCTS_TABLE, so the env-var check could not see it -- and
        the grant would have failed SILENTLY, because that read is best-effort and a failure would simply
        have skipped the return gate on every refund."""
        source = (HANDLERS / "refunds.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"\bPRODUCTS_TABLE\b", "refunds.py now names it; pick another example")
        self.assertRegex(source, r"\bproducts_repository\s*\(")
        self.assertEqual(len(self.functions_by_module.get("refunds", [])), 1)
        self.assertRegex(self.blocks["RefundsFunction"], r"TableName: !Ref ProductsTable\b")

    def test_no_exemption_outlives_its_reason(self):
        factories = self._repository_factories()
        for (function, env), (module, why) in PURE_ENTRY_POINTS.items():
            with self.subTest(function=function, env=env):
                self.assertIn(function, self.blocks, f"{function} is gone; drop the exemption ({why})")
                source = (HANDLERS / f"{module}.py").read_text(encoding="utf-8")
                reached = bool(re.search(rf"\b{env}\b", source)) or any(
                    re.search(rf"\b{factory}\s*\(", source) for factory in factories.get(env, ()))
                self.assertTrue(
                    reached,
                    f"handlers.{module} no longer reaches {env}; the {function} exemption is dead weight")


if __name__ == "__main__":
    unittest.main()
