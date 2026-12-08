"""Built-in skills: packaged instructions plus the tools a back-end model may use for one kind of request.

Each skill is a folder here with a SKILL.md: YAML front matter (name, title, description, triggers, tools)
and the instructions the model follows. A request such as "食品科学校招" is routed to the skill whose
triggers it contains; the skill's runner (agents/discover.py for campus_sources) gives the model the
instructions as its system prompt and only the tools the skill lists. Extra files in the folder are the
skill's own knowledge (campus_sources/fields.yaml).
"""
import functools
from dataclasses import dataclass, field
from pathlib import Path

import yaml

HOME = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Skill:
    name: str
    title: str
    description: str
    instructions: str
    path: Path
    triggers: tuple = ()
    tools: tuple = field(default_factory=tuple)

    def matches(self, request):
        text = request or ""
        return any(t and t in text for t in self.triggers)

    def brief(self):
        return {"name": self.name, "title": self.title, "description": self.description,
                "triggers": list(self.triggers), "tools": list(self.tools)}


def parse(path):
    """A SKILL.md: front matter between the first two '---' lines, then the instructions."""
    text = Path(path).read_text(encoding="utf-8")
    if not text.startswith("---"):
        raise ValueError(f"{path} 缺少 YAML 头")
    _, head, body = text.split("---", 2)
    meta = yaml.safe_load(head) or {}
    missing = [k for k in ("name", "title", "description") if not meta.get(k)]
    if missing:
        raise ValueError(f"{path} 缺少字段：{', '.join(missing)}")
    return Skill(name=meta["name"], title=meta["title"], description=meta["description"],
                 instructions=body.strip(), path=Path(path).parent,
                 triggers=tuple(meta.get("triggers") or ()), tools=tuple(meta.get("tools") or ()))


@functools.cache
def load():
    """name -> Skill, for every folder here with a SKILL.md."""
    return {skill.name: skill for skill in (parse(p) for p in sorted(HOME.glob("*/SKILL.md")))}


def get(name):
    skills = load()
    if name not in skills:
        raise KeyError(f"没有技能 {name}；可用：{', '.join(skills)}")
    return skills[name]


def route(request):
    """The skill a request is for, or None."""
    return next((s for s in load().values() if s.matches(request)), None)


@functools.cache
def campus_fields():
    """campus_sources/fields.yaml: the built-in fields, their search words and checked company sites."""
    data = yaml.safe_load((HOME / "campus_sources" / "fields.yaml").read_text(encoding="utf-8")) or {}
    return data.get("fields") or []
