# 0029. A release applies a clean QA plan without asking

**Status**: Accepted
**Date**: 2026-12-02

## Context

Releasing an app meant choosing workflows by hand, running the infra plan even when the infra had not
changed, and confirming every apply. The plan analysis in `repo-deploy` already classifies a plan as
clean, needing review, or unusable. A clean plan on QA was approved every time.

## Decision

- `repo-deploy <env>`, with no workflow named, is a release: the skill chooses the workflows. Candidates
  are the plan/apply pair and every deploy workflow with an `environment` input.
- A candidate is dropped when its paths have not changed since its last successful run on that
  environment, found by the workflow's `run-name`. Its paths come from the matching CI build workflow's
  `paths:` filter, else its working directory. When in doubt it is kept: a needless redeploy is harmless.
- A release on QA asks nothing. On prod it asks one question covering the apply and the deploys.
- A plan with any destroy, replacement or security-sensitive change, or one that cannot be read, stops
  the release. Nothing else fires.
- A clean plan applies without asking on `qa`. On any other environment it asks once.
- The infra runs first. The schema-script hold and the deploy workflows follow.

## Consequences

- An exception to [ADR-0008](0008-gate-every-mutating-phase-on-a-human.md): a QA apply of a clean plan
  is not gated on a person. Prod stays gated.
- A plan the parser cannot read is treated as unsafe, not as clean.
- A manual change made in Azure since the last apply is not seen when the plan is skipped. Naming
  `infra` explicitly plans anyway.
- A release stopped on a false replacement (a `depends_on` deferring a data source) needs the apply fired
  by hand after reading the plan.

## Alternatives considered

**Apply any plan without a destroy, on every environment.** Rejected: an in-place change can still cut
prod. One app setting removed an API's database access during the SQL managed-identity rollout, and the
plan showed only `1 to change`.

**Always run the plan, deploy every part.** Rejected: minutes of CI on every release for parts that
did not change.

**A `release` keyword.** Rejected: an environment with no workflow named had no other use.

## Relates to

[ADR-0008](0008-gate-every-mutating-phase-on-a-human.md),
[ADR-0027](0027-hold-qa-and-prod-deploys-until-project-schema-scripts-are-run.md)
