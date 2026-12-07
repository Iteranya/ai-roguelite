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

Implemented so far (Python core; web UI comes later):

* **Data models (`src/models.py`)** — plain dataclasses for the whole
  domain: `Persona` (with appearance/speech/traits/goal/flaw for story
  generation), `Stat` (with training + high/low prose descriptions),
  `Event`/`StatCheck`/`Condition` (scheduled story beats, fatal gates,
  random-pool events, stat requirements and modifiers), `Campaign`
  (one full run: Persona + Stats + Events), plus VN sprite types
  (`Outfit`/`Emotion`/`Image`).
* **Database (`src/data.py`)** — SQLite via Python stdlib. One
  `campaigns` table; each Campaign is stored as a JSON blob (WAL
  mode). Full CRUD: `create_campaign`, `get_campaign`,
  `list_campaigns`, `update_campaign`, `delete_campaign`. JSON files
  remain the export/interchange format; PocketBase is a possible
  later move if accounts/cloud hosting are ever needed.
* **LLM client (`src/utils/llm.py`)** — OpenAI-compatible only, stdlib
  `urllib`, no dependencies. Works with KoboldCpp, Ollama, OpenRouter,
  Google AI Studio, or OpenAI. Config via constructor args or
  `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_MODEL` env vars.
* **Campaign generation chain (`src/utils/textgen/`)** — deliberately
  *not* one-shot, so small (4B-class) models can run it. Five steps,
  JSON only at the end:
  1. character facts (labeled lines) → `Persona`
  2. character arc (numbered list over the run's turns)
  3. stats the arc needs (labeled blocks; exactly 4)
  4. event skeleton (one line per event: turn/kind/gate threshold)
  5. final campaign JSON assembled from all of the above
  Templates live in `prompts.py` (tweak zone); parsing in `parser.py`.
* **Image prompt pipeline (`image_prompts.py` + `imagegen.py`)** —
  generates *prompts*, not images yet. Prompts are assembled from
  reusable parts: character `base_prompt` + one default `Outfit.prompt`
  + per-item fragment + style tail.
  * Sprites: one outfit × 6 emotions; each fragment is pose/expression
    only (no appearance/outfit), stored on `Outfit.sprites`.
  * Cut-ins: one per stat/facility (1:1), stored on `Stat.cutin`.
  * CGs: one landscape scene prompt per event, stored on `Event.cg`.
* **Live trial** — the chain was run end-to-end on a free OpenRouter
  model (`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`) with an
  invented character card (Mira Sol, skyport kite-racer). Result:
  `mira_sol_campaign.json` in the project root — complete Persona,
  4 stats, 15 events in ~3 minutes. Known issues spotted: the arc
  spent its finale early (turns 20–21 of 27), and one random event's
  `stat_delta` came back in the wrong shape.

Not yet built:

* PNG card parsing (tEXt/iTXt `chara` chunk) and evolved-card export
* The deterministic core engine / game loop (`controller.py`, `view.py`
  are still placeholders)
* Narrative renderer + single-fork event choices (planned inside the
  Terminal MVP, Milestone 1B — after the core loop)
* Actual image rendering (prompts are stored; `Image.path` is empty)
* Web frontend/API (target platform is web; decided: Python + SQLite
  backend, JSON for export)

Current layout:

```
src/
  models.py            dataclasses (domain)
  data.py              SQLite Campaign CRUD
  controller.py        (placeholder)
  view.py              (placeholder)
  utils/
    llm.py             OpenAI-compatible client
    textgen/
      prompts.py       campaign chain templates (tweak zone)
      parser.py        simple-format + JSON parsers
      generator.py     5-step campaign pipeline
      image_prompts.py image prompt templates (tweak zone)
      imagegen.py      sprite/cutin/CG prompt pipeline
mira_sol_campaign.json sample output from the live trial
```

---

## Roadmap

**Immediate priority: Terminal MVP.** A playable text-only version in
the terminal comes next — before any visual rendering, image display,
or web UI work. Build order inside the MVP: the deterministic loop
first, then the AI "flavoring" layer on top of it.

### Milestone 1A — Terminal core loop (deterministic, no LLM)

Goal: run one complete campaign (e.g. 27 turns) from start to finish
in the terminal, with all mechanics resolved by code.

- [ ] Load a campaign (JSON file or from SQLite via `data.py`)
- [ ] Run state: current turn, stat values, energy, event history
- [ ] Turn loop: show status → player picks an action →
      actions include Train (choose a stat/facility), Rest, Recreation
- [ ] Resolve scheduled story events on their turn (print story beats
      as plain text for now)
- [ ] Resolve random-pool events with a seeded RNG (deterministic
      per seed, so runs are reproducible)
- [ ] Apply `requires` conditions, `StatCheck`s, and stat deltas;
      a failed fatal gate ends the run (game over → retry)
- [ ] Finale: surviving the final turn/gate gives an ending summary
- [ ] Terminal view/controller (`view.py` / `controller.py`)
- [ ] Optional if easy: save/resume a run mid-campaign

### Milestone 1B — AI flavoring during play

Goal: flavor the loop's outcomes with LLM narration and give events
one branching decision — without handing the campaign structure to
the AI.

- [ ] **Single fork per event:** an eligible story/random event may
      present exactly one decision with two options (e.g. safe route
      vs. a stat-checked risky route). Both options reconverge to the
      main timeline — no global branching graph / FSM; only state
      (stats, energy, mood, history) differs. Fatal gates stay fixed
      tests in this version.
- [ ] Player sees each option's description and requirement/check
      before choosing; the engine resolves the chosen option
      deterministically (requirements, check, deltas, mood/energy).
- [ ] **LLM narration after resolution:** the engine decides the
      mechanical outcome first; the narrator then writes flavor prose
      from the persona (voice/goal/flaw), the event beats, the chosen
      option, and the exact result — never rewriting the outcome.
      Scope for MVP: events, forks, and gates.
- [ ] Fallback: if narration is disabled or the LLM call fails, print
      the template beats/mechanical result lines instead.
- [ ] Generation side: mark fork events in the skeleton step and
      expand exactly two options in the final JSON step; validate at
      parse time (unique ids, valid stat refs, both paths reconverge).

Acceptance: a full campaign can be played start-to-finish in the
terminal from `mira_sol_campaign.json`; the same seed reproduces the
same mechanical run; fork choices visibly change state but not the
timeline; narration can be turned off and the game still plays
identically; fatal gates actually end runs.

### Later milestones (in order)

2. **PNG ingestion** — parse a real SillyTavern card PNG and feed its
   text into the existing generation chain; evolved-card PNG export
   after runs work.
3. **Image rendering** — actually generate sprite/cutin/CG files from
   the stored prompts and fill in `Image.path`.
4. **Web version** — API + frontend over the proven terminal mechanics.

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