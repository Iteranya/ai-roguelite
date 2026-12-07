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
    ):
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.model = model or os.environ.get("OPENAI_MODEL", "")
        self.temperature = temperature
        self.timeout = timeout

    async def send_to_llm(self, prompt: str) -> str:
        """Send one prompt, return the reply text."""
        return await asyncio.to_thread(self._send, prompt)

    def _send(self, prompt: str) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.temperature,
        }

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers=headers,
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