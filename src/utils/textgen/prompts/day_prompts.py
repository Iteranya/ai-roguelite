"""Day-scale scene prompts — used DURING play (the active narrative set).

TWEAK ZONE: edit freely.

Why these exist: a turn is ONE FULL DAY, not a moment. The tasks here
deliberately say almost nothing: what the player and character did
today, and nothing else. No prescribed shape, no forced outcome —
how the day goes is the model's to invent. The required details
around the task (persona, stats, worldbuilding, relationship,
recent history, the engine's decided result) all ride in the shared
_base assembly from trainer_prompts; these tasks just name today.

Same contract as trainer_prompts: the engine decides the outcome
first, the LLM only plays the day. The PLAYER is in the fiction as
the character's partner; the only implied
relationship is that the player helps.

Builders:
  training_day_prompt() — PLAYER and character working on a stat today
  rest_day_prompt()     — PLAYER and character resting today
  event_day_prompt()    — this happened today (beats from the event)
  gate_day_prompt()     — gate day (the decided result is in the tail)
"""

from ..unused.trainer_prompts import TrainerContext, _base, _event_block, _opening_note

_DAY_NOTE = (
    " Today is one full day; the next turn is the next day. "
    "Yesterday is RECENT HISTORY — carry its consequences, "
    "don't retell it, and don't write tomorrow."
)


def training_day_prompt(ctx: TrainerContext, stat, success: bool,
                        critical: bool = False) -> str:
    # success/critical stay in the signature for call compatibility;
    # the decided outcome reaches the model via the tail, not the task.
    place = stat.facility_name or "the usual place"
    task = (
        f"Write a short story about what happened today: PLAYER and "
        f"{ctx.persona.name} spent the day working on {stat.name} "
        f"at {place}."
        f"{_DAY_NOTE}"
        f"{_opening_note(ctx)}"
    )
    return _base(ctx, task)


def rest_day_prompt(ctx: TrainerContext, activity: str = "Resting") -> str:
    task = (
        f"Write a short story about what happened today: PLAYER and "
        f"{ctx.persona.name} spent the day {activity.lower()}."
        f"{_DAY_NOTE}"
        f"{_opening_note(ctx)}"
    )
    return _base(ctx, task)


def event_day_prompt(ctx: TrainerContext) -> str:
    event = ctx.event
    hint = ""
    if event is not None and event.check is not None:
        hint = (f"\nPass hint: {event.check.pass_desc}"
                f"\nFail hint: {event.check.fail_desc}")
    task = (
        "Write a short story about what happened today:\n"
        f"{_event_block(event) if event else 'Nothing in particular happened.'}{hint}"
        f"{_DAY_NOTE}"
        f"{_opening_note(ctx)}"
    )
    return _base(ctx, task)


def gate_day_prompt(ctx: TrainerContext, passed: bool) -> str:
    event = ctx.event
    hint = ""
    if event is not None and event.check is not None:
        hint = event.check.pass_desc if passed else event.check.fail_desc
    task = (
        "Write a short story about what happened today:\n"
        f"{_event_block(event) if event else ''}\n"
        f"Outcome flavour hint: {hint}"
        f"{_DAY_NOTE}"
        f"{_opening_note(ctx)}"
    )
    return _base(ctx, task)
