"""Generation flow — the chain, one small step at a time.

    raw text
      -> (1) character facts      labeled lines
      -> (2) character arc        numbered list
      -> (3) stats for the arc    blocks
      -> (4) event skeleton       one line per event
      -> (5) final campaign       JSON, mostly copying what came before

Each step is a separate LLM call with a single job, so a 4B model can
keep up. Pass an OpenAICompatibleLLM (from utils.llm) — or any async
callable taking a prompt string and returning the reply string.
"""

from collections.abc import Awaitable, Callable

from models import Campaign
from utils.llm import OpenAICompatibleLLM

from . import parser, prompts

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

        # 4. Event skeleton (one line per event)
        prompt = prompts.event_skeleton_prompt(persona, arc, stats, total_turns)
        skeleton = parser.extract_list(await send_to_llm(prompt))
        if not skeleton:
            return None

        # 5. Final campaign JSON, built from everything above
        prompt = prompts.final_campaign_prompt(persona, arc, stats, skeleton)
        result = await send_to_llm(prompt)
        return parser.extract_campaign(result, persona, stats)
    except Exception:
        return None