"""Unit tests for antigravity-session-titler."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import titler_core as tc  # noqa: E402


class FakeConversationClient:
    """In-memory mock of ConversationClient for deterministic pipeline tests."""

    def __init__(self, conv: dict) -> None:
        self.conv = conv
        self.updates: list[dict] = []

    def get_conversation(self, conversation_id: str) -> dict:
        return json.loads(json.dumps(self.conv))

    def update_conversation(self, conversation_id: str, annotations: dict) -> dict:
        self.updates.append(dict(annotations))
        self.conv.setdefault("annotations", {}).update(annotations)
        return self.get_conversation(conversation_id)


def _write_transcript(path: Path, user_msgs: list[str], tool_calls: int = 0) -> None:
    lines: list[str] = []
    step = 0
    for idx, msg in enumerate(user_msgs):
        content = (
            f"<USER_REQUEST>\n{msg}\n</USER_REQUEST>\n"
            "<ADDITIONAL_METADATA>\nThe current local time is: 2026-12-08\n</ADDITIONAL_METADATA>\n"
            "<USER_SETTINGS_CHANGE>\nModel Selection changed\n</USER_SETTINGS_CHANGE>"
        )
        lines.append(
            json.dumps(
                {
                    "step_index": step,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": content,
                },
                ensure_ascii=False,
            )
        )
        step += 1
        calls = (
            [{"name": "read_file", "args": {}} for _ in range(tool_calls)]
            if idx == 0 and tool_calls > 0
            else []
        )
        lines.append(
            json.dumps(
                {
                    "step_index": step,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": f"Reply to {idx}",
                    "tool_calls": calls,
                },
                ensure_ascii=False,
            )
        )
        step += 1
    lines.append("{malformed json line")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestTitlerCore(unittest.TestCase):
    def test_detect_language_multi_script(self) -> None:
        self.assertEqual(tc.detect_language("帮我写一个自动归纳会话名称的插件"), "zh")
        self.assertEqual(tc.detect_language("在 Next.js 中配置 TypeScript 和 ESLint"), "zh")
        self.assertEqual(tc.detect_language("请帮我修 bug"), "zh")
        self.assertEqual(tc.detect_language("Build a session titler plugin for Antigravity"), "en")
        self.assertEqual(tc.detect_language("Check what this error means: 错"), "en")
        self.assertEqual(tc.detect_language("Antigravityのセッションタイトルを整理して"), "other")
        self.assertEqual(tc.detect_language("세션 제목을 자동으로 정리하는 플러그인"), "other")
        self.assertEqual(tc.detect_language("Créer un plugin pour gérer les sessions"), "other")

    def test_validate_title_zh_and_en_tags_and_word_safe_trim(self) -> None:
        for tag in tc.ZH_TAGS:
            self.assertTrue(tc.has_tag_prefix(f"{tag} 测试任务"))
            self.assertEqual(tc.validate_title(f"{tag}测试任务"), f"{tag} 测试任务")
        for tag in tc.EN_TAGS:
            self.assertTrue(tc.has_tag_prefix(f"{tag} Test task"))
            self.assertEqual(tc.validate_title(f"{tag.lower()}Test task"), f"{tag} Test task")

        self.assertEqual(tc.validate_title('"[个人] 整理年度体检报告"'), "[个人] 整理年度体检报告")
        self.assertEqual(tc.validate_title("[家庭] 规划春节杭州三日游"), "[家庭] 规划春节杭州三日游")
        self.assertEqual(
            tc.validate_title("[Feat] Implement OAuth2 token refresh flow"),
            "[Feat] Implement OAuth2 token refresh flow",
        )
        self.assertIsNone(tc.validate_title("[Unknown] Some task"))
        self.assertIsNone(tc.validate_title("[开发]   "))

        mixed_complete = tc.validate_title("[调研] 借鉴 knowledge-wiki 架构融入本体 skill")
        self.assertEqual(mixed_complete, "[调研] 借鉴 knowledge-wiki 架构融入本体 skill")

        word_safe = tc.validate_title("[运维] 恢复Stats监控插件自启并清理BetterDisplay", max_len=24)
        self.assertEqual(word_safe, "[运维] 恢复Stats监控插件自启并清理")

    def test_build_title_prompt_adapts_to_language(self) -> None:
        sys_zh, _ = tc._build_title_prompt("摘要", lang="zh")
        self.assertIn("[开发]", sys_zh)
        self.assertIn("[家庭]", sys_zh)

        sys_en, _ = tc._build_title_prompt("digest", lang="en")
        self.assertIn("[Feat]", sys_en)
        self.assertIn("[Family]", sys_en)
        self.assertIn("English", sys_en)

        sys_other, _ = tc._build_title_prompt("digest", lang="other")
        self.assertIn("[Feat]", sys_other)
        self.assertIn("SAME language as the user's messages", sys_other)

    def test_parse_transcript_extracts_user_request_and_language(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp) / "transcript.jsonl"
            _write_transcript(tpath, ["帮我写一个插件", "加上个人和家庭标签"], tool_calls=3)
            digest = tc.parse_transcript(tpath, workspace_paths=["/tmp/my-repo"])
            self.assertIsNotNone(digest)
            assert digest is not None
            self.assertEqual(digest.user_turns, 2)
            self.assertEqual(digest.tool_calls_count, 3)
            self.assertEqual(digest.detected_lang, "zh")
            self.assertEqual(digest.first_user_message, "帮我写一个插件")
            self.assertIn("帮我写一个插件", digest.digest_text)
            self.assertNotIn("ADDITIONAL_METADATA", digest.digest_text)
            self.assertNotIn("USER_SETTINGS_CHANGE", digest.digest_text)

            en_path = Path(tmp) / "en_transcript.jsonl"
            _write_transcript(en_path, ["Fix the OAuth token refresh bug", "Add unit tests"], tool_calls=1)
            en_digest = tc.parse_transcript(en_path)
            self.assertIsNotNone(en_digest)
            assert en_digest is not None
            self.assertEqual(en_digest.detected_lang, "en")

    def test_auto_pipeline_cadence_and_manual_edit_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tpath = tmp_dir / "transcript.jsonl"
            store = tc.StateStore(tmp_dir / "state.json")
            cfg = dict(tc.DEFAULT_CONFIG)

            _write_transcript(tpath, ["你好"], tool_calls=0)
            client = FakeConversationClient(
                {"id": "conv-1", "metadata": {}, "annotations": {"title": "Initial"}}
            )
            calls = []

            def fake_gen(digest, current_title=None, is_reeval=False, config=None, lang=None):
                calls.append((current_title, is_reeval, lang))
                return {
                    "should_update": True,
                    "title": "[开发] 构建 Session 自动命名插件" if not is_reeval else "[开发] 完善插件批量整理功能",
                    "reason": "test",
                    "provider": "mock",
                }

            res1 = tc.process_auto_session(
                {"conversationId": "conv-1", "transcriptPath": str(tpath)},
                client=client,
                store=store,
                config=cfg,
                title_generator=fake_gen,
                now_ts=1000.0,
            )
            self.assertEqual(res1, "skipped:too_early")
            self.assertEqual(len(calls), 0)

            _write_transcript(tpath, ["你好", "写个自动命名插件"], tool_calls=0)
            res2 = tc.process_auto_session(
                {"conversationId": "conv-1", "transcriptPath": str(tpath)},
                client=client,
                store=store,
                config=cfg,
                title_generator=fake_gen,
                now_ts=1000.0,
            )
            self.assertEqual(res2, "renamed")
            self.assertEqual(client.conv["annotations"]["title"], "[开发] 构建 Session 自动命名插件")
            self.assertEqual(store.get("conv-1")["lastWrittenTitle"], "[开发] 构建 Session 自动命名插件")
            self.assertEqual(store.get_meta()["totalRenamed"], 1)

            _write_transcript(tpath, ["1", "2", "3", "4"], tool_calls=0)
            res3 = tc.process_auto_session(
                {"conversationId": "conv-1", "transcriptPath": str(tpath)},
                client=client,
                store=store,
                config=cfg,
                title_generator=fake_gen,
                now_ts=1200.0,
            )
            self.assertEqual(res3, "skipped:cadence")

            _write_transcript(tpath, ["1", "2", "3", "4", "5", "6"], tool_calls=0)
            res4 = tc.process_auto_session(
                {"conversationId": "conv-1", "transcriptPath": str(tpath)},
                client=client,
                store=store,
                config=cfg,
                title_generator=fake_gen,
                now_ts=1060.0,
            )
            self.assertEqual(res4, "skipped:cadence")

            res5 = tc.process_auto_session(
                {"conversationId": "conv-1", "transcriptPath": str(tpath)},
                client=client,
                store=store,
                config=cfg,
                title_generator=fake_gen,
                now_ts=1200.0,
            )
            self.assertEqual(res5, "renamed")
            self.assertEqual(client.conv["annotations"]["title"], "[开发] 完善插件批量整理功能")

            client.conv["annotations"]["title"] = "我手动改的标题"
            res6 = tc.process_auto_session(
                {"conversationId": "conv-1", "transcriptPath": str(tpath)},
                client=client,
                store=store,
                config=cfg,
                title_generator=fake_gen,
                now_ts=1500.0,
            )
            self.assertEqual(res6, "locked:manual_edit")
            self.assertTrue(store.get("conv-1")["locked"])

            _write_transcript(tpath, [str(i) for i in range(12)], tool_calls=0)
            res7 = tc.process_auto_session(
                {"conversationId": "conv-1", "transcriptPath": str(tpath)},
                client=client,
                store=store,
                config=cfg,
                title_generator=fake_gen,
                now_ts=2000.0,
            )
            self.assertEqual(res7, "skipped:locked")
            self.assertEqual(client.conv["annotations"]["title"], "我手动改的标题")

    def test_first_turn_with_tools_and_subagent_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tpath = tmp_dir / "transcript.jsonl"
            _write_transcript(tpath, ["帮我排查报错"], tool_calls=2)
            store = tc.StateStore(tmp_dir / "state.json")

            subagent_client = FakeConversationClient(
                {
                    "id": "sub-1",
                    "metadata": {"parentConversationId": "parent-1"},
                    "annotations": {"title": "Subagent"},
                }
            )
            self.assertEqual(
                tc.process_auto_session(
                    {"conversationId": "sub-1", "transcriptPath": str(tpath)},
                    client=subagent_client,
                    store=store,
                ),
                "skipped:subagent",
            )

            main_client = FakeConversationClient(
                {"id": "main-1", "metadata": {}, "annotations": {"title": "Initial"}}
            )
            res = tc.process_auto_session(
                {"conversationId": "main-1", "transcriptPath": str(tpath)},
                client=main_client,
                store=store,
                title_generator=lambda *a, **kw: {
                    "should_update": True,
                    "title": "[排查] 定位登录接口报错",
                    "reason": "tools",
                    "provider": "mock",
                },
            )
            self.assertEqual(res, "renamed")
            self.assertEqual(main_client.conv["annotations"]["title"], "[排查] 定位登录接口报错")

    def test_star_prompt_lifecycle_and_session_start_hook(self) -> None:
        hook_path = SCRIPTS_DIR / "session_start_hook.py"
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env["PLUGIN_DATA"] = tmp
            store = tc.StateStore(Path(tmp) / "state.json")

            # Below threshold (4 < 5): outputs {}
            for _ in range(4):
                store.record_rename(lang="zh")
            proc1 = subprocess.run(
                [sys.executable, str(hook_path)],
                input="{}",
                text=True,
                capture_output=True,
                env=env,
                timeout=3,
                check=True,
            )
            self.assertEqual(json.loads(proc1.stdout), {})

            # Reaches threshold (5 >= 5): shows star prompt once
            store.record_rename(lang="zh")
            proc2 = subprocess.run(
                [sys.executable, str(hook_path)],
                input="{}",
                text=True,
                capture_output=True,
                env=env,
                timeout=3,
                check=True,
            )
            out2 = json.loads(proc2.stdout)
            md = out2["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
            self.assertIn(tc.REPO_URL, md)
            self.assertIn("5", md)

            # Second call is silent {}
            proc3 = subprocess.run(
                [sys.executable, str(hook_path)],
                input="{}",
                text=True,
                capture_output=True,
                env=env,
                timeout=3,
                check=True,
            )
            self.assertEqual(json.loads(proc3.stdout), {})

    def test_stop_hook_returns_fast_empty_json(self) -> None:
        hook_path = SCRIPTS_DIR / "stop_hook.py"
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env["PLUGIN_DATA"] = tmp
            env.pop("ANTIGRAVITY_LS_ADDRESS", None)
            env.pop("ANTIGRAVITY_CSRF_TOKEN", None)

            payload = {
                "conversationId": "test-hook-conv",
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
            }
            start = time.monotonic()
            proc = subprocess.run(
                [sys.executable, str(hook_path)],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                env=env,
                timeout=3,
                check=True,
            )
            elapsed = time.monotonic() - start
            self.assertEqual(proc.stdout.strip(), "{}")
            self.assertLess(elapsed, 1.5)


if __name__ == "__main__":
    unittest.main()
