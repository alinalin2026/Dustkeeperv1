"""Provider-agnostic chat clients.

Reader and grader must come from at least two different model families
(brief 5.0). Family is declared explicitly rather than guessed from the model
string, and the runner refuses a same-family reader/grader pairing unless it is
told to allow it, so the independence check cannot be skipped by accident.

No API key is required to import this module. A missing key fails at call time
with a clear message, so the corpus and ablation tooling stay usable offline.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

TIMEOUT = 180


class ModelCallError(RuntimeError):
    pass


@dataclass
class Response:
    text: str
    model: str
    family: str
    latency_s: float
    raw: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)


class Client:
    provider = "abstract"
    family = "abstract"

    def __init__(self, model: str, temperature: float | None = None):
        self.model = model
        self.temperature = temperature

    def complete(self, system: str, user: str, seed: int | None = None) -> Response:
        raise NotImplementedError

    def descriptor(self) -> dict:
        return {"provider": self.provider, "family": self.family,
                "model": self.model, "temperature": self.temperature}


def _post(url: str, payload: dict, headers: dict) -> dict:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise ModelCallError(f"{url} -> HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ModelCallError(f"{url} unreachable: {exc.reason}") from exc


class AnthropicClient(Client):
    provider = "anthropic"
    family = "anthropic"

    def complete(self, system: str, user: str, seed: int | None = None) -> Response:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ModelCallError("ANTHROPIC_API_KEY is not set")
        base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
        payload = {
            "model": self.model,
            "max_tokens": 1500,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        t0 = time.time()
        data = _post(f"{base}/v1/messages", payload, {
            "content-type": "application/json",
            "anthropic-version": "2023-06-01",
            "x-api-key": key,
        })
        text = "".join(b.get("text", "") for b in data.get("content", [])
                       if b.get("type") == "text")
        return Response(text=text, model=self.model, family=self.family,
                        latency_s=round(time.time() - t0, 3), raw=data,
                        usage=data.get("usage", {}))


class OpenAIClient(Client):
    provider = "openai"
    family = "openai"

    def complete(self, system: str, user: str, seed: int | None = None) -> Response:
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ModelCallError("OPENAI_API_KEY is not set")
        base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if seed is not None:
            payload["seed"] = seed
        t0 = time.time()
        data = _post(f"{base}/chat/completions", payload, {
            "content-type": "application/json",
            "authorization": f"Bearer {key}",
        })
        text = data["choices"][0]["message"].get("content") or ""
        return Response(text=text, model=self.model, family=self.family,
                        latency_s=round(time.time() - t0, 3), raw=data,
                        usage=data.get("usage", {}))


class MockClient(Client):
    """Deterministic stand-in used only to exercise the pipeline end to end.

    It does not read the artifact in any meaningful sense: it hashes the inputs
    and emits a canned shape. Output produced with this client is plumbing
    evidence, never data. The runner tags every record it produces with
    dryrun=true and writes it to a separate directory so it can never be
    mistaken for a measurement.
    """

    provider = "mock"
    family = "mock"

    def __init__(self, model: str = "mock-1", temperature: float | None = None,
                 role: str = "reader"):
        super().__init__(model, temperature)
        self.role = role

    def complete(self, system: str, user: str, seed: int | None = None) -> Response:
        digest = hashlib.sha256(f"{seed}|{user}".encode()).hexdigest()
        if self.role == "grader":
            score = int(digest[:2], 16) % 3
            text = json.dumps({
                "score": score,
                "supported_by": [],
                "unsupported_claims": [],
                "justification": "MOCK GRADE - not a measurement.",
            })
        else:
            text = f"MOCK READER OUTPUT - not a measurement. digest={digest[:12]}"
        return Response(text=text, model=self.model, family=self.family,
                        latency_s=0.0, raw={"mock": True})


_PROVIDERS = {
    "anthropic": AnthropicClient,
    "openai": OpenAIClient,
    "mock": MockClient,
}


def build_client(spec: str, temperature: float | None = None,
                 role: str = "reader") -> Client:
    """spec is "provider:model", e.g. "anthropic:claude-sonnet-4-5-20250929"."""
    if ":" not in spec:
        raise ValueError(f'client spec must be "provider:model", got {spec!r}')
    provider, model = spec.split(":", 1)
    if provider not in _PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}; "
                         f"known: {sorted(_PROVIDERS)}")
    if provider == "mock":
        return MockClient(model or "mock-1", temperature, role=role)
    return _PROVIDERS[provider](model, temperature)
