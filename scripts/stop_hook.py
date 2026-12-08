"""Non-blocking Stop hook entrypoint for session-titler."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        print("{}")
        return 0

    if not isinstance(payload, dict):
        print("{}")
        return 0

    conv_id = str(payload.get("conversationId") or "").strip()
    if (
        not conv_id
        or payload.get("continuationActive")
        or payload.get("terminationReason") in {"USER_CANCELED", "ERROR"}
    ):
        print("{}")
        return 0

    try:
        worker_path = Path(__file__).resolve().with_name("worker.py")
        fd, tmp_path = tempfile.mkstemp(prefix="session-titler-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)

        subprocess.Popen(
            [sys.executable, str(worker_path), tmp_path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except Exception:
        # Never block or fail the agent loop from a background titler hook.
        pass

    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
