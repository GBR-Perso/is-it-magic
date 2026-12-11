import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import skill_outcomes as so  # noqa: E402

SCRIPT = Path(so.__file__)
SENTINEL = "SENTINEL-SECRET-TEXT"
RECOMMENDED = "Go (Recommended)"
PROPOSAL_HEADER = "Proposal"
ROUTINE_HEADER = "Routine"


class Transcript:
    def __init__(self, repo: str, day: str = "2026-11-05", hour: int = 10) -> None:
        self.repo = repo
        self.clock = datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=timezone.utc)
        self.lines = []
        self.counter = 0

    def add(self, rtype: str, **fields) -> str:
        self.clock += timedelta(minutes=1)
        self.counter += 1
        uid = f"{self.repo}-{rtype}-{self.counter}-{self.clock.timestamp()}"
        self.lines.append({
            "type": rtype, "uuid": uid, "cwd": f"C:\\work\\{self.repo}",
            "timestamp": self.clock.isoformat().replace("+00:00", "Z"), **fields,
        })
        return uid

    def command(self, name: str, args: str = "") -> None:
        text = f"<command-name>/{name}</command-name><command-args>{args}</command-args>"
        self.add("user", message={"content": text}, origin={"kind": "human"})
        self.add("assistant", message={"content": []}, attributionSkill=name)

    def tool(self, name: str, data: dict | None = None, attr: str = "") -> str:
        tool_id = f"tool-{self.counter + 1}"
        block = {"type": "tool_use", "id": tool_id, "name": name, "input": data or {}}
        self.add("assistant", message={"content": [block]}, attributionSkill=attr)
        return tool_id

    def result(self, tool_id: str, error: bool = False, answers: dict | None = None) -> None:
        block = {"type": "tool_result", "tool_use_id": tool_id, "is_error": error}
        extra = {"answers": answers} if answers is not None else "User rejected tool use"
        self.add("user", message={"content": [block]}, toolUseResult=extra)

    def human(self, text: str) -> None:
        self.add("user", message={"content": text}, origin={"kind": "human"})

    def work(self) -> None:
        self.result(self.tool("Write"))

    def commit(self, ok: bool = True, command: str = "git commit -m x") -> None:
        self.result(self.tool("Bash", {"command": command}), error=not ok)

    def edit(self) -> None:
        self.add("attachment", attachment={"type": "edited_text_file"})

    def ask(self, header: str, answer: str = RECOMMENDED, error: bool = False, labels: list | None = None) -> None:
        question = f"{SENTINEL} {header}?"
        labels = labels or [RECOMMENDED, "Stop"]
        tool_id = self.tool("AskUserQuestion", {"questions": [
            {"question": question, "header": header, "options": [{"label": label} for label in labels]},
        ]})
        self.result(tool_id, error=error, answers=None if error else {question: answer})

    def save(self, root: Path, name: str) -> Path:
        path = root / "proj" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(line) for line in self.lines) + "\n", encoding="utf-8")
        return path


class TempCase(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.projects = Path(holder.name) / "projects"
        self.out = Path(holder.name) / "out"
        self.projects.mkdir()

    def context(self) -> so.Context:
        return so.build_context(self.projects)

    def args(self, from_date=None, to=None) -> Namespace:
        return Namespace(projects_dir=str(self.projects), out_dir=str(self.out), from_date=from_date, to=to)

    def scan(self, **kwargs) -> dict:
        return so.scan_command(self.args(**kwargs))

    def record(self, verdicts: dict | None = None, **kwargs) -> dict:
        with mock.patch("sys.stdin", io.StringIO(json.dumps(verdicts or {}))):
            return so.record_command(self.args(**kwargs))

    def data(self) -> dict:
        return json.loads(so.outcomes_path(self.args()).read_text(encoding="utf-8"))

    def rows(self) -> dict:
        return {r["skill"]: r for r in self.data()["runs"]}


class DetectionTests(TempCase):
    def test_run_detection(self) -> None:
        t = Transcript("app")
        t.command(so.CLEAR_COMMAND)
        t.command("p:one")
        t.tool("Skill", {"skill": "one"}, attr="p:one")
        t.human("next")
        t.tool("Skill", {"skill": "p:two"})
        t.command(so.CLEAR_COMMAND)
        t.human("ignored")
        t.save(self.projects, "s1")
        sub = Transcript("app")
        sub.command("p:sub")
        sub.save(self.projects / "proj" / "s1" / so.SUBAGENTS_DIR, "agent")
        self.assertEqual([r.skill for r in self.context().runs], ["p:one", "p:two"])

    @unittest.skipUnless(sys.platform == "win32", "Windows path limit")
    def test_session_path_over_windows_limit_is_read(self) -> None:
        t = Transcript("app")
        t.command("p:one")
        folder = self.projects / ("d" * (240 - len(str(self.projects))))
        folder.mkdir()
        session = so.openable(folder / ("s" * 30 + ".jsonl"))
        session.write_text("\n".join(json.dumps(line) for line in t.lines) + "\n", encoding="utf-8")
        self.addCleanup(session.unlink)
        self.assertEqual([r.skill for r in self.context().runs], ["p:one"])

    def test_same_skill_after_human_prompt_is_new_run(self) -> None:
        t = Transcript("app")
        t.command("p:one")
        t.human("again")
        t.tool("Skill", {"skill": "p:one"})
        t.save(self.projects, "s1")
        self.assertEqual(len(self.context().runs), 2)

    def test_question_outcomes(self) -> None:
        t = Transcript("app")
        t.command("p:ask")
        t.ask("A")
        t.ask("B", answer="Stop")
        t.ask("C", error=True)
        t.ask("D", labels=["Yes", "No"])
        t.save(self.projects, "s1")
        rows = [row for row, _ in so.extract_questions(self.context().runs[0])]
        self.assertEqual({row["header"]: row["outcome"] for row in rows}, {
            "A": so.Outcome.RECOMMENDED, "B": so.Outcome.OTHER,
            "C": so.Outcome.CANCELLED, "D": so.Outcome.UNCLASSIFIABLE,
        })
        answers = {row["header"]: row["answer"] for row in rows}
        self.assertEqual(answers, {"A": so.short_hash("Go"), "B": so.short_hash("Stop"), "C": None, "D": so.short_hash("Go")})

    def test_commit_detection(self) -> None:
        t = Transcript("app")
        t.commit()
        t.commit(command="git commit-tree abc")
        t.commit(ok=False)
        t.commit(command="git -C some/dir commit -m y")
        t.save(self.projects, "s1")
        self.assertEqual(len(self.context().commits["app"]), 2)

    def test_window_extends_into_later_session_until_commit(self) -> None:
        first = Transcript("app")
        first.command("p:build")
        first.work()
        first.save(self.projects, "s1")
        second = Transcript("app", day="2026-11-06")
        second.human("tweak it")
        second.commit()
        second.human("after commit")
        second.save(self.projects, "s2")
        ctx = self.context()
        ev = so.evaluate(ctx.runs[0], ctx)
        self.assertEqual([text for _, text in ev.followups], ["tweak it"])
        self.assertTrue(ev.closed)

    def test_window_stops_at_next_run_in_later_session(self) -> None:
        first = Transcript("app")
        first.command("p:build")
        first.work()
        first.save(self.projects, "s1")
        second = Transcript("app", day="2026-11-06")
        second.command("p:other")
        second.human("belongs to other")
        second.save(self.projects, "s2")
        ctx = self.context()
        self.assertEqual(so.evaluate(ctx.runs[0], ctx).followups, [])

    def test_hostname_is_sanitised(self) -> None:
        self.assertEqual(so.machine_name("My Host!.Local"), "my_host_.local")


def build_matrix(root: Path) -> None:
    def session(repo: str, name: str, skill: str) -> Transcript:
        t = Transcript(repo)
        t.command(skill)
        return t

    t = session("r1", "unaided", "p:unaided")
    t.work()
    t.commit()
    t.save(root, "r1")
    t = session("r2", "abandoned", "p:abandoned")
    t.work()
    t.save(root, "r2")
    t = session("r3", "change", "p:change")
    t.work()
    t.human(f"{SENTINEL} change the output")
    t.commit()
    t.save(root, "r3")
    t = session("r4", "edited", "p:edited")
    t.work()
    t.edit()
    t.commit()
    t.save(root, "r4")
    for repo, skill in (("r5", "p:redo"), ("r6", "p:continue"), ("r7", "p:unsure")):
        t = session(repo, "x", skill)
        t.work()
        t.command(skill)
        t.work()
        t.commit()
        t.save(root, repo)
    t = session("r8", "declined", "p:declined")
    t.ask(PROPOSAL_HEADER, answer="Stop")
    t.ask(ROUTINE_HEADER, answer="Stop")
    t.save(root, "r8")
    t = session("r9", "readonly", "p:readonly")
    t.human("show me")
    t.save(root, "r9")


class ClassificationTests(TempCase):
    def verdicts_from_scan(self) -> dict:
        scanned = self.scan()
        followups, reruns = {}, {}
        for run in scanned["runs"]:
            for f in run["followups"]:
                followups[f["fid"]] = so.Verdict.CHANGE if "change" in f["excerpt"] else so.Verdict.NEW
            if run["rerun"]:
                reruns[run["run"]] = {"p:redo": so.Verdict.REDO, "p:continue": so.Verdict.CONTINUE}.get(
                    run["skill"], so.Verdict.UNSURE)
        kinds = {
            k["key"]: so.Kind.PROPOSAL if PROPOSAL_HEADER in k["key"] else so.Kind.ROUTINE for k in scanned["kinds"]
        }
        return {"followups": followups, "reruns": reruns, "kinds": kinds}

    def test_matrix_with_verdicts(self) -> None:
        build_matrix(self.projects)
        self.record(self.verdicts_from_scan())
        rows = {r["skill"]: r for r in self.data()["runs"] if r["id"] not in self.later_runs()}
        expected = {
            "p:unaided": (so.RunClass.UNAIDED, []),
            "p:abandoned": (so.RunClass.ABANDONED, []),
            "p:change": (so.RunClass.CORRECTED, [so.Reason.CHANGED]),
            "p:edited": (so.RunClass.CORRECTED, [so.Reason.EDITED]),
            "p:redo": (so.RunClass.CORRECTED, [so.Reason.REDONE]),
            "p:continue": (so.RunClass.UNAIDED, []),
            "p:unsure": (so.RunClass.UNAIDED, []),
            "p:declined": (so.RunClass.CORRECTED, [so.Reason.PROPOSAL_DECLINED]),
            "p:readonly": (so.RunClass.UNAIDED, []),
        }
        for skill, (cls, reasons) in expected.items():
            self.assertEqual((rows[skill]["class"], rows[skill]["reasons"]), (cls, reasons), skill)
        self.assertTrue(rows["p:unsure"]["unsure"])
        self.assertFalse(rows["p:continue"]["unsure"])
        self.assertTrue(rows["p:abandoned"]["judged"] is not None and not rows["p:abandoned"]["closed"])
        self.assertTrue(rows["p:unaided"]["closed"] and "judged" not in rows["p:unaided"])

    def later_runs(self) -> set:
        ctx = self.context()
        return {later.id for later in ctx.next_run.values()}

    def test_missing_verdicts_default(self) -> None:
        build_matrix(self.projects)
        self.record()
        rows = self.rows()
        self.assertEqual(rows["p:change"]["class"], so.RunClass.UNAIDED)
        self.assertEqual(rows["p:declined"]["class"], so.RunClass.UNAIDED)
        self.assertTrue(any(r["unsure"] for r in self.data()["runs"] if r["skill"] == "p:redo"))
        self.assertTrue(all(q["kind"] == so.Kind.ROUTINE for q in self.data()["questions"]))

    def test_declined_routine_does_not_count(self) -> None:
        build_matrix(self.projects)
        verdicts = self.verdicts_from_scan()
        verdicts["kinds"] = {k: so.Kind.ROUTINE for k in verdicts["kinds"]}
        self.record(verdicts)
        self.assertEqual(self.rows()["p:declined"]["reasons"], [])

    def test_privacy(self) -> None:
        build_matrix(self.projects)
        self.record(self.verdicts_from_scan())
        raw = so.outcomes_path(self.args()).read_bytes()
        self.assertNotIn(SENTINEL.encode(), raw)
        headers = {q["header"] for q in self.data()["questions"]}
        self.assertEqual(headers, {PROPOSAL_HEADER, ROUTINE_HEADER})
        self.assertNotIn(b'"Go"', raw)

    def test_answers_backfilled_on_recorded_questions(self) -> None:
        build_matrix(self.projects)
        self.record()
        path = so.outcomes_path(self.args())
        old = self.data()
        for q in old["questions"]:
            del q["answer"]
        path.write_text(json.dumps(old), encoding="utf-8")
        self.record()
        self.assertTrue(all("answer" in q for q in self.data()["questions"]))

    def test_idempotent_and_open_runs_update(self) -> None:
        build_matrix(self.projects)
        verdicts = self.verdicts_from_scan()
        self.record(verdicts)
        first = self.data()
        self.record(verdicts)
        second = self.data()
        self.assertEqual({**first, "recorded_on": None}, {**second, "recorded_on": None})

        closed_before = next(r for r in first["runs"] if r["skill"] == "p:unaided")
        tampered = Transcript("r1")
        tampered.command("p:unaided")
        tampered.work()
        tampered.edit()
        tampered.commit()
        tampered.save(self.projects, "r1")
        abandoned = next(r for r in first["runs"] if r["skill"] == "p:abandoned")
        committed = Transcript("r2")
        committed.command("p:abandoned")
        committed.work()
        committed.commit()
        committed.save(self.projects, "r2")
        self.record(verdicts)
        third = self.data()
        self.assertEqual(len(third["runs"]), len(first["runs"]))
        self.assertIn(closed_before, third["runs"])
        updated = next(r for r in third["runs"] if r["id"] == abandoned["id"])
        self.assertEqual((updated["class"], updated["closed"]), (so.RunClass.UNAIDED, True))

    def test_period_and_gap_warnings(self) -> None:
        build_matrix(self.projects)
        first = self.record()
        self.assertEqual(first["warnings"], [])
        self.assertEqual(self.data()["period"]["from"], "2026-11-05")
        warned = self.record(from_date="2026-10-01")
        expected = "history starts 2026-11-05; requested from 2026-10-01 not available"
        self.assertEqual(warned["warnings"], [expected])
        self.record(from_date="2026-10-01")
        self.assertEqual(len(self.data()["gaps"]), 1)
        self.assertEqual(self.data()["period"]["from"], "2026-10-01")


def machine_file(machine: str, recorded_on: str, runs: list, questions: list, period: dict) -> dict:
    return {
        "schema": 1, "machine": machine, "recorded_on": recorded_on, "period": period,
        "history_from": period["from"], "gaps": [], "runs": runs, "questions": questions,
    }


def run_row(skill: str, cls: str = so.RunClass.UNAIDED, reasons: list | None = None, n: int = 0) -> dict:
    return {
        "id": f"{skill}-{cls}-{n}", "skill": skill, "repo": "r", "date": "2026-10-20", "class": cls,
        "reasons": reasons or [], "unsure": False, "closed": True,
    }


def question_rows(header: str, recommended: int, other: int = 0, unclassifiable: int = 0) -> list:
    picks = (
        [(so.Outcome.RECOMMENDED, "Go")] * recommended + [(so.Outcome.OTHER, "Stop")] * other
        + [(so.Outcome.UNCLASSIFIABLE, None)] * unclassifiable
    )
    return [
        {"id": f"{header}-{i}", "run": "x", "skill": "p:q", "header": header, "kind": so.Kind.ROUTINE,
         "outcome": o, "answer": a}
        for i, (o, a) in enumerate(picks)
    ]


class ReportTests(TempCase):
    TWO_MONTHS = {"from": "2026-10-15", "to": "2026-11-14"}

    def report(self, files: dict) -> dict:
        folder = Path(self.out)
        folder.mkdir(parents=True, exist_ok=True)
        for machine, content in files.items():
            (folder / (machine + so.OUTCOMES_SUFFIX)).write_text(json.dumps(content), encoding="utf-8")
        return so.report_command(Namespace(dir=str(folder)))

    def proposals(self, report: dict, action: str) -> list:
        return [p for p in report["proposals"] if p["action"] == action]

    def test_two_machines_aggregated_with_latest_record_date(self) -> None:
        a = machine_file("a", "2026-11-10", [run_row("p:s", n=i) for i in range(2)], [], self.TWO_MONTHS)
        b = machine_file("b", "2026-11-14", [run_row("p:s", n=i + 5) for i in range(2)], [], self.TWO_MONTHS)
        report = self.report({"a": a, "b": b})
        self.assertEqual(report["skills"]["p:s"]["runs"], 4)
        recorded = {m["machine"]: m["recorded_on"] for m in report["machines"]}
        self.assertEqual(recorded, {"a": "2026-11-10", "b": "2026-11-14"})

    def test_weekly_breakdown_uses_iso_weeks(self) -> None:
        runs = [
            {**run_row("p:s", n=0), "date": "2026-11-01"},
            {**run_row("p:s", so.RunClass.CORRECTED, ["changed"], n=1), "date": "2026-11-02"},
            {**run_row("p:t", n=2), "date": "2026-11-03"},
        ]
        report = self.report({"a": machine_file("a", "2026-11-14", runs, [], self.TWO_MONTHS)})
        weeks = {w["week"]: w for w in report["weeks"]}
        self.assertEqual(list(weeks), ["2026-W44", "2026-W45"])
        self.assertEqual(weeks["2026-W45"]["runs"], 2)
        self.assertEqual(weeks["2026-W45"]["pct_corrected"], 50.0)
        self.assertEqual(report["skills"]["p:s"]["runs_by_week"], {"2026-W44": 1, "2026-W45": 1})

    def test_formality_boundaries(self) -> None:
        cases = {
            "n19": question_rows("n19", 19),
            "n20": question_rows("n20", 20),
            "exact95": question_rows("exact95", 95, 5),
            "over95": question_rows("over95", 96, 4),
            "unclassifiable": question_rows("unclassifiable", 0, 0, 25),
        }
        rows = [row for rs in cases.values() for row in rs]
        report = self.report({"a": machine_file("a", "2026-11-14", [], rows, self.TWO_MONTHS)})
        flagged = {p["header"] for p in self.proposals(report, so.Action.DROP_QUESTION)}
        self.assertEqual(flagged, {"n20", "over95"})
        stats = {q["header"]: q for q in report["questions"]}
        self.assertFalse(stats["unclassifiable"]["classifiable"])
        self.assertEqual(stats["exact95"]["pct_recommended"], 95.0)

    def test_varying_answer_is_not_a_formality_even_when_always_recommended(self) -> None:
        rows = question_rows("Draft", 30)
        for row in rows[:12]:
            row["answer"] = "Implement"
        report = self.report({"a": machine_file("a", "2026-11-14", [], rows, self.TWO_MONTHS)})
        self.assertEqual(self.proposals(report, so.Action.DROP_QUESTION), [])
        stats = report["questions"][0]
        self.assertEqual((stats["pct_recommended"], stats["pct_top_answer"]), (100.0, 60.0))

    def test_same_answer_without_recommendation_is_a_formality(self) -> None:
        rows = question_rows("Push", 0, 0, 25)
        for row in rows:
            row["answer"] = "Push"
        report = self.report({"a": machine_file("a", "2026-11-14", [], rows, self.TWO_MONTHS)})
        self.assertEqual([p["header"] for p in self.proposals(report, so.Action.DROP_QUESTION)], ["Push"])

    def test_remove_or_merge_boundary(self) -> None:
        runs = [run_row("p:two", n=i) for i in range(4)] + [run_row("p:one", n=i) for i in range(3)]
        report = self.report({"a": machine_file("a", "2026-11-14", runs, [], self.TWO_MONTHS)})
        self.assertEqual([p["skill"] for p in self.proposals(report, so.Action.REMOVE_OR_MERGE)], ["p:one"])

    def test_investigate_names_top_reason(self) -> None:
        corrected = so.RunClass.CORRECTED
        runs = [
            run_row("p:bad", corrected, [so.Reason.EDITED], 1), run_row("p:bad", corrected, [so.Reason.EDITED], 2),
            run_row("p:bad", corrected, [so.Reason.CHANGED], 3), run_row("p:bad", n=4), run_row("p:bad", n=5),
            run_row("p:ok", corrected, [so.Reason.EDITED], 1), *[run_row("p:ok", n=i) for i in range(2, 7)],
        ]
        report = self.report({"a": machine_file("a", "2026-11-14", runs, [], self.TWO_MONTHS)})
        found = self.proposals(report, so.Action.INVESTIGATE)
        self.assertEqual([(p["skill"], p["top_reason"]) for p in found], [("p:bad", so.Reason.EDITED)])


class EndToEndTests(TempCase):
    def run_cli(self, *argv: str, stdin: str = "") -> dict:
        home = str(self.out.parent / "home")
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *argv], input=stdin, capture_output=True, text=True, check=True,
            env={**os.environ, "USERPROFILE": home, "HOME": home},
        )
        return json.loads(proc.stdout)

    def test_scan_record_report(self) -> None:
        build_matrix(self.projects)
        common = ["--projects-dir", str(self.projects), "--out-dir", str(self.out)]
        scanned = self.run_cli("scan", *common)
        self.assertTrue(scanned["runs"])
        self.assertFalse(self.out.exists())
        summary = self.run_cli("record", *common, stdin="{}")
        self.assertEqual(sum(summary["class_counts"].values()), len(self.data()["runs"]))
        report = self.run_cli("report", "--dir", str(self.out))
        self.assertIn("p:unaided", report["skills"])
        self.assertEqual(len(report["machines"]), 1)

    def test_bare_run_uses_last_record_dir(self) -> None:
        build_matrix(self.projects)
        projects = ["--projects-dir", str(self.projects)]
        self.run_cli("record", *projects, "--out-dir", str(self.out), stdin="{}")
        summary = self.run_cli("record", *projects, stdin="{}")
        self.assertEqual(Path(summary["file"]).parent, self.out)
        self.assertFalse((self.out.parent / "home" / ".claude" / "skill-outcomes").exists())
        self.assertEqual(len(self.run_cli("report")["machines"]), 1)


if __name__ == "__main__":
    unittest.main()
