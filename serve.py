"""Local server for the HTML game: serves index.html (game),
studio.html (campaign studio), /narrate, and campaign file APIs.

The browser sends each finished game moment; this server builds the
narration prompt (src/utils/textgen/prompts/day_prompts.py) and calls
the LLM with the key kept server-side. Run:  python serve.py
Then open http://127.0.0.1:8000  (studio: http://127.0.0.1:8000/studio)
"""

import argparse
import asyncio
import json
import os
import queue
import re
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from data import _build
from models import CampaignRequest, Event, Persona, Stat, WorldTerm
from utils.llm import OpenAICompatibleLLM
from utils.textgen.generator import GenerationError, generate_campaign_from_character
from utils.textgen.prompts.day_prompts import (
    event_day_prompt,
    gate_day_prompt,
    rest_day_prompt,
    training_day_prompt,
)
from utils.textgen.unused.trainer_prompts import CheckOutcome, TrainerContext, clean_narration

ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "index.html"
STUDIO = ROOT / "studio.html"
CAMPAIGNS_DIR = ROOT / "campaigns"  # drop any campaign .json here


def _load_key() -> str:
    """OpenRouter/OpenAI key from env or a local .env (never the browser)."""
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


# Default provider: local KoboldCpp. Override with OPENAI_BASE_URL /
# OPENAI_MODEL env vars, the --model flag, or the provider panels.
LLM = OpenAICompatibleLLM(
    base_url=os.environ.get("OPENAI_BASE_URL", "http://localhost:5001/v1"),
    api_key=_load_key(),
    model=os.environ.get("OPENAI_MODEL", "koboldcpp"),
    temperature=0.7,
)


_LLM_LOCK = threading.Lock()


def _config_dict() -> dict:
    """Current provider settings — never includes the key itself."""
    return {
        "base_url": LLM.base_url,
        "model": LLM.model,
        "has_key": bool(LLM.api_key),
        "timeout": LLM.timeout,
    }


def _apply_config(payload: dict) -> dict:
    """Update provider/base/model/key in memory. api_key: null=keep,
    ""=clear, any other string=replace."""
    base_url = (payload.get("base_url") or "").strip().rstrip("/")
    model = (payload.get("model") or "").strip()
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("base_url must start with http:// or https://")
    if not model:
        raise ValueError("model is required")
    with _LLM_LOCK:
        LLM.base_url = base_url
        LLM.model = model
        if payload.get("api_key") is not None:
            LLM.api_key = payload["api_key"]
        if "timeout" in payload:
            raw = payload.get("timeout")
            try:
                val = int(raw) if raw not in (None, "") else 0
            except (TypeError, ValueError):
                val = 0
            LLM.timeout = val or None
    return _config_dict()


def _safe_campaign_path(name: str) -> Path:
    """Resolve a bare campaign filename inside campaigns/ (no traversal)."""
    name = (name or "").strip()
    candidate = CAMPAIGNS_DIR / name
    if not name or Path(name).name != name or candidate.suffix != ".json":
        raise ValueError("file must be a plain .json filename")
    return candidate


def _save_campaign(name: str, data) -> dict:
    """Write a campaign JSON into campaigns/ (studio editor save).

    Overwriting keeps a `<file>.bak` copy of the previous version
    (not listed by /campaigns.json, which only globs *.json).
    """
    if not isinstance(data, dict):
        raise ValueError("campaign data must be a JSON object")
    CAMPAIGNS_DIR.mkdir(parents=True, exist_ok=True)
    candidate = _safe_campaign_path(name)
    if candidate.is_file():
        (CAMPAIGNS_DIR / (candidate.name + ".bak")).write_bytes(candidate.read_bytes())
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    candidate.write_text(text, encoding="utf-8")
    return {"file": candidate.name, "bytes": len(text.encode("utf-8"))}


def _delete_campaign(name: str) -> dict:
    candidate = _safe_campaign_path(name)
    if not candidate.is_file():
        raise ValueError("campaign not found")
    candidate.unlink()
    return {"file": candidate.name, "deleted": True}


def _prepare_build(payload: dict):
    """Validate a build payload -> (text, request, total_turns, seed, file|None)."""
    text = (payload.get("character_text") or "").strip()
    if not text:
        raise ValueError("character_text is required — paste the ST card text")
    raw_req = payload.get("request") or {}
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
    missing = []
    if not request.player_role.strip(): missing.append("player's role")
    if not request.character_role.strip(): missing.append("character's role")
    if not request.relationship.strip(): missing.append("relationship (player ↔ character)")
    if not request.campaign_request.strip(): missing.append("campaign brief / goal")
    terms = [w for w in (request.worldbuilding or []) if w.term.strip()]
    if not terms and not request.glossary_request.strip():
        missing.append("a glossary request (free text: what the builder should define)")
    if missing:
        raise ValueError("required before building: " + ", ".join(missing))
    total_turns = int(payload.get("total_turns") or 27)
    seed_raw = payload.get("seed")
    seed = int(seed_raw) if seed_raw not in (None, "") else None
    return text, request, total_turns, seed, (payload.get("file") or "").strip() or None


def _provider_label() -> str:
    return f"{getattr(LLM, 'model', '?')} @ {getattr(LLM, 'base_url', '?')}"


def _finish_build(campaign, file_name: str | None) -> dict:
    name = file_name
    if not name:
        base = campaign.name or (campaign.persona.name if campaign.persona else "") or "campaign"
        slug = re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_") or "campaign"
        name = slug + ".json"
    result = _save_campaign(name, asdict(campaign))
    return {**result, "name": campaign.name,
            "events": len(campaign.events or []),
            "stats": len(campaign.stats or [])}


def _build_campaign(payload: dict) -> dict:
    """Run the full builder chain (generator.py) and save the result.

    Holds _LLM_LOCK for the whole build — minutes on a 4B model — so
    narration waits meanwhile: one user, one model, no interleaving.
    The chain streams internally; this entry point just doesn't
    forward the chunks anywhere.
    """
    text, request, total_turns, seed, file_name = _prepare_build(payload)
    try:
        with _LLM_LOCK:
            campaign = asyncio.run(generate_campaign_from_character(
                text, LLM, total_turns=total_turns, seed=seed, request=request))
    except GenerationError as e:
        raise ValueError(f"{e} | provider: {_provider_label()} "
                         "(check the model is running there and replied in the requested shape)") from e
    except Exception as e:
        raise ValueError(f"{type(e).__name__}: {e} | provider: {_provider_label()}") from e
    if campaign is None:
        raise ValueError(f"builder returned no campaign | provider: {_provider_label()}")
    return _finish_build(campaign, file_name)


def _build_prompt(payload: dict) -> str:
    """Build the narration prompt for this moment (no LLM call yet)."""
    persona = _build(Persona, payload.get("persona") or {})
    event = _build(Event, payload["event"]) if payload.get("event") else None
    wb_raw = ((payload.get("request") or {}).get("worldbuilding") or [])
    worldbuilding = tuple(
        ((w.get("term") or "").strip(),
         (w.get("definition") or w.get("desc") or "").strip())
        for w in wb_raw
        if isinstance(w, dict) and (w.get("term") or "").strip()
    )
    ctx = TrainerContext(
        persona=persona,
        mood=payload.get("mood") or "Neutral",
        energy_hint=payload.get("energy_hint") or "",
        turn=payload.get("turn"),
        stats=tuple(_build(Stat, s) for s in payload.get("stats") or []),
        current_stats=tuple(
            (c.get("name") or "", c.get("level") or "")
            for c in payload.get("current_stats") or []
        ),
        check_results=tuple(
            CheckOutcome(
                stat_name=c.get("stat_name") or c.get("stat_id") or "",
                current=c.get("current") or "",
                required=c.get("required") or "",
                op=c.get("op") or ">=",
                passed=bool(c.get("passed")),
            )
            for c in payload.get("check_results") or []
        ),
        recent_narration=tuple(payload.get("recent_narration") or []),
        history=tuple(payload.get("history") or []),
        event=event,
        trainer_name=payload.get("trainer_name") or "Player",
        trainer_tone=payload.get("trainer_tone") or "Direct order",
        trainer_line=payload.get("trainer_line") or "",
        worldbuilding=worldbuilding,
        player_role=(payload.get("request") or {}).get("player_role") or "",
        character_role=(payload.get("request") or {}).get("character_role") or "",
        relationship=(payload.get("request") or {}).get("relationship") or "",
        action=payload.get("action") or "",
        result=payload.get("result") or "",
    )

    kind = payload.get("kind")
    if kind == "training":
        stat = _build(Stat, payload.get("stat") or {})
        prompt = training_day_prompt(ctx, stat, bool(payload.get("success")),
                                       bool(payload.get("critical")))
    elif kind == "rest":
        prompt = rest_day_prompt(ctx, payload.get("activity") or "Resting")
    elif kind == "gate":
        prompt = gate_day_prompt(ctx, bool(payload.get("passed")))
    else:
        prompt = event_day_prompt(ctx)

    return prompt


def _narrate(payload: dict) -> str:
    """Build the prompt and ask the LLM (non-streaming). Returns prose."""
    prompt = _build_prompt(payload)
    reply = asyncio.run(LLM.send_to_llm(prompt))
    return clean_narration(reply, payload.get("fallback") or "")


class Handler(BaseHTTPRequestHandler):
    wbufsize = 0  # unbuffered: streamed chunks must reach the browser now

    def log_message(self, format, *args):
        pass  # quiet

    def _send(self, code: int, body: bytes, content_type: str):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _narrate_stream(self, payload: dict):
        """SSE: forward provider chunks to the browser as they arrive."""
        prompt = _build_prompt(payload)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def push(obj: dict):
            self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())

        chunks: list[str] = []
        try:
            with _LLM_LOCK:
                for chunk in LLM.stream_send(prompt, on_reasoning=lambda t: push({"thinking": t})):
                    chunks.append(chunk)
                    push({"text": chunk})
            push({"done": True, "text": clean_narration("".join(chunks), payload.get("fallback") or "")})
        except Exception as e:
            try:
                push({"error": str(e)})
            except Exception:
                pass

    def _build_stream(self, payload: dict):
        """SSE build: {step}/{text} events live, then {done,result} or {error}."""
        try:
            text, request, total_turns, seed, file_name = _prepare_build(payload)
        except ValueError as e:
            self._send(400, json.dumps({"error": str(e)}).encode(), "application/json")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def push(obj: dict):
            self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
            self.wfile.flush()

        events: queue.Queue = queue.Queue()

        def worker():
            try:
                with _LLM_LOCK:
                    campaign = asyncio.run(generate_campaign_from_character(
                        text, LLM, total_turns=total_turns, seed=seed, request=request,
                        on_step=lambda s: events.put({"step": s}),
                        on_chunk=lambda c: events.put({"text": c}),
                        on_thinking=lambda t: events.put({"thinking": t})))
                events.put({"step": "saving campaign…"})
                events.put({"done": True, "result": _finish_build(campaign, file_name)})
            except GenerationError as e:
                events.put({"error": f"{e} | provider: {_provider_label()} "
                                     "(check the model is running there and replied in the requested shape)"})
            except Exception as e:
                events.put({"error": f"{type(e).__name__}: {e} | provider: {_provider_label()}"})
            finally:
                events.put(None)

        threading.Thread(target=worker, daemon=True).start()
        while True:
            item = events.get()
            if item is None:
                break
            try:
                push(item)
            except (BrokenPipeError, ConnectionResetError):
                break

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/config":
            body = json.dumps(_config_dict()).encode()
            self._send(200, body, "application/json")
        elif parsed.path == "/campaigns.json":
            files = sorted(p.name for p in CAMPAIGNS_DIR.glob("*.json")) if CAMPAIGNS_DIR.exists() else []
            body = json.dumps({"files": files}).encode()
            self._send(200, body, "application/json")
        elif parsed.path == "/campaign":
            name = (parse_qs(parsed.query).get("file") or [""])[0]
            candidate = CAMPAIGNS_DIR / name
            if name and Path(name).name == name and candidate.suffix == ".json" and candidate.is_file():
                self._send(200, candidate.read_bytes(), "application/json")
            else:
                body = json.dumps({"error": "campaign not found"}).encode()
                self._send(404, body, "application/json")
        elif parsed.path in ("/studio", "/studio.html"):
            if STUDIO.is_file():
                self._send(200, STUDIO.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, b"studio.html not found", "text/plain")
        elif parsed.path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if self.path not in ("/narrate", "/narrate-stream", "/config",
                             "/campaign-save", "/campaign-delete", "/build-campaign",
                             "/build-campaign-stream"):
            self._send(404, b"not found", "text/plain")
            return
        payload: dict = {}
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/config":
                body = json.dumps(_apply_config(payload)).encode()
                self._send(200, body, "application/json")
                return
            if self.path == "/campaign-save":
                body = json.dumps(_save_campaign(payload.get("file") or "",
                                                 payload.get("data"))).encode()
                self._send(200, body, "application/json")
                return
            if self.path == "/build-campaign-stream":
                self._build_stream(payload)
                return
            if self.path == "/build-campaign":
                body = json.dumps(_build_campaign(payload)).encode()
                self._send(200, body, "application/json")
                return
            if self.path == "/campaign-delete":
                body = json.dumps(_delete_campaign(payload.get("file") or "")).encode()
                self._send(200, body, "application/json")
                return
            if self.path == "/narrate-stream":
                self._narrate_stream(payload)
                return
            with _LLM_LOCK:
                text = _narrate(payload)
            body = json.dumps({"text": text}).encode()
            self._send(200, body, "application/json")
        except Exception as e:
            if self.path in ("/config", "/campaign-save", "/campaign-delete", "/build-campaign", "/build-campaign-stream"):
                body = json.dumps({"error": str(e)}).encode()
                self._send(400, body, "application/json")
                return
            # Never break the game: hand back the fallback beats.
            body = json.dumps({"text": payload.get("fallback") or "", "error": str(e)}).encode()
            self._send(200, body, "application/json")


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Roguelite HTML server + narration")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--model", default=None, help="Override LLM model id")
    parser.add_argument("--timeout", type=int, default=None,
                        help="Per-request LLM timeout in seconds (0 = no timeout; default: OPENAI_TIMEOUT env or none)")
    args = parser.parse_args()

    if args.model:
        LLM.model = args.model
    if args.timeout is not None:
        LLM.timeout = args.timeout or None

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Serving http://{args.host}:{args.port}  (model: {LLM.model or 'unset'})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
