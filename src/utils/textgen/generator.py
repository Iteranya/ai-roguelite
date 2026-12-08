"""Generation flow — the chain, one small step at a time.

    raw text
      -> (1) character facts      labeled lines
      -> (2) character arc        numbered list
      -> (3) stats for the arc    blocks
      -> (4) campaign schedule    deterministic RNG (turns/gates/balance)
      -> (5) scheduled events     JSON filling the fixed slots
      -> (6) random-pool events   JSON, all slots in one call

Steps 1-3 and 5-6 are LLM calls with a single job each, so a 4B model
can keep up. Step 4 is pure code — the schedule and the numbers are
never the model's to invent. Pass an OpenAICompatibleLLM (from utils.llm) — or any async
callable taking a prompt string and returning the reply string.
"""

from collections.abc import Awaitable, Callable

from models import Campaign
from utils.llm import OpenAICompatibleLLM

from . import parser, prompts
from .schedule import design_campaign_schedule

SendToLLM = Callable[[str], Awaitable[str]]
LLM = OpenAICompatibleLLM | SendToLLM


def _resolve(llm: LLM) -> SendToLLM:
    """Accept an OpenAICompatibleLLM instance or a bare async callable."""
    if isinstance(llm, OpenAICompatibleLLM):
        return llm.send_to_llm
    return llm


async def generate_character_from_text(
    character_text: str,
    llm: LLM,
):
    """Step 1 only: any-format character text -> Persona."""
    send_to_llm = _resolve(llm)
    try:
        result = await send_to_llm(prompts.character_prompt(character_text))
        return parser.extract_persona(result)
    except Exception:
        return None


async def generate_campaign_from_character(
    character_text: str,
    llm: LLM,
    total_turns: int = 27,
    seed: int | None = None,
) -> Campaign | None:
    """Full chain: character text -> Campaign, step by step."""
    send_to_llm = _resolve(llm)
    try:
        # 1. Character facts
        result = await send_to_llm(prompts.character_prompt(character_text))
        persona = parser.extract_persona(result)

        # 2. Character arc (list)
        prompt = prompts.character_arc_prompt(persona, total_turns)
        arc = parser.extract_list(await send_to_llm(prompt))
        if not arc:
            return None

        # 3. Stats the arc needs
        prompt = prompts.stats_prompt(persona, arc)
        stats = parser.extract_stats(await send_to_llm(prompt))
        if not stats:
            return None

        # 4. Campaign schedule (deterministic — no LLM call)
        slots = design_campaign_schedule(stats, total_turns, seed)

        # 5. Scheduled events fill the fixed slots
        prompt = prompts.scheduled_events_prompt(persona, arc, stats, slots)
        result = await send_to_llm(prompt)
        campaign = parser.extract_scheduled_campaign(result, persona, stats, slots)
        if campaign.events is None:
            campaign.events = []

        # 6. Random pool — all slots in a single call
        prompt = prompts.random_events_prompt(persona, arc, stats, slots)
        result = await send_to_llm(prompt)
        campaign.events.extend(parser.extract_random_events(result, slots))

        return campaign
    except Exception:
        return None