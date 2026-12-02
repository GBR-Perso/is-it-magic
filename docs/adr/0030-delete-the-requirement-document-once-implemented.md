# 0030. Delete the requirement document once implemented

**Status**: Accepted
**Date**: 2026-12-02

## Context

`project-requirements` saves each requirement to `docs/requirements/`, and nothing removed it. Once the
code exists, the document describes intent the code now states, and drifts from it with every later
change. The design reviewer already treats it as transient: a requirement id is never written into code.

## Decision

- When the conversation shows a commit implements a requirement file, `repo-commit` offers to delete
  that file, recommended. The deletion lands in the same commit as the code.
- A file git never tracked is still offered, with a warning that it will be lost.

## Consequences

- `docs/requirements/` holds only work not yet done.
- A committed document stays in git history.
- It works whichever way the change was made: `project-implement`, by hand, or in another session that
  read the requirement.
- Where a project tracks work elsewhere (a ticket), that is where the requirement's reasoning lives on.
  Offering it is the project's rule, not this plugin's.

## Alternatives considered

**Offer it at the end of `project-implement`.** Rejected: a change made without `project-implement`
would never be offered, and the code may still be revised before the commit.

## Relates to

[ADR-0028](0028-one-inline-commit-skill-tests-on-request.md)
