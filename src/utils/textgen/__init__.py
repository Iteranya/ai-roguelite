"""Text generation: chained prompts, simple-format parsers, generation flow."""

from .generator import generate_campaign_from_character, generate_character_from_text
from .imagegen import (
    generate_all_image_prompts,
    generate_cg_prompts,
    generate_cutin_prompts,
    generate_sprite_prompts,
)
from .parser import (
    extract_campaign,
    extract_cutin_bits,
    extract_emotions,
    extract_list,
    extract_outfit,
    extract_persona,
    extract_scene,
    extract_stats,
)
from .prompts import (
    character_arc_prompt,
    character_prompt,
    event_skeleton_prompt,
    final_campaign_prompt,
    stats_prompt,
)

__all__ = [
    "generate_campaign_from_character",
    "generate_character_from_text",
    "generate_all_image_prompts",
    "generate_cg_prompts",
    "generate_cutin_prompts",
    "generate_sprite_prompts",
    "extract_campaign",
    "extract_cutin_bits",
    "extract_emotions",
    "extract_list",
    "extract_outfit",
    "extract_persona",
    "extract_scene",
    "extract_stats",
    "character_arc_prompt",
    "character_prompt",
    "event_skeleton_prompt",
    "final_campaign_prompt",
    "stats_prompt",
]