# Deploying stripe-link

```
./deploy/deploy.sh dev                                              # build, measure, deploy
DEPLOY_EXTRA_ARGS=--no-execute-changeset ./deploy/deploy.sh prod    # audited: create + measure, don't execute
```

**Production is always audited.** Read every Remove and Replace in the changeset, then run
`aws cloudformation execute-change-set --change-set-name <arn>`. Use the arn the script prints.

## What a deploy does, in order

1. **Data stack** (`jb-stripe-link-data-<env>`, `template-data.yaml`: every DynamoDB table).
   - This stack is plain CloudFormation. The script prints its capacity, then deploys it via S3.
   - It is never created implicitly. A new environment opts in with `DATA_STACK_CREATE=1`.
   - An audited run stops here if the data stack has a changeset. The last line reads
     `DEPLOY STOPPED`. Execute that changeset, then run the script again for the app.
2. **App stack** (`jb-stripe-link-stack-<env>`, `template.yaml`).
   - `sam build`, then `sam deploy --no-execute-changeset`.
   - The script prints the **capacity report for the proposed changeset**. This is AWS's own processed
     template, not an estimate.
   - It then executes the changeset and waits, or, in an audited run, leaves it for you.
   - If the changeset cannot be created, the local estimate is printed instead.
3. Seeds the billing config if none is present. The Admin Site owns the live copy.

The last line is always the verdict: `DEPLOY OK`, `DEPLOY STOPPED` or `DEPLOY FAILED`. Read it even
when you pipe the output through `tail`.

## Reporting a deployment

A changeset is reported as three separate things. They are not the same, and a summary that gives only
one of them is incomplete.

1. **Actual template changes.** What differs between the deployed and the proposed *processed* template.
   For a code-only release this is the `Code` of the functions and nothing else.
2. **Dynamic dependency entries.** Resources whose definition is identical in both templates, listed
   because they refer to a value CloudFormation cannot know before execution (typically a function's
   `.Arn`): the schedule rules and their invoke permissions, `RestApi`, a role's policies. In
   `describe-change-set` they carry `Evaluation: Dynamic`, and a permission shows
   `Replacement: Conditional`. Count them, name them, and confirm their definitions are unchanged. They
   are a risk to accept before execution, not a change.
3. **Observed resource operations.** What the stack events show AFTER execution: which resources were
   updated, replaced, created or deleted. For every dynamic entry say which it was: untouched, updated
   or replaced. Where one matters operationally (a schedule, a permission, the API), read its physical
   state before and after as well.

State all three counts, e.g. "81 actual changes, 16 dynamic entries, 81 resources updated and none of
the 16 touched". Anything in 3 that is not in 1 stops the work and is reported.

## Before a deployment or a re-render: is a session running?

Check BOTH kinds of session, for every event in the environment:

- the sessions written on the event (`occurrences`), and
- the sessions COMPUTED from a recurring schedule (`domain.events.open_occurrences`). An event with an
  hourly rule has a session in its window most of the time and lists none of them.

For each one that overlaps the work, count its registrations, and report it that way: "no session is
running", or "N sessions are in their window, none with a registration". Do not report "no session"
from the written list alone. (2026-12-21: a check that read only the written list missed an hourly
recurring session that was in its window during a page re-render. It had no registration, so nobody was
affected; `plans/WEBINAR_SALES.md` §26.56.)

## The capacity budget

Each stack has two limits AWS will not raise: **1,000,000 transformed bytes** and **500 resources**. The
stricter of the two sets the status:

| Status | Bytes | Resources | What happens |
|---|---|---|---|
| Normal | < 750,000 | < 375 | — |
| Monitor | 750,000 – 849,999 | 375 – 424 | flagged in the report |
| Mandatory review | 850,000 – 899,999 | 425 – 449 | capacity review before adding infrastructure |
| Block | ≥ 900,000 | ≥ 450 | CI fails; `deploy.sh` deletes a changeset that **grows** either measure |

- **At Block, a deploy that shrinks still goes out**, because the remediation has to be deployable.
- Growth that an approved remediation plan allows: `CAPACITY_OVERRIDE=1 ./deploy/deploy.sh <env>`.

**CI** (`.github/workflows/capacity.yml`) estimates both stacks from every push and pull request, and runs
the template guards. A local estimate is judged with a 0.5% calibration margin.

To measure by hand:

```
scripts/capacity_report.py --env dev                     # deployed (confirmed)
scripts/capacity_report.py --env dev --local             # this working tree (estimated)
scripts/capacity_report.py --env dev --changeset <arn>   # a proposed changeset (confirmed)
scripts/capacity_report.py --env dev --calibrate         # local transform vs AWS, should be within 0.5%
```

Add `--stack data` for the tables. The background is in `plans/TRANSFORM_BUDGET.md`, and the planned
growth is in `plans/CAPACITY_FORECAST.md`.
