"""Terminal game controller — the deterministic core loop.

One run of a Campaign, turn by turn:
  dawn   -> scheduled story events
  action -> Train / Rest / Recreation (player choice)
  random -> at most one random-pool event
  dusk   -> fatal gates (fail = game over)

No LLM calls during play. Same seed + same choices = same run.
"""

import argparse
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

import view
from data import _build
from models import Campaign, Event, Stat


# ─────────────────────────────────────────────────────────────────────────────
# Balance constants — tweak zone
# ─────────────────────────────────────────────────────────────────────────────

TRAIN_COST = 15
TRAIN_GAIN = 12
REST_GAIN = 40
RECREATION_GAIN = 15
CRIT_CHANCE = 0.10
CRIT_MULTIPLIER = 1.5
RANDOM_EVENT_CHANCE = 0.20  # per-turn chance that any random event fires (80% nothing happens)


@dataclass
class RunState:
    turn: int = 1
    stats: dict[str, int] = field(default_factory=dict)  # stat_id -> value
    energy: int = 100
    mood: int = 0  # -2..2
    fired_random: set[str] = field(default_factory=set)
    events_seen: int = 0
    trainings: int = 0
    rests: int = 0
    recreations: int = 0
    failures: int = 0

    def value(self, stat_id: str) -> int:
        return self.stats.get(stat_id, 0)

    def add_stat(self, stat_id: str, delta: int) -> None:
        if stat_id in self.stats:
            self.stats[stat_id] = max(0, self.stats[stat_id] + delta)

    def mood_label(self) -> str:
        return {-2: "Despairing", -1: "Frustrated", 0: "Neutral",
                1: "Content", 2: "Elated"}[self.mood]


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _clamp_mood(state: RunState) -> None:
    state.mood = max(-2, min(2, state.mood))


# Display levels (bands mirror schedule.py LEVEL_BANDS lower bounds).
# Players see levels and bars, never exact stat/threshold numbers.
_LEVEL_BOUNDS = [
    (48, "Very High"), (30, "High"), (18, "Medium"),
    (8, "Low"), (1, "Trace"), (0, "None"),
]
_LEVEL_RANGES = {
    "None": (0, 8), "Trace": (1, 8), "Low": (8, 18),
    "Medium": (18, 30), "High": (30, 48), "Very High": (48, 80),
}


def _level_name(value: int) -> str:
    for minimum, label in _LEVEL_BOUNDS:
        if value >= minimum:
            return label
    return "None"


def _stat_display(value: int) -> str:
    """Level name + coarse progress bar, e.g. 'Medium ▓▓▓░░'."""
    label = _level_name(value)
    low, high = _LEVEL_RANGES[label]
    filled = 5 if value >= high else round((value - low) / (high - low) * 5)
    bar = "▓" * filled + "░" * (5 - filled)
    return f"{label} {bar}"


def _compare(value: int, op: str, target: int) -> bool:
    ops = {
        ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b, "<": lambda a, b: a < b,
        "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
    }
    fn = ops.get(op)
    return fn(value, target) if fn else False


def _requires_met(state: RunState, event: Event) -> bool:
    return all(
        _compare(state.value(c.stat_id), c.op, c.value)
        for c in event.requires or []
    )


def _apply_delta(state: RunState, stats_by_id: dict[str, Stat],
                 delta: dict | None) -> list[str]:
    """Apply a stat delta map, ignoring unknown stats. Returns display lines."""
    lines = []
    for stat_id, raw in (delta or {}).items():
        if stat_id not in state.stats:
            continue
        try:
            change = int(raw)
        except (TypeError, ValueError):
            continue
        if change == 0:
            continue
        before = _level_name(state.value(stat_id))
        state.add_stat(stat_id, change)
        after = _level_name(state.value(stat_id))
        name = stats_by_id[stat_id].name if stat_id in stats_by_id else stat_id
        arrow = "▲" if after != before and change > 0 else ("▼" if after != before else "")
        lines.append(f"   {name}: {_stat_display(state.value(stat_id))} {arrow}".rstrip())
    return lines


def _resolve_event(state: RunState, event: Event,
                   stats_by_id: dict[str, Stat],
                   allow_fatal: bool = True) -> bool:
    """Print an event and apply its mechanics. False = fatal failure."""
    state.events_seen += 1
    view.show_event(event)
    lines: list[str] = []

    if event.check is not None:
        chk = event.check
        # Primary threshold + every secondary minimum must pass (AND).
        requirements = [(chk.stat_id, ">=", chk.threshold)] + [
            (c.stat_id, c.op, c.value) for c in chk.secondary or []
        ]
        passed = True
        for stat_id, op, target in requirements:
            value = state.value(stat_id)
            ok = _compare(value, op, target)
            passed = passed and ok
            stat_name = stats_by_id[stat_id].name if stat_id in stats_by_id else stat_id
            if op == ">=":
                lines.append(f"   CHECK {stat_name}: {_level_name(value)} "
                             f"(needs {_level_name(target)}) -> "
                             f"{'PASS' if ok else 'FAIL'}")
            else:
                lines.append(f"   CHECK {stat_name}: {value} {op} {target} -> "
                             f"{'PASS' if ok else 'FAIL'}")
        if passed:
            if chk.pass_desc:
                lines.append(f"   {chk.pass_desc}")
            lines += _apply_delta(state, stats_by_id, chk.pass_delta)
            state.mood += 1
        else:
            if chk.fail_desc:
                lines.append(f"   {chk.fail_desc}")
            lines += _apply_delta(state, stats_by_id, chk.fail_delta)
            state.mood -= 1
            state.failures += 1
        _clamp_mood(state)
        view.show_lines(lines)
        return not (not passed and chk.fatal_on_fail and allow_fatal)

    view.show_lines(_apply_delta(state, stats_by_id, event.stat_delta))
    return True


def _is_gate(event: Event) -> bool:
    return event.check is not None and event.check.fatal_on_fail


def _next_gate_text(campaign: Campaign, state: RunState,
                    stats_by_id: dict[str, Stat]) -> str:
    future = [e for e in (campaign.events or [])
              if e.turn is not None and e.turn >= state.turn and _is_gate(e)]
    if not future:
        return ""
    gate = min(future, key=lambda e: e.turn)
    chk = gate.check
    reqs = [(chk.stat_id, chk.threshold)] + [
        (c.stat_id, c.value) for c in chk.secondary or [] if c.op == ">="
    ]
    parts = []
    for stat_id, target in reqs:
        name = stats_by_id[stat_id].name if stat_id in stats_by_id else stat_id
        parts.append(f"{name} {_level_name(state.value(stat_id))}→{_level_name(target)}")
    return f"Next gate: turn {gate.turn} — {gate.name} ({', '.join(parts)})"


def _summary_lines(campaign: Campaign, state: RunState,
                   stats_by_id: dict[str, Stat]) -> list[str]:
    lines = [f"Campaign: {campaign.name}"]
    for stat_id, value in state.stats.items():
        name = stats_by_id[stat_id].name if stat_id in stats_by_id else stat_id
        lines.append(f"  {name}: {_stat_display(value)}")
    lines.append(f"Events seen: {state.events_seen} | "
                 f"Trainings: {state.trainings} (failures: {state.failures}) | "
                 f"Rests: {state.rests} | Recreations: {state.recreations}")
    return lines


def _train_success_chance(state: RunState) -> float:
    chance = 90 - (100 - state.energy) * 0.5 + state.mood * 5
    return max(35.0, min(98.0, chance))


def _train_gain(stat: Stat) -> int:
    try:
        factor = float(stat.growth_factor)
    except (TypeError, ValueError):
        factor = 1.0
    return max(1, round(TRAIN_GAIN * factor))


# ─────────────────────────────────────────────────────────────────────────────
# The run
# ─────────────────────────────────────────────────────────────────────────────

def run_campaign(campaign: Campaign, seed: int | None = 42,
                 total_turns: int | None = None) -> bool:
    """Play one full campaign in the terminal. Returns True if completed."""
    stats = campaign.stats or []
    stats_by_id = {s.id: s for s in stats}
    events = campaign.events or []

    if total_turns is None:
        scheduled = [e.turn for e in events if e.turn is not None]
        total_turns = max(scheduled) if scheduled else 27

    rng = random.Random(seed)
    state = RunState(stats={s.id: 0 for s in stats})

    view.show_banner(campaign)

    for turn in range(1, total_turns + 1):
        state.turn = turn

        # Dawn: scheduled non-gate events
        for event in events:
            if event.turn == turn and not _is_gate(event):
                if _requires_met(state, event):
                    _resolve_event(state, event, stats_by_id, allow_fatal=False)
                else:
                    view.show_lines([f"\n>> {event.name} (skipped — conditions unmet)"])

        # Day 1 is the intro day: dawn story only, no player action.
        # The first training happens on Day 2.
        if turn == 1 and not any(e.turn == 1 and _is_gate(e) for e in events):
            view.show_lines(["\nDay 1 — arrival. No training today; "
                             "the campaign begins tomorrow."])
            continue

        view.show_status(
            turn, total_turns, state.energy, state.mood_label(),
            [(s, _stat_display(state.value(s.id))) for s in stats],
            _next_gate_text(campaign, state, stats_by_id),
        )

        # Player action
        action = view.ask_action(stats)
        if action == "quit":
            view.show_lines(["\nRun abandoned."])
            return False

        if action == "rest":
            state.rests += 1
            state.energy = min(100, state.energy + REST_GAIN)
            if state.mood < 0:
                state.mood += 1
            view.show_lines([f"   You rest. Energy +{REST_GAIN} -> {state.energy}"])
        elif action == "recreate":
            state.recreations += 1
            state.energy = min(100, state.energy + RECREATION_GAIN)
            state.mood += 1
            _clamp_mood(state)
            view.show_lines([f"   You take a break. Energy +{RECREATION_GAIN} -> "
                             f"{state.energy}, mood {state.mood_label()}"])
        else:  # train:<stat_id>
            stat_id = action.split(":", 1)[1]
            stat = stats_by_id[stat_id]
            state.trainings += 1
            state.energy = max(0, state.energy - TRAIN_COST)
            chance = _train_success_chance(state)
            roll = rng.random() * 100
            if roll < chance:
                gain = _train_gain(stat)
                crit = rng.random() < CRIT_CHANCE
                if crit:
                    gain = round(gain * CRIT_MULTIPLIER)
                state.add_stat(stat_id, gain)
                label = "CRITICAL! " if crit else ""
                view.show_lines([f"   {label}Training {stat.name} success — "
                                 f"now {_stat_display(state.value(stat_id))}. "
                                 f"Energy {state.energy}"])
            else:
                state.mood -= 1
                state.failures += 1
                _clamp_mood(state)
                view.show_lines([f"   Training {stat.name} FAILED — "
                                 f"mood {state.mood_label()} | Energy {state.energy}"])

        # Random pool: one daily roll — 20% something happens, 80% nothing.
        eligible = [
            e for e in events
            if e.turn is None and e.chance is not None
            and not (e.once and e.id in state.fired_random)
            and _requires_met(state, e)
        ]
        if eligible and rng.random() < RANDOM_EVENT_CHANCE:
            event = rng.choices(
                eligible, weights=[e.chance or 1.0 for e in eligible], k=1
            )[0]
            if event.once:
                state.fired_random.add(event.id)
            _resolve_event(state, event, stats_by_id, allow_fatal=False)

        # Dusk: fatal gates (always run — requires don't apply to gates)
        for event in events:
            if event.turn == turn and _is_gate(event):
                survived = _resolve_event(state, event, stats_by_id, allow_fatal=True)
                if not survived:
                    view.show_game_over(_summary_lines(campaign, state, stats_by_id))
                    return False

    view.show_win(_summary_lines(campaign, state, stats_by_id))
    return True


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def _default_campaign_path() -> Path:
    here = Path(__file__).resolve().parent.parent
    for candidate in (Path("campaigns/mira_sol_campaign_v5.json"),
                      here / "campaigns/mira_sol_campaign_v5.json",
                      Path("mira_sol_campaign_v5.json"),
                      here / "mira_sol_campaign_v5.json",
                      here / "campaigns/mira_sol_campaign.json"):
        if candidate.exists():
            return candidate
    return Path("campaigns/mira_sol_campaign_v5.json")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="AI Roguelite — terminal run")
    parser.add_argument("campaign", nargs="?", type=Path,
                        help="Campaign JSON path (default: mira_sol_campaign_v5.json)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--turns", type=int, default=None,
                        help="Override total turns")
    args = parser.parse_args(argv)

    path = args.campaign or _default_campaign_path()
    if not path.exists():
        # bare filename? try the campaigns folder
        for alt in (Path("campaigns") / path.name,
                    Path(__file__).resolve().parent.parent / "campaigns" / path.name):
            if alt.exists():
                path = alt
                break
    campaign = _build(Campaign, json.loads(path.read_text(encoding="utf-8")))
    run_campaign(campaign, seed=args.seed, total_turns=args.turns)


if __name__ == "__main__":
    main()
