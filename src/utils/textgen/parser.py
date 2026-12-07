"""Parse each pipeline step's simple format back into dataclasses.

Steps 1-4 speak labeled lines / lists / blocks (easy for small models);
step 5 speaks JSON, rebuilt with data._build().
"""

import json
import re

from data import _build
from models import Campaign, Emotion, Event, Outfit, Persona, Stat


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1 — labeled lines -> Persona
# ─────────────────────────────────────────────────────────────────────────────

def _labeled(text: str) -> dict[str, str]:
    """'Name: Aiko' lines -> {'name': 'Aiko'}. Continuation lines append."""
    data: dict[str, str] = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("-*•").strip()
        if not line:
            continue
        if ":" in line:
            key, _, value = line.partition(":")
            current = key.strip().lower()
            data[current] = value.strip()
        elif current:
            data[current] += " " + line
    return data


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def extract_persona(result: str) -> Persona:
    f = _labeled(result)
    name = f.get("name") or None
    traits = [t.strip() for t in re.split(r"[,;]", f.get("traits", "")) if t.strip()]
    return Persona(
        id=_slug(name) if name else "",
        name=name,
        appearance=f.get("appearance") or None,
        speech_style=f.get("speech style") or None,
        traits=traits or None,
        goal=f.get("goal") or None,
        flaw=f.get("flaw") or None,
        base_prompt=f.get("base prompt") or None,
        short_desc=f.get("short desc") or None,
    )


# ─────────────────────────────────────────────────────────────────────────────
# STEP 2/4 — numbered lists (arc, skeleton)
# ─────────────────────────────────────────────────────────────────────────────

def extract_list(result: str) -> list[str]:
    items = []
    for raw in result.splitlines():
        line = raw.strip()
        line = re.sub(r"^\d+\s*[.)\]:-]\s*", "", line)
        line = line.lstrip("-*•").strip()
        if line:
            items.append(line)
    return items


# ─────────────────────────────────────────────────────────────────────────────
# STEP 3 — stat blocks
# ─────────────────────────────────────────────────────────────────────────────

_STAT_LABELS = {
    "id": "id",
    "desc": "desc",
    "facility": "facility_name",
    "training": "training_desc",
    "high": "high_desc",
    "low": "low_desc",
    "icon prompt": "stat_icon_prompt",
    "icon": "stat_icon_png",
    "growth": "growth_factor",
}


def extract_stats(result: str) -> list[Stat]:
    stats = []
    current: dict = {}

    def flush():
        if current.get("name"):
            growth = current.get("growth_factor")
            if not isinstance(growth, float):
                try:
                    growth = float(growth)
                except (TypeError, ValueError):
                    growth = None
            stats.append(Stat(
                name=current["name"],
                growth_factor=growth,
                **{k: v for k, v in current.items()
                   if k not in ("name", "growth_factor")},
            ))

    for raw in result.splitlines():
        line = raw.strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "stat":
            flush()
            current = {"name": value}
        elif key in _STAT_LABELS and current:
            current[_STAT_LABELS[key]] = value
    flush()
    return stats


# ─────────────────────────────────────────────────────────────────────────────
# STEP 5 — final JSON -> Campaign
# ─────────────────────────────────────────────────────────────────────────────

def _extract_json(text: str) -> dict:
    """Pull the first JSON object out of an LLM response."""
    text = text.strip()

    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)

    start, end = text.index("{"), text.rindex("}") + 1
    return json.loads(text[start:end])


def extract_campaign(
    result: str,
    persona: Persona,
    stats: list[Stat],
) -> Campaign:
    """Final JSON -> Campaign, with earlier steps' Persona/Stats attached."""
    data = _extract_json(result)
    events = [_build(Event, e) for e in data.get("events") or []]
    return Campaign(
        name=data.get("name") or "",
        desc=data.get("desc") or "",
        persona=persona,
        stats=stats,
        events=events,
    )


# ─────────────────────────────────────────────────────────────────────────────
# IMAGE PIPELINE — outfit / emotions / cut-in bits / scene
# ─────────────────────────────────────────────────────────────────────────────

def extract_outfit(result: str) -> Outfit:
    f = _labeled(result)
    name = f.get("outfit") or ""
    return Outfit(
        id=_slug(name),
        name=name,
        desc=f.get("desc") or "",
        prompt=f.get("prompt") or "",
    )


def extract_emotions(result: str) -> list[Emotion]:
    emotions = []
    current: dict = {}

    def flush():
        if current.get("name"):
            name = current["name"]
            emotions.append(Emotion(
                id=_slug(name),
                name=name,
                prompt=current.get("prompt", ""),
            ))

    for raw in result.splitlines():
        line = raw.strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "emotion":
            flush()
            current = {"name": value}
        elif key == "prompt" and current:
            current["prompt"] = value
    flush()
    return emotions


def extract_cutin_bits(result: str) -> tuple[str, str]:
    """-> (action_prompt, expression_prompt)"""
    f = _labeled(result)
    return f.get("action") or "", f.get("expression") or ""


def extract_scene(result: str) -> str:
    """One scene line. Tolerates a leading 'Scene:' label."""
    f = _labeled(result)
    if f.get("scene"):
        return " ".join(f["scene"].split())
    for line in result.splitlines():
        line = line.strip().lstrip("-*•").strip()
        if line:
            return " ".join(line.split())
    return ""