---
name: devbox-skill-audit
description: "Map every skill and plugin loaded on this machine to where it comes from (org catalogue, org library, Anthropic, own uploads, local files) and how it got there (pushed by the organisation or chosen), merge /skill-doctor usage from one or more machines, flag never-used skills, duplicates and cut descriptions, write the map as markdown and say what to turn off and where. Removes a duplicate install only after confirmation."
disable-model-invocation: true
---

## Important rules

Read and follow all rules in `${CLAUDE_PLUGIN_ROOT}/skills/shared/_ux-rules.md`.

## Guardrails

- Read-only, except `claude plugin uninstall`, `claude plugin disable` and `skillOverrides` changes the user confirmed.
- Never delete a synced plugin's local copy. The next sync downloads it again.

## Running the script

`python -I "${CLAUDE_PLUGIN_ROOT}/scripts/skill_audit.py" <command>`. Prefer `python`; if it is missing, try `py -3`, then `python3`.

- `sources`: JSON of every plugin's origin (`claude.ai sync` or `installed`), marketplace, `kind`, `install` (`auto_install` = pushed by the organisation, `available` = chosen), names present twice, and local skills (`user`, `project`).
- `usage`: JSON of each skill's uses and last-used day from this machine's session logs, and for skills Claude fired itself, the user prompts just before (`model_fired_after`).

## Steps

1. **Usage.** Ask the user to run `/skill-doctor` and paste the Stats table, plus the same table from each other machine they use. Label them M1, M2…. Each row gives the listing cost (`Context`), 7-day tokens, uses and last-used date.

2. **Sources.** Run `sources` and `claude plugin list`. In the list, a line `"<x>@synced" from claude.ai not loaded — "<x>@<marketplace>" … takes precedence` is a hand install hiding the synced copy.

3. **Log check.** Run `usage`. Read `model_fired_after` for skills that fire on their own: a prompt that plainly asked for something else is a misfire worth naming.

4. **Write the map** to the scratchpad as `skill-map.md`, dated. One section per source, each a table `Plugin | Install | Skill | M1 | M2…`:
   1. the user's own org catalogue(s) (`kind: org_marketplace`), one section each;
   2. the organisation library (`org_library`);
   3. Anthropic (`anthropic-skills`, `anthropic_catalog`, `claude-plugins-official`);
   4. own uploads (`account_uploads`);
   5. local files (`~/.claude/skills`, the project's `.claude/skills`).

   Mark `auto` (pushed by the organisation) against `opt-in`. Collapse a plugin whose skills are all unused into one row. Once the user starts deciding, add a `State` column (keep, removed on M1, to remove on M2, to delete on claude.ai) and keep it current.

5. **Report**, in the reply, as one table of sources (who controls it, plugins, used or not), then the findings:
   - **Never used on any machine**, by plugin.
   - **Duplicates**: the same plugin installed by hand and synced, or the same skill in two plugins (e.g. `skill-creator` as a plugin and inside `anthropic-skills`).
   - **Superseded skills**: a skill whose job another skill now does, wholly or for some repos. Example: `repo-commit` writes EF Core SQL scripts in repos with `.claude/commit-and-deploy.json`, so `repo-ef-sql` is needed only where that file is missing. Read both skills; name where the older one is still needed.
   - **Misleading names**: a name that does not say what the skill acts on or against (e.g. `gap-review` → `template-check`). Renaming is a major bump; keep the old words as trigger phrases in the description.
   - **Slash-only skills** cost nothing per turn (`Context` shows a dash). Removing one only clears clutter, so weigh it by use, not by cost.
   - **Merge candidates**: two skills acting on the same thing at the same moment, one rarely used on its own. Example: `linear-reply-draft` folded into `linear-ticket-sync` as a step offered when an email ticket closes, its trigger phrases moved into the survivor's description. When the absorbed skill also has standalone uses (e.g. `repo-protect` auditing existing repos), move its procedure to a `shared/` file and keep those uses as a mode of the survivor (`repo-scaffold protect`). Removing a skill is a major version bump.
   - **Cut descriptions**: never-used skills whose `Context` is far below the others (about 30 tokens) mean the skill listing is over its budget and Claude Code is shortening descriptions. Skills then fire less reliably. Fewer loaded plugins fixes it.
   - **Where to turn each off**: an installed plugin in `/plugin` → Installed; a synced plugin, `auto` included, on this machine with `claude plugin disable <plugin>@synced` (saved as `false` in `enabledPlugins`); a single synced skill with `"skillOverrides": { "<plugin>:<skill>": "off" }` in `~/.claude/settings.json`; an own upload (`account_uploads`) deleted on claude.ai under My Uploads, which removes it from every machine at the next sync; a local skill by deleting its folder.

6. **Duplicates.** Offer, in one `AskUserQuestion`, to remove each hand install that duplicates a synced plugin or an Anthropic skill: `claude plugin uninstall <plugin>@<marketplace>`. Keep the synced copy. Offer the same for never-used plugins the user installed (`origin: installed`). Then run `claude plugin list` and tell the user to run `/reload-plugins`.

7. **Other machines.** For anything to remove on another machine, give one prompt to paste there: the `claude plugin uninstall` lines, then `claude plugin list` to confirm.

8. **Categorise what stays.** Once the removals are done, rewrite the map with only the active skills, in three tables:
   - **Health, checks and reports**: meant to run on a schedule. Give what each checks and its rhythm (weekly, monthly, per repo).
   - **Workhorses**: used daily, sorted by uses.
   - **Utilities**: kept for occasional jobs, grouped by area (new repo, upgrades, releases, setup, lookups).

   End with the skills whose category is the user's call.

## Verification

- Every plugin in `claude plugin list` and every skill in the `/skill-doctor` tables appears once in the map.
- After removing a duplicate, `claude plugin list` shows the synced copy as loaded and no "takes precedence" line.
