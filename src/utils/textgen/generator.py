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

Streaming is the default transport: when the client can stream, every
step consumes SSE chunks (on_chunk fires per chunk, on_step per step)
and only assembles the full text for parsing. Bare callables without
streaming fall back to a plain awaited call.

Failures raise GenerationError: which step died, the underlying error,
and a snippet of what the model actually replied. Never a bare None.
"""

import inspect
from collections.abc import AsyncIterator, Awaitable, Callable

from models import Campaign, CampaignRequest, Persona
from utils.llm import OpenAICompatibleLLM

from . import parser, prompts
from .schedule import design_campaign_schedule

SendToLLM = Callable[[str], Awaitable[str]]
LLM = OpenAICompatibleLLM | SendToLLM
OnChunk = Callable[[str], None]
OnStep = Callable[[str], None]


class GenerationError(RuntimeError):
    """A builder step failed: which step, why, and what came back."""

    def __init__(self, step: str, detail: str = ""):
        self.step = step
        super().__init__(f"{step}: {detail}" if detail else step)


def _snippet(text: str) -> str:
    t = (text or "").strip()
    return repr(t[:400]) + ("…" if len(t) > 400 else "")


def _resolve(llm: LLM) -> tuple[SendToLLM, Callable[[str], AsyncIterator[str]] | None]:
    """(plain call, streaming call or None) for a client or bare callable."""
    if isinstance(llm, OpenAICompatibleLLM):
        return llm.send_to_llm, llm.stream_to_llm
    return llm, getattr(llm, "stream_to_llm", None)


async def _call(send_fn: SendToLLM, stream_fn, step: str, prompt: str,
                on_chunk: OnChunk | None = None,
                on_thinking: OnChunk | None = None) -> str:
    try:
        if stream_fn is not None:
            parts: list[str] = []
            if on_thinking is not None and _wants_reasoning(stream_fn):
                agen = stream_fn(prompt, on_reasoning=on_thinking)
            else:
                agen = stream_fn(prompt)
            async for chunk in agen:
                if chunk:
                    parts.append(chunk)
                    if on_chunk:
                        on_chunk(chunk)
            return "".join(parts).strip()
        return await send_fn(prompt)
    except GenerationError:
        raise
    except Exception as e:
        raise GenerationError(step, f"LLM call failed ({type(e).__name__}: {e})") from e


def _wants_reasoning(fn) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return "on_reasoning" in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _announce(on_step: OnStep | None, step: str) -> None:
    if on_step:
        on_step(step)


async def generate_character_from_text(
    character_text: str,
    llm: LLM,
    on_chunk: OnChunk | None = None,
    on_step: OnStep | None = None,
    on_thinking: OnChunk | None = None,
) -> Persona:
    """Step 1 only: any-format character text -> Persona. Raises GenerationError."""
    send_fn, stream_fn = _resolve(llm)
    step = "step 1 (character facts)"
    _announce(on_step, step)
    result = await _call(send_fn, stream_fn, step,
                         prompts.character_prompt(character_text), on_chunk, on_thinking)
    try:
        return parser.extract_persona(result)
    except Exception as e:
        raise GenerationError(
            step,
            f"reply did not parse ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e


async def generate_campaign_from_character(
    character_text: str,
    llm: LLM,
    total_turns: int = 27,
    seed: int | None = None,
    request: CampaignRequest | None = None,
    on_chunk: OnChunk | None = None,
    on_step: OnStep | None = None,
    on_thinking: OnChunk | None = None,
) -> Campaign:
    """Full chain: character text -> Campaign, step by step.

    Streams by default when the client supports it: on_step fires with
    each step label as it starts, on_chunk with every reply chunk.
    Raises GenerationError naming the failing step (with the model's
    reply attached) instead of returning None.
    """
    send_fn, stream_fn = _resolve(llm)

    # 1. Character facts
    step = "step 1 (character facts)"
    _announce(on_step, step)
    result = await _call(send_fn, stream_fn, step,
                         prompts.character_prompt(character_text), on_chunk, on_thinking)
    try:
        persona = parser.extract_persona(result)
    except Exception as e:
        raise GenerationError(
            step,
            f"reply did not parse ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e

    # 2. Character arc (list)
    step = "step 2 (character arc)"
    _announce(on_step, step)
    prompt = prompts.character_arc_prompt(persona, total_turns, request)
    result = await _call(send_fn, stream_fn, step, prompt, on_chunk, on_thinking)
    arc = parser.extract_list(result)
    if not arc:
        raise GenerationError(
            step,
            f"model returned no arc lines; reply begins {_snippet(result)}")

    # 3. Stats the arc needs
    step = "step 3 (stats)"
    _announce(on_step, step)
    prompt = prompts.stats_prompt(persona, arc, request)
    result = await _call(send_fn, stream_fn, step, prompt, on_chunk, on_thinking)
    stats = parser.extract_stats(result)
    if not stats:
        raise GenerationError(
            step,
            f"model returned no stat blocks (expected 4); reply begins {_snippet(result)}")

    # 4. Campaign schedule (deterministic — no LLM call)
    _announce(on_step, "step 4 (campaign schedule)")
    slots = design_campaign_schedule(stats, total_turns, seed)

    # 5. Scheduled events fill the fixed slots
    step = "step 5 (scheduled events)"
    _announce(on_step, step)
    prompt = prompts.scheduled_events_prompt(persona, arc, stats, slots, request)
    result = await _call(send_fn, stream_fn, step, prompt, on_chunk, on_thinking)
    try:
        campaign = parser.extract_scheduled_campaign(result, persona, stats, slots, request)
    except Exception as e:
        raise GenerationError(
            step,
            f"reply was not usable JSON ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e
    if campaign.events is None:
        campaign.events = []

    # 6. Random pool — all slots in a single call (reads the RESOLVED request)
    step = "step 6 (random pool)"
    _announce(on_step, step)
    prompt = prompts.random_events_prompt(persona, arc, stats, slots, campaign.request or request)
    result = await _call(send_fn, stream_fn, step, prompt, on_chunk, on_thinking)
    try:
        campaign.events.extend(parser.extract_random_events(result, slots))
    except Exception as e:
        raise GenerationError(
            step,
            f"reply was not usable JSON ({type(e).__name__}: {e}); reply begins {_snippet(result)}") from e

    return campaign
