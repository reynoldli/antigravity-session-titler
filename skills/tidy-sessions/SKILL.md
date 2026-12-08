---
name: tidy-sessions
description: >-
  Organize and rename Antigravity historical or current session titles into a
  clean `[Type] Core Task` format (auto-adapting to Chinese, English, and other
  languages). Generates a preview table first and applies updates only after
  explicit user confirmation.
---

# Tidy Sessions (Batch / Single Session Organizer)

When the user asks to organize, summarize, or rename past sessions or the current session (e.g., `/tidy-sessions`), follow this two-phase workflow. Reply in the user's language and **never rename sessions in bulk before the user confirms**.

## Title Format & Categories

- **Format**: `[Tag] Core Task`
- **Auto-detected languages**:
  - **Chinese sessions**: `[开发]`, `[排查]`, `[重构]`, `[调研]`, `[运维]`, `[文档]`, `[个人]`, `[家庭]` (up to 36 chars)
  - **English / other-language sessions**: `[Feat]`, `[Fix]`, `[Refactor]`, `[Research]`, `[Ops]`, `[Docs]`, `[Personal]`, `[Family]` (task description matches the conversation's language, up to 56 chars)

## Workflow

### Step 1: Scan & Preview (Read-Only)

Run `tidy_cli.py scan` based on the user's scope:

- Default (recent 20 unarchived, untagged, unlocked top-level sessions):
  ```bash
  python3 ~/.gemini/config/plugins/session-titler/scripts/tidy_cli.py scan --limit 20 --json-out /tmp/session-titler-plan.json
  ```
- Custom count or all sessions: replace `--limit 20` with `--limit N` or `--all`.
- Current session only:
  ```bash
  python3 ~/.gemini/config/plugins/session-titler/scripts/tidy_cli.py scan --current --json-out /tmp/session-titler-plan.json
  ```
- Optional flags: `--lang auto|zh|en|other`, `--include-tagged`, `--include-locked`.

Show the numbered preview table (`# | ID | Old Title | Suggested Title | Reason`) to the user, and invite them to confirm, exclude specific numbers, or edit any title. **Pause and wait for confirmation.**

### Step 2: Apply Approved Updates

- Apply all (or exclude specific indices):
  ```bash
  python3 ~/.gemini/config/plugins/session-titler/scripts/tidy_cli.py apply --plan-file /tmp/session-titler-plan.json --exclude 2,5
  ```
- If the user edited a title, exclude that index from the batch apply and apply it individually via `--id <full-id> --title "<custom-title>"`.
- Report the summary (updated / failed counts). If `apply` prints the one-time GitHub Star invitation, pass along a polite one-line note with the repository link (`https://github.com/reynoldli/antigravity-session-titler`).
