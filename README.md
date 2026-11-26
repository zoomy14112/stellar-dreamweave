# 星辰织影 / Stellar Dreamweave

从一句愿望，到一部可以玩的视觉小说。一个本地运行、浏览器交互的全自动创作系统，由六个角色 Skill 分工协作：预处理、编剧、监督、导演、作画、配音。

> 当前进度：**P2 质量闭环与记忆**。许愿式创作、主动澄清、设定变更审批、制作人多轮对话与只读项目检查器已可用；残篇续写与视觉小说将在 P3 接入，完整 Web 创建页在 P4。

## 快速开始

```bash
# 1. 配置密钥（可跳过，先用 Mock 模式）
cp .env.example .env
# 编辑 .env，填入 MAIN_* / IMAGE_* / VOICE_* / SEARCH_* 的 Key

# 2. 启动 Web 骨架（默认 http://127.0.0.1:14112）
python run.py

# 3. 许愿流水线：默认 Mock，无密钥、无网络
python scripts/run_wish.py --quiet

# 4. 制作人多轮对话（把 <id> 换成上一步输出的项目 ID）
python scripts/chat_project.py --project <id> --message "第2章为什么被打回？"

# 5. 只读项目检查器
# 浏览器打开 http://127.0.0.1:14112/inspect.html
```

默认端口为 **14112**，可用 `--port` 临时覆盖。真实模型加 `--live`。

## P2 已实现

- **主动澄清**：预处理产出问题 → 用户回答/默认值 → 写入 `state/clarification.json` 与 `state/decisions.json`；没有回答且不加默认时暂停为 `needs_clarification`；
- **设定变更审批**：编剧在 `world_updates` 提案，监督通过的章节才由编排器写入 `bible/canon_updates.jsonl` 与圣经；重复/无效更新拒绝并留痕；
- **用户画像**：`data/profiles/presets.json` 提供网文读者 / 文学创作者 / 视觉小说玩家，`--profile` 可用；
- **制作人多轮对话**：`chat_project.py` 维护 `chat.jsonl`，注入项目快照、质量、决策与最近 8 轮；P2 只读问答；
- **只读项目检查器**：`/inspect.html` 查看质量、上下文清单、正文、对话与决策；上下文清单可一键导出 JSON；
- **质量报告增强**：章节轮次/分数、问题修复状态、设定变更、澄清决策、审查记录；
- **质量闭环**：定向重写、复审、两轮失败暂停为 `needs_user`，并记录暂停原因。

一次 Mock 运行的产物在 `data/projects/<id>/`：

```
manuscript/full.md            成稿
quality.md / quality.json     质量报告（含设定变更与澄清决策）
review/issues.jsonl           每轮审查与修复记录
state/decisions.json          澄清、暂停、设定拒绝等决策留痕
state/clarification.json      澄清问题与回答
bible/canon_updates.jsonl     设定变更审批记录
chat.jsonl                    制作人对话
logs/agent-*.jsonl            模型调用/Agent 运行日志
logs/context_*.json           每次生成的上下文清单
drafts/rejected/              被拒草稿
```

验收记录：`docs/verification/p1_mock.md`（P1 成稿与质量）与 `docs/verification/p2_memory.md`（P2 澄清/设定变更/对话/检查器）。

## P1 已实现

- **六个 Skill 文件化**：`studio/skills/{preprocess,screenwrite,supervise,direct,illustrate,voice}/SKILL.md` + `schema.json`；
- **Skill 加载器**：解析受限 YAML frontmatter、校验 schema、缺一个拒绝启动；
- **SubAgent 运行时**：上下文包、JSON 动作协议、工具循环、schema 校验/重试、JSONL 日志、上下文清单；
- **三个角色接入**：预处理 → 圣经/人设/风格/大纲；编剧 → 正文 + 元信息块；监督 → 证据化裁决与复审；
- **许愿流水线**：预处理 → 澄清 → 圣经审查 → 大纲审查 → 逐章写作 ⇄ 打回重写 → 成稿 → 终审 → 质量报告；
- **项目持久化**：`project.json`、圣经、章节、被拒草稿、审查记录、状态、成本、检查点；
- **Mock 演示**：固定 3 章故事，第 2 章故意被打回一次，演示「打回 → 定向重写 → 复审通过」；
- **参数映射**：0–100 滑杆 → 分角色 temperature（预处理 0.3 / 编剧 0.6 / 监督 0.1 @ dial=50）。

## P0 已实现

- 前后端分离：`web/` 纯静态 HTML/CSS/JS，`app/` Python 标准库 HTTP 服务；
- `/api/health` 健康检查：返回版本、阶段、端口、模型配置是否齐全（不返回密钥）；
- Anthropic Messages / OpenAI Chat Completions 双协议适配，URL 自动识别；
- 文本客户端：超时、退避重试、`x-api-key → Bearer` 鉴权回退、`thinking` 字段回退、错误脱敏；
- 生图 / 语音 / 搜索三个最小客户端，供探针与后续阶段复用；
- 四类服务探针脚本与报告（`docs/verification/probe.md`）；
- 路径沙箱、统一错误结构、CSP 安全头。

### 图像模型试换（2026-11-26）

- `gpt-image-1.5`：404，服务端说该模型未绑定任何账号；
- `gpt-image-2.5-flare`：503 `upstream failed`；
- `gpt-image-2.5-sunburst`：503 `No available compatible accounts`；
- `gpt-image-2`：**已多次成功**；2026-11-26 21:26 四类完整探针通过（1.86 MB / 60.6s，金色星形图有效）；此前曾有 502/503，按“账户池间歇可用”管理。

默认已切到 **`gpt-image-2`**；当前通道可用，但 P3 仍保留重试与占位图兜底。完整记录见 `docs/verification/image_model_trials.md`。

### 生图双备案（适配层已接入，作画流程待 P3）

- **现有 GPT 通道保留为主用**：`IMAGE_*` 配置与 `gpt-image-2` 行为不变；2026-11-26 复测通过（2.0 MB / 60.7s）；
- **火山方舟 Ark 作为可切换备用**：使用独立 `ARK_*`，不覆盖 GPT；参数为 `watermark=false`、`background`、`output_format=png`，不发送 `quality`/`n`；
- **统一 `ImageRouter`**：主用失败按策略回退一次；两条都失败时返回占位 SVG，视觉小说构建不中断；内容审核/参数错误不回退、不伪装成缺图；
- **当前阻塞**：方舟真实调用返回 401 `The API key format is incorrect`；`.env` 里的值很可能是 Key 名称而不是 Key 值，需换成控制台完整 Key 值后再做真实出图验收（Mock 合同测试已通过）；
- 详细契约、能力矩阵、回退规则、实现与验证记录见 [docs/image_providers.md](docs/image_providers.md)。

## 常用命令

```bash
# 用户画像 / 交互澄清 / 非交互回答
python scripts/run_wish.py --profile 网文读者 --interactive-clarify
python scripts/run_wish.py --no-assume-defaults --answer q1=反转

# 制作人对话
python scripts/chat_project.py --project <id>
python scripts/chat_project.py --project <id> --live

# 探针
python scripts/probe_models.py --dry-run
python scripts/probe_models.py --all --yes

# 测试
python tests/run_all.py
```

## 测试

当前 **152 项**测试：P0 的 `.env`/协议/JSON/沙箱/服务器/客户端，P1 的 Skill 加载、参数映射、JSON Schema、上下文裁剪、项目持久化、确定性校验、Mock 全流程与工具循环，P2 的澄清、设定变更、画像预设、制作人对话与检查器 API，以及生图双 provider 的合同、回退与占位测试。

## 目录

```
app/                   Web 后端：服务器、路由、配置、安全
app/routes/projects.py 只读检查器 API
studio/                创作引擎
studio/skills/         六个角色 Skill（SKILL.md + schema.json）
studio/agents/         SubAgent 运行时、三个角色、制作人
studio/pipeline/       许愿流水线与质量报告
studio/memory/         项目、上下文、画像、澄清、设定变更、对话
studio/validators/     确定性规则校验
studio/llm/            协议、客户端、Mock/真实后端
studio/tools/          生图 / 语音 / 搜索 / 工具注册表
web/                   前端：首页、项目检查器、CSS/JS/SVG
scripts/               探针、许愿 CLI、制作人对话、后续打包
tests/                 单元与集成测试
data/projects/         运行期项目（git 忽略）
data/profiles/         默认画像与三种预设
docs/verification/     探针、图像试换与验收记录
docs/image_providers.md 生图双备案设计、实现与验证记录
```

## 配置

`.env` 中的密钥只在后端读取，页面只显示「已配置 / 未配置」。主要变量见 `.env.example`。

| 变量 | 说明 |
|---|---|
| `MAIN_API_URL` / `MAIN_API_KEY` / `MAIN_MODEL` | 主模型 |
| `MAIN_PROTOCOL` | `auto` / `anthropic` / `openai` |
| `MAIN_THINKING` | `off`（默认，保证 temperature 生效）/ `auto` / `on` |
| `IMAGE_*` | 生图模型（当前默认 `gpt-image-2`） |
| `IMAGE_PROVIDER` / `IMAGE_FALLBACK_PROVIDER` | 生图主用/备用（主用默认 `gpt`，备用按需 `ark`；`none` 关闭备用） |
| `ARK_*` | 方舟备用通道：Key、Model、尺寸、水印、输出格式、背景 |
| `VOICE_*` | 语音模型（CosyVoice2 / MOSS） |
| `SEARCH_*` | 博查搜索 |
| `APP_HOST` / `APP_PORT` | 监听地址与端口（默认 14112） |

## 当前边界

- 许愿式创作与 P2 记忆/质量闭环已接入；残篇续写、视觉小说、作画、配音在 P3 接入；完整 Web 创建页与设置页在 P4 接入；
- 用户决策的**自动执行/恢复**（force accept、手动编辑后继续）留到 P4；P2 先做决策留痕与暂停；
- 制作人对话目前只读，不会修改项目文件；
- `direct` / `illustrate` / `voice` 三个 Skill 已文件化，但尚未接入运行时；
- 图像服务当前可用（`gpt-image-2` 复测通过，2.0 MB / 60.7s）；历史上有间歇 502/503，P3 仍保留重试与占位图兜底。
- 生图双备案适配层已接入：GPT 主用保留、方舟 Ark 备用、占位兜底；方舟真实出图待有效 Key 值；作画流程在 P3 接入（见 `docs/image_providers.md`）。

## 后续

- P3：残篇续写、视觉小说改编、导演/人物 subagent、作画、配音、离线播放器；
- P4：完整设置页、Web 创建页、项目管理、用户决策执行与导出；
- 后续：Windows 发行版与课程报告（暂不执行）。
