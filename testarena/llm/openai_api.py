import json
import os
import urllib.error
import urllib.request

from . import LLMTransport, LLMUnavailable


class OpenAIAPITransport(LLMTransport):
    """Any OpenAI-compatible endpoint: OpenAI, Azure OpenAI, LM Studio, Ollama."""
    name = "openai_api"

    def __init__(self):
        self.base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.key = os.getenv("OPENAI_API_KEY", "")
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    def ask(self, system: str, user: str) -> str:
        if not self.key and "api.openai.com" in self.base:
            raise LLMUnavailable("OPENAI_API_KEY is not set.")
        body = json.dumps({"model": self.model, "temperature": 0.2, "messages": [
            {"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(f"{self.base}/chat/completions", data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read().decode())["choices"][0]["message"]["content"]
        except (urllib.error.URLError, KeyError, IndexError, ValueError, TimeoutError) as e:
            raise LLMUnavailable(f"LLM API call failed: {e}")
