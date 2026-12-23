"""Local service that answers the bot's questions with its user's logged-in Claude Code.

Runs as the user who is logged in, not as the bot. Uses only the standard library, so a
root-owned copy of this file can run on its own. See docs/ai.md.
"""

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import shutil
import signal
import tempfile

PROFILES = {"standard": "claude-opus-5-6", "fast": "claude-haiku-5-5"}
TIMEOUT_SECONDS = 120
MAX_REQUEST_BYTES = 64 * 1024
# Web search is the only tool. No settings, hooks, plugins, MCP servers or saved sessions are used.
RESTRICTIONS = (
    "--restricted", "--safe-mode", "--setting-sources", "", "--strict-mcp-config",
    "--tools", "WebSearch", "--allowedTools", "WebSearch",
    "--permission-mode", "dontAsk", "--permission-prompts", "none",
    "--disable-slash-commands", "--no-chrome", "--no-session-persistence",
)

logger = logging.getLogger("claude_bridge")


class BridgeError(Exception):
    """Safe-to-display failure. Without inference_started, the bot refunds the request."""

    def __init__(self, message: str, inference_started: bool):
        super().__init__(message)
        self.inference_started = inference_started


async def answer(request: dict, claude: str) -> dict:
    if (not isinstance(request, dict) or set(request) != {"instructions", "prompt", "profile"}
            or not all(isinstance(value, str) for value in request.values())
            or request["profile"] not in PROFILES):
        raise BridgeError("The bot sent an invalid AI request.", False)
    # Claude Code attaches files named by @path, so chat text must never contain a literal "@".
    # The prompt is JSON, where the escaped form means the same thing.
    prompt = request["prompt"].replace("@", "\\u0040")
    command = [claude, "-p", "--model", PROFILES[request["profile"]], "--effort", "medium", *RESTRICTIONS,
               "--system-prompt", request["instructions"], "--output-format", "json"]
    with tempfile.TemporaryDirectory(prefix="chaanbot-ai-") as directory:
        return _parse(await _run(command, prompt, directory))


async def _run(command: list, prompt: str, directory: str) -> bytes:
    # Start clean: an inherited API key would silently replace the login and bill per use.
    environment = {key: os.environ[key] for key in ("HOME", "USER", "LOGNAME", "PATH", "LANG")
                   if key in os.environ}
    environment.update(DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    try:
        process = await asyncio.create_subprocess_exec(
            *command, env=environment, cwd=directory, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as error:
        logger.warning("Claude could not be started: %s", error)
        raise BridgeError("Claude could not be started.", False) from error
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            output, errors = await process.communicate(prompt.encode())
    except asyncio.TimeoutError as error:
        raise BridgeError("Claude took too long to answer. Try a simpler question.", True) from error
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
        raise BridgeError("Claude could not be started.", False)
    return output


def _parse(output: bytes) -> dict:
    try:
        result = json.loads(output)
    except ValueError as error:
        raise BridgeError("Claude returned an unreadable answer.", True) from error
    usage = result.get("usage") or {}
    tokens = sum(usage.get(key) or 0 for key in (
        "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    text = result.get("result") or ""
    if result.get("is_error"):
        status = result.get("api_error_status")
        logger.warning("Claude request failed (status %s): %s", status, text[:300])
        raise BridgeError(_error_message(status, text), tokens > 0)
    if result.get("stop_reason") == "refusal":
        text = "Claude declined to answer this question."
    return {"text": text.strip(), "tokens": tokens}


def _error_message(status, text: str) -> str:
    if status in (401, 403) or "/login" in text:
        return "Claude is logged out on the bot's server. Run claude there and use /login."
    if status == 429:
        return "Claude is busy or your plan's usage limit is reached. Try again later."
    return "Claude could not finish the request. The chaanbot-ai log has the reason."


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, claude: str) -> None:
    """Answer one JSON line with one JSON line. Stops Claude if the bot disconnects."""
    try:
        try:
            async with asyncio.timeout(5):
                request = json.loads(await reader.readline())
        except (ValueError, asyncio.TimeoutError):
            request = None
        work = asyncio.ensure_future(answer(request, claude))
        disconnected = asyncio.ensure_future(reader.read())
        try:
            await asyncio.wait({work, disconnected}, return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                return
            reply = work.result()
        except BridgeError as error:
            reply = {"error": str(error), "inference_started": error.inference_started}
        finally:
            work.cancel()
            disconnected.cancel()
            await asyncio.gather(work, disconnected, return_exceptions=True)
        writer.write(json.dumps(reply).encode() + b"\n")
        await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


async def serve(socket: Path, group: str, claude: str) -> None:
    server = await asyncio.start_unix_server(
        lambda reader, writer: handle(reader, writer, claude), socket, limit=MAX_REQUEST_BYTES)
    shutil.chown(socket, group=group)
    socket.chmod(0o660)
    async with server:
        await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, default=Path("/run/chaanbot-ai/bridge.sock"))
    parser.add_argument("--group", default="chaanbot", help="Group that may connect")
    parser.add_argument("--claude", default=str(Path.home() / ".local/bin/claude"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(args.socket, args.group, args.claude))


if __name__ == "__main__":
    main()
