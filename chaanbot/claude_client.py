"""Runs the Claude Code CLI on the owner's Claude plan for the optional AI module."""

import asyncio
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import shutil
import signal
import tempfile
from typing import List

PROFILES = {"standard": "claude-opus-5-6", "fast": "claude-haiku-5-5"}
TIMEOUT_SECONDS = 120
# Web search is the only tool. No settings, hooks, plugins, MCP servers or saved sessions are used.
RESTRICTIONS = (
    "--restricted", "--safe-mode", "--setting-sources", "", "--strict-mcp-config",
    "--tools", "WebSearch", "--allowedTools", "WebSearch",
    "--permission-mode", "dontAsk", "--permission-prompts", "none",
    "--disable-slash-commands", "--no-chrome", "--no-session-persistence",
)

logger = logging.getLogger("claude_client")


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
    def __init__(self, path: str, token: str):
        self._path = path
        self._token = token

    def problem(self) -> str:
        """Return why requests can't be made, or an empty string."""
        if not self._token:
            return "no Claude token is configured"
        if not shutil.which(self._path):
            return "the claude program was not found"
        return ""

    async def ask(self, instructions: str, messages: List[dict], profile: str = "standard") -> Answer:
        # The CLI attaches files named by @path, so chat text must never contain a literal "@".
        # The contents are JSON, where the escaped form means the same thing.
        prompt = "\n".join(message["content"] for message in messages).replace("@", "\\u0040")
        command = [self._path, "-p", "--model", PROFILES[profile], "--effort", "medium", *RESTRICTIONS,
                   "--system-prompt", instructions, "--output-format", "json"]
        with tempfile.TemporaryDirectory(prefix="chaanbot-ai-") as directory:
            home, work = Path(directory, "home"), Path(directory, "work")
            home.mkdir()
            work.mkdir()
            output = await self._run(command, prompt, self._environment(home), work)
        return _parse(output)

    def _environment(self, home: Path) -> dict:
        # Start clean: an inherited API key would silently replace the plan and bill per use.
        environment = {key: os.environ[key] for key in ("PATH", "LANG", "SSL_CERT_FILE", "SSL_CERT_DIR")
                       if key in os.environ}
        environment.update(HOME=str(home), CLAUDE_CONFIG_DIR=str(home), CLAUDE_CODE_OAUTH_TOKEN=self._token,
                           DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        return environment

    @staticmethod
    async def _run(command: List[str], prompt: str, environment: dict, directory: Path) -> bytes:
        try:
            process = await asyncio.create_subprocess_exec(
                *command, env=environment, cwd=directory, start_new_session=True,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError as error:
            logger.warning("Claude could not be started: %s", error)
            raise AiRequestError("Claude could not be started.", inference_started=False) from error
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                output, errors = await process.communicate(prompt.encode())
        finally:
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
        if process.returncode and not output.strip():
            # Invalid options and missing libraries are reported here, before any request.
            logger.warning("Claude exited with %s: %s", process.returncode, errors.decode("utf-8", "replace")[:300])
            raise AiRequestError("Claude could not be started.", inference_started=False)
        return output


def _parse(output: bytes) -> Answer:
    result = json.loads(output)
    usage = result.get("usage") or {}
    tokens = sum(usage.get(key) or 0 for key in (
        "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    text = result.get("result") or ""
    if result.get("is_error"):
        status = result.get("api_error_status")
        logger.warning("Claude request failed (status %s): %s", status, text[:300])
        raise AiRequestError(_error_message(status, text), inference_started=tokens > 0)
    if result.get("stop_reason") == "refusal":
        text = "Claude declined to answer this question."
    return Answer(text.strip(), tokens)


def _error_message(status, text: str) -> str:
    if status in (401, 403) or "Not logged in" in text:
        return "Claude did not accept the bot's token. Create a new one with: claude setup-token"
    if status == 429:
        return "Claude is busy or your plan's usage limit is reached. Try again later."
    return "Claude could not finish the request. The bot's log has the reason."
