"""On-demand narration prompts — used DURING play, not generation.

TWEAK ZONE: edit the templates below freely.

The rule that makes this safe: the engine decides the outcome first
(actions, rolls, checks, deltas — all deterministic code). The LLM
only turns that finished outcome into flavour prose. These prompts
repeat that contract every time, demand prose only, and hide exact
numbers (levels and feelings, not thresholds and rolls).

Continuity: recent_narration carries the actual prose already shown
for the last few turns (raw text, no labels). Builders include it
after the static prefix so the narrator stays consistent with mood,
promises, and injuries from earlier turns without retelling them.
Order matters for prefix caching on local models: static material
(system/character/stats/recent prose) first, dynamic moment last.

Builders:
  training_prompt() — one sentence for a Train action result
  rest_prompt()     — one sentence for Rest / Recreation
  event_prompt()    — story/random event scene from its beats
  gate_prompt()     — two short paragraphs for a gate pass/fail
"""

import re
from dataclasses import dataclass, replace

from models import Event, Persona, Stat

from .prompts import persona_block


SYSTEM_RULES = """\
You are an impartial visual-novel narrator writing flavour text for a
deterministic game. The engine has ALREADY decided everything that
happens — your job is only to describe it beautifully.

Hard rules:
- NEVER change the outcome. Do not invent new mechanical effects,
  stats, items, or plot twists. Naming a minor background person
  or place in passing is fine.
- Expand only what the beats/context give you. Sensory detail,
  gestures, and dialogue in the character's established voice are
  welcome; major new facts are not.
- Vary your imagery and sentence openings. Use at most one signature
  appearance detail (hair, clothing, gloves) per reply, and never
  repeat a descriptive phrase from RECENT HISTORY.
- Let Mood and Energy visibly shape body language, tempo, and temper.
- RECENT HISTORY lines are established facts from earlier turns.
  Stay consistent with them (mood, injuries, promises, who was
  helped or refused). Do not repeat or contradict them.
- Do NOT mention exact numbers, dice rolls, thresholds, or game
  mechanics. Describe strength and mood qualitatively.
- Output prose only. No titles, no labels, no markdown, no quotes
  around the whole reply."""


@dataclass(frozen=True)
class CheckOutcome:
    """One decided sub-check, in words the narrator can use."""

    stat_name: str
    current: str = ""    # level reached, e.g. "High"
    required: str = ""   # level needed, e.g. "Very High"
    op: str = ">="
    passed: bool = False


@dataclass(frozen=True)
class NarrationContext:
    """Everything the narrator is allowed to know about this moment."""

    persona: Persona
    mood: str = "Neutral"          # mood label after resolution
    action: str = ""               # what the player did, in plain words
    result: str = ""               # engine outcome, in plain words
    choice: str = ""               # selected fork option label (future)
    event: Event | None = None     # event being narrated, if any
    turn: int | None = None        # current turn number, if known
    history: tuple[str, ...] = ()  # recent completed moments, oldest first
    stats: tuple[Stat, ...] = ()   # what each stat means (definitions)
    check_results: tuple[CheckOutcome, ...] = ()  # per-requirement outcomes
    recent_narration: tuple[str, ...] = ()  # actual prose shown, per recent turn
    energy_hint: str = ""          # qualitative energy, e.g. "very tired"
    current_stats: tuple[tuple[str, str], ...] = ()  # (stat name, level label) snapshot


HISTORY_LIMIT = 5  # how many past moments the narrator gets to see
RECENT_NARRATION_LIMIT = 4  # how many recent turns of actual prose to include


def with_history(ctx: NarrationContext, entry: str) -> NarrationContext:
    """Return a copy with one completed moment appended (capped)."""
    history = (ctx.history + (entry,))[-HISTORY_LIMIT:]
    return replace(ctx, history=history)


def _stats_definitions(ctx: NarrationContext) -> list[str]:
    lines = ["STATS (what each one means):"]
    for s in ctx.stats:
        lines.append(
            f"- {s.name} ({s.id}): {s.desc} Trains at {s.facility_name} "
            f"via {s.training_desc} High reads as: {s.high_desc} Low reads as: {s.low_desc}"
        )
    return lines


def _raw_prose(entry: str) -> str:
    """Strip any caller-added 'Turn N:' label — prose goes in raw."""
    return re.sub(r"^Turn\s+\d+:\s*", "", entry.strip())


def _base(ctx: NarrationContext, task: str) -> str:
    # Order is deliberate: static, cacheable material first
    # (system / character / stats / recent prose), dynamic moment last.
    lines = [
        SYSTEM_RULES,
        "",
        "CHARACTER",
        persona_block(ctx.persona),
    ]
    if ctx.stats:
        lines.append("")
        lines += _stats_definitions(ctx)
    if ctx.recent_narration:
        lines.append("")
        lines.append("RECENT HISTORY")
        for entry in ctx.recent_narration[-RECENT_NARRATION_LIMIT:]:
            lines.append(_raw_prose(entry)[:500])
            lines.append("")

    lines.append("ACTION TAKEN")
    if ctx.action:
        lines.append(ctx.action)
    if ctx.result:
        lines.append(f"Engine result (already decided): {ctx.result}")
    if ctx.choice:
        lines.append(f"Option chosen: {ctx.choice}")
    if ctx.turn is not None:
        lines.append(f"Current turn: {ctx.turn}")
    lines.append(f"Mood: {ctx.mood}")
    if ctx.energy_hint:
        lines.append(f"Energy: {ctx.energy_hint}")
    if ctx.current_stats:
        snapshot = ", ".join(f"{name} {level}" for name, level in ctx.current_stats)
        lines.append(f"Current stats: {snapshot}")
    if ctx.history:
        lines.append("")
        lines.append("ESTABLISHED FACTS (do not contradict):")
        lines += [f"- {entry}" for entry in ctx.history[-3:]]

    if ctx.check_results:
        lines.append("")
        lines.append("CHECK RESULTS (already decided — narrate exactly these):")
        for r in ctx.check_results:
            if r.op == ">=":
                lines.append(
                    f"- {r.stat_name}: reached {r.current or '?'} "
                    f"(needed {r.required or '?'}) -> {'PASS' if r.passed else 'FAIL'}"
                )
            else:
                lines.append(
                    f"- {r.stat_name}: {r.current or '?'} {r.op} {r.required or '?'} "
                    f"-> {'PASS' if r.passed else 'FAIL'}"
                )
    lines += ["", task]
    return "\n".join(lines)


def _event_block(event: Event) -> str:
    lines = [f"Event: {event.name}"]
    if event.desc:
        lines.append(f"Summary: {event.desc}")
    if event.story:
        lines.append("Beats (expand in this order):")
        lines += [f"- {beat}" for beat in event.story]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Training — one sentence
# ─────────────────────────────────────────────────────────────────────────────

def training_prompt(ctx: NarrationContext, stat: Stat,
                    success: bool, critical: bool = False) -> str:
    outcome = "a critical success" if critical else ("a success" if success else "a failure")
    task = f"""\
Write ONE sentence (maximum 35 words) describing {ctx.persona.name}'s {stat.facility_name or "training"}
session for {stat.name}, as {outcome}."""
    return _base(ctx, task)


# ─────────────────────────────────────────────────────────────────────────────
# Rest / Recreation — one sentence
# ─────────────────────────────────────────────────────────────────────────────

def rest_prompt(ctx: NarrationContext, activity: str = "Resting") -> str:
    task = f"Write ONE sentence (maximum 35 words) describing {ctx.persona.name} {activity.lower()} and recovering."
    return _base(ctx, task)


# ─────────────────────────────────────────────────────────────────────────────
# Story / random events — expand the beats
# ─────────────────────────────────────────────────────────────────────────────

def event_prompt(ctx: NarrationContext) -> str:
    event = ctx.event
    hint = ""
    if event is not None and event.check is not None:
        hint = f"\nPass hint: {event.check.pass_desc}\nFail hint: {event.check.fail_desc}"
    task = (
        "Write a short scene (one paragraph, maximum 120 words) expanding these beats in order:\n"
        f"{_event_block(event) if event else ''}{hint}"
    )
    return _base(ctx, task)


# ─────────────────────────────────────────────────────────────────────────────
# Gates — two short paragraphs, pass or fail
# ─────────────────────────────────────────────────────────────────────────────

def gate_prompt(ctx: NarrationContext, passed: bool) -> str:
    event = ctx.event
    hint = ""
    if event is not None and event.check is not None:
        hint = event.check.pass_desc if passed else event.check.fail_desc
    task = (
        f"Write TWO short paragraphs (maximum 180 words total) for the moment {ctx.persona.name} "
        f"{'passes' if passed else 'fails'} this gate.\n"
        f"{_event_block(event) if event else ''}\n"
        f"Outcome flavour hint: {hint}"
    )
    return _base(ctx, task)


# ─────────────────────────────────────────────────────────────────────────────
# Cleanup — whatever the model hands back, make it safe to print
# ─────────────────────────────────────────────────────────────────────────────

def clean_narration(reply: str, fallback: str = "") -> str:
    text = (reply or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    for label in ("Narration:", "Prose:", "Output:", "Text:"):
        if text.lower().startswith(label.lower()):
            text = text[len(label):].strip()
            break
    return text or fallback