"""Small shared HTTP helpers for adapters (httpx only, no vendor SDKs)."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

import httpx

from ..config import _is_loopback
from ..redact import redact_provider_text
from .base import ProviderError, StreamTiming, parse_retry_after

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
LOCAL_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)


def timeout_for(url: str) -> httpx.Timeout:
    """LOCAL_TIMEOUT for a loopback server, DEFAULT_TIMEOUT for anything else."""
    try:
        host = httpx.URL(url).host
    except Exception:
        return DEFAULT_TIMEOUT
    return LOCAL_TIMEOUT if host and _is_loopback(host) else DEFAULT_TIMEOUT


USER_AGENT = "barohae/0.1"

_clients: dict[str, tuple[asyncio.AbstractEventLoop, httpx.AsyncClient]] = {}


def _origin(url: str) -> str:
    """Keep local and remote pools separate without caching paths or query strings."""
    target = httpx.URL(url)
    return f"{target.scheme}://{target.netloc.decode('ascii')}"


def client(base_url: str = "") -> httpx.AsyncClient:
    """One pooled client per base URL and event loop so TLS sessions are reused."""
    loop = asyncio.get_running_loop()
    entry = _clients.get(base_url)
    if entry is None or entry[0] is not loop or entry[1].is_closed:
        c = httpx.AsyncClient(
            timeout=timeout_for(base_url),
            headers={"user-agent": USER_AGENT},
            trust_env=not _is_loopback(httpx.URL(base_url).host),
        )
        _clients[base_url] = (loop, c)
    else:
        c = entry[1]
    return c


async def aclose_all() -> None:
    """Close this loop's pooled clients."""
    loop = asyncio.get_running_loop()
    for key in [k for k, (owner, _) in _clients.items() if owner is loop]:
        await _clients.pop(key)[1].aclose()


def _safe_error_text(body: bytes, limit: int = 400) -> str:
    """Error message only, with credentials scrubbed."""
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text)
        err = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(err, list) and err and isinstance(err[0], dict):
            err = err[0].get("error", err[0])
        if isinstance(err, dict):
            text = str(err.get("message") or err.get("type") or err.get("status") or err)
            code = err.get("code") or err.get("status")
            if isinstance(code, (str, int)) and str(code) not in text:
                text = f"{text} ({code})"
        else:
            text = str(err)
    except (ValueError, AttributeError):
        pass
    return redact_provider_text(text)[:limit]


async def _sse_data(resp: httpx.Response) -> AsyncIterator[str | None]:
    """Mark event boundaries with None, including a missing final blank line."""
    saw_data = False
    async for line in resp.aiter_lines():
        if not line:
            yield None
        elif line.startswith("data:"):
            data = line[5:].strip()
            if not data:
                continue
            saw_data = True
            if data == "[DONE]":
                break
            yield data
    if not saw_data:
        kind = resp.headers.get("content-type", "").split(";")[0] or "no content type"
        raise ProviderError(f"{resp.url.host} sent no stream events (reply type {kind})")
    yield None


def model_not_found_hint(model_spec: str) -> str:
    """After a 404: which model Barohae asked for, and where that name is set."""
    vendor = model_spec.partition(":")[0]
    return (
        f' Barohae asked this server for the model "{model_spec}", from the `provider` setting.'
        " Pick a model the server has: in the app, Settings > Models; in ~/.config/barohae/config.toml,"
        f' provider = "{vendor}:<model name>".'
    )


async def sse_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timing: StreamTiming | None = None,
    base_url: str = "",
    model_spec: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """POST `payload` and yield each SSE `data:` JSON object as it arrives."""
    c = client(base_url or _origin(url))
    async with c.stream("POST", url, headers=headers, json=payload) as resp:
        if timing:
            timing.mark_headers()
        if resp.status_code >= 400:
            body = await resp.aread()
            text = f"HTTP {resp.status_code} from {httpx.URL(url).host}: {_safe_error_text(body)}"
            if resp.status_code == 404 and model_spec:
                text += model_not_found_hint(model_spec)
            error = ProviderError(
                text,
                status=resp.status_code,
                retry_after=parse_retry_after(resp.headers.get("retry-after")),
            )
            error.body = body.decode("utf-8", "replace")
            raise error
        pending: list[str] = []
        async for data in _sse_data(resp):
            if data is None:
                if not pending:
                    continue
                raw = "\n".join(pending)
                pending.clear()
            elif pending:
                pending.append(data)
                continue
            else:
                raw = data
            try:
                event = json.loads(raw)
            except json.JSONDecodeError as exc:
                if data is not None and exc.pos == len(raw):
                    pending.append(data)
                continue
            if isinstance(event, dict):
                yield event


async def post_json(
    url: str, *, headers: dict[str, str], payload: dict[str, Any], base_url: str = "", timeout: float | None = None
) -> dict[str, Any]:
    c = client(base_url or _origin(url))
    resp = await c.post(url, headers=headers, json=payload, timeout=timeout or timeout_for(url))
    if resp.status_code >= 400:
        raise ProviderError(
            f"HTTP {resp.status_code} from {httpx.URL(url).host}: {_safe_error_text(resp.content)}",
            status=resp.status_code,
            retry_after=parse_retry_after(resp.headers.get("retry-after")),
        )
    return resp.json()
