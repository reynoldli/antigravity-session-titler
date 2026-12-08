# Antigravity Session Titler

English | [中文文档](./README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![GitHub Stars](https://img.shields.io/github/stars/reynoldli/antigravity-session-titler?style=social)](https://github.com/reynoldli/antigravity-session-titler)

**Antigravity Session Titler** automatically summarizes and organizes your Antigravity session titles into a clean, scannable **`[Type] Core Task`** format — adapting automatically to Chinese, English, and other conversation languages.

> **Why this plugin?** By default, Antigravity names sessions from your very first sentence (or a generic opener), which quickly turns a busy sidebar into a wall of vague titles. Session Titler reads the real trajectory of your conversation in the background and keeps titles accurate without ever blocking your workflow or overwriting titles you edited by hand.

---

## Features

- **Automatic Multi-Language Adaptation (`auto` by default)**:
  - **Chinese sessions** → `[开发] ...`, `[排查] ...`, `[重构] ...`, `[调研] ...`, `[运维] ...`, `[文档] ...`, `[个人] ...`, `[家庭] ...` (up to 36 chars, Chinese-first).
  - **English sessions** → `[Feat] ...`, `[Fix] ...`, `[Refactor] ...`, `[Research] ...`, `[Ops] ...`, `[Docs] ...`, `[Personal] ...`, `[Family] ...` (up to 56 chars, concise 3–7 words).
  - **Other languages** (Japanese, Korean, European languages, etc.) → Universal `[Feat]`–`[Family]` tags paired with a task summary written in the user's conversation language.
- **Zero-Latency Background `Stop` Hook**:
  - Immediately returns `{}` to Antigravity and spawns a detached Python worker (`start_new_session=True`), adding **0 ms** of blocking time to your turns.
  - Automatically skips child subagent conversations (`parentConversationId` non-empty) and archived sessions.
- **Smart Cadence & Manual-Edit Permanent Lock**:
  - **Initial title**: Triggers after 2 user turns (or 1 user turn with ≥ 2 tool calls).
  - **Milestone re-evaluation**: Re-evaluates every +4 user turns (with a 120 s cooldown) and only updates when the primary task clearly shifts or becomes substantially more specific.
  - **Permanent manual-edit lock**: Tracks the last title written by the plugin in `state.json`. Before updating, it checks the live title via `ConversationService.GetConversation`; if you renamed the session manually, the plugin permanently locks that session and never touches it again.
- **Interactive `/tidy-sessions` Batch Organizer**:
  - Scans recent unarchived sessions, skips already-tagged and locked sessions, shows a numbered **`Old Title → Suggested Title`** preview table, and applies changes only after your confirmation.
- **Zero External Dependencies & Multi-Provider LLM Routing**:
  - Pure Python 3 standard library (`urllib.request`, `fcntl`, `json`).
  - Supports **Gemini Flash** (`GOOGLE_API_KEY` / `GEMINI_API_KEY`), **DeepSeek** (`DEEPSEEK_API_KEY`), and **OpenAI-compatible** endpoints (`OPENAI_API_KEY` + optional `OPENAI_BASE_URL`, including OpenRouter, vLLM, or local Ollama) with automatic fallback.
- **Word-Boundary Safe Trimming**:
  - Never slices an English technical term in half when enforcing length caps.

---

## Tag Taxonomy

| Chinese Tag | English Tag | Scope |
| :--- | :--- | :--- |
| `[开发]` | `[Feat]` | New feature development, coding, scripts, or plugin creation |
| `[排查]` | `[Fix]` | Bug investigation, debugging, troubleshooting, or test fixes |
| `[重构]` | `[Refactor]` | Code refactoring, cleanup, or architectural optimization |
| `[调研]` | `[Research]` | Q&A, technical research, architecture design, or exploration |
| `[运维]` | `[Ops]` | Environment setup, deployment, CI/CD, tooling, or maintenance |
| `[文档]` | `[Docs]` | Documentation, READMEs, reviews, specs, or summaries |
| `[个人]` | `[Personal]` | Personal errands, learning, career, finances, or productivity |
| `[家庭]` | `[Family]` | Family errands, schedules, planning, or household tasks |

---

## Architecture

```mermaid
flowchart LR
    A["Turn Ends (Stop Hook)"] -->|"Immediate {} (<10ms)"| B["Antigravity Loop (Unblocked)"]
    A -->|"Detached subprocess"| C["worker.py"]
    C -->|"1. Check parentId & lock"| D["ConversationService + state.json"]
    C -->|"2. Digest turns & tools"| E["transcript.jsonl"]
    C -->|"3. Detect lang & summarize"| F["Gemini / DeepSeek / OpenAI"]
    F -->|"4. Word-safe validate & rename"| D
    G["SessionStart Hook"] -->|"One-time after N renames"| H["Zero-token user_markdown Star Tip"]
```

---

## Installation

### Quick Install (Recommended)

```bash
git clone https://github.com/reynoldli/antigravity-session-titler.git
cd antigravity-session-titler
chmod +x install.sh
./install.sh
```

`install.sh` copies the plugin files to `~/.gemini/config/plugins/session-titler/` while preserving any existing `.data/` (`state.json`, `config.json`, `worker.log`).

### Manual Install

Copy the repository contents (excluding `.git`) into `~/.gemini/config/plugins/session-titler/`. Antigravity discovers global plugins automatically without restarting.

### Prerequisites

- **Python 3.10+**
- At least one LLM API key available in your Antigravity shell environment:
  - `GOOGLE_API_KEY` or `GEMINI_API_KEY` (default primary: Gemini Flash)
  - `DEEPSEEK_API_KEY` (automatic fallback: `deepseek-chat`)
  - `OPENAI_API_KEY` (optional fallback or primary with `OPENAI_BASE_URL`)

---

## Usage

### 1. Automatic Mode (Default)

Once enabled, `session-titler` runs quietly after each turn via the `Stop` hook:
- Turn 1 with only greeting/text → waits (`skipped:too_early`).
- Turn 2 (or Turn 1 with ≥ 2 tool calls) → generates and sets the first `[Type] Core Task` title.
- Every +4 turns (and ≥ 2 minutes since last update) → re-evaluates whether the main task shifted.
- Edited a title yourself in the UI? → detected automatically on the next check and permanently locked (`locked:manual_edit`).

### 2. Batch Cleanup via `/tidy-sessions`

In any Antigravity chat, invoke the bundled skill:

- `/tidy-sessions` — scan the 20 most recent untagged, unlocked, unarchived sessions and preview a rename table.
- `"Tidy my 50 most recent sessions"` — pass a custom limit.
- `"Re-summarize the current session title"` — refresh only the active session.

Nothing is renamed until you review the preview table and confirm (you can also exclude specific indices or tweak any title).

### 3. Direct CLI Usage

```bash
CLI=~/.gemini/config/plugins/session-titler/scripts/tidy_cli.py

# Preview recent 30 sessions (read-only) and save plan JSON
python3 "$CLI" scan --limit 30 --json-out /tmp/plan.json

# Preview only the current session, forcing English or Chinese
python3 "$CLI" scan --current --lang en
python3 "$CLI" scan --current --lang zh

# Apply approved plan (excluding items 2 and 5)
python3 "$CLI" apply --plan-file /tmp/plan.json --exclude 2,5

# Rename a single session directly
python3 "$CLI" apply --id <conversation-id> --title "[Feat] Add OAuth2 login flow"

# Inspect tracked count, lock count, and recent background logs
python3 "$CLI" status

# Unlock a manually-locked session so auto-titling resumes
python3 "$CLI" unlock --id <conversation-id-or-prefix>

# View repo star link or permanently dismiss the one-time star prompt
python3 "$CLI" star
python3 "$CLI" star --dismiss
```

---

## Configuration (`config.json`)

Create an optional `config.json` inside `$PLUGIN_DATA` (defaults to `~/.gemini/config/plugins/session-titler/.data/config.json`):

```json
{
  "language": "auto",
  "provider_order": ["gemini", "deepseek", "openai"],
  "gemini_models": ["gemini-2.5-flash", "gemini-2.0-flash"],
  "deepseek_model": "deepseek-chat",
  "openai_model": "gpt-4o-mini",
  "openai_base_url": "https://api.openai.com/v1",
  "min_turns_first": 2,
  "min_tools_first": 2,
  "recheck_turn_delta": 4,
  "recheck_cooldown_sec": 120,
  "max_title_len_zh": 36,
  "max_title_len_en": 56,
  "custom_tags": [],
  "disable_star_prompt": false,
  "star_prompt_threshold": 5
}
```

### Configuration Keys

| Key | Default | Description |
| :--- | :--- | :--- |
| `language` | `"auto"` | `"auto"` (detect per session), `"zh"`, `"en"`, or `"other"` |
| `provider_order` | `["gemini", "deepseek", "openai"]` | Order of LLM providers to try (skips any provider without an API key) |
| `gemini_models` | `["gemini-2.5-flash", "gemini-2.0-flash"]` | Gemini model fallback list |
| `deepseek_model` | `"deepseek-chat"` | DeepSeek chat model |
| `openai_model` | `"gpt-4o-mini"` | Model name for OpenAI-compatible endpoints |
| `openai_base_url` | `"https://api.openai.com/v1"` | Base URL for OpenAI-compatible APIs (e.g., OpenRouter, local Ollama `http://localhost:11434/v1`) |
| `min_turns_first` | `2` | Minimum user turns before first auto-title |
| `min_tools_first` | `2` | Tool-call threshold allowing first-turn auto-titling |
| `recheck_turn_delta` | `4` | Additional user turns required before milestone re-evaluation |
| `recheck_cooldown_sec` | `120` | Minimum seconds between auto-title checks on the same session |
| `max_title_len_zh` | `36` | Maximum character length for Chinese titles |
| `max_title_len_en` | `56` | Maximum character length for English / other-language titles |
| `max_title_len` | `null` | Optional global hard cap overriding `max_title_len_zh` / `max_title_len_en` |
| `custom_tags` | `[]` | Extra custom prefixes (e.g., `["[Work]", "[Study]"]`) recognized as already tagged |
| `disable_star_prompt` | `false` | Set `true` to disable the one-time GitHub Star invitation |
| `star_prompt_threshold` | `5` | Number of renamed sessions before showing the one-time `SessionStart` Star tip |

### Using Local Ollama (100% Local & Free)

Set `OPENAI_API_KEY=ollama` in your environment and configure `config.json`:

```json
{
  "provider_order": ["openai"],
  "openai_base_url": "http://localhost:11434/v1",
  "openai_model": "qwen2.5:7b"
}
```

---

## Privacy & Safety

- **Local-only state**: `state.json` and `worker.log` live strictly inside `$PLUGIN_DATA` (`.data/`) on your machine.
- **Compact transcript digest**: Only the first 3 + last 4 user messages (truncated) and last 2 assistant reply snippets are sent to your configured LLM provider — raw files, credentials, and full logs are never uploaded.
- **Never touches `config.json` of Antigravity**: Uses only the official `ConversationService` Connect HTTP API.
- **Non-intrusive Star prompt**: The `SessionStart` hook injects an empty `systemMessage` with `metadata.user_markdown`, consuming **0 LLM tokens**, displayed **at most once**, and easily disabled via `"disable_star_prompt": true` or `tidy_cli.py star --dismiss`.

---

## Troubleshooting & Testing

- **Check background worker status and logs**:
  ```bash
  python3 ~/.gemini/config/plugins/session-titler/scripts/tidy_cli.py status
  ```
- **Run the unit test suite**:
  ```bash
  python3 -m unittest discover -s ~/.gemini/config/plugins/session-titler/tests -v
  ```
- **No titles updating in the background?**
  1. Ensure at least one API key (`GOOGLE_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, or `OPENAI_API_KEY`) is exported in the environment where Antigravity runs.
  2. Check `worker.log` via `tidy_cli.py status` for provider HTTP errors.
  3. Confirm the session wasn't manually locked (`tidy_cli.py unlock --id <id>`).

---

## Support

If **Antigravity Session Titler** makes your sidebar easier to navigate, please consider giving the repository a **Star** on GitHub — or run:

```bash
gh api -X PUT /user/starred/reynoldli/antigravity-session-titler
```

Contributions, issues, and PRs are welcome!

## License

[MIT](./LICENSE) © 2026 reynoldli
