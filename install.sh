#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${ANTIGRAVITY_PLUGIN_DIR:-$HOME/.gemini/config/plugins/session-titler}"

echo "Installing session-titler to: $TARGET_DIR"
mkdir -p "$TARGET_DIR/scripts" "$TARGET_DIR/skills/tidy-sessions" "$TARGET_DIR/tests"

cp "$REPO_DIR/plugin.json" "$TARGET_DIR/plugin.json"
cp "$REPO_DIR/hooks.json" "$TARGET_DIR/hooks.json"
cp "$REPO_DIR/README.md" "$TARGET_DIR/README.md"
cp "$REPO_DIR/README.zh-CN.md" "$TARGET_DIR/README.zh-CN.md"
cp "$REPO_DIR/LICENSE" "$TARGET_DIR/LICENSE"

cp "$REPO_DIR/scripts/titler_core.py" "$TARGET_DIR/scripts/titler_core.py"
cp "$REPO_DIR/scripts/stop_hook.py" "$TARGET_DIR/scripts/stop_hook.py"
cp "$REPO_DIR/scripts/session_start_hook.py" "$TARGET_DIR/scripts/session_start_hook.py"
cp "$REPO_DIR/scripts/worker.py" "$TARGET_DIR/scripts/worker.py"
cp "$REPO_DIR/scripts/tidy_cli.py" "$TARGET_DIR/scripts/tidy_cli.py"
cp "$REPO_DIR/skills/tidy-sessions/SKILL.md" "$TARGET_DIR/skills/tidy-sessions/SKILL.md"
cp "$REPO_DIR/tests/test_titler_core.py" "$TARGET_DIR/tests/test_titler_core.py"

echo ""
echo "✅ session-titler installed successfully (existing .data/ state preserved)."
echo "   Enable/verify it in Antigravity Customizations, and set at least one LLM API key:"
echo "   GOOGLE_API_KEY / GEMINI_API_KEY, DEEPSEEK_API_KEY, or OPENAI_API_KEY."
echo ""
echo "⭐ If you find this plugin helpful, please star the repo:"
echo "   https://github.com/reynoldli/antigravity-session-titler"
