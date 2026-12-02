# 0031. Fold plugin-commit into repo-commit

**Status**: Accepted
**Date**: 2026-12-02

## Context

`plugin-commit` committed a plugin repo: it asked for the message, proposed a version bump, staged a
fixed list of folders, then checked nothing was left behind. The folder list could not be complete, and
a missed folder shipped a commit with only the version bump. It released one plugin per run and did not
run `claude plugin validate`, which both catalogue repos require before every push.
`repo-commit` already stages the exact changed files and writes the message ([ADR-0028](0028-one-inline-commit-skill-tests-on-request.md)).

## Decision

- `repo-commit` detects a plugin by a changed file under a folder holding `.claude-plugin/plugin.json`.
- For a commit touching a plugin it runs `claude plugin validate`, stopping on errors, and proposes a
  bump per changed plugin: major for a removed or renamed skill or agent, minor for an added skill,
  agent or rule, patch otherwise. The bumps are confirmed in the same question as its other checks.
- `plugin-commit` is retired.
- Publishing to an organisation catalogue stays out of the base plugin; the organisation's own rule
  offers it after the push.

## Consequences

- One commit skill for projects and plugins.
- Several changed plugins ship in one commit, each with its own bump.
- A commit to a plugin repo costs one more call, for the validation.

## Relates to

[ADR-0028](0028-one-inline-commit-skill-tests-on-request.md)
