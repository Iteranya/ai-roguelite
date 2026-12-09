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

Failures raise GenerationError: which step died, the underlying error,
and a snippet of what the model actually replied. Never a bare None.
"""

from collections.abc import Awaitable, Callable

from models import Campaign, CampaignRequest, Persona
from utils.llm import OpenAICompatibleLLM

from . import parser, prompts
from .schedule import design_campaign_schedule

SendToLLM = Callable[[str], Awaitable[str]]
LLM = OpenAICompatibleLLM | SendToLLM


class GenerationError(RuntimeError):
    """A builder step failed: which step, why, and what came back."""

    def __init__(self, step: str, detail: str = ""):
        self.step = step
        super().__init__(f"{step}: {detail}" if detail else step)


def _snippet(text: str) -> str:
    t = (text or "").strip()
    return repr(t[:400]) + ("…" if len(t) > 400 else "")


def _resolve(llm: LLM) -> SendToLLM:
    """Accept an OpenAICompatibleLLM instance or a bare async callable."""
    if isinstance(llm, OpenAICompatibleLLM):
        return llm.send_to_llm
    return llm


async def _call(send_to_llm: SendToLLM, step: str, prompt: str) -> str:
    try:
        return await send_to_llm(prompt)
    except GenerationError:
        raise
    except Exception as e:
        raise GenerationError(step, f"LLM call failed ({type(e).__name__}: {e})") from e


async def generate_character_from_text(
    character_text: str,
    llm: LLM,
) -> Persona:
    """Step 1 only: any-format character text -> Persona. Raises GenerationError."""
    send_to_llm = _resolve(llm)
    result = await _call(send_to_llm, "step 1 (character facts)",
                         prompts.character_prompt(character_text))
    try:
        return parser.extract_persona(result)
    except Exception as e:
        raise GenerationError(
            "step 1 (character facts)",
            f"reply did not parse ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e


async def generate_campaign_from_character(
    character_text: str,
    llm: LLM,
    total_turns: int = 27,
    seed: int | None = None,
    request: CampaignRequest | None = None,
) -> Campaign:
    """Full chain: character text -> Campaign, step by step.

    Raises GenerationError naming the failing step (with the model's
    reply attached) instead of returning None.
    """
    send_to_llm = _resolve(llm)

    # 1. Character facts
    result = await _call(send_to_llm, "step 1 (character facts)",
                         prompts.character_prompt(character_text))
    try:
        persona = parser.extract_persona(result)
    except Exception as e:
        raise GenerationError(
            "step 1 (character facts)",
            f"reply did not parse ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e

    # 2. Character arc (list)
    prompt = prompts.character_arc_prompt(persona, total_turns, request)
    result = await _call(send_to_llm, "step 2 (character arc)", prompt)
    arc = parser.extract_list(result)
    if not arc:
        raise GenerationError(
            "step 2 (character arc)",
            f"model returned no arc lines; reply begins {_snippet(result)}")

    # 3. Stats the arc needs
    prompt = prompts.stats_prompt(persona, arc, request)
    result = await _call(send_to_llm, "step 3 (stats)", prompt)
    stats = parser.extract_stats(result)
    if not stats:
        raise GenerationError(
            "step 3 (stats)",
            f"model returned no stat blocks (expected 4); reply begins {_snippet(result)}")

    # 4. Campaign schedule (deterministic — no LLM call)
    slots = design_campaign_schedule(stats, total_turns, seed)

    # 5. Scheduled events fill the fixed slots
    prompt = prompts.scheduled_events_prompt(persona, arc, stats, slots, request)
    result = await _call(send_to_llm, "step 5 (scheduled events)", prompt)
    try:
        campaign = parser.extract_scheduled_campaign(result, persona, stats, slots, request)
    except Exception as e:
        raise GenerationError(
            "step 5 (scheduled events)",
            f"reply was not usable JSON ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e
    if campaign.events is None:
        campaign.events = []

    # 6. Random pool — all slots in a single call
    prompt = prompts.random_events_prompt(persona, arc, stats, slots, campaign.request or request)  # resolved data, not the human ask
    result = await _call(send_to_llm, "step 6 (random pool)", prompt)
    try:
        campaign.events.extend(parser.extract_random_events(result, slots))
    except Exception as e:
        raise GenerationError(
            "step 6 (random pool)",
            f"reply was not usable JSON ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e

    return campaign
