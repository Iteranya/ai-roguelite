"""Parse each pipeline step's simple format back into dataclasses.

Steps 1-3 speak labeled lines / lists / blocks (easy for small models);
steps 5-6 speak JSON, rebuilt with data._build(). Step 4 (the schedule)
is deterministic code — see schedule.py.
"""

import json
import re

from data import _build
from models import Campaign, CampaignRequest, Condition, Emotion, Event, Outfit, Persona, Stat, StatCheck

from .schedule import ScheduleSlot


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
# STEP 5/6 — scheduled + random JSON -> Campaign/Event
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


def _fallback_story(ev: Event, slot: ScheduleSlot,
                    stats: list[Stat], persona: Persona) -> list[str]:
    """Last-resort beats when the model omits story (gates especially).

    Thin, but the narrator always has concrete material to work with.
    """
    names = {s.id: s.name for s in stats}
    who = persona.name or "The character"
    if slot.kind == "Gate":
        req_ids = [slot.stat_id] + [sid for sid, _ in slot.secondaries]
        req_names = ", ".join(names.get(sid, sid) for sid in req_ids)
        return [
            ev.desc or f"{ev.name} begins.",
            f"The moment of truth: {who} is tested on {req_names}.",
        ]
    return [
        ev.desc or f"{ev.name} unfolds.",
        f"{who} faces this moment head-on.",
    ]


def extract_scheduled_campaign(
    result: str,
    persona: Persona,
    stats: list[Stat],
    slots: list[ScheduleSlot],
    request: CampaignRequest | None = None,
) -> Campaign:
    """Scheduled-events JSON -> Campaign.

    Slot fields (id, turn, gate stat/threshold) are enforced here, so
    balance decided by the scheduler survives whatever the LLM wrote.
    """
    data = _extract_json(result)
    raw = [_build(Event, e) for e in data.get("events") or []]
    by_id = {e.id: e for e in raw if e.id}

    events = []
    for slot in slots:
        if slot.kind == "Random":
            continue
        ev = by_id.get(slot.slot_id) or Event(id=slot.slot_id, name=slot.slot_id)
        ev.id = slot.slot_id
        ev.turn = slot.turn
        ev.chance = None
        ev.once = True
        if slot.kind == "Gate":
            if ev.check is None:
                ev.check = StatCheck(
                    stat_id=slot.stat_id,
                    threshold=slot.threshold,
                    fatal_on_fail=True,
                )
            else:
                ev.check.stat_id = slot.stat_id
                ev.check.threshold = slot.threshold
                ev.check.fatal_on_fail = True
            ev.check.secondary = [
                Condition(stat_id=sid, op=">=", value=val)
                for sid, val in slot.secondaries
            ] or None
        else:
            ev.check = None

        # Narrative completeness: gates especially must never ship
        # with empty story/descriptions for the narrator to work from.
        if not ev.story:
            ev.story = _fallback_story(ev, slot, stats, persona)
        if slot.kind == "Gate" and ev.check is not None:
            primary_name = next(
                (s.name for s in stats if s.id == ev.check.stat_id),
                ev.check.stat_id,
            )
            if not (ev.check.pass_desc or "").strip():
                ev.check.pass_desc = f"{primary_name} holds firm when it matters most."
            if not (ev.check.fail_desc or "").strip():
                ev.check.fail_desc = f"{primary_name} falters at the critical moment."

        events.append(ev)

    # The builder AI resolves the human's REQUESTS into campaign data:
    # its output request wins field by field, human ask is the fallback.
    resolved = _build(CampaignRequest, data.get("request") or {})
    if request is not None:
        for f in ("player_role", "character_role", "relationship", "campaign_request", "glossary_request"):
            if not getattr(resolved, f):
                setattr(resolved, f, getattr(request, f))
        if not resolved.worldbuilding:
            resolved.worldbuilding = request.worldbuilding
    if not (resolved.player_role or resolved.character_role or resolved.relationship
            or resolved.campaign_request or resolved.worldbuilding):
        resolved = request
    return Campaign(
        name=data.get("name") or "",
        desc=data.get("desc") or "",
        persona=persona,
        stats=stats,
        events=events,
        request=resolved,
    )


def extract_random_events(result: str, slots: list[ScheduleSlot]) -> list[Event]:
    """Random-pool JSON -> [Event], one per Random slot, fields pinned."""
    data = _extract_json(result)
    raw = [_build(Event, e) for e in data.get("events") or []]
    by_id = {e.id: e for e in raw if e.id}

    events = []
    random_slots = [s for s in slots if s.kind == "Random"]

    # Match by id first; unmatched slots fall back to order (the prompt
    # asks for slot order), so drifted ids don't lose the content.
    assigned: dict[int, Event] = {}
    used: set[int] = set()
    for i, slot in enumerate(random_slots):
        ev = by_id.get(slot.slot_id)
        if ev is not None and id(ev) not in used:
            assigned[i] = ev
            used.add(id(ev))
    for i in range(len(random_slots)):
        if i not in assigned:
            for ev in raw:
                if id(ev) not in used:
                    assigned[i] = ev
                    used.add(id(ev))
                    break

    for i, slot in enumerate(random_slots):
        ev = assigned.get(i) or Event(id=slot.slot_id, name=slot.slot_id)
        ev.id = slot.slot_id
        ev.turn = None
        ev.chance = slot.chance
        ev.once = True
        if ev.check is not None:
            ev.check.fatal_on_fail = False  # random pool is never fatal
        events.append(ev)
    return events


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