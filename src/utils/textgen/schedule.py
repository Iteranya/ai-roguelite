"""Deterministic campaign schedule — RNG owns turns and balance.

The AI should write story, not invent the calendar. This module decides,
before any event prose exists:

- how many acts the run has and where the gates land,
- the requirement LEVEL of every stat at every gate (all four stats,
  escalating — see the role matrix below), with the exact threshold
  rolled secretly inside each level's band,
- where scheduled story beats sit (spaced out, not every other turn),
- how many random-pool events exist and their chances (low enough that
  only a few are expected to fire, however long their content is).

Same seed + same stats -> same schedule. The LLM later fills names and
story beats into these fixed slots. Players only ever see level names
(Low/Medium/High/Very High), never the exact numbers.
"""

import random
import re
from dataclasses import dataclass, field

from models import Stat


# ─────────────────────────────────────────────────────────────────────────────
# Balance assumptions — tweak zone (keep in sync with the engine later)
# ─────────────────────────────────────────────────────────────────────────────

TRAIN_GAIN = 12            # stat gained per successful train
TRAIN_SUCCESS_RATE = 0.85  # expected fraction of trainings that succeed

# Requirement levels and the exact-threshold band rolled inside each.
LEVEL_BANDS = {
    "None": (0, 0),
    "Low": (8, 14),
    "Medium": (18, 26),
    "High": (30, 42),
    "VeryHigh": (48, 62),
}

# Role matrix: every stat has a role (seeded), and its required level
# never decreases across gates. Early spikes first, Mid spikes absurdly
# at gate 2, Late looks ignorable until the final gate demands it too.
ROLE_MATRIX = [
    {"Early": "High", "Mid": "Low", "Steady": "Low", "Late": "None"},
    {"Early": "High", "Mid": "VeryHigh", "Steady": "Medium", "Late": "Low"},
    {"Early": "VeryHigh", "Mid": "VeryHigh", "Steady": "High", "Late": "High"},
]

RANDOM_COUNT = 10          # random-pool slots in the campaign calendar
EXPECTED_RANDOM_FIRES = 3  # target number of random events seen per run
MIN_RANDOM_CHANCE = 0.05
MAX_RANDOM_CHANCE = 0.28


@dataclass
class ScheduleSlot:
    """One fixed slot in the campaign calendar, waiting for AI flavour."""

    kind: str                       # "Story" | "Gate" | "Random"
    slot_id: str                    # story_1, gate_1, random_01, ...
    turn: int | None = None         # set for Story/Gate
    chance: float | None = None     # set for Random
    stat_id: str = ""               # Gate primary stat
    threshold: int = 0              # Gate primary exact threshold
    secondaries: list[tuple[str, int]] = field(default_factory=list)
    # Gate secondary requirements: [(stat_id, exact threshold), ...]


def _stat_id(stat: Stat) -> str:
    if stat.id:
        return stat.id
    return re.sub(r"[^a-z0-9]+", "_", stat.name.lower()).strip("_")


def _roll_level(rng: random.Random, level: str) -> int:
    low, high = LEVEL_BANDS[level]
    return rng.randint(low, high) if high > low else low


def _growth_budget(turn: int) -> int:
    """Expected cumulative stat growth by this turn, with a safety margin.

    ~75% of turns are trainings, 85% succeed, crits/events add ~10%,
    then we plan at 85% of that so a real player can actually make it.
    """
    return int(turn * TRAIN_GAIN * 0.75 * TRAIN_SUCCESS_RATE * 1.1 * 0.85)


def _gate_requirements(
    rng: random.Random,
    gate_index: int,
    role_by_stat: dict[str, str],
    stat_ids: list[str],
    prev_exact: dict[str, int],
) -> dict[str, int]:
    """Exact thresholds for one gate: level matrix + in-band roll,
    monotonic per stat, then squeezed under the growth budget."""
    template = ROLE_MATRIX[gate_index]
    exact: dict[str, int] = {}
    for stat_id in stat_ids:
        level = template[role_by_stat[stat_id]]
        exact[stat_id] = max(_roll_level(rng, level), prev_exact.get(stat_id, 0))

    return exact


def design_campaign_schedule(
    stats: list[Stat],
    total_turns: int = 27,
    seed: int | None = None,
) -> list[ScheduleSlot]:
    rng = random.Random(seed)
    stat_ids = [_stat_id(s) for s in stats]

    # Split the run into 3 acts; a gate ends each act.
    act_count = 3
    base, extra = divmod(total_turns, act_count)
    acts: list[tuple[int, int]] = []
    start = 1
    for i in range(act_count):
        end = start + base + (1 if i < extra else 0) - 1
        acts.append((start, end))
        start = end + 1

    # Assign each stat a role (seeded shuffle).
    role_names = ["Early", "Mid", "Late", "Steady"]
    shuffled = rng.sample(stat_ids, k=len(stat_ids)) if stat_ids else []
    role_by_stat = {
        stat_id: role_names[i] if i < len(role_names) else "Steady"
        for i, stat_id in enumerate(shuffled)
    }

    slots: list[ScheduleSlot] = []
    story_n = 0
    prev_exact: dict[str, int] = {}

    for act_i, (act_start, act_end) in enumerate(acts):
        seg_len = act_end - act_start + 1

        # Gate at the end of the act: every stat required, at its level.
        if stat_ids:
            exact = _gate_requirements(rng, act_i, role_by_stat, stat_ids, prev_exact)

            # Squeeze under the growth budget, reducing the largest
            # slack above (previous gate / band floor) first.
            budget = _growth_budget(act_end)
            while sum(exact.values()) > budget:
                reducible = []
                for sid, val in exact.items():
                    level = ROLE_MATRIX[act_i][role_by_stat[sid]]
                    floor = max(LEVEL_BANDS[level][0], prev_exact.get(sid, 0))
                    if val > floor:
                        reducible.append((val - floor, sid))
                if not reducible:
                    break
                _, sid = max(reducible)
                exact[sid] -= 1

            prev_exact = dict(exact)

            primary = max(stat_ids, key=lambda s: exact[s])
            secondaries = sorted(
                ((s, exact[s]) for s in stat_ids if s != primary),
                key=lambda p: -p[1],
            )
            slots.append(ScheduleSlot(
                kind="Gate",
                slot_id=f"gate_{act_i + 1}",
                turn=act_end,
                stat_id=primary,
                threshold=exact[primary],
                secondaries=[(s, v) for s, v in secondaries if v > 0],
            ))

        # Story beats: 2 per act (1 for very short acts), spaced out,
        # never on the gate turn or the turn right before it.
        story_count = 2 if seg_len >= 6 else 1
        banned = {act_end, act_end - 1}
        chosen: list[int] = []
        if act_i == 0:
            chosen.append(act_start)
        attempts = 0
        while len(chosen) < story_count and attempts < 100:
            attempts += 1
            turn = rng.randint(act_start, act_end)
            if turn in banned:
                continue
            if any(abs(turn - c) < 2 for c in chosen):
                continue
            chosen.append(turn)

        for turn in sorted(chosen):
            story_n += 1
            slots.append(ScheduleSlot(
                kind="Story",
                slot_id=f"story_{story_n}",
                turn=turn,
            ))

    # Random pool: many slots, low chances, ~EXPECTED_RANDOM_FIRES seen.
    random_count = RANDOM_COUNT
    base_chance = EXPECTED_RANDOM_FIRES / random_count
    for i in range(random_count):
        chance = base_chance * rng.uniform(0.65, 1.35)
        chance = max(MIN_RANDOM_CHANCE, min(MAX_RANDOM_CHANCE, chance))
        slots.append(ScheduleSlot(
            kind="Random",
            slot_id=f"random_{i + 1:02d}",
            chance=round(chance, 2),
        ))

    scheduled = sorted(
        (s for s in slots if s.kind != "Random"),
        key=lambda s: s.turn or 0,
    )
    randoms = [s for s in slots if s.kind == "Random"]
    return scheduled + randoms


def schedule_to_lines(slots: list[ScheduleSlot]) -> list[str]:
    """Render slots in the one-line format the prompts already speak."""
    lines = []
    for s in slots:
        if s.kind == "Gate":
            line = f"Turn {s.turn} | Gate | {s.stat_id} {s.threshold}"
            for sec_id, sec_val in s.secondaries:
                line += f" + {sec_id} {sec_val}"
            lines.append(f"{line} | {s.slot_id}")
        elif s.kind == "Story":
            lines.append(f"Turn {s.turn} | Story | {s.slot_id}")
        else:
            pct = int(round((s.chance or 0) * 100))
            lines.append(f"Random {pct}% | Random | {s.slot_id}")
    return lines