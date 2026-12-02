---
name: repo-commit
description: "Commit the changes with a conventional-commit message, then push once the user confirms. No tests unless asked with `test`: CI runs them. Generates the project's declared schema scripts when the commit adds migrations. In a plugin repo, validates the plugin and bumps the version of each changed plugin. Runs inline, so it can flag changed files unrelated to the session. Use when the user wants to commit, save, push or release their work, in a project or a plugin repo. To deploy afterwards, use repo-deploy."
---

## Arguments

`$ARGUMENTS` is optional. Both tokens can be combined, in any order:

- a path: scope the commit to that subdirectory. Default: every change in the repo. A path in another
  repository commits in that repository (every git command runs with `git -C <its root>`).
- `test`: run the test suite first and stop if it fails. Default: no tests, because CI runs them.

**Examples:** `/repo-commit`, `/repo-commit api`, `/repo-commit test`, `/repo-commit api test`.

## Important rules

Read and follow the context resolution contract in `${CLAUDE_PLUGIN_ROOT}/skills/shared/_context-resolution.md`.

Runs inline: it sees the conversation, so it can tell which changed files belong to the session. Every
call re-sends the session, so keep calls few and output small. Without `test`, new migrations or a changed
plugin, two Bash calls before the push (ADR-0028).

## Process

### 1. Survey (call 1)

One Bash call:

- `git status --porcelain` and `git diff --stat`, plus `git diff --stat --cached` when something is
  already staged. Append `-- <scope>/` when scoped.
- `git remote get-url origin`, and the context manifest (`$HOME/.claude/contexts.json`) if it exists.
- `.claude/commit-and-deploy.json` if it exists.
- `git ls-files ':(glob)**/.claude-plugin/plugin.json'`: the plugins in the repo, if any.

Paths come from the porcelain output: for a rename (`R  old -> new`) use the new path; quote paths with
spaces. Nothing changed → report it and **stop**.

### 2. Checks (no Bash call)

- **Relevance.** Compare the changed files with what the conversation shows was done; if it is unclear,
  judge from the stat. Files unrelated to the session, or risky (`.env`, secrets or keys, build output,
  large binaries) → ask **one** `AskUserQuestion` listing them: `Include them` / `Leave them out`. Every
  changed file left out → report nothing to commit and **stop**.
- **Requirement document.** When the conversation shows the change implements a requirement file (under
  `docs/requirements/`, or one the session read as its requirement), offer to delete it with this commit:
  `Delete <path> (Recommended)` / `Keep it`. If git does not track it, say it was never committed and
  will be lost. Ask it in the same `AskUserQuestion` call as the relevance question when both apply.
  Deleted, it is staged with the rest (ADR-0030).
- **Remote owner.** Apply R.2–R.3 of the context resolution contract: match the working directory
  against the manifest's `path_globs` (first match wins), then compare the remote's owner with the
  context's `github_org` or `github_user`. Record `owner matches <context>`, a mismatch, or `no context`.

### 3. Tests (only with `test`)

Detect the toolchain(s) in scope and run them quietly, each piped through `tail -n 40` under
`set -o pipefail`:

- **.NET**: a `*.sln` or `*.csproj` → `dotnet test <solution-or-project> --verbosity quiet --nologo`
- **Node**: a `package.json` with a `test` script → the lockfile's manager (`npm test --silent`,
  `pnpm test --silent`, `yarn test --silent`)
- **Python**: `pyproject.toml`, `pytest.ini` or a `tests/` directory → `pytest -q`
- Other toolchains: detect from their manifest, in their quiet mode.

No test setup → note `no tests detected for <scope>`. Any failure → report it and **stop**. Nothing is
committed.

### 4. Plugin versions (only when a plugin changed)

A plugin changed when a changed file sits under the folder holding one of the surveyed `plugin.json`
files (ADR-0031).

1. Run `claude plugin validate <repo root>`. Errors → report them and **stop**. Warnings are fine.
2. Per changed plugin, propose a bump from its changed files:

   | Bump | When |
   |---|---|
   | **major** | A skill or agent was removed or renamed: a deleted `SKILL.md` or agent file, a renamed skill folder |
   | **minor** | A skill, agent or rule was added |
   | **patch** | Anything else |

3. Ask one `AskUserQuestion` question per plugin, in the same call as step 2's questions:
   `<name> <old> → <new> (<bump>, <one-line reason>)` with options `Looks right (Recommended)` /
   `Patch instead` / `Minor instead` / `Major instead` / `No bump`.
4. Edit each `plugin.json` `version`, and stage it with the rest. Add a body line per bump:
   `chore: bump <name> to <new>`.

### 5. Schema scripts (only when the project declares them)

When `.claude/commit-and-deploy.json` exists and the survey shows files added (`??` or `A`) under its
`migrationsPath`, run **Commit-time generation** from
`${CLAUDE_PLUGIN_ROOT}/skills/shared/_project-deploy-steps.md`. A failure stops before the commit.

### 6. Stage and commit (call 2)

One Bash call: `git add -- <file>...` with explicit paths, generated scripts included (never `-A` or
`.`), then `git commit -m ... -- <file>...` with the same paths, so other staged files stay staged and
are not committed.

- Format: `type(scope): description`, under 72 chars, lowercase, no period.
- Body bullets only for several distinct changes.
- When the commit implements a requirement file whose name starts with an issue key (`ABC-123-…`),
  add a body line `Refs ABC-123`.
- End with the session's `Co-Authored-By` attribution line, taken from the system reminder; do not
  hard-code a model.

### 7. Push

Ask via `AskUserQuestion` first, naming the branch (ADR-0008): `Push now (Recommended)` /
`Leave the commit local`. On a remote-owner mismatch, name both owners in the question and offer
`Push anyway — I've verified this is correct` / `Leave the commit local — I'll fix the remote first`.

Then `git push`.

- Rejected as non-fast-forward → `git pull --rebase`, then push again. Only then.
- Conflict → `git rebase --abort`, **stop**, and say the commit is saved locally.
- Never force-push. Any other failure is reported, then **stop**.

## Output

```
Committed: <commit message, first line>
Pushed to: <branch>
```

or `Left local on: <branch>` in place of the second line. After generated scripts, add the
**Reporting scripts** report from `${CLAUDE_PLUGIN_ROOT}/skills/shared/_project-deploy-steps.md`.
