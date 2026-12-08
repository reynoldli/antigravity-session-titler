"""Non-blocking SessionStart hook to show a one-time GitHub Star invitation."""

from __future__ import annotations

import json
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from titler_core import StateStore, format_star_message, load_config  # noqa: E402


def main() -> int:
    try:
        sys.stdin.read()
        cfg = load_config()
        disabled = bool(cfg.get("disable_star_prompt", False))
        threshold = int(cfg.get("star_prompt_threshold", 5))
        should_show, total, lang = StateStore().consume_star_prompt(
            min_renames=threshold,
            disabled=disabled,
        )
        if not should_show:
            print("{}")
            return 0

        msg = format_star_message(total, lang=lang)
        print(
            json.dumps(
                {
                    "injectSteps": [
                        {
                            "systemMessage": {
                                "systemMessage": "",
                                "metadata": {"user_markdown": msg},
                            }
                        }
                    ]
                },
                ensure_ascii=False,
            )
        )
    except Exception:
        print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
