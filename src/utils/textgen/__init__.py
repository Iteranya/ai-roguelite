"""Text generation: chained prompts, simple-format parsers, generation flow."""

from .generator import generate_campaign_from_character, generate_character_from_text
from .imagegen import (
    generate_all_image_prompts,
    generate_cg_prompts,
    generate_cutin_prompts,
    generate_sprite_prompts,
)
from .narration_prompts import (
    HISTORY_LIMIT,
    RECENT_NARRATION_LIMIT,
    CheckOutcome,
    NarrationContext,
    clean_narration,
    event_prompt,
    gate_prompt,
    rest_prompt,
    training_prompt,
    with_history,
)
from .parser import (
    extract_cutin_bits,
    extract_emotions,
    extract_list,
    extract_outfit,
    extract_persona,
    extract_random_events,
    extract_scene,
    extract_scheduled_campaign,
    extract_stats,
)
from .prompts import (
    character_arc_prompt,
    character_prompt,
    random_events_prompt,
    scheduled_events_prompt,
    stats_prompt,
)
from .trainer_prompts import (
    TrainerContext,
    event_scene_prompt,
    gate_scene_prompt,
    rest_scene_prompt,
    training_scene_prompt,
)
from .schedule import ScheduleSlot, design_campaign_schedule, schedule_to_lines

__all__ = [
    "generate_campaign_from_character",
    "generate_character_from_text",
    "generate_all_image_prompts",
    "generate_cg_prompts",
    "generate_cutin_prompts",
    "generate_sprite_prompts",
    "NarrationContext",
    "CheckOutcome",
    "RECENT_NARRATION_LIMIT",
    "HISTORY_LIMIT",
    "with_history",
    "clean_narration",
    "event_prompt",
    "gate_prompt",
    "rest_prompt",
    "training_prompt",
    "extract_cutin_bits",
    "extract_emotions",
    "extract_list",
    "extract_outfit",
    "extract_persona",
    "extract_random_events",
    "extract_scene",
    "extract_scheduled_campaign",
    "extract_stats",
    "character_arc_prompt",
    "character_prompt",
    "random_events_prompt",
    "scheduled_events_prompt",
    "stats_prompt",
    "ScheduleSlot",
    "TrainerContext",
    "event_scene_prompt",
    "gate_scene_prompt",
    "rest_scene_prompt",
    "training_scene_prompt",
    "design_campaign_schedule",
    "schedule_to_lines",
]