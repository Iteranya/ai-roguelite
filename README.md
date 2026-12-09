# Project Codex: "AI" (Working Title)
### *A Zero-Cost Roguelite Management Sim for Tavern/Chub Character Cards*

> **Development disclosure:** This project is vibe-coded. A substantial
> portion of the code, prompts, and documentation was generated with AI
> coding assistants, under human direction and review.

---

## Architecture Overview

```
 [User's .PNG Card] (Chub/Botbooru/Tavern)
         │
         ▼
 ┌────────────────────────────────────────┐
 │ 1. Ingestion Layer (LLM One-Shot)       │ ──> Compiles card persona into game rules
 └────────────────────────────────────────┘
         │
         ▼
 ┌────────────────────────────────────────┐
 │ 2. The Core Engine (Deterministic Math)│ ──> 100% code-driven stats, rolls, turns
 └────────────────────────────────────────┘
         │  ▲
         │  │ (Trigger data / State changes)
         ▼  │
 ┌────────────────────────────────────────┐
 │ 3. The Narrative Renderer (LLM)        │ ──> Generates in-character flavor & VN scenes
 └────────────────────────────────────────┘
         │
         ▼
 ┌────────────────────────────────────────┐
 │ 4. Card Exporter (Tavern Spec)         │ ──> Saves evolved PNG back to user's drive
 └────────────────────────────────────────┘
```

---

## Development Status

Implemented so far (playable end-to-end in terminal and browser):

* **Data models (`src/models.py`)** — plain dataclasses for the whole
  domain: `Persona` (appearance/speech/traits/goal/flaw), `Stat`
  (training + high/low prose descriptions), `Event`/`StatCheck`/
  `Condition` (scheduled story beats, fatal gates with primary +
  secondary stat requirements, random-pool events, stat modifiers),
  `Campaign` (one full run), plus VN sprite types
  (`Outfit`/`Emotion`/`Image`).
* **Database (`src/data.py`)** — SQLite via Python stdlib. One
  `campaigns` table; each Campaign stored as JSON (WAL mode), full
  CRUD. JSON files in `campaigns/` remain the interchange format the
  game actually loads.
* **LLM client (`src/utils/llm.py`)** — OpenAI-compatible only, stdlib
  `urllib`, no dependencies, streaming included (`stream_send`).
  Works with KoboldCpp, Ollama, OpenRouter, Google AI Studio, or
  OpenAI. Config via constructor args or `OPENAI_BASE_URL` /
  `OPENAI_API_KEY` / `OPENAI_MODEL` env vars. `max_tokens` is sent
  explicitly (default 8192) so local servers don't truncate JSON.
* **Campaign generation chain (`src/utils/textgen/`)** — deliberately
  *not* one-shot, so small (4B-class) models can run it. **The builder
  runs on a 4B model:** the full chain has been executed end-to-end
  on a local 4B (`Huihui-Qwen3-4B-Instruct-2507-abliterated.Q5_K_M`
  via KoboldCpp), producing a complete playable campaign
  (`campaigns/topaz_campaign_kobold_v2.json`). Six steps,
  JSON only at the end:
  1. character facts (labeled lines) → `Persona`
  2. character arc (numbered list over the run's turns)
  3. stats the arc needs (labeled blocks; exactly 4)
  4. **deterministic schedule (`schedule.py`, no LLM)** — the model
     never invents the calendar or the balance. 3 acts with a gate at
     each act end; every gate requires *all four* stats at escalating
     requirement levels (None/Low/Medium/High/Very High) with exact
     thresholds rolled secretly inside each level's band, monotonic
     per stat and squeezed under a growth budget; seeded
     Early/Mid/Steady/Late roles shape which stat spikes when.
     Plus 2 story beats per act and a random pool of 10 slots with
     jittered chances (~3 expected fires per run).
  5. scheduled events (JSON filling the fixed slots; gates must ship
     story beats + pass/fail lines)
  6. random pool (JSON, all slots in one call; diversity rules and a
     stat-id whitelist)
  The parser enforces the schedule after the fact: ids, turns, gate
  stats/thresholds/secondaries are pinned from the slots, random
  events can never be fatal, and missing gate story/pass/fail text is
  filled with fallbacks — balance survives model drift.
* **Live trials** — Mira Sol (skyport kite-racer) through v9, and
  Topaz (debt-recovery manager) generated with both
  `stealth/tinsel-alpha` and a local 4B (`Huihui-Qwen3-4B-Instruct`
  abliterated, KoboldCpp). Generated campaigns live in `campaigns/`;
  dropping a JSON there is enough for the game and studio to see it.
* **Terminal game (`src/controller.py`, `src/view.py`,
  `play_terminal.py`)** — the deterministic 27-turn loop: dawn story
  events → Train/Rest/Recreation → 20% chance of a random event →
  dusk fatal gates. Seeded RNG, levels-only stat display.
* **Browser game (`index.html`, served by `serve.py`)** — same loop
  with buttons, a campaign dropdown that scans `campaigns/`, a Story
  Browser, an AI Provider panel (presets for OpenRouter/Ollama/
  KoboldCpp/OpenAI/Google + custom endpoint; the key stays
  server-side), and token-streamed narration with a live status
  indicator.
* **Runtime narration (`day_prompts.py`, reusing the `trainer_prompts.py` partner-POV assembly)**
  — the engine resolves the moment first; the LLM only flavours
  prose and never sees exact numbers (stat *levels* only). Two prompt
  sets: the original third-person narration (kept as fallback) and
  the partner-POV set `serve.py` currently routes to — the player is
  in-scene as "you", implied only to help the character, with
  opening turns spent sizing the partner up. Continuity comes from
  recent prose (last 4 turns) plus an established-facts ledger
  (last 3). Per-kind word budgets; narration off or failed falls
  back to template beats.
* **Campaign Studio (`studio.html`, at `/studio`)** — a glorified
  JSON editor: open/save/save-as/duplicate/delete/import/export
  campaign files; edit Overview, Persona, Stats, and Events (beats,
  conditions, checks, deltas); raw JSON view; live validation panel
  (duplicate ids, unknown stat refs, gates without story). Saves
  write straight into `campaigns/` and keep the previous version as
  a `.bak`.
* **Prompt flowchart (`docs/prompt_flow.mmd` / `docs/prompt_flow.html`)** —
  Mermaid diagram of the whole pipeline above.
* **Image prompt pipeline (`image_prompts.py` + `imagegen.py`)** —
  generates *prompts*, not images yet (sprites: one outfit × 6
  emotions; cut-ins per stat; one CG scene prompt per event).

Not yet built:

* PNG card parsing (tEXt/iTXt `chara` chunk) and evolved-card
  export — input is currently raw text/JSON
* Actual image rendering (prompts are stored; `Image.path` is empty)
* Single-fork event choices (designed under Milestone 1B, deferred)
* Save/resume mid-run; support-card placement / bond system
  (Phase 2 design item)

## Running it

```
python serve.py            # game: http://127.0.0.1:8000/ · studio: /studio
python play_terminal.py campaigns/topaz_campaign_v2.json
```

Drop any campaign JSON into `campaigns/` — no registry edits needed.
The provider defaults to `stealth/tinsel-alpha` on OpenRouter with
the key read from env/`.env` server-side only, and can be changed
from the game page's AI Provider panel.

Current layout:

```
src/
  models.py            dataclasses (domain)
  data.py              SQLite Campaign CRUD
  controller.py        terminal game loop
  view.py              terminal printing/prompts (view only)
  utils/
    llm.py             OpenAI-compatible client (streaming)
    textgen/
      prompts.py       generation chain templates (tweak zone)
      schedule.py      deterministic campaign schedule (no LLM)
      parser.py        simple-format + JSON parsers, slot enforcement
      generator.py     6-step campaign pipeline
      unused/narration_prompts.py  archived third-person set (not routed)
      day_prompts.py        full-day scene prompts (routed by serve.py)
      trainer_prompts.py    short-scene partner-POV variant + shared helpers
      image_prompts.py image prompt templates (tweak zone)
      imagegen.py      sprite/cutin/CG prompt pipeline
campaigns/             campaign JSON files (drop-in, no registry)
index.html             browser game
studio.html            Campaign Studio editor (/studio)
serve.py               game + studio server, /narrate(-stream), /config
play_terminal.py       terminal game launcher
docs/                prompt-engineering flowchart + audit artifacts
```

---

## Roadmap

**Status: Terminal MVP and the first web version are playable.**
The deterministic loop, AI narration, and campaign studio are done;
what remains is ingestion, images, and depth features.

### Milestone 1A — Terminal core loop (deterministic, no LLM) ✅ done

- [x] Load a campaign (JSON file from `campaigns/`, or SQLite via `data.py`)
- [x] Run state: current turn, stat values, energy, mood, event history
- [x] Turn loop: dawn story events → player action (Train a stat /
      Rest / Recreation) → 20% random-event roll → dusk gates
- [x] Scheduled story events resolve on their turn; random pool uses
      a seeded RNG (same seed = same run)
- [x] `requires` conditions, multi-stat `StatCheck`s (primary +
      secondaries), stat deltas; failed fatal gate ends the run
- [x] Finale: surviving the final gate completes the campaign with a
      summary (stats, events seen, trainings/rests/failures)
- [x] Terminal view/controller (`view.py` / `controller.py`) behind
      the `play_terminal.py` launcher
- [ ] Optional save/resume a run mid-campaign — not built yet

### Milestone 1B — AI flavouring during play ✅ mostly done (forks deferred)

- [x] **LLM narration after resolution:** the engine decides the
      outcome first (actions, rolls, checks, deltas); the narrator
      only plays the scene — partner-POV prompts in
      `day_prompts.py` (routed by `serve.py`; each turn written as one full day in paragraphs), third-person set
      set archived in `unused/`. The model never
      sees exact numbers, only stat levels and qualitative hints.
- [x] Continuity: recent prose (last 4 turns) + established-facts
      ledger (last 3) are fed back into every prompt; opening turns
      establish the partner dynamic.
- [x] Streaming: narration tokens stream into the browser log live
      (`/narrate-stream` SSE); a status indicator shows while the
      model is writing.
- [x] Fallback: narration off, server down, or empty reply → print
      the template beats instead. The game plays identically.
- [ ] **Single fork per event** — designed (one decision, two
      options, reconverging paths, engine-resolved) but deferred;
      revisit after PNG ingestion.

Acceptance (met): a full campaign plays start-to-finish in both the
terminal and the browser; the same seed reproduces the same
mechanical run; narration can be turned off without changing any
outcome; fatal gates actually end runs; campaigns are editable in
the Campaign Studio and picked up by the game with no rebuild.

### Later milestones (in order)

1. **PNG ingestion** — parse a real SillyTavern card PNG and feed its
   text into the existing generation chain; evolved-card PNG export
   after runs work. (Next priority.)
2. **Image rendering** — actually generate sprite/cutin/CG files from
   the stored prompts and fill in `Image.path`.
3. **Single-fork events + save/resume** — the deferred 1B items.
4. **Support cards / bond system** — Phase 2 design item: place up
   to 3 support cards per turn; bond unlocks boosted gains.
5. **Accounts/cloud** — only if ever needed; local SQLite/JSON is
   the current foundation.

---

## Phase 0: Zero-Cost Technical Foundation

**Goal:** Zero dollars spent. No credit cards, no paid APIs.

* **Target Platform:** Web (HTML5/TypeScript/React or lightweight single-page app).
  * *Why Web?* PNG metadata extraction in JavaScript takes about 15 lines of code, and it runs in any browser without installation.
* **LLM Backend Support (User-Provided):**
  * **Option A (Local / 100% Free & Offline):** Connect to a local instance of **KoboldCpp** or **Ollama** via OpenAI-compatible endpoints (`http://localhost:5001/v1`).
  * **Option B (Free Cloud):** Support **Google AI Studio API** (free-tier Gemini Flash gives hundreds of requests per day with no credit card required) or free models on **OpenRouter**.

---

## Phase 1: Card Ingestion & The "Compiler"

**Goal:** Turn an arbitrary character card into a structured game preset.

1. **Card Parsing:**
   * Read the `tEXt` or `iTXt` chunk of the imported PNG.
   * Parse the `chara` JSON payload (Character Card V2 / V3 spec: `name`, `personality`, `description`, `scenario`).
2. **The "Game Setup" Prompt (One-shot LLM call):**
   * Feed the persona into the LLM with a strict JSON Schema:
     * 4 contextual **Stat Names** (e.g., *Speed/Power* for athletes, *Deduction/Patience* for detectives, *Arcana/Willpower* for mages).
     * 1 **Resource Pool Name** (e.g., *Stamina*, *Sanity*, *Stress*).
     * 4 **Training Facilities** mapped to the 4 stats.
     * 3–4 **Checkpoint Trials** distributed across the run (e.g., Turn 10, Turn 20, Turn 30).
     * 1 **Final Climax Event** (The endgame objective).
3. **Engine Translation:**
   * Store these labels as aliases pointing to backend variables: `slot_1`, `slot_2`, `slot_3`, `slot_4`, and `energy`.

---

## Phase 2: The Headless Engine (Pure Math, No AI)

**Goal:** A fully playable, text-only state machine running entirely in deterministic code.

1. **Calendar Budget:**
   * Set run duration: e.g., 36 turns (3 "years" of 12 turns, or 36 weeks).
2. **Action Economy:**
   * **Train:** Increases targeted stat by $+X$, depletes `Energy` by $-Y$.
   * **Rest:** Restores `Energy` by $+Y$.
   * **Recreation:** Small energy recovery + boosts `Mood` (-2 to +2 multiplier).
3. **Risk & Failure Curve:**
   * Formula: $\text{Failure Rate \%} = \max(0, (100 - \text{Energy}) \times 0.75)$.
   * A failed check reduces stats, drops Mood, or applies a temporary status debuff (e.g., *Burnt Out*).
4. **Support Placement RNG:**
   * Allow the player to load up to 3 "Support Cards" (other cards from their folder).
   * Each turn, randomly disperse support cards into training rooms.
   * Training in a room with a support card raises **Bond/Friendship**. At 100% bond, unlocks double stat gains (the "Rainbow" state).
5. **Checkpoint Thresholds:**
   * At designated turns, check if `Target_Stat >= Benchmark`.
   * Calculate **Degree of Success**: *Critical Pass, Narrow Pass, Costly Fail, Catastrophic Fail*.

---

## Phase 3: The Narrative Renderer

**Goal:** Turn cold numerical triggers into atmospheric visual novel prose.

1. **Micro-Event Prompts (Fast, 1–2 sentences):**
   * Triggered on daily training:
     * Inputs: `Character Persona`, `Training Name`, `Success/Fail`, `Mood`.
     * Task: Output a quick 1-sentence reaction to the training result.
2. **Checkpoint / Trial Prompts (Cinematic, 2 paragraphs):**
   * Triggered on trials:
     * Inputs: `Character Persona`, `Event Name`, `Degree of Success`, `Current Energy/Mood`.
     * Task: Output a dramatic scene depicting how they handled the trial using their stats.
3. **Tone Guardrails:**
   * System instruction: *"You are an impartial narrator describing actions in a visual novel. Keep the exact mechanical outcome intact; do not rewrite history."*

---

## Phase 4: Climax & Card Evolution (The Loop Closure)

**Goal:** Reward the player with an ending and an updated, exportable card.

1. **The Final Climax:**
   * The final turn triggers the Grand Challenge (the substitute for Umamusume's *URA Finals*).
   * Evaluates all stats combined against the final difficulty curve.
2. **The Epilogue Scene:**
   * The LLM generates a personalized VN ending (Triumph, Bittersweet Victory, or Tragic Defeat) based on the run's complete stat portfolio.
3. **Card Mutation & Re-Export:**
   * The LLM receives the character's original `personality`/`description` and appends a concise **"Run Legacy"** section:
     * New earned perks (e.g., *Veteran Marksman*, *Unshakable Will*).
     * Narrative scars or milestones from the run.
   * The engine packages this updated JSON back into the PNG chunk.
   * Automatic file download: `[CharacterName]_Evolved.png`.
   * **Meta-Progression:** This exported card can now be used as a high-tier Support Card for future trainees, or imported into SillyTavern for chatting!

---

## Phase 5: UI & Game Feel ("The Juice")

**Goal:** Make clicking buttons feel like an arcade game, not an admin panel.

* **VN Aesthetic:** Clean visual novel layout—character portrait on the left, event feed/prose box at the bottom, stat dashboard at the top.
* **Punchy Animations:**
  * Animated progress bars that "fill" when stats increase.
  * Big colorful numbers popping up ($+15$ Tech-Savvy!).
  * Failure alarms (screen shake and red flash when a training failure rolls).
* **Streaming Text:** Stream the LLM text token-by-token with a retro typewriter sound effect.