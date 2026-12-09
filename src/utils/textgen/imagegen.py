"""Image prompt pipeline — fills Image.prompt fields on a Campaign.

Stages (each either one LLM call or a loop of small ones):
  A. Sprites — invent the default outfit + emotion pose/expression
     prompts, then assemble one sprite prompt per emotion in code.
  B. Cut-ins — one action/expression prompt per stat, assembled.
  C. CGs — one scene prompt per event, assembled.

Nothing here renders images — it only produces the prompts, stored on
the dataclasses (Outfit.sprites, Stat.cutin, Event.cg) ready for
whatever image generator comes later.
"""

from models import Campaign, Image, Outfit, Persona

from . import parser
from .generator import LLM, _resolve
from .prompts import image_prompts


# ─────────────────────────────────────────────────────────────────────────────
# Style tails — tweak zone
# ─────────────────────────────────────────────────────────────────────────────

SPRITE_STYLE = "visual novel sprite, full body, standing, transparent background, clean lineart"
CUTIN_STYLE = "square 1:1 composition, upper body, dynamic pose, dramatic lighting"
CG_STYLE = "wide landscape shot, cinematic composition, detailed background, no text"


def _join(*parts: str) -> str:
    """Join prompt fragments, dropping empties and stray punctuation."""
    cleaned = []
    for p in parts:
        p = (p or "").strip().strip(",").rstrip(".").strip()
        if p:
            cleaned.append(p)
    return ", ".join(cleaned)


def _base(persona: Persona) -> str:
    """The character's reusable appearance tags (defined once, on Persona)."""
    return persona.base_prompt or persona.appearance or ""


def _outfit(persona: Persona) -> Outfit | None:
    if persona.sprites:
        return persona.sprites[0]
    return None


# ─────────────────────────────────────────────────────────────────────────────
# A. Sprites — one outfit, one prompt per emotion
# ─────────────────────────────────────────────────────────────────────────────

async def generate_sprite_prompts(campaign: Campaign, llm: LLM) -> Campaign | None:
    persona = campaign.persona
    if persona is None:
        return None
    send_to_llm = _resolve(llm)

    try:
        result = await send_to_llm(image_prompts.outfit_prompt(campaign, persona))
        outfit = parser.extract_outfit(result)

        result = await send_to_llm(image_prompts.emotions_prompt(persona))
        emotions = parser.extract_emotions(result)

        if not outfit.prompt or not emotions:
            return None

        outfit.sprites = {}
        for emotion in emotions:
            prompt = _join(_base(persona), outfit.prompt, emotion.prompt, SPRITE_STYLE)
            outfit.sprites[emotion.id] = Image(
                id=f"sprite_{emotion.id}",
                filename=f"sprite_{emotion.id}.png",
                type="Sprite",
                prompt=prompt,
            )

        persona.sprites = [outfit]
        return campaign
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# B. Cut-ins — one per stat/facility
# ─────────────────────────────────────────────────────────────────────────────

async def generate_cutin_prompts(campaign: Campaign, llm: LLM) -> Campaign | None:
    persona = campaign.persona
    outfit = _outfit(persona) if persona else None
    if persona is None or outfit is None or not campaign.stats:
        return None
    send_to_llm = _resolve(llm)

    try:
        for stat in campaign.stats:
            result = await send_to_llm(image_prompts.cutin_prompt(persona, stat))
            action, expression = parser.extract_cutin_bits(result)

            prompt = _join(_base(persona), outfit.prompt, action, expression, CUTIN_STYLE)
            stat.cutin = Image(
                id=f"cutin_{stat.id}",
                filename=f"cutin_{stat.id}.png",
                type="Asset",
                prompt=prompt,
            )
        return campaign
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# C. CGs — one per event
# ─────────────────────────────────────────────────────────────────────────────

async def generate_cg_prompts(campaign: Campaign, llm: LLM) -> Campaign | None:
    persona = campaign.persona
    outfit = _outfit(persona) if persona else None
    if persona is None or outfit is None or not campaign.events:
        return None
    send_to_llm = _resolve(llm)

    try:
        for event in campaign.events:
            result = await send_to_llm(image_prompts.cg_prompt(campaign, persona, event))
            scene = parser.extract_scene(result)

            prompt = _join(_base(persona), outfit.prompt, scene, CG_STYLE)
            event.cg = Image(
                id=f"cg_{event.id}",
                filename=f"cg_{event.id}.png",
                type="CG",
                prompt=prompt,
            )
        return campaign
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# All of it, in order
# ─────────────────────────────────────────────────────────────────────────────

async def generate_all_image_prompts(campaign: Campaign, llm: LLM) -> Campaign | None:
    """Sprites (defines the outfit) -> Cut-ins -> CGs."""
    result = await generate_sprite_prompts(campaign, llm)
    if result is None:
        return None
    campaign = result

    result = await generate_cutin_prompts(campaign, llm)
    if result is None:
        return None
    campaign = result

    return await generate_cg_prompts(campaign, llm)