# 0032. Offer small fixes a direct edit

**Status**: Accepted
**Date**: 2026-12-04

## Context

Follow-up corrections ("align this", "make it outline", "wrong colour") went through the same pipeline as
new work. A corrected implement run cost 4.2M tokens against 2.0M for an unaided one. Even `quick`
([ADR-0004](0004-scale-planning-rigour-to-complexity.md)) spawns a developer agent, which re-reads every
rule and convention before a one-line change. Many corrections were also "use the standard component",
which the developer had not looked for.

## Decision

- With no mode given, `project-implement` applies a small-fix test: a correction to something already
  built, presentation only, no new behaviour, data, API or test, one or two files.
- When it holds, the skill asks before choosing. On the user's OK, the session edits the files itself,
  runs the developer agent's checks, and stops. This is the one exception to "never apply fixes yourself".
- If the files show the change is bigger, the skill stops before editing and asks for a mode.
- Before writing any UI element, the developer agent, and the direct edit, reuse the component the app
  already uses for that job.

## Consequences

- A small correction costs one edit, not an agent run.
- Rigour is never lost silently: the user confirms every direct edit.
- The test is judged by the model, so a misjudged fix is caught by the user's answer or by step 1's re-check.

## Relates to

[ADR-0004](0004-scale-planning-rigour-to-complexity.md),
[ADR-0008](0008-gate-every-mutating-phase-on-a-human.md)
