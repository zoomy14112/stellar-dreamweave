# 星辰织影 / Stellar Dreamweave

从一句愿望，到一部可以玩的视觉小说。一个本地运行、浏览器交互的全自动创作系统，由六个角色 Skill 分工协作：预处理、编剧、监督、导演、作画、配音。

> 当前进度：**P1 Skill 与文本流水线**。许愿式创作已可在 Mock 模式下端到端跑通；残篇续写与视觉小说分别在 P2/P3 接入。

## 快速开始

```bash
# 1. 配置密钥（可跳过，先用 Mock 模式）
cp .env.example .env
# 编辑 .env，填入 MAIN_* / IMAGE_* / VOICE_* / SEARCH_* 的 Key

# 2. 启动 Web 骨架（默认 http://127.0.0.1:14112）
python run.py

# 3. P1 文本流水线：默认 Mock，无密钥、无网络
python scripts/run_wish.py --quiet

# 真实模型（需要主模型配置）
python scripts/run_wish.py --live --brief "写一个失忆剑客在雨夜客栈醒来的仙侠故事"
```

默认端口为 **14112**，可用 `--port` 临时覆盖。

## P1 已实现

- **六个 Skill 文件化**：`studio/skills/{preprocess,screenwrite,supervise,direct,illustrate,voice}/SKILL.md` + `schema.json`；
- **Skill 加载器**：解析受限 YAML frontmatter、校验 schema、缺一个拒绝启动；
- **SubAgent 运行时**：上下文包、JSON 动作协议、工具循环、schema 校验/重试、JSONL 日志、上下文清单；
- **三个角色接入**：预处理 → 圣经/人设/风格/大纲；编剧 → 正文 + 元信息块；监督 → 证据化裁决与复审；
- **许愿流水线**：预处理 → 圣经审查 → 大纲审查 → 逐章写作 ⇄ 打回重写 → 成稿 → 终审 → 质量报告；
- **项目持久化**：`project.json`、圣经、章节、被拒草稿、审查记录、状态、成本、检查点；
- **Mock 演示**：固定 3 章故事，第 2 章故意被打回一次，演示「打回 → 定向重写 → 复审通过」；
- **参数映射**：0–100 滑杆 → 分角色 temperature（预处理 0.3 / 编剧 0.6 / 监督 0.1 @ dial=50）。

一次 Mock 运行的产物在 `data/projects/<id>/`：

```
manuscript/full.md      成稿
quality.md / quality.json  质量报告
review/issues.jsonl     每轮审查与修复记录
logs/agent-*.jsonl      模型调用/Agent 运行日志
logs/context_*.json     每次生成的上下文清单
drafts/rejected/        被拒草稿
```

P1 Mock 验收记录见 `docs/verification/p1_mock.md`（含质量报告与成稿全文）。

## P0 已实现

- 前后端分离：`web/` 纯静态 HTML/CSS/JS，`app/` Python 标准库 HTTP 服务；
- `/api/health` 健康检查：返回版本、阶段、端口、模型配置是否齐全（不返回密钥）；
- Anthropic Messages / OpenAI Chat Completions 双协议适配，URL 自动识别；
- 文本客户端：超时、退避重试、`x-api-key → Bearer` 鉴权回退、`thinking` 字段回退、错误脱敏；
- 生图 / 语音 / 搜索三个最小客户端，供探针与后续阶段复用；
- 四类服务探针脚本与报告（`docs/verification/probe.md`）；
- 路径沙箱、统一错误结构、CSP 安全头；
- 单元/集成测试与 Mock 模式。

## 探针

```bash
# 只看配置，不发请求
python scripts/probe_models.py --dry-run

# 只跑便宜的主模型 + 搜索
python scripts/probe_models.py

# 四类全跑（图像/语音会产生少量费用）
python scripts/probe_models.py --all --yes
```

探针报告写入 `docs/verification/probe.md` 与 `probe.json`；图片/音频产物在 `data/probe/`（已被 git 忽略）。

> 最近一次真实探针（2026-11-26）：主模型、语音、搜索通过；图像服务返回上游 `No available compatible accounts`（账户池不可用），客户端协议与错误链路正常，待服务恢复后重试 `--only image --yes`。

## 测试

```bash
python tests/run_all.py
```

当前 **114 项**测试：P0 的 `.env`/协议/JSON/沙箱/服务器/客户端，加上 P1 的 Skill 加载、参数映射、JSON Schema、上下文裁剪、项目持久化、确定性校验、Mock 全流程与工具循环。

## 目录

```
app/                   Web 后端：服务器、路由、配置、安全
studio/                创作引擎
studio/skills/         六个角色 Skill（SKILL.md + schema.json）
studio/agents/         SubAgent 运行时与预处理/编剧/监督
studio/pipeline/       许愿流水线与质量报告
studio/memory/         项目工作区、上下文、画像
studio/validators/     确定性规则校验
studio/llm/            协议、客户端、Mock/真实后端
studio/tools/          生图 / 语音 / 搜索 / 工具注册表
web/                   前端：HTML/CSS/JS + SVG 资产
scripts/               探针、许愿 CLI、后续打包脚本
tests/                 单元与集成测试
data/projects/         运行期项目（git 忽略）
data/profiles/         用户画像默认值
docs/verification/     探针与验收记录
```

## 配置

`.env` 中的密钥只在后端读取，页面只显示「已配置 / 未配置」。主要变量见 `.env.example`。

| 变量 | 说明 |
|---|---|
| `MAIN_API_URL` / `MAIN_API_KEY` / `MAIN_MODEL` | 主模型 |
| `MAIN_PROTOCOL` | `auto` / `anthropic` / `openai` |
| `MAIN_THINKING` | `off`（默认，保证 temperature 生效）/ `auto` / `on` |
| `IMAGE_*` | 生图模型 |
| `VOICE_*` | 语音模型（CosyVoice2 / MOSS） |
| `SEARCH_*` | 博查搜索 |
| `APP_HOST` / `APP_PORT` | 监听地址与端口（默认 14112） |

## 当前边界

- 许愿式创作已接入 P1；残篇续写、视觉小说、作画、配音、完整设置页与项目管理分别在 P2–P4 接入；
- Web 页面目前仍是 P0 状态壳，P4 才接项目创建与进度；
- `direct` / `illustrate` / `voice` 三个 Skill 已文件化，但尚未接入运行时；
- 图像服务上游账户池当前不可用，P3 前需要恢复或换通道。

## 后续

- P2：残篇续写、质量闭环增强、记忆、澄清、多轮对话；
- P3：视觉小说改编、导演/人物 subagent、作画、配音、离线播放器；
- P4：完整设置页、项目管理与导出；
- 后续：Windows 发行版与课程报告（暂不执行）。
