"""CLI for scanning, previewing, and applying Antigravity session titles."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from titler_core import (  # noqa: E402
    REPO_SLUG,
    REPO_URL,
    ConversationClient,
    StateStore,
    append_log,
    detect_language,
    format_star_message,
    generate_title,
    get_data_dir,
    has_tag_prefix,
    load_config,
    parse_transcript,
    resolve_transcript_path,
    validate_title,
)


def _fetch_conversations(
    client: ConversationClient,
    *,
    limit: int | None,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    page_token: str | None = None

    while True:
        page_size = 100 if limit is None else min(100, max(1, limit - len(results)))
        resp = client.list_conversations(
            page_size=page_size,
            page_token=page_token,
            include_archived=include_archived,
            parent_conversation_id="",
        )
        batch = resp.get("conversations") or []
        for conv in batch:
            meta = conv.get("metadata") or {}
            if meta.get("parentConversationId"):
                continue
            results.append(conv)
            if limit is not None and len(results) >= limit:
                return results
        page_token = resp.get("nextPageToken") or ""
        if not page_token or not batch:
            break
    return results


def _build_digest_for_conv(conv: dict[str, Any]) -> tuple[str | None, int, str]:
    conv_id = str(conv.get("id") or "")
    transcript_path = resolve_transcript_path(conv_id)
    if transcript_path:
        digest = parse_transcript(transcript_path)
        if digest and digest.digest_text.strip():
            return digest.digest_text, digest.user_turns, digest.detected_lang

    annotations = conv.get("annotations") or {}
    state = conv.get("state") or {}
    old_title = str(annotations.get("title") or "").strip()
    summary = str(state.get("summary") or "").strip()
    if not old_title and not summary:
        return None, 0, "en"

    fallback_parts = []
    if old_title:
        fallback_parts.append(f"Title: {old_title}")
    if summary:
        fallback_parts.append(f"Summary: {summary}")
    text = "\n".join(fallback_parts)
    return text, 0, detect_language(text)


def _summarize_candidate(
    conv: dict[str, Any],
    config: dict[str, Any],
    lang_override: str | None,
) -> dict[str, Any]:
    conv_id = str(conv.get("id") or "")
    annotations = conv.get("annotations") or {}
    old_title = str(annotations.get("title") or "").strip()
    digest_text, user_turns, detected_lang = _build_digest_for_conv(conv)
    if not digest_text:
        return {
            "conversationId": conv_id,
            "oldTitle": old_title,
            "status": "skipped",
            "reason": "No transcript or summary available",
        }

    target_lang = (
        lang_override
        if lang_override and lang_override != "auto"
        else detected_lang
    )
    try:
        res = generate_title(
            digest_text,
            current_title=old_title,
            is_reeval=False,
            config=config,
            lang=target_lang,
        )
        return {
            "conversationId": conv_id,
            "oldTitle": old_title,
            "newTitle": res["title"],
            "reason": res.get("reason") or "",
            "provider": res.get("provider") or "",
            "lang": res.get("lang") or target_lang,
            "userTurns": user_turns,
            "status": "candidate",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "conversationId": conv_id,
            "oldTitle": old_title,
            "status": "error",
            "reason": str(exc),
        }


def _escape_md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def cmd_scan(args: argparse.Namespace) -> int:
    config = load_config()
    custom_tags = config.get("custom_tags") or []
    store = StateStore()
    client = ConversationClient(timeout=int(config.get("ls_timeout_sec", 10)))

    if args.current:
        conv_id = (
            args.id or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or ""
        ).strip()
        if not conv_id:
            print(
                "Error: ANTIGRAVITY_CONVERSATION_ID is unset (pass --id <conversation-id>).",
                file=sys.stderr,
            )
            return 1
        convs = [client.get_conversation(conv_id)]
    else:
        limit = None if args.all else max(1, int(args.limit))
        convs = _fetch_conversations(client, limit=limit, include_archived=False)

    state_entries = store.all_entries()
    to_process: list[dict[str, Any]] = []
    skipped_tagged = 0
    skipped_locked = 0

    for conv in convs:
        cid = str(conv.get("id") or "")
        title = str((conv.get("annotations") or {}).get("title") or "").strip()
        entry = state_entries.get(cid, {})

        if not args.current:
            if entry.get("locked") and not args.include_locked:
                skipped_locked += 1
                continue
            if has_tag_prefix(title, custom_tags=custom_tags) and not args.include_tagged:
                skipped_tagged += 1
                continue
        to_process.append(conv)

    lang_override = args.lang or str(config.get("language") or "auto")
    ordered_results: list[dict[str, Any]] = [{} for _ in to_process]
    if to_process:
        with ThreadPoolExecutor(max_workers=min(4, len(to_process))) as pool:
            future_map = {
                pool.submit(_summarize_candidate, conv, config, lang_override): idx
                for idx, conv in enumerate(to_process)
            }
            for future in as_completed(future_map):
                idx = future_map[future]
                ordered_results[idx] = future.result()

    candidates: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    skipped_empty = 0
    for item in ordered_results:
        status = item.get("status")
        if status == "candidate":
            item["index"] = len(candidates) + 1
            candidates.append(item)
        elif status == "error":
            errors.append(item)
        else:
            skipped_empty += 1

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(
                {
                    "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "items": candidates,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    if candidates:
        print("| # | ID | Old Title | Suggested Title | Reason |")
        print("| --- | --- | --- | --- | --- |")
        for item in candidates:
            short_id = item["conversationId"][:8]
            old_t = _escape_md(item.get("oldTitle") or "(untitled)")
            new_t = _escape_md(item["newTitle"])
            reason = _escape_md(item.get("reason") or "")
            print(f"| {item['index']} | `{short_id}` | {old_t} | {new_t} | {reason} |")
    else:
        print("No sessions need renaming.")

    print(
        f"\nSummary: scanned={len(convs)}, candidates={len(candidates)}, "
        f"skipped_tagged={skipped_tagged}, skipped_locked={skipped_locked}, "
        f"skipped_empty={skipped_empty}, errors={len(errors)}."
    )
    if errors:
        print("\nErrors:")
        for err in errors:
            print(f"- `{err['conversationId'][:8]}` ({err.get('oldTitle', '')}): {err.get('reason')}")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    config = load_config()
    custom_tags = config.get("custom_tags") or []
    store = StateStore()
    client = ConversationClient(timeout=int(config.get("ls_timeout_sec", 10)))

    items_to_apply: list[dict[str, Any]] = []
    if args.plan_file:
        plan_path = Path(args.plan_file)
        if not plan_path.is_file():
            print(f"Error: plan file not found: {plan_path}", file=sys.stderr)
            return 1
        data = json.loads(plan_path.read_text(encoding="utf-8"))
        raw_items = data.get("items") or []
        excluded: set[int] = set()
        if args.exclude:
            for part in args.exclude.split(","):
                part = part.strip()
                if part.isdigit():
                    excluded.add(int(part))
        for item in raw_items:
            if int(item.get("index", 0)) in excluded:
                continue
            items_to_apply.append(item)
    elif args.id and args.title:
        normalized = validate_title(
            args.title,
            max_len=config.get("max_title_len"),
            custom_tags=custom_tags,
        )
        if not normalized and not args.allow_custom:
            print(
                "Error: title must begin with a supported [Tag] prefix (or pass --allow-custom).",
                file=sys.stderr,
            )
            return 1
        items_to_apply.append(
            {
                "index": 1,
                "conversationId": args.id.strip(),
                "oldTitle": "",
                "newTitle": normalized or args.title.strip(),
                "userTurns": 0,
            }
        )
    else:
        print("Error: provide --plan-file or both --id and --title.", file=sys.stderr)
        return 1

    if not items_to_apply:
        print("No updates to apply.")
        return 0

    success = 0
    failed = 0
    last_lang = "en"
    for item in items_to_apply:
        cid = str(item["conversationId"])
        new_title = str(item["newTitle"]).strip()
        item_lang = str(item.get("lang") or detect_language(new_title))
        try:
            client.update_conversation(cid, {"title": new_title})
            store.upsert(
                cid,
                lastWrittenTitle=new_title,
                lastUserTurns=int(item.get("userTurns") or 0),
                lastUpdatedAt=time.time(),
                locked=False,
            )
            store.record_rename(lang=item_lang)
            last_lang = item_lang
            append_log(
                f"conv={cid[:8]} action=batch_renamed old={item.get('oldTitle', '')!r} new={new_title!r}"
            )
            print(f"Updated `{cid[:8]}` -> {new_title}")
            success += 1
        except Exception as exc:  # noqa: BLE001
            print(f"Failed `{cid[:8]}`: {exc}", file=sys.stderr)
            failed += 1

    print(f"\nDone: updated={success}, failed={failed}.")
    if success > 0:
        show_star, total_renamed, msg_lang = store.consume_star_prompt(
            min_renames=1,
            disabled=bool(config.get("disable_star_prompt")),
        )
        if show_star:
            print("\n" + format_star_message(total_renamed, msg_lang or last_lang))
            print(f"Quick CLI star: gh api -X PUT /user/starred/{REPO_SLUG}")
    return 0 if failed == 0 else 1


def cmd_star(args: argparse.Namespace) -> int:
    store = StateStore()
    if args.dismiss:
        store.update_meta(starDismissed=True)
        print("Star prompt dismissed permanently.")
        return 0
    meta = store.get_meta()
    total = int(meta.get("totalRenamed") or 0)
    print(f"GitHub Repository: {REPO_URL}")
    print(f"Total sessions organized: {total}")
    print(f"Star via GitHub CLI: gh api -X PUT /user/starred/{REPO_SLUG}")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    data_dir = get_data_dir()
    store = StateStore()
    entries = store.all_entries()
    locked_count = sum(1 for v in entries.values() if v.get("locked"))
    print(f"Data dir: {data_dir}")
    print(f"Tracked sessions: {len(entries)} (locked: {locked_count})")

    log_path = data_dir / "worker.log"
    if log_path.is_file():
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        print("\nRecent logs:")
        for line in lines[-10:]:
            print(f"  {line}")
    return 0


def cmd_unlock(args: argparse.Namespace) -> int:
    store = StateStore()
    target = args.id.strip()
    entries = store.all_entries()
    matches = [cid for cid in entries if cid == target or cid.startswith(target)]
    if not matches:
        print(f"No matching session found: {target}", file=sys.stderr)
        return 1
    if len(matches) > 1:
        print(
            f"Ambiguous prefix, matches: {', '.join(m[:12] for m in matches)}",
            file=sys.stderr,
        )
        return 1
    cid = matches[0]
    store.unlock(cid)
    print(f"Unlocked `{cid}` for automatic renaming.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Antigravity Session Titler CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan sessions and preview suggested titles")
    p_scan.add_argument("--limit", type=int, default=20, help="Recent N unarchived top-level sessions (default 20)")
    p_scan.add_argument("--all", action="store_true", help="Scan all unarchived top-level sessions")
    p_scan.add_argument("--include-tagged", action="store_true", help="Include sessions already starting with a [Tag]")
    p_scan.add_argument("--include-locked", action="store_true", help="Include manually locked sessions")
    p_scan.add_argument("--current", action="store_true", help="Scan only the current (or --id) session")
    p_scan.add_argument("--id", help="Target conversation ID (with --current)")
    p_scan.add_argument("--lang", choices=["auto", "zh", "en", "other"], default=None, help="Override title language")
    p_scan.add_argument("--json-out", help="Write candidate plan JSON for apply")
    p_scan.set_defaults(func=cmd_scan)

    p_apply = sub.add_parser("apply", help="Apply approved title updates")
    p_apply.add_argument("--plan-file", help="Plan JSON file generated by scan --json-out")
    p_apply.add_argument("--exclude", help="Comma-separated indices to exclude, e.g. 1,3")
    p_apply.add_argument("--id", help="Conversation ID for a single update")
    p_apply.add_argument("--title", help="New title for a single update")
    p_apply.add_argument("--allow-custom", action="store_true", help="Allow titles without a fixed [Tag] prefix")
    p_apply.set_defaults(func=cmd_apply)

    p_status = sub.add_parser("status", help="Show tracked session stats and recent worker logs")
    p_status.set_defaults(func=cmd_status)

    p_unlock = sub.add_parser("unlock", help="Clear manual-edit lock for a session")
    p_unlock.add_argument("--id", required=True, help="Conversation ID (prefix supported)")
    p_unlock.set_defaults(func=cmd_unlock)

    p_star = sub.add_parser("star", help="Show GitHub star link or dismiss the star prompt")
    p_star.add_argument("--dismiss", action="store_true", help="Permanently disable star prompts")
    p_star.set_defaults(func=cmd_star)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
