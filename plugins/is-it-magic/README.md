# is-it-magic — Claude Code Plugin

General-purpose Claude Code plugin providing an AI-assisted development workflow — orchestration skills, specialised agents, project bootstrapping, and language rules.

## What's included

| Component  | Count | Items                                                                                                                                                                                                                                                                                                                              |
| ---------- | ----- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Skills** | 18    | `devbox-init`, `project-investigate`, `project-decide`, `project-requirements`, `project-implement`, `project-upgrade-npm-safe`, `project-upgrade-nuget`, `apply-conventions`, `repo-commit`, `repo-git-env`, `repo-deploy`, `repo-security-scan`, `devbox-scan-secrets`, `devbox-set-context`, `devbox-skill-outcomes`, `az-query`, `explain`, `session-to-skill` |
| **Agents** | 14    | `architect`, `developer`, `test-writer`, `reviewer-quality`, `reviewer-design`, `reviewer-perf`, `codebase-explorer`, `repo-archaeologist`, `project-locator`, `azure-investigator`, `scanner-secrets`, `scanner-injection`, `scanner-exposure`, `scanner-devbox`                            |
| **Rules**  | 7     | `general`, `csharp-lang`, `typescript-lang`, `infra-lang`, `infra-naming`, `python-lang`, `adr` — synced to `~/.claude/rules/` by `/devbox-init`                                                                                                                                                                                                     |

---

## Installation

### Prerequisites

- [Claude Code](https://code.claude.com) installed

### Step 1 — Register the marketplace

```powershell
claude plugin marketplace add GBR-Perso/is-it-magic
```

### Step 2 — Install the plugin

```powershell
claude plugin install is-it-magic@gbr-perso --scope user
```

### Step 3 — Reload plugins

```
/reload-plugins
```

### Step 4 — Initialise this machine

Run once after install (and again after any plugin update to pick up refreshed rules):

```
/devbox-init
```

This syncs all bundled plugin rules into `~/.claude/rules/` so they load globally in every Claude Code session, and ensures the favoured language LSP plugins are present in `~/.claude/settings.json`.

---

## Skills

### Project workflow

| Skill                   | Purpose                                                                                                                                                                          |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/devbox-init`          | Set up this machine for the is-it-magic plugin — sync all plugin rules into `~/.claude/rules/` and enable favoured language LSPs in user settings. Idempotent; re-run to refresh. |
| `/project-investigate`  | Investigate a codebase or system — bug hunt, analytical question, or full repository archaeology. Always read-only.                                                             |
| `/project-decide`       | Decision layer between investigation and implementation. Infers debt trajectory, generates 2–4 solution options with pros/cons and effort, and commits to a recommendation. Read-only. |
| `/project-requirements` | Produce a formal, versioned requirements document for app evolution — never proposes implementation details.                                                                   |
| `/project-implement`    | Implement a requirement. `full` (default): architect → dev → test → review. `draft`: architect + dev only. `quick`: dev only. A small presentation fix is offered `direct`: edited in the session, no agent. Never commits.                                   |
| `/apply-conventions`    | Inject generic convention bundles (clean architecture, Vue app, MCP server, …) into this project — copies them into `.claude/` and links them via `@import` in `CLAUDE.md` as guidance. Idempotent. |

### Repository operations

| Skill                       | Purpose                                                                                                                  |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `/repo-commit`              | Stage, commit and push with a conventional-commit message, after confirming the push. No tests unless asked with `test` (CI runs them). Runs inline so it can flag files unrelated to the session. Generates a project's declared schema scripts when the commit adds migrations. In a plugin repo, validates and bumps each changed plugin's version. |
| `/repo-git-env`             | Manage GitHub environment variables and secrets from a JSON config — validates, confirms, and applies via `gh`.          |
| `/repo-deploy`              | Trigger GitHub Actions workflows via `workflow_dispatch`, then watch each run and report its result. Resolves shortnames (app, api, mcp, infra, all), gated by confirmation. `/repo-deploy qa` or `prod` releases the app: deploys only the parts changed since their last deploy there, infra first, stops on destroy; no question on qa, one on prod. Holds a QA/prod deploy until a project's declared schema script has been run. |
| `/repo-security-scan`       | Scan a repo for secrets, injection vulnerabilities, and exposure risks via three parallel scanner agents. Read-only report. |
| `/project-upgrade-npm-safe` | Upgrade a JS/TS project's npm dependencies to the latest stable with controlled risk — optionally align Node to Active LTS, bump safe minors and low-risk tooling majors, verify with the project's gates. Never commits. |
| `/project-upgrade-nuget`    | Upgrade a .NET API's NuGet packages to their latest versions and verify with build + tests, holding back majors known-incompatible with the current framework. |

### Dev machine & context

| Skill                  | Purpose                                                                                                              |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `/devbox-scan-secrets` | Audit the local dev machine for exposed secrets — writes a CSV report to `.claude/secret-audit-<date>.csv`.         |
| `/devbox-set-context`  | Manage the user-level `contexts.json` manifest describing your GitHub/Azure accounts.                               |
| `/devbox-skill-outcomes` | Record how skill runs ended on this machine into `<machine>.skill-outcomes.json` (weekly or monthly), or report across machines' files in chat. Publishes nothing. |
| `/az-query`            | Read-only Azure lookups (app registrations, groups, Key Vault, resources) using natural language.                  |

### Explanation

| Skill               | Purpose                                                                                                                  |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `/explain`          | Explain something on the project's throwaway `scratchpad-<project>` page — What, Why, How, one worked example.            |

### Meta

| Skill               | Purpose                                                                                                  |
| ------------------- | -------------------------------------------------------------------------------------------------------- |
| `/session-to-skill` | Retroactively distil a completed piece of session work into a reusable `fix-` or `migrate-` skill.       |

---

## Agents

Agents are spawned by skills (and can be invoked directly). Grouped by role:

| Group                     | Agents                                                                       |
| ------------------------- | ---------------------------------------------------------------------------- |
| **Implementation pipeline** | `architect`, `developer`, `test-writer`, `reviewer-quality`, `reviewer-design`, `reviewer-perf` |
| **Investigation**         | `codebase-explorer`, `repo-archaeologist`, `project-locator`, `azure-investigator` |
| **Security scanners**     | `scanner-secrets`, `scanner-injection`, `scanner-exposure`, `scanner-devbox` |

---

## Updating the plugin

```powershell
claude plugin update is-it-magic@gbr-perso
```

---

## Local development

```powershell
claude --plugin-dir "C:/Workspace/Dev/Perso.Applications/is-it-magic/plugins/is-it-magic"
```
