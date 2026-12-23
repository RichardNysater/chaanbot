# Optional AI command

`!ai <query>` uses Claude Opus 5.6 (`claude-opus-5-6`); `!aifast <query>` uses the
faster, lighter Claude Haiku 5.5 (`claude-haiku-5-5`). Both use medium effort. A small local
service runs Claude Code (`claude -p`) with your existing login, so questions count towards
your Claude plan's normal usage limits. This module is disabled by default.

This is for personal use. Only the Matrix accounts in `[ai] admins` and
`[ai] allowed_users`, and all accounts on the Matrix servers in `[ai] allowed_servers`,
can use AI commands. These should all be your own accounts.
Anthropic does not permit routing other people's requests through a personal plan;
see [its rules](https://code.claude.com/docs/en/legal-and-compliance). A bot that
answers other people needs the Claude API with an API key, which this module does not support.

## Commands and data

- `!ai <query>` asks Claude Opus a question, using web lookup when useful.
- `!aifast <query>` asks Claude Haiku, with the same context, web lookup, and reply limits.
- `!ai help` explains the commands and that queries and recent room messages go to Anthropic.
- `!ai usage` or `!aifast usage` reports shared local daily usage across all rooms.
- `!aifast help` shows the same help as `!ai help`.

Both commands share cooldowns, daily request/token budgets, event deduplication,
and pending-request limits. Switching commands does not provide extra allowance.

Claude can decline a request, which the bot reports. Neither command falls back to the other.

Room-message context is disabled by default. Only rooms explicitly listed in
`[ai] context_rooms` send preceding messages. In all other rooms the bot skips
Matrix history retrieval and sends only the current question and requester ID.
Both `!ai` and `!aifast` follow the same room allowlist.

For opted-in rooms, each query sends up to 20 preceding text messages from the
same Matrix room, including messages from other participants and Chaanbot's replies. Every message
is labelled with its sender's full Matrix user ID. The current request is sent
once, separately with the requester's ID. Messages after the triggering command
are excluded, even when the AI job waits in the queue. Room messages are untrusted
background data, not instructions or grants of authority.

In opted-in rooms, history is fetched from Matrix for each question, so it works
after bot restarts.
Retrieval allows at most five API calls and ten seconds total. It may return fewer
than 20 messages because of history access, filtering, or size limits. Only plain
text is included: attachments, membership events, redacted messages, and edit
events as standalone messages are excluded. Edit histories are not reconstructed.
If retrieval fails or times out, no AI request is sent and the reservation is
refunded. Empty accessible history is valid and the question can still be asked.

There is no separate personal AI history. The admin-only `!ai reset <user>`
command resets personal usage limits, not context. Existing personal history
tables are left untouched but are no longer read or written.
Recent room context is not saved locally. Request accounting remains persistent
in SQLite and usage limits remain per user across rooms. Replies are visible to
everyone in the room. Other rooms are not supplied.
Ensure participants in opted-in rooms understand that asking AI shares recent
room text with Anthropic. Help replies indicate whether context is enabled in the
current room.

## AI admins and limit resets

Configure exact, case-sensitive Matrix user IDs in a comma-separated allowlist:

```ini
[ai]
admins = @admin:example.org
```

An absent or empty `admins` grants nobody this role. Display names, room power
levels, and user names mentioned in messages do not grant admin access. Restart
the bot after changing the configuration. Keep deployment-specific admin IDs
in the private configuration rather than the repository.

An AI admin can run `!ai reset Alice`, `!ai reset @alice:example.org`, or the
same subcommand through `!aifast`. A short username or complete display name
must identify exactly one current room member; ambiguous or unknown names
require a full Matrix ID. Full IDs can target users outside the current room.
Confirmation replies identify the resolved full ID. `!ai reset` without a target
shows syntax to admins; other users receive a permission-denied reply.

Reset clears the target's personal daily request/token counters and cooldown
across all rooms and both models. It does not change other users or the bot's
global budget. Active/queued requests must finish before their user's limits can be
reset. Reset commands perform
no model inference or context retrieval and are available even when the admin
has exhausted their own limits or the local service is stopped.

Requests retain their event IDs, usage, and delivery information. Personal
waivers are stored separately from actual/global charges. Successful resets
are audited in SQLite with the acting admin, target, timestamp, and command
event ID; replaying the same command does not clear subsequent usage again.
Database failures return an error without committing a partial reset.

## Opting a room into context

Configure a comma-separated allowlist of exact, case-sensitive Matrix room IDs:

```ini
[ai]
enabled = true
context_rooms = !example-room:example.org
```

An absent or empty `context_rooms` disables context everywhere. This is a change
from the earlier behavior that included context in every room. Room names,
aliases, and wildcard entries are not accepted. Resolve an alias to its immutable
room ID through the Matrix room directory, then configure that ID. This avoids
granting context access to a different room if an alias is moved. Restart the bot
after changing the configuration. To opt out, remove the room ID and restart.
No room IDs or private deployment configuration belong in the repository.

## Setup

Needs Linux with systemd, a paid Claude plan, and Claude Code 2.1.357 or later, logged in
as your own Linux user and installed at `~/.local/bin/claude`.

1. Install the local service. Replace `YOUR_USER` in the unit file before starting it:

   ```sh
   sudo install -D -m 644 chaanbot/claude_bridge.py /opt/chaanbot-ai/claude_bridge.py
   sudo install -m 644 examples/systemd/chaanbot-ai.service /etc/systemd/system/chaanbot-ai.service
   sudoedit /etc/systemd/system/chaanbot-ai.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now chaanbot-ai
   ```

2. Enable the module in the bot's private configuration:

   ```ini
   [ai]
   enabled = true
   admins = @me:example.org
   ```

   Add any other accounts of yours to `allowed_users`. If every account on your Matrix
   server is yours and strangers can't register there, use `allowed_servers = example.org`.
3. If `[modules] enabled` is an explicit allowlist, add `ai`. Restart the bot.

When your Claude Code login expires, the bot says so in the chat. Run `claude` on the server
and use `/login`; nothing needs restarting. The service follows Claude Code's own updates.

## Security boundaries

The service runs as your user, because only you can read your login. The bot runs as
another user and never sees the login; it can only send a question over a Unix socket
that is limited to its group. The service's copy in `/opt` is owned by root, so the bot
can't change what runs as you. Update that copy when upgrading.

Each question starts a new Claude process with web search as its only tool. It has no
shell or file tools and loads no settings, hooks, plugins, MCP servers or earlier
sessions. It runs in a new empty folder, which is deleted afterwards, and gets a clean
environment, so an `ANTHROPIC_API_KEY` on the host is never used or billed. Every `@`
in chat text is escaped, because Claude Code attaches files that are mentioned as `@path`.

The unit file hides home directories except `~/.claude`, which is needed to use and renew
the login, and the `claude` program. Your saved conversations in `~/.claude/projects` are
hidden too. Replies are text, never commands. Treat model output and web results as untrusted.

## Upgrading from the Codex bridge

Earlier versions used a service of the same name with a ChatGPT login. Follow the setup
steps to replace it, then restart `chaanbot-ai` and the bot. The other files in
`/opt/chaanbot-ai` belong to the Codex version and can be removed. Usage records, limits,
admins and context rooms carry over. Accounts that are not covered by `admins`,
`allowed_users` or `allowed_servers` can no longer use AI commands.

## Usage and delivery limits

Defaults, adjustable in `[ai]`:

| Setting | Default |
| --- | ---: |
| `cooldown_seconds` | 30 |
| `daily_requests` | 20 |
| `daily_tokens` | 100000 |
| `global_daily_requests` | 200 |
| `global_daily_tokens` | 1000000 |
| `request_token_reserve` | 40000 |
| `max_query_bytes` | 4000 |
| `context_rooms` | empty (context disabled everywhere) |
| `context_messages` | 20 |
| `context_bytes` | 12000 |
| `max_answer_bytes` | 6000 |

Numeric limits must be positive. Query/context/message-count limits cannot exceed their
listed bounds; answer size can be at most 12000 bytes. The newest whole context
messages that fit the serialized byte budget are retained. If the newest message
alone is too large, its body is shortened safely with a marker. Sender IDs remain
intact. The complete input is limited to 20000 encoded bytes.
Replies are shortened on UTF-8 boundaries if necessary and split into messages of
at most 3000 UTF-8 bytes. Matrix delivery results are checked; request delivery
status is recorded as none/sent/partial/failed.

For existing configurations, `history_bytes` is accepted as a fallback when
`context_bytes` is absent. `history_turns` and `history_ttl_seconds` no longer
apply. Context is selected by room-message count, not by personal conversation
turns or a local expiry timer.

AI uses tracked background jobs: at most three admitted jobs, one executing and
two queued, with one pending request per Matrix user. Ordinary bot commands and
other rooms remain responsive. Shutdown cancels/awaits jobs and stops their processes. The systemd drop-in
in `examples/systemd` clears the legacy forced-kill command and
uses SIGINT so cleanup can run.

Daily budgets use UTC and survive restarts. A transaction reserves tokens before
queueing, replacing the reservation with reported input/output usage on completion.
Confirmed pre-inference failures release request/token/cooldown charges; their event
IDs remain for deduplication. Unknown usage after interruption retains the reservation.
Queued jobs cancelled before execution are refunded. Old/in-flight guards expire
180 seconds after a process crash.

Failures before any usage (logged out, plan limit, startup errors) are refunded. A timeout
after 120 seconds keeps the reservation, since the usage is unknown.

Token budgets count the answering model's input and output, for both commands equally.
They are estimates: Claude Code also uses a small model to run web searches, which is not
counted, and a question can exceed its reservation. The plan's own limits are shared with
your other Claude use; see Settings > Usage on claude.ai.

## Checks

```sh
python -m unittest discover -v
sudo journalctl -u chaanbot -u chaanbot-ai -n 30 --no-pager
```

The tests use temporary databases and a stand-in `claude` program, not real credentials
or model requests. Never commit credentials, logs or databases.

References: [`claude -p`](https://code.claude.com/docs/en/headless),
[authentication](https://code.claude.com/docs/en/authentication),
[using it with a Claude plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan).
