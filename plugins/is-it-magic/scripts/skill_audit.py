"""Facts for devbox-skill-audit: where each plugin comes from, and how often each skill ran."""
import argparse
import collections
import glob
import json
import os
import re

CLAUDE_DIR = os.path.expanduser("~/.claude")
PLUGINS_DIR = os.path.join(CLAUDE_DIR, "plugins")
PROJECTS_DIR = os.path.join(CLAUDE_DIR, "projects")
COMMAND_TAG = re.compile(r"<command-name>/?([\w:.-]+)</command-name>")
PROMPT_PREVIEW_CHARS = 160
PROMPTS_PER_SKILL = 5
# Turns a skill or tool injects; the user prompt before them is the trigger.
NOT_A_PROMPT = ("<", "Base directory", "[Image", "This session is being continued")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def long_path(path):
    # Windows refuses the deep session folders without the extended-length prefix.
    return "\\\\?\\" + os.path.abspath(path) if os.name == "nt" else path


def sources():
    plugins = []
    for meta in glob.glob(os.path.join(PLUGINS_DIR, "synced", "*", "*.meta.json")):
        m = read_json(meta)
        plugins.append({
            "plugin": os.path.basename(meta)[: -len(".meta.json")].split("~")[0],
            "origin": "claude.ai sync",
            "marketplace": m.get("marketplace_name"),
            "kind": m.get("marketplace_kind"),
            "install": m.get("installation_preference"),
        })
    installed = read_json(os.path.join(PLUGINS_DIR, "installed_plugins.json"))
    for key, entries in installed.get("plugins", installed).items():
        name, _, marketplace = key.partition("@")
        scopes = sorted({e.get("scope") for e in entries}) if isinstance(entries, list) else []
        plugins.append({"plugin": name, "origin": "installed", "marketplace": marketplace, "scopes": scopes})
    names = collections.Counter(p["plugin"] for p in {(p["plugin"], p["origin"]): p for p in plugins}.values())
    local = {
        "user": sorted(os.path.basename(os.path.dirname(d)) for d in glob.glob(os.path.join(CLAUDE_DIR, "skills", "*", "SKILL.md"))),
        "project": sorted(os.path.basename(os.path.dirname(d)) for d in glob.glob(os.path.join(".claude", "skills", "*", "SKILL.md"))),
    }
    return {
        "plugins": plugins,
        "same_name_twice": sorted(n for n, c in names.items() if c > 1),
        "local_skills": local,
    }


def prompt_text(entry):
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list) and content and content[0].get("type") == "text":
        content = content[0]["text"]
    return content if isinstance(content, str) else None


def usage():
    uses, last, prompts = collections.Counter(), {}, collections.defaultdict(list)
    first = None
    for path in glob.glob(os.path.join(PROJECTS_DIR, "*", "*.jsonl")):
        try:
            fh = open(long_path(path), encoding="utf-8", errors="ignore")
        except OSError:
            continue
        last_prompt = None
        with fh:
            for line in fh:
                if '"Skill"' not in line and "<command-name>" not in line and '"user"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                day = entry.get("timestamp", "")[:10]
                names, typed = [], []
                if entry.get("type") == "user":
                    text = prompt_text(entry)
                    if text and not text.startswith(NOT_A_PROMPT):
                        last_prompt = text.strip().replace("\n", " ")[:PROMPT_PREVIEW_CHARS]
                    typed = COMMAND_TAG.findall(json.dumps((entry.get("message") or {}).get("content")))
                elif entry.get("type") == "assistant":
                    for block in (entry.get("message") or {}).get("content") or []:
                        if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                            names.append(block.get("input", {}).get("skill", ""))
                for name in names + typed:
                    short = name.split(":")[-1]
                    uses[short] += 1
                    last[short] = max(last.get(short, ""), day)
                    first = min(first or day, day) if day else first
                for name in names:
                    short = name.split(":")[-1]
                    if last_prompt and len(prompts[short]) < PROMPTS_PER_SKILL:
                        prompts[short].append(last_prompt)
                    last_prompt = None
    return {
        "since": first,
        "skills": [
            {"skill": s, "uses": c, "last_used": last[s], "model_fired_after": prompts.get(s, [])}
            for s, c in uses.most_common()
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["sources", "usage"])
    args = parser.parse_args()
    print(json.dumps(sources() if args.command == "sources" else usage(), indent=1))


if __name__ == "__main__":
    main()
