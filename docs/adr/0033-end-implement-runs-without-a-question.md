# 0033. End implement runs without a question

**Status**: Accepted
**Date**: 2026-12-04

## Context

Full mode always ended by asking whether to commit, and draft mode by asking whether to promote to
full. The answer was nearly always to review the diff first, so each run cost an extra round trip for
no decision.

## Decision

- Full mode ends with one line: "Review the diff. Say commit (or run /repo-commit) when ready." It asks
  only when the review left Warnings: fix them first, leave them, or commit as is.
- Draft mode ends with one line: "Draft done, not tested or reviewed. Review the diff." It no longer
  offers promotion. Promotion to full still runs when the user asks for it.
- Increment mode is unchanged.

## Consequences

- A clean run ends without a question.
- Promotion from draft is no longer offered, which narrows [ADR-0004](0004-scale-planning-rigour-to-complexity.md):
  it stays available, on request.

## Relates to

[ADR-0004](0004-scale-planning-rigour-to-complexity.md),
[ADR-0017](0017-loop-only-on-violations.md)
