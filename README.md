# 星辰织影 / Stellar Dreamweave

从一句愿望或一篇完整小说，到一部可以玩的故事。一个本地运行、浏览器交互的全自动创作系统，由六个角色 Skill 分工协作：预处理、编剧、监督、导演、作画、配音。

> 当前进度：**P5 测试与真实冒烟已完成**。三种模式（许愿 / 残篇续写 / 视觉小说）、完整 Web 工坊、离线播放器、设置与项目管理均已接入。

## 快速开始

```bash
# 1. 配置密钥（可跳过，先用 Mock 模式）
cp .env.example .env
# 编辑 .env，填入 MAIN_* / IMAGE_* / VOICE_* / SEARCH_*；方舟主用填 ARK_*
chmod 600 .env

# 2. 启动 Web 工坊（默认 http://127.0.0.1:14112）
python run.py
# 无密钥 / 无外部调用：
python run.py --mock

# 3. 浏览器完成三种模式
#    #/new/wish      许愿式创作
#    #/new/continue  残篇续写
#    #/new/vn        视觉小说（粘贴完整小说全文，再改编/作画/配音/构建）
```

默认端口 **14112**，可用 `--port` 临时覆盖。Web 工坊里的运行模式由启动参数决定：`--mock` 全程不调用外部 API；不加 `--mock` 时使用 `.env` 中的真实配置。

## 三种模式

### 许愿式创作

一句愿望 → 预处理（圣经/人物/风格/大纲）→ 澄清 → 圣经审查 → 大纲审查 → 逐章写作 ⇄ 监督打回 → 成稿 → 终审 → 质量报告。

```bash
python scripts/run_wish.py --quiet                       # Mock
python scripts/run_wish.py --live --chapters 1           # 真实模型
python scripts/run_wish.py --live --accept-warnings      # 非阻断问题继续
```

### 残篇续写

原文逐字冻结（`manuscript/original.md` + SHA-256）→ 风格指纹 → 续写契约 → 逐章续写 ⇄ 监督 → 原文 + 续写合并 → 质量报告。

```bash
python scripts/run_continue.py --original-file draft.md --chapters 1
python scripts/run_continue.py --live --original-file draft.md
```

低温度下若编剧/监督反复打回：先自动升温重试；仍保留问题时继续合并成稿，质量报告标记 `needs_user`，由用户决定接受、重新生成或停止。监督不再直接中止项目。

续写会先剥离引号台词，检测原文是第一/第二/第三人称，并把该人称写入契约、编剧约束与监督清单；第一人称原文不会续写成第三人称。若定向重写后仍偏离，任务以 `POV_MISMATCH` 中止，不交付错视角成稿。

### 视觉小说

**输入必须是完整小说全文**（或已完成项目的成稿）；系统不会把一句愿望自动扩写成小说。

用户提供的完整小说 → 导演/人物 subagent 场景改编 → VN 脚本校验 → **用户确认剧本** → 作画（方舟 Ark 主用 + GPT 备用 + 占位）→ 配音（CosyVoice2，缓存/缺音）→ 构建内嵌播放器 → 资源完整性校验。Web 工坊中，剧本完成监督后项目停在 `awaiting_confirmation`；监督有保留意见时同样进入待用户决定状态。此时前端只展示改编后的剧本，由用户选择“接受 / 重新生成 / 停止”，不在质检页逐条展开内部问题。用户接受后才进入作画、配音和构建；CLI 默认连续执行。

改编会为演出做适当调整：对话与心理描写自动显示对应人物立绘（心理描写使用 `mode=thought`），同一 `staging.location` 复用同一张背景，不按场景/情绪做无意义差分。人物抽取优先使用原文姓名；如果全文没有姓名、只用「我/他/她」指代，则建立“叙述者/同行者”人物卡并绑定代词别名，拒绝把高考、时候等普通词当人名。每张人物卡都必须填写 `gender`（男/女/其他/未明确），性别依据写入推断说明；立绘与选角提示词会带上性别。前端剧本页会逐句显示 speaker、source 与推断依据。

预处理先由 `preprocess` SKILL 模型执行输入清洗：删除 HTML、Markdown 标记、章节号/页码、目录、版权/致谢/作者说明，并可丢弃明显的后记、附录、番外说明等非正文内容；保留人物、事件、对话、伏笔与结局。必要时按段/句分块清洗，避免输出截断；模型清洗结果写入 `manuscript/cleaned.md`，Web 的“正文”栏优先展示它，原始输入仍保留在归档文件中。人物卡、世界观、风格卡、大纲与澄清问题仍由同一 `preprocess` SKILL + 模型生成，Python 只做必要的输入切片、格式归一化与结果校验。视觉小说的小说分析调用失败或返回无法解析的 JSON 时直接标记失败，不再降级为本地角色抽取；预处理清洗/分析输出上限为 16000 token。

生成后先由编剧逐句确认 speaker 与 source（按场景/对话分批，输出归属表与证据）；每句 `dialogue` 必须带 `source`（原文中含该台词与说话人归属的原句/原段）。监督再逐句核对 speaker/source；未通过会把问题同时发给编剧（补说话人与来源）和导演（调整演出），修订后重新审核。最多 3 轮；仍未通过时保留问题并停在待用户决定状态，由用户选择接受、重新生成或停止。

```bash
python scripts/run_vn.py --novel-file novel.md --tier preview --voice key
python scripts/run_vn.py --novel "这里是完整小说全文……" --tier preview
python scripts/run_vn.py --project <id> --live --tier preview --voice key
```

产物：

```text
data/projects/<id>/vn/
  index.html          双击可玩，脚本与引擎已内嵌
  index_single.html   单文件版（资源小于 30MB 时）
  script.json         VN 脚本
  assets/             背景 / 立绘 / 音频（相对路径）
  assets.json         资源清单与缺失项
  assets_manifest.json
  voice_manifest.json
  build.json          构建与校验结果
```

播放器能力：标题页、点击/空格/回车推进、打字机、自动、跳过、回想、3 槽存读档（localStorage）、音量/全屏、移动端、键盘可访问。`file://` 下不依赖 `fetch`、CDN 或外部字体。

## Web 工坊

单页应用，hash 路由：

| 路由 | 页面 |
|---|---|
| `#/` | 创作台、最近项目、服务状态 |
| `#/new/wish` / `#/new/continue` / `#/new/vn` | 新建项目 |
| `#/projects` | 项目列表 |
| `#/project/:id` | 工作台：阶段时间线、SSE 进度、成本、决策 |
| `#/project/:id/manuscript` | 正文阅读 / 编辑 / 立即复审 |
| `#/project/:id/quality` | 质检报告、问题列表、Markdown |
| `#/project/:id/vn` | 视觉小说试玩、资产网格、重建/导出 |
| `#/project/:id/bible` | 圣经 JSON 编辑（标记 stale） |
| `#/project/:id/context` | 上下文清单 |
| `#/project/:id/chat` | 制作人多轮对话 |
| `#/skills` | 六个 Skill 正文与 schema |
| `#/settings` | 五组配置、连接测试、`.env` 导入 |

后端 API 统一返回 `{"ok": true, "data": ...}` 或 `{"ok": false, "error": {...}}`；支持项目创建/启动/取消/澄清/对话/导出/删除、章节与圣经保存、章节复审、SSE 事件、文件沙箱、设置读写与 `.env` 导入、技能/风格/画像。

## 六个 Skill

| Skill | 角色 | 接入 |
|---|---|---|
| `preprocess` | 预处理 | 圣经、人设、风格、大纲、澄清 |
| `screenwrite` | 编剧 | 逐章正文 + 元信息/世界更新 |
| `supervise` | 监督 | 圣经/大纲/逐章/终审，证据化问题 |
| `direct` | 导演 | 场景节拍、台词、调度、人物 subagent |
| `illustrate` | 作画 | VN 资产提示词、ImageRouter、缓存/占位 |
| `voice` | 配音 | 选角、清洗、TTS、缓存/缺音 |

人物 subagent 隔离人格卡、关系、知识边界与记忆；导演合并台词与调度，不替人物说话。

## 配置

`.env` 中的密钥只在后端读取；页面只显示掩码/是否配置。

| 变量 | 说明 |
|---|---|
| `MAIN_API_URL` / `MAIN_API_KEY` / `MAIN_MODEL` | 主模型 |
| `MAIN_PROTOCOL` / `MAIN_THINKING` / `MAIN_TIMEOUT` | 协议、thinking、超时 |
| `IMAGE_PROVIDER` / `IMAGE_FALLBACK_PROVIDER` | 生图主用 / 备用（当前 `.env`：`ark` / `gpt`） |
| `IMAGE_*` | GPT 兼容通道（默认 `gpt-image-2`） |
| `ARK_*` | 方舟 Seedream 备用通道 |
| `VOICE_*` | CosyVoice2 / MOSS |
| `SEARCH_*` | 博查搜索 |
| `APP_HOST` / `APP_PORT` | 监听地址 / 端口（默认 14112） |

`.env.example` 是模板，`ARK_API_KEY=*` 表示未配置。设置页保存时只写白名单键，密钥字段回传掩码时不会覆盖真实值。

## 测试与验收

```bash
python tests/run_all.py                 # 257 项单元/集成测试
python tests/scenarios/run.py --mock    # 19 个场景，生成 docs/scenario_test_report.md
python scripts/probe_models.py --all --yes
python scripts/smoke_real.py --mode all
```

当前证据：

- `docs/verification/p5_probe.md`：四类服务真实探针通过；
- `docs/scenario_test_report.md`：19/19 场景通过；
- `docs/verification/p5_real_smoke.md`：三模式真实冒烟（许愿 104.1s / 残篇 46.8s / VN 多图 + 1 音频，verify ok）；
- `docs/verification/vn_adaptation.md`：VN 演出适配、对话/心声立绘与同地点背景复用验证；
- `docs/verification/continuation_pov.md`：残篇续写第一人称/第三人称一致性验证；
- `docs/verification/vn_review_loop.md`：VN 监督反馈给编剧/导演、逐句对话来源核验与审核闸门；
- `docs/verification/p1_mock.md`、`p2_memory.md`：P1/P2 验收；
- `docs/verification/ark_flash_probe.md`：方舟 `doubao-seedream-5-0-flash-260915` 真实出图成功（Ark 主用，无回退）；`ark_image_probe.md` 保留 5.5 未开通的历史记录。

## 目录

```text
app/                    Web 后端：服务器、路由、配置、任务队列、安全
app/routes/             项目/设置/技能/画像/任务运行器
studio/skills/          六个角色 Skill（SKILL.md + schema.json）
studio/agents/          SubAgent、三角色、导演、人物 subagent、制作人
studio/pipeline/        许愿 / 残篇 / VN / 质量 / 取消
studio/memory/          项目、上下文、画像、澄清、设定变更、对话
studio/tools/           生图路由、方舟、占位、作画、配音、搜索、TTS
studio/vn/              VN 脚本校验、播放器模板、构建/导出
studio/validators/      确定性规则校验
studio/llm/             协议、客户端、Mock/真实后端
web/                    单页工坊（HTML/CSS/JS，无构建工具、无 CDN）
scripts/                CLI、探针、真实冒烟
tests/                  单元 / 集成 / 19 场景
data/projects/          运行期项目（git 忽略）
docs/                   设计、验收与测试证据
```

## 安全边界

- 密钥只进本地 `.env`（`chmod 600`），不进入日志、报告、示例、前端或 zip；`.gitignore` 忽略 `.env` 与 `.env.*`。
- 所有项目文件访问走 `Project.path` / `safe_join`，拒绝绝对路径、`..`、空字节；静态文件只服务 `web/`。
- 生成 VN 的所有故事文本使用 `textContent`；内嵌 JSON 转义 `</script>`；构建后检查无 `fetch`/外部 URL。
- 上传限制：JSON 8 MB、单文件 20 MB、章节文本 200k 字符；PDF 用 `mutool` 抽取，失败给明确提示。
- 内容审核/参数错误不回退到另一家 provider，也不伪装成缺图。

## 当前边界

- 方舟 Ark 的 Key 鉴权已通过；账号已开通 `doubao-seedream-5-0-flash-260915` 并真实出图；当前 `.env` 主用 Ark、备用 GPT，5.5 等未开通模型会自动回退 GPT。
- 档位不再截断场景/立绘数量；背景按 `staging.location` 去重复用，缺失项用占位图并在 `assets.json.missing` 标记。
- 方舟 flash 的透明背景需要恰好 1 张参考图；没有参考图时角色立绘使用纯色浅灰底，并在资产清单标记 `transparent_background`。
- 制作人对话目前以只读问答为主；修改指令会记录为决策，不自动改写正文。
- 恢复任务采用“重新启动流水线”的保守策略，未做逐阶段断点续跑；已有产物与决策会保留。
- 用户测试与课程报告（P6/P7）不在本次范围内。
