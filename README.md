# 星辰织影 / Stellar Dreamweave

从一句愿望，到一部可以玩的视觉小说。一个本地运行、浏览器交互的全自动创作系统，由六个角色 Skill 分工协作：预处理、编剧、监督、导演、作画、配音。

> 当前进度：**P0 骨架与探针**。三种创作模式将在 P1–P3 依次接入；本阶段先保证「能启动、能探测、能测试」。

## 快速开始

```bash
# 1. 配置密钥（可跳过，先用 Mock 模式）
cp .env.example .env
# 编辑 .env，填入 MAIN_* / IMAGE_* / VOICE_* / SEARCH_* 的 Key

# 2. 启动（默认 http://127.0.0.1:14112）
python run.py

# 无密钥/Mock 模式
python run.py --mock --no-browser
```

默认端口为 **14112**，可用 `--port` 临时覆盖：

```bash
python run.py --port 14113
```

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

# 临时覆盖协议
python scripts/probe_models.py --only text --protocol openai
```

探针报告写入 `docs/verification/probe.md` 与 `probe.json`；图片/音频产物在 `data/probe/`（已被 git 忽略）。

> 最近一次真实探针（2026-11-26）：主模型、语音、搜索通过；图像服务返回上游 `No available compatible accounts`（账户池不可用），客户端协议与错误链路正常，待服务恢复后重试 `--only image --yes`。

## 测试

```bash
python tests/run_all.py
```

P0 测试覆盖：`.env` 解析、协议端点构造、Anthropic/OpenAI 响应解析、JSON 提取、路径沙箱、图片/音频格式识别、搜索响应解析、服务器健康检查与静态文件。

## 目录

```
app/                 Web 后端：服务器、路由、配置、安全
studio/              创作引擎：协议适配、HTTP、工具客户端
studio/llm/          文本模型协议与客户端
studio/tools/        生图 / 语音 / 搜索
web/                 前端：HTML/CSS/JS + SVG 资产
scripts/             探针与后续打包脚本
tests/               单元与集成测试
data/projects/       运行期项目（git 忽略）
docs/verification/   探针记录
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

## P0 边界

本阶段不实现三种创作模式、任务队列、SSE、视觉小说播放器和设置页；这些分别在 P1–P4 接入。当前页面的「即将开放」按钮是刻意的状态提示，不是可点击的完整功能。

## 后续

- P1：预处理 / 编剧 / 监督 + 许愿式创作；
- P2：质量闭环、记忆、澄清、多轮对话；
- P3：残篇续写、视觉小说改编、作画、配音、离线播放器；
- P4：完整设置页、项目管理与导出；
- 后续：Windows 发行版与课程报告（暂不执行）。
