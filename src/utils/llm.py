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
"""

import asyncio
import json
import os
import urllib.error
import urllib.request


class OpenAICompatibleLLM:
    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        model: str = "",
        temperature: float = 0.7,
        timeout: int = 120,
        max_tokens: int | None = 8192,
    ):
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.model = model or os.environ.get("OPENAI_MODEL", "")
        self.temperature = temperature
        self.timeout = timeout
        if max_tokens is None and os.environ.get("OPENAI_MAX_TOKENS"):
            max_tokens = int(os.environ["OPENAI_MAX_TOKENS"])
        self.max_tokens = max_tokens

    async def send_to_llm(self, prompt: str) -> str:
        """Send one prompt, return the reply text."""
        return await asyncio.to_thread(self._send, prompt)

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

    def stream_send(self, prompt: str):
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