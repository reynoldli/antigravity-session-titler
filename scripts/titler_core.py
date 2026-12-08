"""Core library for the antigravity-session-titler plugin."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.request
from typing import Any, Iterator

ZH_TAGS: tuple[str, ...] = (
    "[开发]",
    "[排查]",
    "[重构]",
    "[调研]",
    "[运维]",
    "[文档]",
    "[个人]",
    "[家庭]",
)

EN_TAGS: tuple[str, ...] = (
    "[Feat]",
    "[Fix]",
    "[Refactor]",
    "[Research]",
    "[Ops]",
    "[Docs]",
    "[Personal]",
    "[Family]",
)

ALLOWED_TAGS: tuple[str, ...] = ZH_TAGS + EN_TAGS

REPO_SLUG = "reynoldli/antigravity-session-titler"
REPO_URL = f"https://github.com/{REPO_SLUG}"

DEFAULT_CONFIG: dict[str, Any] = {
    "language": "auto",  # "auto" | "zh" | "en" | "other"
    "provider_order": ["gemini", "deepseek", "openai"],
    "gemini_models": ["gemini-2.5-flash", "gemini-2.0-flash"],
    "deepseek_model": "deepseek-chat",
    "openai_model": "gpt-4o-mini",
    "openai_base_url": "https://api.openai.com/v1",
    "min_turns_first": 2,
    "min_tools_first": 2,
    "recheck_turn_delta": 4,
    "recheck_cooldown_sec": 120,
    "max_title_len": None,
    "max_title_len_zh": 36,
    "max_title_len_en": 56,
    "custom_tags": [],
    "disable_star_prompt": False,
    "star_prompt_threshold": 5,
    "llm_timeout_sec": 20,
    "ls_timeout_sec": 10,
}

_TAG_DEFINITIONS_ZH = (
    "- [开发]：新功能开发、编码实现、脚本或插件编写\n"
    "- [排查]：Bug 定位修复、报错调试、测试排错\n"
    "- [重构]：代码重构、结构优化、清理整理\n"
    "- [调研]：问答咨询、技术调研、方案设计、架构讨论\n"
    "- [运维]：环境配置、部署上线、CI/CD、工具链维护\n"
    "- [文档]：文档编写、README、评审报告、总结归档\n"
    "- [个人]：个人事务、日常安排、个人学习、效率规划\n"
    "- [家庭]：家庭事务、家人日程、家庭消费或规划"
)

_TAG_DEFINITIONS_EN = (
    "- [Feat]: New feature development, coding, scripts, or plugin creation\n"
    "- [Fix]: Bug investigation, debugging, troubleshooting, or test fixes\n"
    "- [Refactor]: Code refactoring, cleanup, or architectural optimization\n"
    "- [Research]: Q&A, technical research, architecture design, or exploration\n"
    "- [Ops]: Environment setup, deployment, CI/CD, tooling, or maintenance\n"
    "- [Docs]: Documentation, READMEs, reviews, specs, or summaries\n"
    "- [Personal]: Personal tasks, learning, career, or productivity\n"
    "- [Family]: Family errands, schedules, planning, or household tasks"
)

_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
_METADATA_BLOCK_RE = re.compile(
    r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SKILL)>.*?</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SKILL)>",
    re.DOTALL,
)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_ASCII_ALPHA_RE = re.compile(r"[A-Za-z]")
_ACCENTED_LATIN_RE = re.compile(r"[\u00c0-\u024f]")
_OTHER_SCRIPT_RE = re.compile(r"[\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u0900-\u097f]")


@dataclass(frozen=True)
class TranscriptDigest:
    """Compact summary extracted from a conversation transcript."""

    user_turns: int
    tool_calls_count: int
    digest_text: str
    first_user_message: str
    detected_lang: str = "en"


def get_plugin_root() -> Path:
    """Return the root directory of the session-titler plugin."""
    return Path(__file__).resolve().parent.parent


def get_data_dir(data_dir: str | Path | None = None) -> Path:
    """Return the persistent data directory for state, config, and logs."""
    if data_dir is not None:
        path = Path(data_dir)
    elif os.environ.get("PLUGIN_DATA"):
        path = Path(os.environ["PLUGIN_DATA"])
    else:
        path = get_plugin_root() / ".data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_config(data_dir: str | Path | None = None) -> dict[str, Any]:
    """Load default config merged with optional config.json in the data dir."""
    config = dict(DEFAULT_CONFIG)
    cfg_path = get_data_dir(data_dir) / "config.json"
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                for key, val in loaded.items():
                    if val is not None:
                        config[key] = val
        except (OSError, ValueError):
            pass
    return config


def append_log(message: str, data_dir: str | Path | None = None) -> None:
    """Append a single timestamped line to worker.log without raising."""
    try:
        log_path = get_data_dir(data_dir) / "worker.log"
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {message}\n")
    except OSError:
        pass


def detect_language(text: str) -> str:
    """Detect whether text is primarily Chinese ('zh'), English ('en'), or 'other'."""
    if not text or not text.strip():
        return "en"

    cjk = len(_CJK_RE.findall(text))
    kana = len(_KANA_RE.findall(text))
    hangul = len(_HANGUL_RE.findall(text))
    latin = len(_ASCII_ALPHA_RE.findall(text))
    accented = len(_ACCENTED_LATIN_RE.findall(text))
    other_script = len(_OTHER_SCRIPT_RE.findall(text))

    # Japanese uses Kana + Kanji; Korean uses Hangul.
    if kana >= 2 or (kana > 0 and kana >= cjk * 0.2):
        return "other"
    if hangul >= 2 and hangul >= cjk:
        return "other"
    if other_script >= 3 or accented >= 2:
        return "other"

    total_zh_en = cjk + latin
    if cjk > 0 and kana == 0 and hangul == 0:
        if cjk >= 4 and (total_zh_en == 0 or cjk / total_zh_en >= 0.15):
            return "zh"
        if total_zh_en == cjk or cjk / max(1, total_zh_en) >= 0.25:
            return "zh"

    return "en"


class StateStore:
    """File-locked JSON store tracking written titles and manual-edit locks."""

    def __init__(self, state_path: str | Path | None = None) -> None:
        if state_path is not None:
            self.path = Path(state_path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
        else:
            self.path = get_data_dir() / "state.json"
        self.lock_path = self.path.with_suffix(".lock")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def _read_unlocked(self) -> dict[str, Any]:
        default_meta = {
            "totalRenamed": 0,
            "starPromptShown": False,
            "starDismissed": False,
            "lastLang": "en",
        }
        if not self.path.is_file():
            return {"conversations": {}, "meta": default_meta}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("conversations"), dict):
                meta = dict(default_meta)
                if isinstance(data.get("meta"), dict):
                    meta.update(data["meta"])
                data["meta"] = meta
                return data
        except (OSError, ValueError):
            pass
        return {"conversations": {}, "meta": default_meta}

    def _write_unlocked(self, data: dict[str, Any]) -> None:
        tmp_path = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        tmp_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, self.path)

    def get(self, conversation_id: str) -> dict[str, Any]:
        """Return a copy of the state entry for a conversation."""
        with self._locked():
            data = self._read_unlocked()
            entry = data["conversations"].get(conversation_id)
            return dict(entry) if isinstance(entry, dict) else {}

    def all_entries(self) -> dict[str, dict[str, Any]]:
        """Return a shallow copy of all stored conversation states."""
        with self._locked():
            data = self._read_unlocked()
            return {
                k: dict(v)
                for k, v in data["conversations"].items()
                if isinstance(v, dict)
            }

    def upsert(self, conversation_id: str, **fields: Any) -> dict[str, Any]:
        """Merge fields into a conversation's state entry atomically."""
        with self._locked():
            data = self._read_unlocked()
            convs = data["conversations"]
            entry = convs.get(conversation_id)
            if not isinstance(entry, dict):
                entry = {}
            entry.update(fields)
            convs[conversation_id] = entry
            self._write_unlocked(data)
            return dict(entry)

    def lock(self, conversation_id: str) -> dict[str, Any]:
        """Permanently lock a conversation against automatic renames."""
        return self.upsert(conversation_id, locked=True)

    def unlock(self, conversation_id: str) -> dict[str, Any]:
        """Clear the manual-edit lock for a conversation."""
        return self.upsert(conversation_id, locked=False)

    def get_meta(self) -> dict[str, Any]:
        """Return a copy of plugin-wide metadata."""
        with self._locked():
            return dict(self._read_unlocked()["meta"])

    def update_meta(self, **fields: Any) -> dict[str, Any]:
        """Atomically update plugin-wide metadata fields."""
        with self._locked():
            data = self._read_unlocked()
            data["meta"].update(fields)
            self._write_unlocked(data)
            return dict(data["meta"])

    def record_rename(self, lang: str = "en") -> dict[str, Any]:
        """Increment totalRenamed and remember the latest detected language."""
        with self._locked():
            data = self._read_unlocked()
            meta = data["meta"]
            meta["totalRenamed"] = int(meta.get("totalRenamed") or 0) + 1
            if lang:
                meta["lastLang"] = lang
            self._write_unlocked(data)
            return dict(meta)

    def consume_star_prompt(
        self, min_renames: int = 1, disabled: bool = False
    ) -> tuple[bool, int, str]:
        """Check and mark the one-time GitHub Star invitation atomically."""
        with self._locked():
            data = self._read_unlocked()
            meta = data["meta"]
            total = int(meta.get("totalRenamed") or 0)
            lang = str(meta.get("lastLang") or "en")
            if (
                disabled
                or meta.get("starPromptShown")
                or meta.get("starDismissed")
                or total < min_renames
            ):
                return False, total, lang
            meta["starPromptShown"] = True
            self._write_unlocked(data)
            return True, total, lang


def format_star_message(total_renamed: int, lang: str = "en") -> str:
    """Format a polite, one-time GitHub Star invitation."""
    if lang == "zh":
        return (
            f"✨ **Session Titler** 已累计帮你自动整理了 **{total_renamed}** 个会话标题。"
            f"如果觉得顺手，欢迎去 [GitHub]({REPO_URL}) 点个 **Star** 支持一下（此提示仅出现一次）。"
        )
    return (
        f"✨ **Session Titler** has organized **{total_renamed}** session titles for you. "
        f"If you find it helpful, consider giving it a **Star** on [GitHub]({REPO_URL}) (shown once)."
    )


class ConversationClient:
    """Minimal Connect HTTP+JSON client for Antigravity ConversationService."""

    def __init__(
        self,
        ls_address: str | None = None,
        csrf_token: str | None = None,
        timeout: int = 10,
    ) -> None:
        self.ls_address = (
            ls_address or os.environ.get("ANTIGRAVITY_LS_ADDRESS") or ""
        ).strip()
        self.csrf_token = (
            csrf_token or os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or ""
        ).strip()
        self.timeout = timeout
        if not self.ls_address or not self.csrf_token:
            raise RuntimeError(
                "Missing ANTIGRAVITY_LS_ADDRESS or ANTIGRAVITY_CSRF_TOKEN"
            )

    def _post(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = (
            f"http://{self.ls_address}"
            f"/product.v1.ConversationService/{method}"
        )
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": self.csrf_token,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(
                f"ConversationService.{method} HTTP {exc.code}: {detail}"
            ) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"ConversationService.{method} connection error: {exc.reason}"
            ) from exc

    def list_conversations(
        self,
        page_size: int = 20,
        page_token: str | None = None,
        include_archived: bool = False,
        parent_conversation_id: str | None = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "pageSize": page_size,
            "includeArchived": include_archived,
        }
        if page_token:
            payload["pageToken"] = page_token
        if parent_conversation_id is not None:
            payload["parentConversationId"] = parent_conversation_id
        return self._post("ListConversations", payload)

    def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        resp = self._post("GetConversation", {"conversationId": conversation_id})
        if "id" not in resp and isinstance(resp.get("conversation"), dict):
            return resp["conversation"]
        return resp

    def update_conversation(
        self, conversation_id: str, annotations: dict[str, Any]
    ) -> dict[str, Any]:
        resp = self._post(
            "UpdateConversation",
            {
                "conversationId": conversation_id,
                "annotations": annotations,
            },
        )
        if "id" not in resp and isinstance(resp.get("conversation"), dict):
            return resp["conversation"]
        return resp


def resolve_transcript_path(
    conversation_id: str, explicit_path: str | Path | None = None
) -> Path | None:
    """Locate the transcript.jsonl path for a conversation across product dirs."""
    if explicit_path:
        candidate = Path(explicit_path)
        if candidate.is_file():
            return candidate
    gemini_dir = Path.home() / ".gemini"
    for product_dir in ("antigravity", "antigravity-cli", "antigravity-ide"):
        candidate = (
            gemini_dir
            / product_dir
            / "brain"
            / conversation_id
            / ".system_generated"
            / "logs"
            / "transcript.jsonl"
        )
        if candidate.is_file():
            return candidate
    return None


def extract_user_request_text(raw_content: str) -> str:
    """Strip Antigravity XML wrappers and metadata from a user input step."""
    if not raw_content:
        return ""
    match = _USER_REQUEST_RE.search(raw_content)
    text = match.group(1) if match else raw_content
    text = _METADATA_BLOCK_RE.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def _truncate(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def parse_transcript(
    transcript_path: str | Path,
    workspace_paths: list[str] | None = None,
    max_digest_chars: int = 3500,
) -> TranscriptDigest | None:
    """Parse transcript.jsonl into a compact task digest and turn/tool counts."""
    path = Path(transcript_path)
    if not path.is_file():
        return None

    user_messages: list[str] = []
    assistant_replies: list[str] = []
    tool_names: Counter[str] = Counter()
    tool_calls_count = 0

    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue

                entry_type = entry.get("type")
                source = entry.get("source")

                if entry_type == "USER_INPUT" and source == "USER_EXPLICIT":
                    cleaned = extract_user_request_text(
                        str(entry.get("content") or "")
                    )
                    if cleaned:
                        user_messages.append(cleaned)
                elif entry_type == "PLANNER_RESPONSE":
                    calls = entry.get("tool_calls")
                    if isinstance(calls, list):
                        tool_calls_count += len(calls)
                        for call in calls:
                            if isinstance(call, dict) and call.get("name"):
                                tool_names[str(call["name"])] += 1
                    content = str(entry.get("content") or "").strip()
                    if content:
                        assistant_replies.append(content)
    except OSError:
        return None

    total_u = len(user_messages)
    if total_u <= 7:
        selected_indices = list(range(total_u))
    else:
        selected_indices = sorted(
            set(range(3)) | set(range(total_u - 4, total_u))
        )

    parts: list[str] = []
    if workspace_paths:
        names = [Path(p).name or p for p in workspace_paths if p]
        if names:
            parts.append("Workspace: " + ", ".join(names[:4]))

    if tool_names:
        top_tools = ", ".join(f"{name}({cnt})" for name, cnt in tool_names.most_common(6))
        parts.append(f"Tools: {top_tools}")

    if selected_indices:
        parts.append("User turns:")
        for idx in selected_indices:
            parts.append(f"- [U{idx + 1}] {_truncate(user_messages[idx], 380)}")

    if assistant_replies:
        parts.append("Recent assistant replies:")
        for idx, reply in enumerate(assistant_replies[-2:], start=1):
            parts.append(f"- [A{idx}] {_truncate(reply, 320)}")

    digest_text = "\n".join(parts)
    if len(digest_text) > max_digest_chars:
        digest_text = digest_text[:max_digest_chars].rstrip() + "\n…"

    lang_sample = "\n".join(user_messages) if user_messages else "\n".join(assistant_replies[-2:])
    return TranscriptDigest(
        user_turns=total_u,
        tool_calls_count=tool_calls_count,
        digest_text=digest_text,
        first_user_message=user_messages[0] if user_messages else "",
        detected_lang=detect_language(lang_sample),
    )


def _all_allowed_tags(custom_tags: list[str] | tuple[str, ...] | None = None) -> tuple[str, ...]:
    extra = tuple(str(t).strip() for t in (custom_tags or []) if str(t).strip())
    return ALLOWED_TAGS + extra


def _match_tag_prefix(
    text: str, custom_tags: list[str] | tuple[str, ...] | None = None
) -> str | None:
    """Match any Chinese, English (case-insensitive), or custom tag prefix."""
    for tag in ZH_TAGS:
        if text.startswith(tag):
            return tag
    lower_text = text.lower()
    for tag in EN_TAGS:
        if lower_text.startswith(tag.lower()):
            return tag
    for tag in custom_tags or []:
        t = str(tag).strip()
        if t and lower_text.startswith(t.lower()):
            return t
    return None


def has_tag_prefix(
    title: str | None,
    custom_tags: list[str] | tuple[str, ...] | None = None,
) -> bool:
    """Return True if title already begins with a supported tag."""
    cleaned = (title or "").strip()
    return _match_tag_prefix(cleaned, custom_tags=custom_tags) is not None


def validate_title(
    raw_title: str | None,
    max_len: int | None = None,
    lang: str = "zh",
    custom_tags: list[str] | tuple[str, ...] | None = None,
) -> str | None:
    """Validate and normalize a candidate `[Type] Core Task` title."""
    if not raw_title:
        return None
    text = str(raw_title).strip()
    text = text.strip("`\"'“”‘’")
    text = re.sub(r"\s+", " ", text).strip()

    matched_tag = _match_tag_prefix(text, custom_tags=custom_tags)
    if not matched_tag:
        return None

    body = text[len(matched_tag) :].strip()
    body = body.lstrip(":：-—· ").strip()
    if not body:
        return None

    if max_len is None:
        if matched_tag in ZH_TAGS:
            effective_max = 36
        elif matched_tag in EN_TAGS:
            effective_max = 56
        else:
            effective_max = 36 if lang == "zh" else 56
    else:
        effective_max = int(max_len)

    full = f"{matched_tag} {body}"
    if len(full) <= effective_max:
        return full

    allowed_body_len = max(4, effective_max - len(matched_tag) - 1)
    cut = body[:allowed_body_len]
    if (
        len(body) > allowed_body_len
        and re.match(r"[A-Za-z0-9_-]", body[allowed_body_len - 1])
        and re.match(r"[A-Za-z0-9_-]", body[allowed_body_len])
    ):
        match_word = re.match(r"^(.*?)([A-Za-z0-9_-]+)$", cut)
        if match_word and match_word.group(1).strip(" ，。、,;；:：-—_"):
            cut = match_word.group(1)
    trimmed = cut.rstrip(" ，。、,;；:：-—_")
    if not trimmed:
        trimmed = body[:allowed_body_len]
    return f"{matched_tag} {trimmed}"


def _build_title_prompt(
    digest_text: str,
    current_title: str | None = None,
    is_reeval: bool = False,
    lang: str = "zh",
) -> tuple[str, str]:
    if lang == "zh":
        system_prompt = (
            "你是一个负责归纳对话会话标题的助手。请根据对话摘要提炼用户当前的核心任务，输出严格 JSON。\n"
            "标题规范：\n"
            "1. 必须严格使用格式 `[类型] 核心任务`（标签后有一个半角空格）。\n"
            "2. `[类型]` 只能从以下 8 个固定中文标签中选 1 个：\n"
            f"{_TAG_DEFINITIONS_ZH}\n"
            "3. `核心任务` 以中文为主（必要技术名词可保留英文）。纯中文尽量精炼在 12~18 字内；若含英文术语，必须保证词组语义完整，总长（含标签）不超过 32 字（硬上限 36 字），严禁写出半截词或残缺表述。\n"
            "4. 要准确概括整个会话的核心目标，不要照抄寒暄、命令词或第一句话片段。\n"
        )
        if is_reeval and current_title:
            system_prompt += (
                "5. 当前是里程碑复审：只有当主任务发生明显变化、或者新标题比旧标题准确得多时，"
                "才设置 `\"should_update\": true`；如果只是在同一个任务上继续细节讨论，请设置 `\"should_update\": false`。\n"
                "输出 JSON Schema：{\"should_update\": boolean, \"title\": string, \"reason\": string}"
            )
            user_prompt = f"当前标题：{current_title}\n\n会话摘要：\n{digest_text}"
        else:
            system_prompt += (
                "输出 JSON Schema：{\"should_update\": true, \"title\": string, \"reason\": string}"
            )
            user_prompt = (
                f"已有原始标题（仅供参考，可能不准确）：{current_title or '（无）'}\n\n"
                f"会话摘要：\n{digest_text}"
            )
        return system_prompt, user_prompt

    lang_rule = (
        "3. Keep the task summary in concise English (3-7 words, total length <= 56 chars), focusing on the real primary goal rather than greetings or the first raw sentence.\n"
        if lang == "en"
        else "3. Write the task summary in the SAME language as the user's messages in the transcript (concise, total length <= 56 chars), focusing on the real primary goal.\n"
    )
    system_prompt = (
        "You are a session title summarizer. Distill the user's primary task from the conversation digest and return strict JSON.\n"
        "Title rules:\n"
        "1. Strictly use the format `[Tag] Core Task` (one ASCII space after the tag).\n"
        "2. `[Tag]` MUST be exactly one of these 8 tags:\n"
        f"{_TAG_DEFINITIONS_EN}\n"
        f"{lang_rule}"
        "4. Never truncate mid-word or output vague filler.\n"
    )
    if is_reeval and current_title:
        system_prompt += (
            "5. This is a milestone re-evaluation: set `\"should_update\": true` ONLY if the main goal clearly shifted or became substantially more specific; otherwise set `\"should_update\": false`.\n"
            "Output JSON Schema: {\"should_update\": boolean, \"title\": string, \"reason\": string}"
        )
        user_prompt = f"Current title: {current_title}\n\nConversation digest:\n{digest_text}"
    else:
        system_prompt += (
            "Output JSON Schema: {\"should_update\": true, \"title\": string, \"reason\": string}"
        )
        user_prompt = (
            f"Existing fallback title (for reference only): {current_title or '(none)'}\n\n"
            f"Conversation digest:\n{digest_text}"
        )
    return system_prompt, user_prompt


def _parse_llm_json(raw_text: str) -> dict[str, Any]:
    cleaned = _CODE_FENCE_RE.sub("", raw_text.strip()).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response is not a JSON object")
    return parsed


def _call_gemini(
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: int,
) -> dict[str, Any]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 256,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    candidates = data.get("candidates") or []
    parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
    text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
    if not text.strip():
        raise RuntimeError(f"Empty response from Gemini model {model}")
    return _parse_llm_json(text)


def _call_openai_compatible(
    api_key: str,
    base_url: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: int,
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 256,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    text = ((choices[0].get("message") or {}).get("content") or "") if choices else ""
    if not text.strip():
        raise RuntimeError(f"Empty response from model {model}")
    return _parse_llm_json(text)


def _resolve_max_len(cfg: dict[str, Any], resolved_lang: str) -> int:
    override = cfg.get("max_title_len")
    if override is not None:
        return int(override)
    if resolved_lang == "zh":
        return int(cfg.get("max_title_len_zh", 36))
    return int(cfg.get("max_title_len_en", 56))


def generate_title(
    digest_text: str,
    current_title: str | None = None,
    is_reeval: bool = False,
    config: dict[str, Any] | None = None,
    lang: str | None = None,
) -> dict[str, Any]:
    """Generate or re-evaluate a session title with automatic language detection."""
    cfg = config or load_config()
    timeout = int(cfg.get("llm_timeout_sec", 20))
    custom_tags = cfg.get("custom_tags") or []

    configured_lang = str(lang or cfg.get("language") or "auto").strip().lower()
    if configured_lang in {"zh", "en", "other"}:
        resolved_lang = configured_lang
    else:
        resolved_lang = detect_language(digest_text)

    max_len = _resolve_max_len(cfg, resolved_lang)
    system_prompt, user_prompt = _build_title_prompt(
        digest_text=digest_text,
        current_title=current_title,
        is_reeval=is_reeval,
        lang=resolved_lang,
    )

    google_key = (
        os.environ.get("GOOGLE_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or ""
    ).strip()
    deepseek_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    openai_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    openai_base_url = (
        os.environ.get("OPENAI_BASE_URL")
        or str(cfg.get("openai_base_url") or "https://api.openai.com/v1")
    ).strip()

    provider_order = cfg.get("provider_order") or ["gemini", "deepseek", "openai"]
    attempts: list[tuple[str, Any]] = []
    for provider in provider_order:
        p = str(provider).strip().lower()
        if p == "gemini" and google_key:
            for model in cfg.get("gemini_models", ["gemini-2.5-flash", "gemini-2.0-flash"]):
                attempts.append(
                    (
                        f"gemini:{model}",
                        lambda m=model: _call_gemini(
                            google_key, m, system_prompt, user_prompt, timeout
                        ),
                    )
                )
        elif p == "deepseek" and deepseek_key:
            ds_model = str(cfg.get("deepseek_model", "deepseek-chat"))
            attempts.append(
                (
                    f"deepseek:{ds_model}",
                    lambda m=ds_model: _call_openai_compatible(
                        deepseek_key,
                        "https://api.deepseek.com",
                        m,
                        system_prompt,
                        user_prompt,
                        timeout,
                    ),
                )
            )
        elif p == "openai" and openai_key:
            oa_model = str(cfg.get("openai_model", "gpt-4o-mini"))
            attempts.append(
                (
                    f"openai:{oa_model}",
                    lambda m=oa_model: _call_openai_compatible(
                        openai_key,
                        openai_base_url,
                        m,
                        system_prompt,
                        user_prompt,
                        timeout,
                    ),
                )
            )

    if not attempts:
        raise RuntimeError(
            "No API key found (set GOOGLE_API_KEY/GEMINI_API_KEY, DEEPSEEK_API_KEY, or OPENAI_API_KEY)"
        )

    errors: list[str] = []
    for provider_name, caller in attempts:
        try:
            raw = caller()
            should_update = bool(raw.get("should_update", True))
            reason = str(raw.get("reason") or "").strip()
            if is_reeval and not should_update:
                return {
                    "should_update": False,
                    "title": current_title or "",
                    "reason": reason or "Main task unchanged",
                    "provider": provider_name,
                    "lang": resolved_lang,
                }
            normalized = validate_title(
                raw.get("title"),
                max_len=max_len,
                lang=resolved_lang,
                custom_tags=custom_tags,
            )
            if not normalized:
                raise ValueError(f"Invalid title format: {raw.get('title')!r}")
            return {
                "should_update": True,
                "title": normalized,
                "reason": reason,
                "provider": provider_name,
                "lang": resolved_lang,
            }
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{provider_name} -> {exc}")

    raise RuntimeError("All LLM providers failed: " + "; ".join(errors))


def process_auto_session(
    payload: dict[str, Any],
    *,
    client: ConversationClient | None = None,
    store: StateStore | None = None,
    config: dict[str, Any] | None = None,
    title_generator: Any = None,
    now_ts: float | None = None,
) -> str:
    """Run the automatic Stop-hook summarization and rename pipeline."""
    conv_id = str(payload.get("conversationId") or "").strip()
    if not conv_id:
        return "skipped:missing_id"

    cfg = config or load_config()
    state_store = store or StateStore()
    now = time.time() if now_ts is None else now_ts
    custom_tags = cfg.get("custom_tags") or []

    try:
        conv_client = client or ConversationClient(
            timeout=int(cfg.get("ls_timeout_sec", 10))
        )
        conv = conv_client.get_conversation(conv_id)
    except Exception as exc:  # noqa: BLE001
        append_log(f"conv={conv_id[:8]} error=get_conversation:{exc}")
        return "error:get_conversation"

    metadata = conv.get("metadata") or {}
    if metadata.get("parentConversationId"):
        return "skipped:subagent"

    annotations = conv.get("annotations") or {}
    if annotations.get("archived"):
        return "skipped:archived"

    current_title = str(annotations.get("title") or "").strip()
    entry = state_store.get(conv_id)
    if entry.get("locked"):
        return "skipped:locked"

    last_written = entry.get("lastWrittenTitle")
    if last_written and current_title != last_written:
        state_store.lock(conv_id)
        append_log(
            f"conv={conv_id[:8]} locked=manual_edit expected={last_written!r} actual={current_title!r}"
        )
        return "locked:manual_edit"

    if not last_written and has_tag_prefix(current_title, custom_tags=custom_tags):
        state_store.lock(conv_id)
        append_log(f"conv={conv_id[:8]} locked=existing_tag title={current_title!r}")
        return "locked:existing_tag"

    transcript_path = resolve_transcript_path(conv_id, payload.get("transcriptPath"))
    if not transcript_path:
        return "skipped:no_transcript"

    digest = parse_transcript(
        transcript_path,
        workspace_paths=payload.get("workspacePaths"),
    )
    if not digest:
        return "skipped:empty_transcript"

    is_reeval = bool(last_written)
    if not is_reeval:
        min_turns = int(cfg.get("min_turns_first", 2))
        min_tools = int(cfg.get("min_tools_first", 2))
        if digest.user_turns < min_turns and not (
            digest.user_turns >= 1 and digest.tool_calls_count >= min_tools
        ):
            return "skipped:too_early"
    else:
        turn_delta = digest.user_turns - int(entry.get("lastUserTurns") or 0)
        elapsed = now - float(entry.get("lastUpdatedAt") or 0)
        if turn_delta < int(cfg.get("recheck_turn_delta", 4)) or elapsed < float(
            cfg.get("recheck_cooldown_sec", 120)
        ):
            return "skipped:cadence"

    configured_lang = str(cfg.get("language") or "auto").strip().lower()
    target_lang = (
        configured_lang
        if configured_lang in {"zh", "en", "other"}
        else digest.detected_lang
    )

    gen_fn = title_generator or generate_title
    try:
        result = gen_fn(
            digest.digest_text,
            current_title=current_title,
            is_reeval=is_reeval,
            config=cfg,
            lang=target_lang,
        )
    except Exception as exc:  # noqa: BLE001
        append_log(f"conv={conv_id[:8]} error=llm:{exc}")
        return "error:llm"

    if is_reeval and not result.get("should_update"):
        state_store.upsert(
            conv_id,
            lastUserTurns=digest.user_turns,
            lastUpdatedAt=now,
        )
        append_log(
            f"conv={conv_id[:8]} action=keep provider={result.get('provider')} title={current_title!r}"
        )
        return "kept:unchanged"

    new_title = str(result.get("title") or "").strip()
    if not new_title or new_title == current_title:
        state_store.upsert(
            conv_id,
            lastWrittenTitle=current_title or last_written or "",
            lastUserTurns=digest.user_turns,
            lastUpdatedAt=now,
        )
        return "kept:same_title"

    try:
        latest_conv = conv_client.get_conversation(conv_id)
        latest_title = str((latest_conv.get("annotations") or {}).get("title") or "").strip()
        if last_written and latest_title != last_written:
            state_store.lock(conv_id)
            append_log(f"conv={conv_id[:8]} locked=concurrent_edit actual={latest_title!r}")
            return "locked:manual_edit"
        if (
            not last_written
            and latest_title != current_title
            and has_tag_prefix(latest_title, custom_tags=custom_tags)
        ):
            state_store.lock(conv_id)
            return "locked:existing_tag"
        conv_client.update_conversation(conv_id, {"title": new_title})
    except Exception as exc:  # noqa: BLE001
        append_log(f"conv={conv_id[:8]} error=update:{exc}")
        return "error:update"

    state_store.upsert(
        conv_id,
        lastWrittenTitle=new_title,
        lastUserTurns=digest.user_turns,
        lastUpdatedAt=now,
        locked=False,
    )
    state_store.record_rename(lang=target_lang)
    append_log(
        f"conv={conv_id[:8]} action=renamed lang={target_lang} provider={result.get('provider')} old={current_title!r} new={new_title!r}"
    )
    return "renamed"
