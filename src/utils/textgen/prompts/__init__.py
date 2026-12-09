"""Prompt templates, grouped by job.

builder_prompts — campaign generation chain templates (steps 1-6)
day_prompts — runtime day-scene builders
image_prompts — image-generation prompt builders

Re-exporting the builder names here keeps `from . import prompts`
(generator) and `from .prompts import persona_block` (archived set)
working after the move into a subpackage.
"""

from .builder_prompts import (
    brief_block,
    character_arc_prompt,
    character_prompt,
    numbered,
    persona_block,
    random_events_prompt,
    scheduled_events_prompt,
    stats_block,
    stats_prompt,
)

__all__ = [
    "brief_block",
    "character_arc_prompt",
    "character_prompt",
    "numbered",
    "persona_block",
    "random_events_prompt",
    "scheduled_events_prompt",
    "stats_block",
    "stats_prompt",
]
