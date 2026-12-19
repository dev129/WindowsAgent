"""Skills (OpenJarvis / agentskills.io idea): small recipe files that teach the agent a repeated task.
Built-in ones live in windowsagent/skill_files/<name>/SKILL.md; your own go in
%APPDATA%\\WindowsAgent\\skills\\<name>\\SKILL.md with the same front matter:

    ---
    name: my-skill
    description: what it is for, with the words you'd say (Hinglish welcome)
    ---
    steps...

At most two matching skills are added to a task. They are advice to the model only: the safety gate is code."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

BUILTIN_DIR = Path(__file__).resolve().parent / "skill_files"
MAX_BODY = 2500
STOP = set("""a an the to of in on at for and or with my me i you is are be it this that please karo kar
karna kardo do de dena mein me pe par se ka ki ke ko hai hain ho na aur ya bhi""".split())


@dataclass
class Skill:
    name: str
    description: str
    body: str
    source: str  # "builtin" or "user"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP}


def parse_skill(text: str, source: str) -> Skill | None:
    m = re.match(r"^\s*---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return None
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    name, desc = meta.get("name", "").strip(), meta.get("description", "").strip()
    if not name or not desc:
        return None
    return Skill(name=name[:60], description=desc[:300], body=m.group(2).strip()[:MAX_BODY], source=source)


class SkillLibrary:
    def __init__(self, user_dir: Path | None = None, builtin_dir: Path = BUILTIN_DIR):
        self.user_dir = user_dir
        self.builtin_dir = builtin_dir
        self.skills: list[Skill] = []
        self.reload()

    def reload(self) -> None:
        found: dict[str, Skill] = {}
        for base, src in ((self.builtin_dir, "builtin"), (self.user_dir, "user")):
            if not base or not base.is_dir():
                continue
            for f in sorted(base.glob("*/SKILL.md")):
                try:
                    s = parse_skill(f.read_text("utf-8"), src)
                except (OSError, UnicodeDecodeError):
                    s = None
                if s:
                    found[s.name] = s  # a user skill with the same name replaces the built-in
        self.skills = list(found.values())

    def match(self, task: str, k: int = 2) -> list[Skill]:
        tw = _words(task)
        scored = []
        for s in self.skills:
            sw = _words(s.name.replace("-", " ") + " " + s.description)
            score = len(tw & sw)
            if score:
                scored.append((score, s.name, s))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [s for _, _, s in scored[:k]]

    def prompt_block(self, task: str) -> str:
        hits = self.match(task)
        if not hits:
            return ""
        return "Skill notes that may help (recipes; the rules above still apply):\n" + "\n\n".join(
            f"## {s.name}: {s.description}\n{s.body}" for s in hits)
