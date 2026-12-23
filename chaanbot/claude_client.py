"""Claude API client for the optional AI module."""

import asyncio
from dataclasses import dataclass
import logging
from typing import List, Tuple

import anthropic

PROFILES = {"standard": "claude-opus-5-6", "fast": "claude-haiku-5-5"}
# Declined requests are retried by the API on the model it recommends. Haiku has no such fallback.
FALLBACK_PROFILES = frozenset({"standard"})
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Searches run on Anthropic's servers. No tool here can reach the bot's host.
WEB_SEARCH = {"type": "web_search_20260318", "name": "web_search", "max_uses": 3, "allowed_callers": ["direct"]}
MAX_TOKENS = 8000
MAX_CONTINUATIONS = 3
TIMEOUT_SECONDS = 120

logger = logging.getLogger("claude_client")


class AiRequestError(ValueError):
    """Safe-to-display failure. Without inference_started, the reservation is refunded."""

    def __init__(self, message: str, inference_started: bool = True):
        super().__init__(message)
        self.inference_started = inference_started


@dataclass(frozen=True)
class Answer:
    text: str
    sources: Tuple[str, ...]
    tokens: int


class ClaudeClient:
    def __init__(self, api_key: str):
        self._client = anthropic.AsyncAnthropic(api_key=api_key) if api_key else None

    def available(self) -> bool:
        return self._client is not None

    async def aclose(self) -> None:
        if self._client:
            await self._client.close()

    async def ask(self, instructions: str, messages: List[dict], profile: str = "standard") -> Answer:
        request = {
            "model": PROFILES[profile],
            "max_tokens": MAX_TOKENS,
            "system": instructions,
            "output_config": {"effort": "medium"},
            "tools": [WEB_SEARCH],
        }
        if profile in FALLBACK_PROFILES:
            request.update(betas=[FALLBACK_BETA], fallbacks="default")
        messages, content, tokens = list(messages), [], 0
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                for _ in range(MAX_CONTINUATIONS + 1):
                    response = await self._client.beta.messages.create(messages=messages, **request)
                    tokens += _total_tokens(response.usage)
                    content.extend(response.content)
                    if response.stop_reason != "pause_turn":
                        break
                    # A long search turn was paused. Send it back unchanged to continue.
                    messages.append({"role": "assistant", "content": response.content})
        except anthropic.APIStatusError as error:
            # An error response is not billed, but earlier parts of a paused turn are.
            logger.warning("Claude API error %s: %s (request %s)",
                           error.status_code, error.message[:300], error.request_id)
            raise AiRequestError(_status_message(error), inference_started=tokens > 0) from error
        except anthropic.APIError as error:
            logger.warning("Claude API connection failed (%s)", type(error).__name__)
            raise AiRequestError("Could not reach Claude. Try again later.") from error
        if response.stop_reason == "refusal":
            return Answer("Claude declined to answer this question.", (), tokens)
        text, sources = _final_answer(content)
        if text and response.stop_reason == "max_tokens":
            text += "\n[Answer cut off at the length limit.]"
        return Answer(text, sources, tokens)


def _status_message(error: anthropic.APIStatusError) -> str:
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "Claude rejected the bot's API key."
    if isinstance(error, anthropic.RateLimitError):
        return "Claude is busy. Try again shortly."
    if error.status_code >= 500:
        return "Claude is temporarily unavailable. Try again shortly."
    return "Claude could not accept the request. The bot's log has the reason."


def _total_tokens(usage) -> int:
    # With a refusal fallback, the top-level usage only covers the last attempt.
    return sum((part.input_tokens or 0) + (part.output_tokens or 0)
               + (part.cache_creation_input_tokens or 0) + (part.cache_read_input_tokens or 0)
               for part in usage.iterations or [usage])


def _final_answer(content: list) -> Tuple[str, Tuple[str, ...]]:
    """Return the text after the last search, without "I'll look that up" remarks, and its sources."""
    start = max((index + 1 for index, block in enumerate(content)
                 if block.type == "web_search_tool_result"), default=0)
    texts, sources = [], []
    for block in content[start:]:
        if block.type != "text":
            continue
        # Citations split one passage into several blocks, so join without separators.
        texts.append(block.text)
        for citation in block.citations or []:
            url = getattr(citation, "url", None) or ""
            if url.startswith(("https://", "http://")) and url not in sources:
                sources.append(url)
    return "".join(texts).strip(), tuple(sources)
