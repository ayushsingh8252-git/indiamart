"""Asks a language model for JSON. Groq first; Gemini if Groq is busy, slow or down."""

import asyncio
import json
import logging
from decimal import Decimal
from typing import Any, NamedTuple

import httpx
from arq.connections import ArqRedis
from redis.exceptions import RedisError

from app.config import Settings

log = logging.getLogger("arq.worker")
MILLION = Decimal(1_000_000)


class Answer(NamedTuple):
    data: dict[str, Any] | None  # None if the model did not return a JSON object
    tokens: int
    cost_rupees: Decimal
    provider: str


class Provider(NamedTuple):
    name: str
    url: str
    key: str
    model: str
    timeout: float
    usd_per_million: tuple[Decimal, Decimal]  # input, output
    per_minute: int | None = None
    extra: dict[str, Any] = {}


class Llm:
    def __init__(
        self,
        providers: list[Provider],
        rupees_per_usd: Decimal,
        redis: ArqRedis | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.providers = providers
        self._rate = rupees_per_usd
        self._redis = redis
        self._http = httpx.AsyncClient(transport=transport)

    async def close(self) -> None:
        await self._http.aclose()

    async def _may_call(self, provider: Provider) -> bool:
        if provider.per_minute is None or self._redis is None:
            return True
        key = f"limit:llm:{provider.name}"
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                count, _ = await pipe.incr(key).expire(key, 60, nx=True).execute()
        except (RedisError, OSError):
            return True  # the provider enforces its own limit too
        return count <= provider.per_minute

    async def _call(self, provider: Provider, prompt: str, schema: dict) -> Answer:
        response = await self._http.post(
            provider.url,
            headers={"authorization": f"Bearer {provider.key}"},
            json={
                "model": provider.model,
                "messages": [{"role": "user", "content": prompt}],
                "max_completion_tokens": 800,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "answer", "strict": True, "schema": schema},
                },
                **provider.extra,
            },
        )
        response.raise_for_status()
        body = response.json()
        usage = body.get("usage") or {}
        tokens_in, total = usage.get("prompt_tokens") or 0, usage.get("total_tokens") or 0
        # Thinking tokens are billed as output but not always listed, so count from the total
        tokens_out = max(total - tokens_in, usage.get("completion_tokens") or 0)
        price_in, price_out = provider.usd_per_million
        cost = (tokens_in * price_in + tokens_out * price_out) / MILLION * self._rate
        try:
            data = json.loads(body["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError, ValueError):
            data = None
        data = data if isinstance(data, dict) else None
        return Answer(data, tokens_in + tokens_out, cost, provider.name)

    async def ask(self, prompt: str, schema: dict) -> list[Answer]:
        """Every answer that has to be paid for. Only the last one can be usable."""
        answers: list[Answer] = []
        for provider in self.providers:
            if not await self._may_call(provider):
                continue
            try:
                answer = await asyncio.wait_for(
                    self._call(provider, prompt, schema), provider.timeout
                )
            except httpx.HTTPStatusError as exc:
                log.warning("%s answered %s", provider.name, exc.response.status_code)
                continue
            except (TimeoutError, httpx.HTTPError, ValueError, AttributeError, TypeError) as exc:
                log.warning("%s failed: %s", provider.name, type(exc).__name__)
                continue
            answers.append(answer)
            if answer.data is not None:
                break
        return answers


def make_llm(settings: Settings, redis: ArqRedis | None = None) -> Llm:
    """Without keys there are no providers, and leads are scored by rules only."""
    providers = []
    if settings.groq_api_key:
        providers.append(
            Provider(
                "groq",
                "https://api.groq.com/openai/v1/chat/completions",
                settings.groq_api_key,
                settings.groq_model,
                1.5,  # both timeouts together keep scoring under 3 seconds
                (Decimal("0.17"), Decimal("0.36")),
                settings.groq_requests_per_minute,
                {"reasoning_effort": "low", "include_reasoning": False},
            )
        )
    if settings.gemini_api_key:
        providers.append(
            Provider(
                "gemini",
                "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                settings.gemini_api_key,
                settings.gemini_model,
                1.2,
                (Decimal("0.30"), Decimal("2.50")),
            )
        )
    return Llm(providers, settings.rupees_per_usd, redis)
