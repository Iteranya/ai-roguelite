from dataclasses import dataclass


# AI Generated Scaffold
@dataclass
class Stat:
    id: str = "" 
    name: str = "" # Name of the stat, this is AI Generated
    desc: str = "" # Description of the stat, also AI Generated
    stat_icon_prompt: str = "" # THe prompt an Image Gen would use to generate the icon
    stat_icon_png: str = "" # The location of the png *or* an emoji
    facility_name: str = "" # Name of the facility used to increase stat
    training_desc: str = "" # What training this stat looks like (activities, vibes) — for story flavor text
    high_desc: str = "" # How this reads at a high value — for checkpoint prose
    low_desc: str = "" # How this reads at a low value — for checkpoint prose
    growth_factor: any = None # Any for now, we'll figure it out as thing goes along
    cutin: Image|None = None # 1:1 cut-in image of character training this stat

# --------------------
# MEDIA
#---------------

@dataclass
class Image:
    id: str = "" # The ID (nice to have)
    filename: str|None = None # Name of the character
    type: str|None = None # I forgot how to type enum. Anyway, there are three types. CG, Sprite, and Asset
    prompt: str|None = None # The prompt used to generate this image
    generation_data: str|None = None # The image metadata
    path: str = ""



# ---------------------
# PERSONA
# ---------------------

# This JSON will be generated in either

# A: Multi shot using low param model and GBNF
# B: Single Shot using high param model

# Oh also we're calling these characters 'Persona'
@dataclass
class Persona:
    id: str = "" # The ID of the character (nice to have)
    name: str|None = None # Name of the character
    nickname: str = "" # Editable nickname
    short_desc: str | None = None # This is the description of the character that will be prepended into the LLM when generating flavor texts
    long_desc: str | None = None # This is the lengthy description of the character that will be prepended into the LLM if the player is rich enough
    base_prompt: str | None = None # List of danbooru tag to generate character if OC, just character name and source if popular enough
    appearance: str | None = None # Visual description (hair, eyes, build) — keeps prose + sprite prompts consistent
    speech_style: str | None = None # How they talk (tone, patterns, catchphrases) — for in-character dialogue
    traits: list[str] | None = None # Distilled personality traits, e.g. ["stubborn", "warm-hearted"]
    goal: str | None = None # What they want — drives the campaign arc
    flaw: str | None = None # Their weakness — drives conflict and fail scenes
    sprites: list[Outfit]|None = None
    full_picture:str|None = None


# ---------------------
# VISUAL NOVEL SPRITES
# ---------------------

# No layering. 1 outfit x 1 emotion = 1 unique sprite (pose/body language included)
# e.g. 5 outfits x 6 emotions = 30 sprites

@dataclass
class Emotion:
    id: str = ""
    name: str = "" # happy, sad, angry, etc.
    desc: str = ""
    prompt: str = "" # Expression + pose/body-language tags ONLY (no appearance, no outfit)


@dataclass
class Outfit:
    id: str = ""
    name: str = "" # casual, uniform, battle, etc.
    desc: str = ""
    prompt: str = "" # Outfit tags ONLY (clothes, accessories) — reused in every sprite prompt
    sprites: dict[str, Image] | None = None # emotion_id -> sprite, one per emotion


# ---------------------
# CAMPAIGN / EVENT
# ---------------------

# One Campaign = one full run, generated from a SillyTavern card.
# Ingestion output: 1 Persona + list[Stat] + list[Event].
# The story is just the ordered list[Event] — any length, reorder/remove freely.

@dataclass
class Condition:
    stat_id: str = "" # Stat tested (Stat.id)
    op: str = ">=" # One of: >=  <=  >  <  ==  !=
    value: int = 0 # Compare stat value against this


@dataclass
class StatCheck:
    stat_id: str = "" # Which stat is tested (Stat.id)
    threshold: int = 0 # Stat value needed to pass
    fatal_on_fail: bool = False # True = gate: fail is game over. False = just pass/fail outcomes
    secondary: list[Condition]|None = None # Extra AND thresholds — ALL must pass too (e.g. secondary stat >= 20)
    pass_desc: str = "" # Story hint for what happens on pass
    fail_desc: str = "" # Story hint for what happens on fail
    pass_delta: dict[str, int]|None = None # stat_id -> stat change on pass
    fail_delta: dict[str, int]|None = None # stat_id -> stat change on fail


@dataclass
class Event:
    id: str = ""
    name: str = ""
    desc: str = "" # Short summary of the beat
    story: list[str]|None = None # Story template beats, in order. Any amount.

    # Placement — pick one:
    turn: int|None = None # Hardcoded turn it fires on (e.g. turn 5 of 27). None = random pool.
    chance: float|None = None # Random only: per-turn probability (0.0-1.0) to fire
    once: bool = True # Random only: take out of the pool after firing

    # Logic — all optional, combine freely:
    requires: list[Condition]|None = None # ALL must be true or event doesn't fire (AND)
    check: StatCheck|None = None # Stat test on fire. None = no check (pure story/modifier)
    stat_delta: dict[str, int]|None = None # stat_id -> change applied when it fires (no-check events)
    cg: Image|None = None # Landscape CG of this event happening


@dataclass
class WorldTerm:
    term: str = "" # e.g. a currency, a guild, a place
    definition: str = "" # what it means in this world — glossary entry for builder + narrator


@dataclass
class CampaignRequest:
    # HUMAN -> BUILDER AI input (the requests), resolved by the builder
    # into Campaign.request — the data the CAMPAIGN AI consumes.
    # Required before building; worldbuilding definitions are optional
    # hints — the builder authors the final definitions.
    player_role: str = "" # who the player is (e.g. fixer, coach's assistant, rival handler)
    character_role: str = "" # who the character is in this campaign (arc function, e.g. the disgraced racer)
    relationship: str = "" # player ↔ character (e.g. partners — the player helps the character)
    campaign_request: str = "" # free-text brief: the campaign goal, tone, must-haves, don'ts
    glossary_request: str = "" # free-text ask to the builder: what the glossary should cover (open-ended, NOT a list)
    worldbuilding: list[WorldTerm]|None = None # RESOLVED glossary list in campaign JSON — builder-authored entries


@dataclass
class Campaign:
    id: str = ""
    name: str = ""
    desc: str = ""
    persona: Persona|None = None
    stats: list[Stat]|None = None
    events: list[Event]|None = None # The whole story, in order
    request: CampaignRequest|None = None # Resolved campaign data for the CAMPAIGN AI (roles, relationship, glossary)