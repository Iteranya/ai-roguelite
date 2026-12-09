"""Campaign builder CLI — character card + request -> campaign JSON.

    uv run builder.py                  # reads ./template.json
    uv run builder.py my_request.json  # custom template
    uv run builder.py --output foo.json --quiet

Edit template.json first: paste the character card, fill the request
(player role, character role, relationship, campaign brief, glossary
request), then run. The builder streams live in your terminal; the
result lands in campaigns/<slug>.json unless --output says otherwise
(a bare filename goes to campaigns/, a path is taken as-is).

Provider defaults mirror serve.py: KoboldCpp at
http://localhost:5001/v1 (model koboldcpp). Override per-template via
"provider", or with OPENAI_BASE_URL / OPENAI_MODEL / OPENAI_TIMEOUT /
OPENAI_MAX_TOKENS env vars. The API key comes from the template, env,
or a local .env — and is never printed.
"""

import argparse
import asyncio
import json
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from models import CampaignRequest, WorldTerm
from utils.llm import OpenAICompatibleLLM
from utils.textgen.generator import GenerationError, generate_campaign_from_character


def _load_key() -> str:
    """API key from env or a local .env (same places serve.py looks)."""
    for var in ("OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        if os.environ.get(var):
            return os.environ[var]
    candidates = [
        ROOT / ".env",
        Path.home() / "AppData/Local/hermes/profiles/nexus/.env",
        Path.home() / ".hermes/.env",
    ]
    for path in candidates:
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                for var in ("OPENAI_API_KEY", "OPENROUTER_API_KEY"):
                    if line.startswith(var + "="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_") or "campaign"


def main() -> int:
    ap = argparse.ArgumentParser(description="Build a campaign JSON from a character card + request (see template.json)")
    ap.add_argument("template", nargs="?", default=str(ROOT / "template.json"),
                    help="request template JSON (default: ./template.json)")
    ap.add_argument("--output", default=None, help="output file (bare filename -> campaigns/)")
    ap.add_argument("--turns", type=int, default=None, help="override total_turns from template")
    ap.add_argument("--seed", type=int, default=None, help="override seed from template")
    ap.add_argument("--quiet", action="store_true", help="don't echo streamed reply text (step lines still show)")
    args = ap.parse_args()

    tpl_path = Path(args.template)
    if not tpl_path.is_file():
        print(f"template not found: {tpl_path}\nCopy template.json, fill it in, then run again.", file=sys.stderr)
        return 2
    tpl = json.loads(tpl_path.read_text(encoding="utf-8"))

    card = (tpl.get("character_card") or "").strip()
    raw_req = tpl.get("request") or {}
    request = CampaignRequest(
        player_role=raw_req.get("player_role") or "",
        character_role=raw_req.get("character_role") or "",
        relationship=raw_req.get("relationship") or "",
        campaign_request=raw_req.get("campaign_request") or "",
        glossary_request=raw_req.get("glossary_request") or "",
        worldbuilding=[
            WorldTerm(term=w.get("term") or "",
                      definition=w.get("definition") or w.get("desc") or "")
            for w in (raw_req.get("worldbuilding") or [])
            if isinstance(w, dict)
        ] or None,
    )

    # Everything beyond the card is required before building.
    missing = []
    if not card or card.startswith("PASTE"):
        missing.append("character_card — paste the card text into the template")
    if not request.player_role.strip(): missing.append("request.player_role")
    if not request.character_role.strip(): missing.append("request.character_role")
    if not request.relationship.strip(): missing.append("request.relationship")
    if not request.campaign_request.strip(): missing.append("request.campaign_request")
    terms = [w for w in (request.worldbuilding or []) if w.term.strip()]
    if not terms and not request.glossary_request.strip():
        missing.append("request.glossary_request — free text: what the builder should define")
    if missing:
        print("Nothing built — fill these in first:", file=sys.stderr)
        for m in missing:
            print(f"  - {m}", file=sys.stderr)
        return 2

    provider = tpl.get("provider") or {}
    llm = OpenAICompatibleLLM(
        base_url=provider.get("base_url") or os.environ.get("OPENAI_BASE_URL", "http://localhost:5001/v1"),
        api_key=provider.get("api_key") or _load_key(),
        model=provider.get("model") or os.environ.get("OPENAI_MODEL", "koboldcpp"),
    )
    total_turns = args.turns or int(tpl.get("total_turns") or 27)
    seed = args.seed if args.seed is not None else tpl.get("seed")

    def on_step(step: str) -> None:
        print(f"\n→ {step}", flush=True)

    def on_chunk(chunk: str) -> None:
        sys.stdout.write(chunk)
        sys.stdout.flush()

    print(f"Building with {llm.model} @ {llm.base_url} …")
    try:
        campaign = asyncio.run(generate_campaign_from_character(
            card, llm, total_turns=total_turns, seed=seed, request=request,
            on_step=on_step, on_chunk=None if args.quiet else on_chunk))
    except GenerationError as e:
        print(f"\nbuild failed — {e} | provider: {llm.model} @ {llm.base_url}", file=sys.stderr)
        return 1

    out = args.output or tpl.get("output")
    if out:
        out_path = Path(out)
        if out_path.parent == Path("."):
            out_path = ROOT / "campaigns" / out_path
        elif not out_path.is_absolute():
            out_path = ROOT / out_path
    else:
        base = campaign.name or (campaign.persona.name if campaign.persona else "") or "campaign"
        out_path = ROOT / "campaigns" / (_slug(base) + ".json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(asdict(campaign), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    glossary = len(campaign.request.worldbuilding or []) if campaign.request else 0
    print(f"\nSaved {out_path} — {campaign.name!r}: "
          f"{len(campaign.events or [])} events, {len(campaign.stats or [])} stats, "
          f"{glossary} glossary terms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
