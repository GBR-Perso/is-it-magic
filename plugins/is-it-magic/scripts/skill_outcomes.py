"""Record how skill runs ended from local session transcripts, and report across machines."""

import argparse
import hashlib
import json
import re
import socket
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path, PureWindowsPath

SCHEMA_VERSION = 1
OUTCOMES_SUFFIX = ".skill-outcomes.json"
DEFAULT_OUT_DIR = Path.home() / ".claude" / "skill-outcomes"
DEFAULT_PROJECTS_DIR = Path.home() / ".claude" / "projects"
REMEMBERED_DIR_FILE = Path.home() / ".claude" / "skill-outcomes-dir.txt"
SUBAGENTS_DIR = "subagents"
SKIPPED_LINE_PREFIX = '{"type":"api-request'
WINDOWS_LONG_PATH_PREFIX = "\\\\?\\"
EXCERPT_LEN = 200
MAX_FOLLOWUPS = 5
ID_LEN = 12
RECOMMENDED_MARK = "(Recommended)"
CLEAR_COMMAND = "clear"
SKILL_TOOL = "Skill"
ASK_TOOL = "AskUserQuestion"
BASH_TOOL = "Bash"
WORK_TOOLS = ("Edit", "Write", "NotebookEdit")
EDITED_ATTACHMENT = "edited_text_file"
HISTORY_EXPIRED = "history-expired"
KEY_SEPARATOR = "|"
COMMIT_RE = re.compile(r"\bgit\s+(-C\s+\S+\s+)?commit(?![-\w])")
COMMAND_NAME_RE = re.compile(r"<command-name>/?([^<\s]+)</command-name>")
COMMAND_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)
INJECTED_TEXT_RE = re.compile(r"\s*<(command-|local-command)")
HOSTNAME_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]")

FORMALITY_MIN_OCCURRENCES = 20
FORMALITY_RATE_PCT = 95
MIN_RUNS_PER_MONTH = 2
INVESTIGATE_MIN_RUNS = 5
INVESTIGATE_CORRECTED_PCT = 30
TOP_REASONS = 3


class RunClass:
    UNAIDED = "unaided"
    CORRECTED = "corrected"
    ABANDONED = "abandoned"


class Reason:
    CHANGED = "changed"
    EDITED = "edited"
    REDONE = "redone"
    PROPOSAL_DECLINED = "proposal_declined"


class Kind:
    PROPOSAL = "proposal"
    ROUTINE = "routine"


class Outcome:
    RECOMMENDED = "recommended"
    OTHER = "other"
    CANCELLED = "cancelled"
    UNCLASSIFIABLE = "unclassifiable"


class Verdict:
    CHANGE = "change"
    NEW = "new"
    REDO = "redo"
    CONTINUE = "continue"
    UNSURE = "unsure"
    FOLLOWUP = (CHANGE, NEW)
    RERUN = (REDO, CONTINUE, UNSURE)


class Action:
    REMOVE_OR_MERGE = "remove_or_merge"
    DROP_QUESTION = "drop_question"
    INVESTIGATE = "investigate"


FILE_KEYS = {"schema", "machine", "recorded_on", "period", "history_from", "gaps", "runs", "questions"}
RUN_KEYS = {"id", "skill", "repo", "date", "class", "reasons", "unsure", "closed", "judged"}
QUESTION_KEYS = {"id", "run", "skill", "header", "kind", "outcome", "answer"}
GAP_KEYS = {"from", "to", "reason"}
PERIOD_KEYS = {"from", "to"}


@dataclass
class Rec:
    kind: str
    ts: datetime
    uuid: str
    cwd: str
    attr: str
    human: bool = False
    command: str = ""
    args: str = ""
    text: str = ""
    tools: list = field(default_factory=list)
    results: dict = field(default_factory=dict)


@dataclass
class Session:
    path: Path
    recs: list
    repo: str
    results: dict
    runs: list = field(default_factory=list)


@dataclass
class Run:
    id: str
    skill: str
    repo: str
    start: datetime
    args: str
    session: Session
    first: int
    last: int = 0
    ended_by_end: bool = False

    @property
    def date(self) -> str:
        return day(self.start)


@dataclass
class Eval:
    run: Run
    has_work: bool
    committed: bool
    closed: bool
    edited: bool
    followups: list
    rerun: "Run | None"
    questions: list


@dataclass
class Context:
    sessions: list
    commits: dict
    runs: list
    next_run: dict
    history_from: "str | None"


def short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:ID_LEN]


def parse_ts(stamp: str) -> datetime:
    parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def day(stamp: datetime) -> str:
    return stamp.astimezone(timezone.utc).date().isoformat()


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def excerpt(text: str) -> str:
    return " ".join(text.split())[:EXCERPT_LEN]


def repo_name(cwd: str) -> str:
    return PureWindowsPath(cwd).name


def machine_name(hostname: str) -> str:
    return HOSTNAME_UNSAFE_RE.sub("_", hostname.lower())


def user_text(content) -> str:
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def tool_payload(name: str, data: dict):
    if name == SKILL_TOOL:
        return (str(data.get("skill", "")).lstrip("/"), str(data.get("args", "")))
    if name == ASK_TOOL:
        return [
            {
                "question": q.get("question", ""),
                "header": q.get("header", ""),
                "labels": [o.get("label", "") for o in q.get("options", [])],
            }
            for q in data.get("questions", [])
        ]
    if name == BASH_TOOL:
        return bool(COMMIT_RE.search(str(data.get("command", ""))))
    return None


def parse_user(rec: Rec, raw: dict) -> None:
    content = raw["message"]["content"] if isinstance(raw.get("message"), dict) else None
    rec.text = user_text(content)
    found = COMMAND_NAME_RE.search(rec.text)
    if found:
        rec.command = found.group(1)
        args = COMMAND_ARGS_RE.search(rec.text)
        rec.args = args.group(1) if args else ""
    answers = (raw.get("toolUseResult") or {}).get("answers") if isinstance(raw.get("toolUseResult"), dict) else None
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_result":
            rec.results[block.get("tool_use_id")] = (bool(block.get("is_error")), answers)
    origin = (raw.get("origin") or {}).get("kind")
    rec.human = origin == "human" and not rec.command and not rec.results and not INJECTED_TEXT_RE.match(rec.text)
    rec.text = excerpt(rec.text)


def parse_record(raw: dict) -> "Rec | None":
    rtype = raw.get("type")
    stamp = raw.get("timestamp")
    if rtype not in ("user", "assistant", "attachment") or not stamp:
        return None
    if rtype == "attachment":
        if (raw.get("attachment") or {}).get("type") != EDITED_ATTACHMENT:
            return None
        rtype = "edit"
    rec = Rec(rtype, parse_ts(stamp), raw.get("uuid", ""), raw.get("cwd", ""), raw.get("attributionSkill", ""))
    if rtype == "user":
        parse_user(rec, raw)
    elif rtype == "assistant":
        content = (raw.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                name = str(block.get("name", ""))
                rec.tools.append((block.get("id"), name, tool_payload(name, block.get("input") or {})))
    return rec


def openable(path: Path) -> Path:
    # Windows refuses a path over 260 characters unless it carries this prefix or long paths are enabled.
    if sys.platform != "win32" or str(path).startswith(WINDOWS_LONG_PATH_PREFIX):
        return path
    return Path(WINDOWS_LONG_PATH_PREFIX + str(path.absolute()))


def read_session(path: Path) -> list:
    recs = []
    with openable(path).open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.startswith(SKIPPED_LINE_PREFIX):
                continue
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            rec = parse_record(raw) if isinstance(raw, dict) else None
            if rec:
                recs.append(rec)
    recs.sort(key=lambda r: r.ts)
    return recs


def iter_records(projects_dir: Path):
    for path in sorted(projects_dir.rglob("*.jsonl")):
        if SUBAGENTS_DIR in path.parts:
            continue
        recs = read_session(path)
        if recs:
            yield path, recs


def qualify(name: str, attrs: set) -> str:
    if ":" in name:
        return name
    return next((a for a in sorted(attrs) if a.endswith(":" + name)), name)


def same_skill(left: str, right: str) -> bool:
    return left.split(":")[-1] == right.split(":")[-1]


def find_runs(session: Session) -> list:
    attrs = {r.attr for r in session.recs if r.attr}
    runs, current, human_seen = [], None, False

    def end(index: int, by_end: bool) -> None:
        nonlocal current
        if current:
            current.last, current.ended_by_end = index, by_end
            runs.append(current)
        current = None

    def start(rec: Rec, index: int, skill: str, args: str) -> None:
        nonlocal current, human_seen
        end(index - 1, False)
        run_id = short_hash(f"{session.path.stem}:{rec.uuid}")
        current = Run(run_id, skill, repo_name(rec.cwd) or session.repo, rec.ts, args, session, index)
        human_seen = False

    for i, rec in enumerate(session.recs):
        if rec.command:
            skill = qualify(rec.command, attrs)
            if rec.command == CLEAR_COMMAND:
                end(i - 1, False)
            elif skill in attrs:
                start(rec, i, skill, rec.args)
            continue
        human_seen = human_seen or (rec.human and current is not None)
        for _, name, payload in rec.tools:
            if name != SKILL_TOOL:
                continue
            skill = qualify(payload[0], attrs)
            if not (current and not human_seen and same_skill(current.skill, skill)):
                start(rec, i, skill, payload[1])
    end(len(session.recs) - 1, True)
    return runs


def question_outcome(question: dict, is_error: bool, answers) -> str:
    recommended = [label for label in question["labels"] if RECOMMENDED_MARK in label]
    if not recommended:
        return Outcome.UNCLASSIFIABLE
    if is_error:
        return Outcome.CANCELLED
    return Outcome.RECOMMENDED if (answers or {}).get(question["question"]) in recommended else Outcome.OTHER


def chosen_answer(question: dict, is_error: bool, answers):
    picked = None if is_error else (answers or {}).get(question["question"])
    return short_hash(picked.replace(RECOMMENDED_MARK, "").strip()) if picked else None


def extract_questions(run: Run) -> list:
    found = []
    for rec in run.session.recs[run.first : run.last + 1]:
        for tool_id, name, payload in rec.tools:
            result = run.session.results.get(tool_id)
            if name != ASK_TOOL or result is None:
                continue
            for index, question in enumerate(payload):
                row = {
                    "id": short_hash(f"{tool_id}:{index}"),
                    "run": run.id,
                    "skill": run.skill,
                    "header": question["header"],
                    "outcome": question_outcome(question, *result),
                    "answer": chosen_answer(question, *result),
                }
                found.append((row, question))
    return found


def find_commits(sessions: list) -> dict:
    commits = defaultdict(list)
    for session in sessions:
        for rec in session.recs:
            for tool_id, name, payload in rec.tools:
                if name == BASH_TOOL and payload and session.results.get(tool_id, (True,))[0] is False:
                    commits[repo_name(rec.cwd) or session.repo].append(rec.ts)
    return {repo: sorted(stamps) for repo, stamps in commits.items()}


def first_commit(stamps: list, after: datetime):
    return next((s for s in stamps if s >= after), None)


def window(run: Run, own: list, commit, has_work: bool, sessions: list) -> list:
    recs = [r for r in own if commit is None or r.ts <= commit]
    if not (has_work and run.ended_by_end) or (commit is not None and commit <= own[-1].ts):
        return recs
    later = [s for s in sessions if s is not run.session and s.repo == run.repo and s.recs[0].ts > run.start]
    for session in sorted(later, key=lambda s: s.recs[0].ts):
        starts = {r.first for r in session.runs}
        for index, rec in enumerate(session.recs):
            if index in starts or (commit is not None and rec.ts > commit):
                return recs
            recs.append(rec)
    return recs


def evaluate(run: Run, ctx: Context) -> Eval:
    own = run.session.recs[run.first : run.last + 1]
    commit = first_commit(ctx.commits.get(run.repo, []), run.start)
    has_work = (commit is not None and commit <= own[-1].ts) or any(
        name in WORK_TOOLS for rec in own for _, name, _ in rec.tools
    )
    recs = window(run, own, commit, has_work, ctx.sessions)
    followups = [(short_hash(r.uuid or r.ts.isoformat()), r.text) for r in recs if r.human and r.text]
    later = ctx.next_run.get(run.id)
    rerun = later if has_work and later and (commit is None or later.start < commit) else None
    closed = commit is not None if has_work else run.date < today()
    return Eval(
        run, has_work, commit is not None, closed, any(r.kind == "edit" for r in recs),
        followups, rerun, extract_questions(run),
    )


def build_context(projects_dir: Path) -> Context:
    sessions = []
    for path, recs in iter_records(projects_dir):
        first_cwd = next((r.cwd for r in recs if r.cwd), "")
        results = {tid: res for rec in recs for tid, res in rec.results.items()}
        sessions.append(Session(path, recs, repo_name(first_cwd), results))
    runs = []
    for session in sessions:
        session.runs = find_runs(session)
        runs.extend(session.runs)
    runs.sort(key=lambda r: r.start)
    groups, next_run = {}, {}
    for run in runs:
        previous = groups.get((run.skill, run.repo))
        if previous:
            next_run[previous.id] = run
        groups[(run.skill, run.repo)] = run
    stamps = [s.recs[0].ts for s in sessions]
    history_from = day(min(stamps)) if stamps else None
    return Context(sessions, find_commits(sessions), runs, next_run, history_from)


def load_outcomes(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def candidate_evals(ctx: Context, prev: dict, from_date, to_date: str) -> list:
    chosen = []
    for run in ctx.runs:
        old = prev.get(run.id)
        in_range = (not from_date or run.date >= from_date) and run.date <= to_date
        if old and old["closed"] or not (old or in_range):
            continue
        chosen.append(evaluate(run, ctx))
    return chosen


def scan_command(args) -> dict:
    existing = load_outcomes(outcomes_path(args))
    prev = {r["id"]: r for r in existing.get("runs", [])}
    known = {(q["skill"], q["header"]) for q in existing.get("questions", [])}
    runs, kinds = [], {}
    ctx = build_context(Path(args.projects_dir))
    from_date = args.from_date or default_from(existing)
    for ev in candidate_evals(ctx, prev, from_date, args.to or today()):
        judged = (prev.get(ev.run.id) or {}).get("judged", {})
        followups = [{"fid": f, "excerpt": e} for f, e in ev.followups if f not in judged][:MAX_FOLLOWUPS]
        rerun = ev.rerun if ev.rerun and ev.run.id not in judged else None
        if followups or rerun:
            runs.append({
                "run": ev.run.id, "skill": ev.run.skill, "repo": ev.run.repo, "followups": followups,
                "rerun": rerun and {
                    "later_run": rerun.id, "excerpt": excerpt(rerun.args),
                    "gap_days": (rerun.start.date() - ev.run.start.date()).days,
                },
            })
        for row, question in ev.questions:
            key = row["skill"] + KEY_SEPARATOR + row["header"]
            if (row["skill"], row["header"]) not in known:
                kinds[key] = {
                    "key": key, "question_excerpt": excerpt(question["question"]), "options": question["labels"],
                }
    return {"runs": runs, "kinds": list(kinds.values())}


def outcomes_path(args) -> Path:
    return Path(args.out_dir) / (machine_name(socket.gethostname()) + OUTCOMES_SUFFIX)


def default_from(existing: dict):
    return (existing.get("period") or {}).get("to")


def parse_verdicts(text: str) -> dict:
    raw = json.loads(text) if text.strip() else {}

    def valid(section: str, allowed: tuple) -> dict:
        return {k: v for k, v in (raw.get(section) or {}).items() if v in allowed}

    return {
        "followups": valid("followups", Verdict.FOLLOWUP),
        "reruns": valid("reruns", Verdict.RERUN),
        "kinds": valid("kinds", (Kind.PROPOSAL, Kind.ROUTINE)),
    }


def classify(ev: Eval, reasons: set) -> str:
    if reasons:
        return RunClass.CORRECTED
    return RunClass.ABANDONED if ev.has_work and not ev.committed else RunClass.UNAIDED


def run_row(ev: Eval, old, verdicts: dict, questions: dict) -> dict:
    judged = dict((old or {}).get("judged", {}))
    for fid, _ in ev.followups:
        if fid in verdicts["followups"]:
            judged[fid] = verdicts["followups"][fid]
    if ev.rerun and ev.run.id in verdicts["reruns"]:
        judged[ev.run.id] = verdicts["reruns"][ev.run.id]
    reasons = set((old or {}).get("reasons", []))
    if any(judged.get(fid) == Verdict.CHANGE for fid, _ in ev.followups):
        reasons.add(Reason.CHANGED)
    if ev.edited:
        reasons.add(Reason.EDITED)
    if ev.rerun and judged.get(ev.run.id) == Verdict.REDO:
        reasons.add(Reason.REDONE)
    declined = (q for q in questions.values() if q["run"] == ev.run.id and q["kind"] == Kind.PROPOSAL)
    if any(q["outcome"] == Outcome.OTHER for q in declined):
        reasons.add(Reason.PROPOSAL_DECLINED)
    row = {
        "id": ev.run.id, "skill": ev.run.skill, "repo": ev.run.repo, "date": ev.run.date,
        "class": classify(ev, reasons), "reasons": sorted(reasons),
        "unsure": bool(ev.rerun) and judged.get(ev.run.id) not in (Verdict.REDO, Verdict.CONTINUE),
        "closed": ev.closed,
    }
    if not ev.closed:
        row["judged"] = judged
    return row


def merge_file(existing: dict, ctx: Context, verdicts: dict, from_date, to_date: str, machine: str) -> tuple:
    prev = {r["id"]: r for r in existing.get("runs", [])}
    questions = {q["id"]: q for q in existing.get("questions", [])}
    kinds = {(q["skill"], q["header"]): q["kind"] for q in questions.values()}
    runs, new_runs, updated = dict(prev), 0, 0
    for ev in candidate_evals(ctx, prev, from_date, to_date):
        for row, _ in ev.questions:
            key = row["skill"] + KEY_SEPARATOR + row["header"]
            row["kind"] = verdicts["kinds"].get(key) or kinds.get((row["skill"], row["header"]), Kind.ROUTINE)
            questions[row["id"]] = row
        row = run_row(ev, prev.get(ev.run.id), verdicts, questions)
        new_runs += ev.run.id not in prev
        updated += ev.run.id in prev and prev[ev.run.id] != row
        runs[ev.run.id] = row
    for run in ctx.runs:
        for row, _ in extract_questions(run):
            old = questions.get(row["id"])
            if old and "answer" not in old:
                old["answer"] = row["answer"]
    history_from = ctx.history_from or existing.get("history_from")
    requested = from_date or None
    starts = (requested or history_from, (existing.get("period") or {}).get("from"))
    period_from = min([d for d in starts if d] or [to_date])
    period = {"from": period_from, "to": max(to_date, default_from(existing) or to_date)}
    gaps, warnings = list(existing.get("gaps", [])), []
    if requested and history_from and requested < history_from:
        warnings.append(f"history starts {history_from}; requested from {requested} not available")
        gap = {"from": requested, "to": history_from, "reason": HISTORY_EXPIRED}
        if not any(g["from"] <= requested and g["to"] >= history_from for g in gaps):
            gaps.append(gap)
    data = {
        "schema": SCHEMA_VERSION, "machine": machine, "recorded_on": today(), "period": period,
        "history_from": history_from, "gaps": gaps,
        "runs": sorted(runs.values(), key=lambda r: (r["date"], r["id"])),
        "questions": sorted(questions.values(), key=lambda q: q["id"]),
    }
    return data, {"new_runs": new_runs, "updated_runs": updated, "warnings": warnings}


def assert_allowed_keys(data: dict) -> None:
    assert set(data) <= FILE_KEYS, "unexpected top-level key"
    assert set(data["period"]) <= PERIOD_KEYS
    assert all(set(g) <= GAP_KEYS for g in data["gaps"])
    assert all(set(r) <= RUN_KEYS for r in data["runs"])
    assert all(set(q) <= QUESTION_KEYS for q in data["questions"])


def record_command(args) -> dict:
    path = outcomes_path(args)
    existing = load_outcomes(path)
    verdicts = parse_verdicts("" if sys.stdin.isatty() else sys.stdin.read())
    from_date = args.from_date or default_from(existing)
    data, summary = merge_file(
        existing, build_context(Path(args.projects_dir)), verdicts, from_date, args.to or today(),
        machine_name(socket.gethostname()),
    )
    assert_allowed_keys(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return {
        "file": str(path), "period": data["period"], **summary,
        "class_counts": dict(Counter(r["class"] for r in data["runs"])),
        "unsure": sum(r["unsure"] for r in data["runs"]),
    }


def pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def months_spanned(periods: list) -> int:
    low, high = min(p["from"] for p in periods), max(p["to"] for p in periods)
    return max(1, (int(high[:4]) - int(low[:4])) * 12 + int(high[5:7]) - int(low[5:7]) + 1)


def iso_week(day: str) -> str:
    year, week, _ = date.fromisoformat(day).isocalendar()
    return f"{year}-W{week:02d}"


def week_stats(runs: list) -> list:
    by_week = defaultdict(list)
    for r in runs:
        by_week[iso_week(r["date"])].append(r)
    rows = []
    for week, rs in sorted(by_week.items()):
        classes = Counter(r["class"] for r in rs)
        rows.append({
            "week": week,
            "runs": len(rs),
            "pct_unaided": pct(classes[RunClass.UNAIDED], len(rs)),
            "pct_corrected": pct(classes[RunClass.CORRECTED], len(rs)),
            "pct_abandoned": pct(classes[RunClass.ABANDONED], len(rs)),
        })
    return rows


def skill_stats(runs: list, months: int) -> dict:
    total = len(runs)
    classes = Counter(r["class"] for r in runs)
    reasons = Counter(x for r in runs for x in r["reasons"])
    return {
        "runs": total,
        "runs_by_month": dict(sorted(Counter(r["date"][:7] for r in runs).items())),
        "runs_by_week": dict(sorted(Counter(iso_week(r["date"]) for r in runs).items())),
        "runs_per_month": round(total / months, 2),
        "pct_unaided": pct(classes[RunClass.UNAIDED], total),
        "pct_corrected": pct(classes[RunClass.CORRECTED], total),
        "pct_abandoned": pct(classes[RunClass.ABANDONED], total),
        "top_reasons": [
            {"reason": k, "count": n, "pct": pct(n, classes[RunClass.CORRECTED])}
            for k, n in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_REASONS]
        ],
        "unsure": sum(r["unsure"] for r in runs),
        "corrected": classes[RunClass.CORRECTED],
    }


def question_stats(rows: list) -> dict:
    outcomes = Counter(q["outcome"] for q in rows)
    classified = len(rows) - outcomes[Outcome.UNCLASSIFIABLE]
    recommended = outcomes[Outcome.RECOMMENDED]
    answers = Counter(q["answer"] for q in rows if q.get("answer"))
    answered = sum(answers.values())
    top_count = answers.most_common(1)[0][1] if answers else 0
    flagged = answered >= FORMALITY_MIN_OCCURRENCES and top_count * 100 > FORMALITY_RATE_PCT * answered
    return {
        "occurrences": len(rows),
        "classifiable": classified > 0,
        "pct_recommended": pct(recommended, classified) if classified else None,
        "answered": answered,
        "pct_top_answer": pct(top_count, answered) if answered else None,
        "formality": flagged,
    }


def propose(skills: dict, questions: list) -> list:
    proposals = []
    for skill, stats in sorted(skills.items()):
        if stats["runs_per_month"] < MIN_RUNS_PER_MONTH:
            proposals.append(
                {"action": Action.REMOVE_OR_MERGE, "skill": skill, "runs_per_month": stats["runs_per_month"]}
            )
        often = stats["corrected"] * 100 >= INVESTIGATE_CORRECTED_PCT * stats["runs"]
        if stats["runs"] >= INVESTIGATE_MIN_RUNS and often:
            top = stats["top_reasons"][0]["reason"] if stats["top_reasons"] else None
            proposals.append({
                "action": Action.INVESTIGATE, "skill": skill, "pct_corrected": stats["pct_corrected"],
                "top_reason": top,
            })
    for q in questions:
        if q["formality"]:
            proposals.append({
                "action": Action.DROP_QUESTION, "skill": q["skill"], "header": q["header"],
                "pct_top_answer": q["pct_top_answer"],
            })
    return proposals


def report_command(args) -> dict:
    files = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(args.dir).glob("*" + OUTCOMES_SUFFIX))]
    runs = [r for f in files for r in f["runs"]]
    months = months_spanned([f["period"] for f in files]) if files else 1
    by_skill, by_question = defaultdict(list), defaultdict(list)
    for r in runs:
        by_skill[r["skill"]].append(r)
    for q in (q for f in files for q in f["questions"]):
        by_question[(q["skill"], q["header"])].append(q)
    skills = {s: skill_stats(rs, months) for s, rs in by_skill.items()}
    questions = [{"skill": s, "header": h, **question_stats(rows)} for (s, h), rows in sorted(by_question.items())]
    return {
        "months": months,
        "weeks": week_stats(runs),
        "skills": skills,
        "questions": questions,
        "machines": [
            {"machine": f["machine"], "recorded_on": f["recorded_on"], "period": f["period"], "gaps": f["gaps"]}
            for f in files
        ],
        "proposals": propose(skills, questions),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("scan", "record"):
        sub = commands.add_parser(name)
        sub.add_argument("--projects-dir", default=str(DEFAULT_PROJECTS_DIR))
        sub.add_argument("--out-dir")
        sub.add_argument("--from", dest="from_date")
        sub.add_argument("--to")
    commands.add_parser("report").add_argument("--dir")
    return parser


def resolve_out_dir(given: str | None) -> str:
    if given:
        return given
    if REMEMBERED_DIR_FILE.exists():
        return REMEMBERED_DIR_FILE.read_text(encoding="utf-8").strip()
    return str(DEFAULT_OUT_DIR)


def main(argv=None) -> None:
    args = build_parser().parse_args(argv)
    handler = {"scan": scan_command, "record": record_command, "report": report_command}[args.command]
    if args.command == "report":
        args.dir = resolve_out_dir(args.dir)
        result = handler(args)
    else:
        given = args.out_dir
        args.out_dir = resolve_out_dir(given)
        result = handler(args)
        if args.command == "record" and given:
            REMEMBERED_DIR_FILE.parent.mkdir(parents=True, exist_ok=True)
            REMEMBERED_DIR_FILE.write_text(given + "\n", encoding="utf-8")
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
