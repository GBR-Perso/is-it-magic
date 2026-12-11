---
name: devbox-skill-outcomes
description: "Record how skill runs ended on this machine (weekly or monthly), or report across the machines' record files. Writes only this machine's .skill-outcomes.json file into a folder; nothing is published."
disable-model-invocation: true
---

## Important rules

Read and follow all rules in `${CLAUDE_PLUGIN_ROOT}/skills/shared/_ux-rules.md`.

## Guardrails

- Never write conversation text, excerpts or question wording to any file. Excerpts exist only in the scan output you judge.
- Never write outside the out-dir, except the script's own note of the out-dir. The write needs no confirmation.
- Never publish or copy the file anywhere; the user moves it themselves.
- Never add a question or step to any other skill.

## Arguments

```
/devbox-skill-outcomes [record] [out-dir] [from] [to]
/devbox-skill-outcomes report [dir]
```

No argument means `record`. `from` and `to` are `YYYY-MM-DD`.

A `record` given an `out-dir` remembers it on this machine; a later run without one, `report` included, uses it. With none ever given, the default is `~/.claude/skill-outcomes/`. The scan starts where the record file in that folder ends.

## Running the script

Use `python -I "${CLAUDE_PLUGIN_ROOT}/scripts/skill_outcomes.py" <command> …`. Prefer `python`; if it is missing, try `py -3`, then `python3`.

---

### record

#### Step 1 — Scan

Run `scan` with `--out-dir`, `--from` and `--to` when given; leave out what was not given. It writes nothing and prints JSON: `runs[]` (each with `followups[]` and an optional `rerun`) and `kinds[]`.

#### Step 2 — Judge

Read the scan in slices: pipe `scan` into `python -I -c` and print one slice per call. Call `sys.stdout.reconfigure(encoding="utf-8")` first, as the Windows console cannot print every character. Never redirect the scan to a file.

Judge every candidate:

| Candidate | Verdict | Rule |
|---|---|---|
| followup `fid` | `change` | The user asked Claude to alter what the skill produced |
| | `new` | Anything else (new work, a question, a comment) |
| rerun (keyed by the run id) | `redo` | The later run redoes or fixes the earlier run's work |
| | `continue` | Next phase or next part of the same job |
| | `unsure` | Cannot tell |
| kind `key` | `proposal` | The question judges the skill's output: version bump, ticket draft, deletion, plan verdict |
| | `routine` | Push, mode, which workflows; also when ambiguous |

#### Step 3 — Record

Run `record` with the same options, piping on stdin:

```json
{"followups": {"<fid>": "change|new"}, "reruns": {"<run id>": "redo|continue|unsure"}, "kinds": {"<key>": "proposal|routine"}}
```

#### Step 4 — Print the result

From the `record` summary print: file path, period, runs per class as a small table, unsure count, and any warnings. When the file is in `~/.claude/skill-outcomes/`, end with: `To share it, move it into your shared folder yourself, then run once with that folder as out-dir; later runs use it.`

---

### report

Run `report`, with `--dir` when given, and present, as tables:

- per ISO week: runs, % unaided, % corrected, % abandoned — the weekly check;
- per skill: runs per month and per week, % unaided, % corrected with top reasons, % abandoned, unsure count;
- per question: occurrences, % recommended, % most common answer, formality flag (the same answer picked over 95 % of at least 20 answered asks; a question with no "(Recommended)" option shows "not classifiable" for % recommended);
- per machine: latest record date, period, gaps — so a stale machine is visible;
- proposed actions.

Say that nothing was published.
