"""OpenAI-compatible LLM call — nothing fancy.

Works against anything that speaks POST /v1/chat/completions:
KoboldCpp, Ollama, OpenRouter, Google AI Studio, OpenAI itself.

Usage:
    llm = OpenAICompatibleLLM(
        base_url="http://localhost:11434/v1",   # Ollama
        api_key="",                            # local servers usually skip this
        model="llama3.1:8b",
    )
    campaign = await generate_campaign_from_character(text, llm)

Timeout: none by default. Reasoning models can think for 30+ minutes,
so the only limit is one you set yourself — OPENAI_TIMEOUT=<seconds>
(0 = no timeout), or pass timeout=... to the constructor.
max_tokens: explicit arg wins, else OPENAI_MAX_TOKENS, else 8192.
"""

import asyncio
import inspect
import json
import os
import urllib.error
import threading
import urllib.request


def _reasoning_text(delta: dict) -> str:
    """Thinking text from one SSE delta, across provider shapes:
    reasoning_content / reasoning strings, or reasoning_details parts."""
    for key in ("reasoning_content", "reasoning"):
        v = delta.get(key)
        if isinstance(v, str) and v:
            return v
    parts = []
    for det in delta.get("reasoning_details") or []:
        if isinstance(det, dict):
            t = det.get("text") or det.get("content") or ""
            if t:
                parts.append(t)
    return "".join(parts)


class OpenAICompatibleLLM:
    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        model: str = "",
        temperature: float = 0.7,
        timeout: int | None = None,
        max_tokens: int | None = None,
    ):
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.model = model or os.environ.get("OPENAI_MODEL", "")
        self.temperature = temperature
        if timeout is None and os.environ.get("OPENAI_TIMEOUT"):
            timeout = int(os.environ["OPENAI_TIMEOUT"]) or None
        self.timeout = timeout
        if max_tokens is None:
            max_tokens = int(os.environ["OPENAI_MAX_TOKENS"]) if os.environ.get("OPENAI_MAX_TOKENS") else 8192
        self.max_tokens = max_tokens

    async def send_to_llm(self, prompt: str) -> str:
        """Send one prompt, return the reply text."""
        return await asyncio.to_thread(self._send, prompt)

    async def stream_to_llm(self, prompt: str, on_reasoning=None):
        """Async generator: yield reply chunks as they arrive (SSE upstream).

        The sync stream_send runs in a thread and hands chunks over
        through an asyncio queue, so callers can stream by default
        without blocking the event loop. Reasoning/thinking chunks
        (delta.reasoning_content / reasoning / reasoning_details) are
        NOT yielded as content; they go to on_reasoning(text) instead,
        so a thinking model is visibly thinking, not stalled.
        """
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def produce():
            def _on_reasoning(t):
                loop.call_soon_threadsafe(queue.put_nowait, ("reasoning", t))

            try:
                params = inspect.signature(self.stream_send).parameters
                kwargs = {"on_reasoning": _on_reasoning} if (
                    "on_reasoning" in params
                    or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())) else {}
                for chunk in self.stream_send(prompt, **kwargs):
                    loop.call_soon_threadsafe(queue.put_nowait, ("content", chunk))
            except BaseException as e:  # surfaced to the consumer below
                loop.call_soon_threadsafe(queue.put_nowait, ("error", e))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        threading.Thread(target=produce, daemon=True).start()
        while True:
            item = await queue.get()
            if item is None:
                break
            kind, payload = item
            if kind == "error":
                raise payload
            if kind == "reasoning":
                if on_reasoning:
                    on_reasoning(payload)
                continue
            yield payload

    def _payload(self, prompt: str, stream: bool = False) -> dict:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.temperature,
        }
        if stream:
            payload["stream"] = True
        if self.max_tokens:
            payload["max_tokens"] = self.max_tokens
        return payload

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _send(self, prompt: str) -> str:
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(self._payload(prompt)).encode(),
            headers=self._headers(),
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            raise RuntimeError(f"LLM request failed ({e.code}): {body}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"LLM request failed: {e.reason}") from e

        return data["choices"][0]["message"]["content"].strip()

    def stream_send(self, prompt: str, on_reasoning=None):
        """Yield reply text chunks as the provider generates them (sync)."""
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(self._payload(prompt, stream=True)).encode(),
            headers=self._headers(),
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode(errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        obj = json.loads(data_str)
                    except (ValueError, TypeError):
                        continue
                    choices = obj.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if on_reasoning:
                        rt = _reasoning_text(delta)
                        if rt:
                            on_reasoning(rt)
                    content = delta.get("content")
                    if content is None:
                        content = (choices[0].get("message") or {}).get("content")
                    if content:
                        yield content
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            raise RuntimeError(f"LLM request failed ({e.code}): {body}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"LLM request failed: {e.reason}") from e