"""Detached background worker invoked by stop_hook.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from titler_core import append_log, process_auto_session  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        return 0
    payload_path = Path(sys.argv[1])
    try:
        raw = payload_path.read_text(encoding="utf-8")
        payload = json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        append_log(f"worker error=read_payload:{exc}")
        return 0
    finally:
        try:
            os.unlink(payload_path)
        except OSError:
            pass

    if not isinstance(payload, dict):
        return 0

    try:
        process_auto_session(payload)
    except Exception as exc:  # noqa: BLE001
        conv_id = str(payload.get("conversationId") or "")[:8]
        append_log(f"conv={conv_id} worker_unhandled={exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
