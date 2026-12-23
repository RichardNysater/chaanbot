"""Bot side of the local Claude service, for the optional AI module."""

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
from typing import List

# Longer than the service's own time limit, so its error message arrives first.
TIMEOUT_SECONDS = 140
MAX_REPLY_BYTES = 4 * 1024 * 1024


class AiRequestError(ValueError):
    """Safe-to-display failure. Without inference_started, the reservation is refunded."""

    def __init__(self, message: str, inference_started: bool = True):
        super().__init__(message)
        self.inference_started = inference_started


@dataclass(frozen=True)
class Answer:
    text: str
    tokens: int


class ClaudeClient:
    def __init__(self, socket: str):
        self._socket = Path(socket)

    def available(self) -> bool:
        return self._socket.is_socket()

    async def ask(self, instructions: str, messages: List[dict], profile: str = "standard") -> Answer:
        request = {"instructions": instructions, "profile": profile,
                   "prompt": "\n".join(message["content"] for message in messages)}
        try:
            reader, writer = await asyncio.open_unix_connection(self._socket, limit=MAX_REPLY_BYTES)
        except OSError as error:
            raise AiRequestError("The local Claude service is not running.", inference_started=False) from error
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                writer.write(json.dumps(request).encode() + b"\n")
                await writer.drain()
                reply = await reader.readline()
        except ConnectionError as error:
            raise AiRequestError("The local Claude service stopped unexpectedly.") from error
        finally:
            # Closing the connection also makes the service stop an unfinished request.
            writer.close()
        if not reply:
            raise AiRequestError("The local Claude service stopped unexpectedly.")
        result = json.loads(reply)
        if "error" in result:
            raise AiRequestError(result["error"], result["inference_started"])
        return Answer(result["text"], result["tokens"])
