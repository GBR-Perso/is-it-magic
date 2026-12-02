---
name: repo-deploy
description: Trigger one or more GitHub Actions workflows via workflow_dispatch on a target repo, then watch each run to the end and report whether it succeeded, with the failing step when it did not. Given only an environment (`/repo-deploy qa`, `/repo-deploy prod`), it releases the app: it works out which parts (infra, api, web, mcp…) changed since their last successful deploy there, runs the infra plan first if needed, stops on any destroy, replacement or security-sensitive change, applies a clean plan, holds for the schema scripts, then deploys the changed parts — without asking on qa, after one confirmation on prod. Resolves workflow shortnames by matching against the repo's discovered workflows and auto-detects required inputs. Pass no-watch to return as soon as the runs are queued. Fires immediately when the user invokes it directly with scope and all required inputs (including environment) fully specified — even for prod; otherwise gates firing behind explicit confirmation.
---

Trigger GitHub Actions workflows via `workflow_dispatch` on the current repo or a sibling project in the same org.

The skill resolves the target repo, looks up which workflows match the user's shortlist, discovers each workflow's required inputs, asks for any missing values, shows a confirmation gate, then fires all selected workflows in parallel, watches every run to completion and reports each result.

## Arguments

`$ARGUMENTS` is **optional**. Free-text describing which workflows to trigger and on which project.

**Examples:**

- `/repo-deploy` → ask interactively
- `/repo-deploy app` → trigger the workflow matching "app" on the current repo
- `/repo-deploy app api mcp` → trigger workflows matching "app", "api", and "mcp" on the current repo
- `/repo-deploy all` → trigger every workflow_dispatch-enabled workflow on the current repo
- `/repo-deploy app on my-service` → trigger the "app" workflow on the repo matching "my-service"
- `/repo-deploy api mcp on my-service prod` → trigger the "api" and "mcp" workflows on my-service with `environment=prod`
- `/repo-deploy app no-watch` → trigger the "app" workflow and report as soon as it is queued
- `/repo-deploy qa` → release to qa: the skill deploys only what changed since the last deploy there, infra first
- `/repo-deploy prod` → the same on prod, after one confirmation

## Important rules

Read and follow all rules in `${CLAUDE_PLUGIN_ROOT}/skills/shared/_ux-rules.md`.

## Guardrails

- **The confirmation gate is conditional** (see step 6). Fire *without* it only on a **direct, fully-specified user invocation** — the user personally typed `/repo-deploy` with the scope (workflow tokens) and every required input (including `environment`) supplied in the arguments. In **every** other case — programmatic invocation (Claude via the Skill tool, another skill/workflow, or an agent), or any value that was defaulted, asked, or interactively resolved — an explicit confirmation gate is **mandatory**, even for `qa`. When the source is unclear, treat it as programmatic and ask.
- The **plan/apply rule** (step 6) **always** applies, regardless of how the skill was invoked: an apply fires only after a fresh plan whose analysis shows no destroy, replacement or security-sensitive change. A clean plan applies on its own only on `qa`; any other environment asks once (ADR-0029).
- **Never** assume input values (especially `environment`) — read them from the user's arguments, or ask.
- **Always** verify the target repo exists (`gh repo view`) before firing.
- **Never** trigger on a branch other than the default branch unless the user explicitly named one.
- If a workflow is gated by `if: github.ref == 'refs/heads/main'` (or similar), confirm the ref matches before firing — otherwise the run will queue then no-op.

## Process

### 1. Parse arguments

Extract from `$ARGUMENTS`:

- **Workflow tokens** — one or more free tokens (e.g. `app`, `api`, `infra`), each matched as a case-insensitive substring against the workflows discovered on the target repo (step 3), plus the literal `all` (every `workflow_dispatch` workflow). No fixed shortname list is assumed — tokens resolve against whatever the repo actually has.
- **Project hint** — text after `on`, `for`, or `in` (e.g. `on my-service`). If absent, target the current repo.
- **Environment / inputs** — bare tokens like `prod`, `qa`, `staging` are treated as candidate `environment` input values. Anything in `key=value` form is a direct input override.
- **Branch** — text after `from` or `on branch` (e.g. `from main`, `on branch release/v2`). Defaults to the repo's default branch.
- **`no-watch`** — skip step 9; the skill stops once the runs are queued.

An environment with no workflow token is a **release**: the skill chooses the workflows (step 3). No token and no environment → ask via `AskUserQuestion` after step 2 (once the available workflows are known).

### 2. Resolve target repo

**If a project hint was given:**

1. Detect the current GitHub org from `gh repo view --json owner -q .owner.login` (current repo's owner).
2. List repos in that org:
   ```
   gh repo list <org> --limit 200 --json name,nameWithOwner
   ```
3. Filter by case-insensitive substring match against the project hint. The hint may be a partial name (e.g. `ops` matches `my-ops-service`).
4. If exactly one match → use it.
5. If multiple matches → ask the user to pick via `AskUserQuestion`, listing each candidate with its full `nameWithOwner`.
6. If zero matches → print the hint, list the closest 5 names, and **stop**.

**If no project hint was given:**

Run `gh repo view --json nameWithOwner,defaultBranchRef -q '{repo: .nameWithOwner, branch: .defaultBranchRef.name}'`. If it fails (not in a git repo with a GitHub remote), print the error and **stop**.

Store as `TARGET_REPO` (e.g. `myorg/my-service`) and `DEFAULT_BRANCH` (e.g. `main`). If a branch was named in the arguments, it overrides `DEFAULT_BRANCH`.

**Unpushed work.** When the target is the current repo, run `git status --porcelain` and `git log @{u}..HEAD --oneline`. If either lists anything, the deploy will not include it: ask via `AskUserQuestion`, even on a direct invocation, `Deploy what is pushed` / `Stop — I'll commit and push first (/repo-commit)`.

### 3. Discover workflows on the target repo

Run:

```
gh workflow list --repo <TARGET_REPO>
```

Resolve the user's tokens against the discovered workflows:

- For each token, match it **case-insensitively as a substring** against the discovered workflow filenames (and display names). A token may match more than one workflow.
- The literal `all` selects every workflow on the repo that has a `workflow_dispatch` trigger.
- If a token matches **no** workflow on this repo, list the available workflows and ask the user to pick via `AskUserQuestion`.
- If a token matches **multiple** workflows and that is likely unintended, confirm the matched set with the user before proceeding.

To detect `workflow_dispatch` support, run `gh workflow view <file> --repo <TARGET_REPO> --yaml` and look for `workflow_dispatch:` in the `on:` block.

If no tokens and no environment were given in arguments, ask now:

> "Which workflow(s) do you want to trigger on `<TARGET_REPO>`?"
>
> [multiSelect option list of workflows that have `workflow_dispatch`]

Store the chosen workflow filenames as `SELECTED_WORKFLOWS`.

**Release (an environment, no workflow token).** The skill chooses the workflows (ADR-0029). Only when the target is the current repo; otherwise ask for workflows as above.

1. Candidates: the plan/apply pair, and every `workflow_dispatch` workflow whose filename contains `deploy` and that declares an `environment` input.
2. For each candidate (the pair counts once, through its apply), find its last successful run on the environment: `gh run list --workflow=<file> --repo <TARGET_REPO> --status success --limit 20 --json headSha,displayTitle`, first run whose `displayTitle` contains `[<env>]` (the template's `run-name`).
3. Its paths: the `paths:` filter of the CI build workflow named like it (`api-deploy` → `ci-api-build`); else its `working-directory` (for the pair, the plan's), up to the top folder; else the top folder named like it (`api/`). Add the workflow file itself.
4. `git fetch origin`, then `git diff --quiet <headSha> origin/<branch> -- <paths>`. Exit 0 → unchanged, drop it. No run found, no paths found, an unknown sha, or any other result → keep it: a needless redeploy is harmless, a missed one is not.
5. Show the outcome, one line per candidate with its reason: `api  deploy  api/ changed since 1a2b3c4`, `web  skip  unchanged since 5d6e7f8`.
6. Nothing kept → report that the environment is up to date and **stop**.

A manual change made in Azure since the last apply is not detected; name the pair (`infra`) to plan anyway. Named tokens always override the choice.

**Plan/apply pairs.** After resolving `SELECTED_WORKFLOWS`, check for a plan/apply pair: two selected workflows that share a common stem where one name contains `plan` and the other contains `apply` (e.g. `infra-plan.yml` + `infra-apply.yml`, `terraform-plan.yml` + `terraform-apply.yml`). When such a pair is present, it runs **first and sequentially** (plan → analysis → apply), and the other workflows fire only once it has finished or been skipped — see step 6.
### 4. Discover each workflow's inputs

For each filename in `SELECTED_WORKFLOWS`, run:

```
gh workflow view <file> --repo <TARGET_REPO> --yaml
```

Parse the `on.workflow_dispatch.inputs` block. For each declared input, record:

- `name` (e.g. `environment`, `target_environment`)
- `required` (true / false)
- `type` (e.g. `choice`, `string`, `boolean`, `environment`)
- `options` (for `choice` type)
- `default` (if set)

Build `WORKFLOW_INPUTS[workflow] = [...inputs]`.

### 5. Resolve input values

For each workflow's required inputs:

1. **If the argument string contains a `key=value` override** matching the input name → use that value (validate it against `options` if `choice`).
2. **Else if the input name suggests environment** (`environment`, `target_environment`, `env`) and a bare environment token was given in arguments (`prod`, `qa`, `staging`) → use it (validate against `options`).
3. **Else if the input has a `default`** → use the default (but still surface it in the confirmation gate).
4. **Else** → ask the user via `AskUserQuestion`. For `choice` inputs, present the options. For boolean, present Yes/No. For free-text, present the most likely values plus "Other".

Group all questions for all selected workflows into a single `AskUserQuestion` call where possible — never one prompt per workflow if they share inputs.

Store as `RESOLVED_INPUTS[workflow] = { key: value, ... }`.

### 6. Confirmation gate

**Always applies, even on a direct fully-specified invocation:** the deploy hold in `${CLAUDE_PLUGIN_ROOT}/skills/shared/_project-deploy-steps.md`. Run its **Deploy hold** once per distinct resolved `environment` declared there, across all selected workflows, before firing any.

**Gate applicability — decide first whether the routine confirmation is required.**

Skip the confirmation prompt and fire immediately — **even when `environment=prod`** — only when **all** of these hold:

- **Direct user invocation** — the user personally typed `/repo-deploy …` this turn (not Claude via the Skill tool, not another skill or workflow, not an agent/subagent).
- **Scope fully specified** — every target workflow was resolved from explicit tokens in the user's arguments; nothing in step 3 was chosen through an interactive prompt.
- **Inputs fully specified** — every required input, including `environment`, was taken directly from the user's arguments (step 5 case 1 or 2). None fell back to a default (case 3) or had to be asked (case 4).

When all three hold, still **show the summary picture below** (so the user sees exactly what fired), then proceed straight to step 7 — do **not** call `AskUserQuestion`.

In **every other case** — programmatic invocation, or any workflow/input that was defaulted, asked, or interactively resolved — the gate is **mandatory**. When the invocation source is unclear, treat it as programmatic and ask.

**A release** (step 3) typed directly: on `qa`, no routine question. On any other environment, **one** question covers the release: asked after the plan's verdict when the plan/apply pair is kept, otherwise now. It names the apply (with its verdict and counts) and every workflow to deploy: `Release` / `Cancel`.

Show the user the full picture:

```
──────────────────────────────────────
  REPO:    <TARGET_REPO>
           https://github.com/<TARGET_REPO>
  BRANCH:  <DEFAULT_BRANCH or override>
──────────────────────────────────────

  Will trigger:
    • <workflow>.yml     environment=prod
    • <workflow>.yml     environment=prod

  Total: N workflows
──────────────────────────────────────
```

**If the gate applies** (per "Gate applicability" above), ask via `AskUserQuestion`:

> "Trigger these workflows on `<TARGET_REPO>`?"

Options:

1. Yes — trigger all *(Recommended)*
2. Cancel

If the selection contains a **plan/apply pair** (detected in step 3), the routine gate above covers the plan and the other workflows only. The apply follows this rule, which **always applies, even on a direct fully-specified invocation** (ADR-0029):

- Fire the plan alone and poll `gh run list --workflow=<plan-file> --repo <TARGET_REPO> --limit 1` until status is `completed`:
  1. Resolve the run id:
     ```
     gh run list --workflow=<plan-file> --repo <TARGET_REPO> --limit 1 --json databaseId,conclusion -q '.[0]'
     ```
  2. **If `conclusion` is not `success`** (failure, cancelled, timed out) → report the failed plan run URL and **stop**. Nothing else fires.
  3. Fetch the plan log and **analyse it** (see **Plan analysis** below). Keep only the resource and summary lines, not the whole log:
     ```
     gh run view <run-id> --repo <TARGET_REPO> --log | grep -E '# .* (will be|must be)|forces replacement|Plan:|No changes|Error|Warning' | head -n 200
     ```
     If nothing matches, the plan format is not Terraform's: read `--log | tail -n 80` instead.
- Act on the verdict:
  - `No changes` → skip the apply; continue with the other workflows.
  - ❌ **Do not apply** or ⚠️ **Review needed** → **stop**. No apply, and no other workflow fires. List the items. A person who has read the plan can fire the apply workflow on its own.
  - ✅ **Looks good** on `qa` → fire the apply without asking.
  - ✅ **Looks good** on any other environment → ask via `AskUserQuestion`, with the verdict and counts in the question: `Apply` / `Cancel`. Cancel fires nothing else. In a release this is the release's one question.
- Watch the apply to completion before firing the other workflows. A failed apply stops the run.

**Plan analysis.** From the fetched plan log, extract and summarise the proposed changes so the user gets a verdict instead of a raw log. This is Terraform-oriented — adapt to whatever IaC tool the plan actually uses (Terraform, OpenTofu, Pulumi, Bicep/ARM what-if, CloudFormation change set):

- **Change summary** — the headline line (e.g. `Plan: N to add, M to change, K to destroy`, or `No changes`). Report the counts.
- **Destroys & replacements** — resources marked `will be destroyed`, or `-/+ ... must be replaced` / `# forces replacement`. List each by resource address. These are the highest-risk items.
- **Security-sensitive changes** — IAM roles/policies, security groups / firewall rules, public-access or ACL changes, secrets, Key Vault / KMS access. Flag any that appear.
- **Errors or warnings** surfaced in the plan output.

Then present one verdict line:

- ✅ **Looks good** — only additions and in-place updates; no destroys, replacements, or security-sensitive changes.
- ⚠️ **Review needed** — one or more destroys, replacements, or security-sensitive changes; list them explicitly so the user can weigh them.
- ❌ **Do not apply** — the plan errored, was truncated beyond use, or produced no valid plan.

State plainly that this is an **advisory summary parsed from the plan log**, not a guarantee. If the log is truncated or the plan format is unrecognised, the verdict is ❌: say so and show the tail of the raw plan output rather than inventing a verdict.

If any workflow's resolved environment is `prod`, present it prominently in the gate text — but do not require a second prompt unless the user has configured one. The `AskUserQuestion` itself is the prod gate.

### 7. Fire workflows

After confirmation, and after the plan/apply pair when there is one, fire the remaining selected workflows in parallel (one `Bash` tool call per workflow, all in a single message). Each command:

```
gh workflow run <file> --repo <TARGET_REPO> --ref <branch> -f <input>=<value> [-f <input2>=<value2> ...]
```

Capture the URL returned by `gh workflow run` for each.

### 8. Verify and report

For each fired workflow, run:

```
gh run list --workflow=<file> --repo <TARGET_REPO> --limit 1
```

Confirm the run shows up with status `queued` or `in_progress` and a recent timestamp (within the last ~60 seconds — older means we matched a previous run). Keep its `databaseId` for step 9.

Print:

```
Triggered <N> workflows on <TARGET_REPO>:

  • <file>  → <status>  <url>
  • <file>  → <status>  <url>
  ...
```

If any `gh workflow run` returned an error, list it explicitly and do not pretend the run was queued.

With `no-watch`, add `Watch them with: gh run watch --repo <TARGET_REPO>` and stop.

### 9. Watch and report the result

Watch every queued run until it completes, all runs in parallel. A deploy outlives a foreground command timeout, so run each watch in the background where the harness allows it:

```
gh run watch <run-id> --repo <TARGET_REPO> --exit-status --interval 30 > /dev/null
```

When a run completes, read its outcome:

```
gh run view <run-id> --repo <TARGET_REPO> --json conclusion,url,createdAt,updatedAt,jobs
```

For a run whose `conclusion` is not `success`, name the failed job and step and show the end of its failed log:

```
gh run view <run-id> --repo <TARGET_REPO> --log-failed | tail -n 40
```

Print:

```
<TARGET_REPO> — <N> runs finished

  ✅ <file>  success  <duration>  <url>
  ❌ <file>  failure  <duration>  <url>
       job <job> › step <step>
       <last relevant log lines>
```

## Verification

- Every selected workflow appears in `gh run list` with status `queued` or `in_progress` and a fresh timestamp.
- `gh run view <run-id> --repo <TARGET_REPO>` resolves for each printed URL.
- Unless `no-watch` was given, every run's final conclusion was reported, never only its queued state.
- No workflow was fired without passing through the step 6 gate — **except** on a direct, fully-specified user invocation, where the routine gate is intentionally skipped (the plan/apply rule still applies).
- No apply fired after a ⚠️ or ❌ verdict, and none outside `qa` without its question.
