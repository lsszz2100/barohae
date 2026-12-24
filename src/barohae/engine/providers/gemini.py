"""Google Gemini `streamGenerateContent` (SSE) over httpx."""

from __future__ import annotations

import asyncio
import re
import time
from typing import AsyncIterator, Sequence

from ...lang import t
from ..redact import redact_provider_text
from ._http import sse_json
from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec


def default_thinking(model: str) -> dict | None:
    """Lowest-latency thinking setting for a control loop."""
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", model)
    major = int(m.group(1)) if m else 2
    minor = int(m.group(2)) if m and m.group(2) is not None else 0
    if major >= 4:
        if any(tag in model for tag in ("live", "image", "tts", "embedding", "decision")):
            return None
        return {"thinkingLevel": "low"}
    if "flash" not in model:
        return None
    if major < 3:
        return {"thinkingBudget": 0}
    if major == 3 and minor >= 8:
        return {"thinkingLevel": "low"}
    return {"thinkingLevel": "minimal"}


THINKING_HEADROOM = 2048
MAX_OUTPUT_CAP = 32768


def output_budget(max_tokens: int, thinking: dict | None) -> int:
    """maxOutputTokens for a turn of `max_tokens` visible tokens."""
    if thinking and (thinking.get("thinkingBudget") == 0 or thinking.get("thinkingLevel") == "minimal"):
        return max_tokens
    return max(max_tokens, min(max_tokens + THINKING_HEADROOM, MAX_OUTPUT_CAP))


def build_payload(messages: list[Message], images: Sequence[Frame], max_tokens: int, thinking: dict | None) -> dict:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    contents: list[dict] = []
    for m in messages:
        if m.role == "system":
            continue
        role = "model" if m.role == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m.content}]})
    if images:
        if not contents or contents[-1]["role"] != "user":
            contents.append({"role": "user", "parts": []})
        parts = [{"inline_data": {"mime_type": f.mime, "data": f.b64()}} for f in images]
        contents[-1]["parts"] = parts + contents[-1]["parts"]
    gen: dict = {"maxOutputTokens": output_budget(max_tokens, thinking), "temperature": 0.2}
    if thinking:
        gen["thinkingConfig"] = dict(thinking)
    payload: dict = {"contents": contents, "generationConfig": gen}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    return payload


def _drop_thinking_for_retry(payload: dict, exc: ProviderError) -> bool:
    """Retry a bad request once, reusing the frames encoded for this turn."""
    if not str(exc).startswith("HTTP 400 from "):
        return False
    return payload["generationConfig"].pop("thinkingConfig", None) is not None


# Free keys have a separate quota for each model, so another one can go on at once.
FREE_MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash")
DAY_BLOCK_S = 3600.0  # ask again after an hour; the daily quota starts anew at midnight Pacific time
MINUTE_S = 60.0
blocked: dict[str, float] = {}  # model -> when it may be asked again


def quota(exc: ProviderError) -> tuple[bool, float]:
    """From a 429 answer: whether the key is a free one, and for how long the model is blocked."""
    free = "FreeTier" in exc.body or "free_tier" in exc.body
    if "PerDay" in exc.body or re.search(r"limit: 0\b", exc.body):
        return free, DAY_BLOCK_S
    wait = re.search(r'"retryDelay":\s*"([\d.]+)s"', exc.body) or re.search(r"retry in ([\d.]+)s", exc.body)
    return free, min(float(wait[1]) + 0.5, MINUTE_S) if wait else exc.retry_after or 5.0


class GeminiProvider:
    supports_images = True
    supports_audio_in = True
    coordinate_space = "norm1000"

    def __init__(self, model: str, api_key: str | None, base_url: str, thinking: dict | None | str = "auto"):
        self.model = model.removeprefix("models/")
        self.name = f"gemini:{self.model}"
        self._key = api_key
        self.base_url = base_url
        self.thinking = default_thinking(self.model) if thinking == "auto" else thinking
        self.timing = StreamTiming()
        self.notice = lambda text: None  # tells the user why it takes longer

    def _use(self, model: str) -> None:
        self.model = model
        self.name = f"gemini:{model}"
        self.thinking = default_thinking(model)

    async def _after_limit(self, exc: ProviderError) -> bool:
        """Go on with another free model, or wait when the limit ends within a minute. False: nothing helps now."""
        free, wait = quota(exc)
        now = time.monotonic()
        blocked[self.model] = now + wait
        choices = [self.model, *(m for m in FREE_MODELS if m != self.model)] if free else [self.model]
        model = min(choices, key=lambda m: blocked.get(m, 0.0))
        wait = blocked.get(model, 0.0) - now
        if wait > MINUTE_S:
            return False
        if wait > 0:
            self.notice(t(f"사용 한도 때문에 {wait:.0f}초 기다리는 중…", f"Usage limit: waiting {wait:.0f} s…"))
            await asyncio.sleep(wait)
        elif model != self.model:
            self.notice(t(f"한도가 차서 {model} 모델로 이어서 하는 중…", f"Usage limit: going on with {model}…"))
        if model != self.model:
            self._use(model)
        return True

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self._key:
            raise ProviderError("no Gemini API key (set GEMINI_API_KEY)")
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}
        self.timing = StreamTiming()
        payload = build_payload(messages, images, max_tokens, self.thinking)
        retried = False
        limits = 0
        while True:
            yielded = False
            url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse"
            try:
                async for ev in sse_json(
                    url,
                    headers=headers,
                    payload=payload,
                    timing=self.timing,
                    base_url=self.base_url,
                    model_spec=self.name,
                ):
                    if "error" in ev:
                        err = ev["error"] if isinstance(ev["error"], dict) else {}
                        status = err.get("status", "unknown")
                        detail = redact_provider_text(str(err.get("message") or ""))[:200]
                        raise ProviderError(f"Gemini error: {status}" + (f": {detail}" if detail else ""))
                    for cand in ev.get("candidates", []):
                        for part in cand.get("content", {}).get("parts", []):
                            text = part.get("text")
                            if text and not part.get("thought"):
                                self.timing.mark_token()
                                if not yielded:
                                    yielded = not retried or not text.isspace()
                                yield text
                        if cand.get("finishReason") == "MAX_TOKENS":
                            self.timing.truncated = True
                    usage = ev.get("usageMetadata")
                    if usage:
                        self.timing.input_tokens = usage.get("promptTokenCount")
                        self.timing.output_tokens = usage.get("candidatesTokenCount")
            except ProviderError as exc:
                if exc.status == 404 and limits and not yielded:
                    exc.body = "free_tier limit: 0"  # this key does not have the other model
                    exc.status = 429
                if exc.status == 429 and not yielded and limits < 5 and await self._after_limit(exc):
                    limits += 1
                    payload = build_payload(messages, images, max_tokens, self.thinking)
                    self.timing = StreamTiming()
                    continue
                if not yielded and _drop_thinking_for_retry(payload, exc):
                    retried = True
                    self.timing = StreamTiming()
                    continue
                raise
            if retried and yielded:
                self.thinking = None
            self.timing.mark_done()
            return


def create(model: str, config) -> GeminiProvider:
    return GeminiProvider(model, config.api_key("gemini"), config.base_url("gemini"))
