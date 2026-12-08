# Antigravity Session Titler

[English](./README.md) | 中文文档

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![GitHub Stars](https://img.shields.io/github/stars/reynoldli/antigravity-session-titler?style=social)](https://github.com/reynoldli/antigravity-session-titler)

**Antigravity Session Titler** 是一个 Antigravity 全局插件，能够自动归纳并整理每个对话（session）的标题，统一格式化为清晰易读的 **`[类型] 核心任务`**，并支持根据对话语言自动切换中英文及多语种输出。

> **解决什么痛点？** 默认情况下，Antigravity 会根据第一句话自动生成 session 标题。对话多了以后，侧边栏很快变成一堆模糊甚至误导的标题，回头根本找不到哪个会话在干嘛。本插件会在后台悄悄提炼核心任务、加上分类标签，同时绝不卡顿界面、也绝不覆盖你手动改过的标题。

---

## 核心特性

- **多语言自动适配（默认 `auto`）**：
  - **中文会话** → 使用中文标签 `[开发]`、`[排查]`、`[重构]`、`[调研]`、`[运维]`、`[文档]`、`[个人]`、`[家庭]`（中文为主，含英文术语时上限 36 字符）。
  - **英文会话** → 使用英文标签 `[Feat]`、`[Fix]`、`[Refactor]`、`[Research]`、`[Ops]`、`[Docs]`、`[Personal]`、`[Family]`（精炼英文短语，上限 56 字符）。
  - **其他语种**（日文、韩文、法/德/西语等）→ 使用通用英文标签 `[Feat]`–`[Family]`，任务描述自动使用用户对话的母语生成。
- **零阻塞后台 `Stop` 钩子**：
  - 每轮对话结束时，钩子立即返回 `{}` 并以分离进程（`start_new_session=True`）启动后台 Python worker，对主对话响应时间 **0 毫秒延迟**。
  - 自动跳过子 Agent 会话（`parentConversationId` 非空）和已归档会话。
- **智能节奏控制 + 手动改名永久锁**：
  - **首次定名**：用户消息满 2 轮（或第 1 轮已调用 ≥ 2 次工具）后自动生成首个标题。
  - **里程碑复审**：之后每新增 4 轮用户消息且距离上次更新 ≥ 120 秒时复审一次；仅在主任务明显转移或变得更具体时才更新。
  - **手动改名永久锁**：插件在本地 `state.json` 中记录自己上次写入的标题；每次更新前先通过 `ConversationService.GetConversation` 比对当前标题，一旦发现与上次写入不一致（说明你手动修改过），立即永久锁定该会话，之后绝不再动。
- **交互式 `/tidy-sessions` 批量整理**：
  - 扫描最近未归档会话，自动跳过已有标签或已锁定的会话，先展示带编号的 **「旧标题 → 建议新标题」** 对照表，**经你确认或剔除后再真正执行改名**。
- **零外部依赖 + 多模型通道支持**：
  - 纯 Python 3 标准库实现（`urllib.request`、`fcntl`、`json`），无需 `pip install` 任何第三方包。
  - 按优先级自动尝试 **Gemini Flash**（`GOOGLE_API_KEY` / `GEMINI_API_KEY`）、**DeepSeek**（`DEEPSEEK_API_KEY`）及 **OpenAI 兼容接口**（`OPENAI_API_KEY` + `OPENAI_BASE_URL`，支持 OpenRouter、vLLM 或本地 Ollama），主通道失败自动降级。
- **英文词边界安全截断**：
  - 超出长度限制时会自动回退到英文单词边界，不会把英文词组砍成半截。

---

## 分类标签体系

| 中文标签 | 英文标签 | 适用场景 |
| :--- | :--- | :--- |
| `[开发]` | `[Feat]` | 新功能开发、代码实现、脚本或插件编写 |
| `[排查]` | `[Fix]` | Bug 排查、报错调试、测试修复、视觉验收排错 |
| `[重构]` | `[Refactor]` | 代码重构、结构整理、性能优化 |
| `[调研]` | `[Research]` | 技术咨询、方案设计、架构讨论、工具调研 |
| `[运维]` | `[Ops]` | 环境配置、部署上线、账号认证、CI/CD 与工具链维护 |
| `[文档]` | `[Docs]` | 文档撰写、README、评审报告、总结归档 |
| `[个人]` | `[Personal]` | 个人事务、求职学习、个人财务与效率规划 |
| `[家庭]` | `[Family]` | 家庭事务、家人日程、家庭消费或出行规划 |

---

## 工作原理

```mermaid
flowchart LR
    A["对话轮次结束 (Stop Hook)"] -->|"秒回 {} (<10ms)"| B["主对话循环（零阻塞）"]
    A -->|"分离后台子进程"| C["worker.py"]
    C -->|"1. 校验子会话与手动锁"| D["ConversationService + state.json"]
    C -->|"2. 提取轨迹与工具调用"| E["transcript.jsonl"]
    C -->|"3. 自动识别语种并归纳"| F["Gemini / DeepSeek / OpenAI"]
    F -->|"4. 词边界校验并改名"| D
    G["SessionStart Hook"] -->|"累计改名达标后触发一次"| H["零 Token 消耗的 Star 引导提示"]
```

---

## 安装指南

### 一键安装（推荐）

```bash
git clone https://github.com/reynoldli/antigravity-session-titler.git
cd antigravity-session-titler
chmod +x install.sh
./install.sh
```

`install.sh` 会将插件文件安装或更新到 `~/.gemini/config/plugins/session-titler/`，同时完整保留你原有的 `.data/` 目录（包括 `state.json`、`config.json` 和 `worker.log`）。

### 手动安装

将仓库内容（不含 `.git`）复制到 `~/.gemini/config/plugins/session-titler/` 即可，Antigravity 会自动热加载全局插件，无需重启。

### 运行环境要求

- **Python 3.10+**
- 在 Antigravity 运行环境中至少配置以下任意一个 API Key：
  - `GOOGLE_API_KEY` 或 `GEMINI_API_KEY`（默认首选：Gemini Flash）
  - `DEEPSEEK_API_KEY`（默认备选：`deepseek-chat`）
  - `OPENAI_API_KEY`（可选 OpenAI 或兼容接口，支持配合 `OPENAI_BASE_URL` 使用）

---

## 使用说明

### 1. 后台自动模式（默认开启）

启用插件后，每次对话结束时 `Stop` hook 会自动在后台运行：
- 仅寒暄 1 句且未调用工具 → 暂不改名（`skipped:too_early`）。
- 聊满 2 轮（或第 1 轮就调用了 ≥ 2 次工具）→ 自动生成首个 `[类型] 核心任务` 标题。
- 之后每新增 4 轮且间隔 ≥ 2 分钟 → 复审一次，仅在主任务变化时更新。
- 一旦你在界面中手动改过标题 → 下次检查自动识别并永久锁定（`locked:manual_edit`）。

### 2. 使用 `/tidy-sessions` 批量整理旧会话

在任意对话中直接输入命令或自然语言即可：

- `/tidy-sessions` — 默认扫描最近 20 个未归档、未打标签、未锁定的顶层会话。
- `帮我整理最近 50 个 session` — 自定义扫描数量。
- `重新归纳并更新当前 session 标题` — 仅重新归纳当前会话。

所有批量操作都会先输出「旧标题 → 建议新标题」预览表，等你确认或剔除指定序号后才会真正修改。

### 3. 命令行（CLI）直接操作

```bash
CLI=~/.gemini/config/plugins/session-titler/scripts/tidy_cli.py

# 只读扫描最近 30 条会话并保存计划文件
python3 "$CLI" scan --limit 30 --json-out /tmp/plan.json

# 仅针对当前会话生成建议（可强制指定 zh / en）
python3 "$CLI" scan --current --lang zh
python3 "$CLI" scan --current --lang en

# 应用计划文件中的修改（可排除第 2、5 项）
python3 "$CLI" apply --plan-file /tmp/plan.json --exclude 2,5

# 手动指定单个会话标题
python3 "$CLI" apply --id <conversation-id> --title "[开发] 接入 OAuth2 登录流程"

# 查看已跟踪会话数、锁定数及最近后台日志
python3 "$CLI" status

# 解除某个会话的手动锁定，恢复自动归纳
python3 "$CLI" unlock --id <conversation-id-or-prefix>

# 查看 GitHub Star 引导或永久关闭提示
python3 "$CLI" star
python3 "$CLI" star --dismiss
```

---

## 配置参考（`config.json`）

可在 `$PLUGIN_DATA` 目录（默认为 `~/.gemini/config/plugins/session-titler/.data/config.json`）下创建可选配置文件：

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

### 配置项说明

| 字段 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `language` | `"auto"` | `"auto"`（按会话自动识别）、`"zh"`、`"en"` 或 `"other"` |
| `provider_order` | `["gemini", "deepseek", "openai"]` | 模型通道尝试顺序（自动跳过未配置 Key 的通道） |
| `gemini_models` | `["gemini-2.5-flash", "gemini-2.0-flash"]` | Gemini 模型优先级列表 |
| `deepseek_model` | `"deepseek-chat"` | DeepSeek 模型名称 |
| `openai_model` | `"gpt-4o-mini"` | OpenAI 兼容接口使用的模型名称 |
| `openai_base_url` | `"https://api.openai.com/v1"` | OpenAI 兼容接口地址（如 OpenRouter 或本地 Ollama `http://localhost:11434/v1`） |
| `min_turns_first` | `2` | 首次自动起名前所需的最少用户轮数 |
| `min_tools_first` | `2` | 首轮工具调用达到该次数时提前触发起名 |
| `recheck_turn_delta` | `4` | 触发里程碑复审所需的新增用户轮数 |
| `recheck_cooldown_sec` | `120` | 同一会话两次自动检查之间的最短冷却时间（秒） |
| `max_title_len_zh` | `36` | 中文标题最大字符数 |
| `max_title_len_en` | `56` | 英文 / 其他语种标题最大字符数 |
| `max_title_len` | `null` | 若设为整数，则统一覆盖中英文长度上限 |
| `custom_tags` | `[]` | 自定义额外标签前缀（如 `["[工作]", "[学习]"]`），命中后视为已分类 |
| `disable_star_prompt` | `false` | 设为 `true` 可关闭一次性的 GitHub Star 提示 |
| `star_prompt_threshold` | `5` | 累计整理达到多少个会话后在 `SessionStart` 展示一次 Star 引导 |

### 接入本地 Ollama（完全离线免费）

在环境变量中设置 `OPENAI_API_KEY=ollama`，并在 `config.json` 中配置：

```json
{
  "provider_order": ["openai"],
  "openai_base_url": "http://localhost:11434/v1",
  "openai_model": "qwen2.5:7b"
}
```

---

## 隐私与安全设计

- **数据完全本地保存**：`state.json` 与 `worker.log` 仅保存在本机 `$PLUGIN_DATA`（`.data/`）目录。
- **最小摘要发送**：仅提取会话前 3 轮 + 后 4 轮用户消息摘要与最近 2 条回复要点发送给所选模型，绝不上传代码库文件、密钥或完整日志。
- **不篡改 Antigravity 核心配置**：所有标题更新均通过官方 `ConversationService` 本地接口完成。
- **克制的一次性 Star 引导**：`SessionStart` 钩子使用空的 `systemMessage` + `metadata.user_markdown` 渲染提示，**消耗 0 个模型 Token**，整个生命周期**最多显示一次**，也可通过 `"disable_star_prompt": true` 或 `tidy_cli.py star --dismiss` 随时关闭。

---

## 排查与测试

- **查看运行状态与最近日志**：
  ```bash
  python3 ~/.gemini/config/plugins/session-titler/scripts/tidy_cli.py status
  ```
- **运行单元测试**：
  ```bash
  python3 -m unittest discover -s ~/.gemini/config/plugins/session-titler/tests -v
  ```
- **后台没有自动改名？**
  1. 确认 Antigravity 启动环境中至少导出了一个可用 API Key（`GOOGLE_API_KEY`、`GEMINI_API_KEY`、`DEEPSEEK_API_KEY` 或 `OPENAI_API_KEY`）。
  2. 通过 `tidy_cli.py status` 查看 `worker.log` 中是否有接口或模型报错。
  3. 检查该会话是否已被手动锁定（可执行 `tidy_cli.py unlock --id <会话ID>` 解锁）。

---

## 支持作者

如果 **Antigravity Session Titler** 让你的会话列表清爽了许多，欢迎去 GitHub 点个 **Star** 支持一下！也可以直接运行：

```bash
gh api -X PUT /user/starred/reynoldli/antigravity-session-titler
```

欢迎提交 Issue 和 Pull Request！

## 开源协议

[MIT](./LICENSE) © 2026 reynoldli
