# 0028. One inline commit skill, tests on request

**Status**: Accepted
**Date**: 2026-12-02

## Context

Three skills committed: `repo-commit` (forked, tests always), `repo-quick-commit` (inline, no tests) and
`repo-commit-and-deploy` (inline, tests, then deploy). They shared most of their steps. CI runs the tests
on every push, so a local test run mostly repeats it. With one developer, a red build on `main` is seen
minutes later and costs little.

## Decision

- `repo-commit` runs inline. It surveys, checks relevance and the remote owner, stages and commits in two
  Bash calls, then asks before the push.
- Tests run only when asked: `/repo-commit test`. A failure stops before the commit.
- `repo-commit` runs the project's schema-script generation when the commit adds migrations
  (`skills/shared/_project-deploy-steps.md`). This moves it from `repo-commit-and-deploy`.
- `repo-quick-commit` and `repo-commit-and-deploy` are retired. Deploying is `repo-deploy`'s job.

## Consequences

- One commit skill to maintain, where there were three.
- The relevance check, which needs the conversation, now covers every commit.
- The fork's cost saving is lost. Without tests the skill makes two calls, the cost ADR-0026 accepted.
- Committing and deploying takes two commands: `/repo-commit`, then `/repo-deploy`.
- Every push is still confirmed ([ADR-0008](0008-gate-every-mutating-phase-on-a-human.md)).

## Alternatives considered

**Ask about tests on every commit.** Rejected: a question asked on every commit gets answered without
being read.

**Keep the fork, add a `test` argument.** Rejected: a fork cannot see the conversation or ask, so no
relevance check and no schema generation.

## Relates to

Supersedes [ADR-0022](0022-fork-repo-commit-and-confirm-every-push.md) and
[ADR-0026](0026-add-an-inline-test-free-commit-skill.md). Moves the commit-time generation of
[ADR-0027](0027-hold-qa-and-prod-deploys-until-project-schema-scripts-are-run.md) into `repo-commit`.
