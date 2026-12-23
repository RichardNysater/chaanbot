# Optional AI command

`!ai <query>` uses Claude Opus 5.6 (`claude-opus-5-6`); `!aifast <query>` uses the
faster, much cheaper Claude Haiku 5.5 (`claude-haiku-5-5`). Both use medium effort
through the Claude API with your own API key. This module is disabled by default.

Every account that can send commands to the bot spends money on your API key.
Keep ordinary room/invitation restrictions in place, and set a spend limit in the
[Claude Console](https://platform.claude.com). An API key is required: Anthropic does
not permit routing other people's requests through a Claude Free, Pro, Max or Ultra
login. Max and Ultra plans include monthly API credits that can be claimed for the
Console organization that owns the key.

## Commands and data

- `!ai <query>` asks Claude Opus a question, using web lookup when useful.
- `!aifast <query>` asks Claude Haiku, with the same context, web lookup, and reply limits.
- `!ai help` explains the commands and that queries and recent room messages go to Anthropic.
- `!ai usage` or `!aifast usage` reports shared local daily usage across all rooms.
- `!aifast help` shows the same help as `!ai help`.

Both commands share cooldowns, daily request/token budgets, event deduplication,
and pending-request limits. Switching commands does not provide extra allowance.

Anthropic's safety classifiers can decline a request. For `!ai`, the API then retries
it on the Claude model Anthropic recommends (`fallbacks: "default"`). Haiku has no such
fallback, so `!aifast` reports the refusal. Neither command falls back to the other.
Claude Opus 5.6 requires 30-day data retention at Anthropic.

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
has exhausted their own limits or no API key is configured.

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

1. Create an API key in the [Claude Console](https://platform.claude.com/keys/api-keys),
   preferably in its own workspace with a spend limit.
2. Add it to the bot's private configuration, readable only by the bot's user:

   ```ini
   [ai]
   enabled = true
   api_key = YOUR_KEY
   ```

   The `ANTHROPIC_API_KEY` environment variable is used if `api_key` is empty.
3. If `[modules] enabled` is an explicit allowlist, add `ai`. Restart the bot.

Claude's only tool is web search, which runs on Anthropic's servers. The model has no
access to the bot's host, files or shell, and its replies are text, never commands.
Treat model output and web results as untrusted.

## Upgrading from the Codex bridge

Earlier versions used a local `chaanbot-ai` service with a ChatGPT login. It is no longer
used, and `bridge_socket` is ignored. After the new version works, turn the service off:

```sh
sudo systemctl disable --now chaanbot-ai
```

`/opt/chaanbot-ai` and `/etc/systemd/system/chaanbot-ai.service` can then be removed.
Usage records, limits, admins and context rooms carry over.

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
other rooms remain responsive. Shutdown cancels/awaits jobs. The systemd drop-in
in `examples/systemd` clears the legacy forced-kill command and
uses SIGINT so cleanup can run.

Daily budgets use UTC and survive restarts. A transaction reserves tokens before
queueing, replacing the reservation with reported input/output usage on completion.
Confirmed pre-inference failures release request/token/cooldown charges; their event
IDs remain for deduplication. Unknown usage after interruption retains the reservation.
Queued jobs cancelled before execution are refunded. Old/in-flight guards expire
180 seconds after a process crash.

Rejected API requests (bad key, rate limit, overload) are refunded. A lost connection
or timeout keeps the reservation, since the usage is unknown.

Token budgets count input and output tokens of both models equally and are estimates,
not hard spending caps: search results can push a request past its reservation. Each
request is limited to 3 web searches, 8000 output tokens and 120 seconds. Web searches
are billed separately from tokens and are not part of the token budgets. Generated
answers that fail Matrix delivery still cost money. See the Console for actual spend.

## Checks

```sh
python -m unittest discover -v
sudo journalctl -u chaanbot -n 30 --no-pager
```

The tests use temporary databases and mocked HTTP, not real credentials or model
requests. Failed API requests are logged with their status and request ID.
Never commit credentials, logs or databases.

References: [models and pricing](https://platform.claude.com/docs/en/about-claude/pricing),
[web search](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool),
[refusals and fallbacks](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback).
