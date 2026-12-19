# 视觉小说改编与演出适配 · 验证记录

日期：2026-11-30

## 目标

1. 完整小说改编为视觉小说时，允许为演出形式做节奏、站位与调度调整，但不改变情节。
2. 展示对话与心理描写时，显示对应人物的立绘。
3. 相同场景复用同一张背景，不为每个场景/情绪制造无意义差分。
4. 审阅并同步六个 Skill 的约定。

## Skill 审阅结果

| Skill | 调整 |
|---|---|
| `preprocess` | VN 模式输出 `world.locations`（id/name/aliases/description），同一地点别名合并；外观要能支撑固定立绘。 |
| `screenwrite` | VN 改编允许演出拆分、忠实直接台词与 `show/hide/wait/background` 调度；心理描写用 `narration + mode=thought + speaker`；对话/心声安排立绘与站位；同地点复用背景。 |
| `supervise` | 增加 VN 审查清单：保真、文本类型、立绘对应、背景复用、资源空镜。 |
| `direct` | 输出 `beats` 支持 thought 对象；dialogue 支持 position/emotion；staging.location 作为背景去重键；站位避免重叠。 |
| `illustrate` | 先按 `staging.location` 建最小背景集合；同地点复用；立绘固定、对话/心声共用；不为每种情绪单独抽卡。 |
| `voice` | `full` 档心声使用思考者音色，普通旁白使用旁白音色。 |

## 代码改动

- `studio/vn/script.py`：校验 `narration.mode`、`narration.speaker`、`position`；thought 必须带 speaker；统计新增 `thoughts`、`backgrounds`。
- `studio/agents/director.py`：
  - 心理描写识别并转为 `narration + mode=thought + speaker`，去掉「他心想：」一类归因前缀。
  - 场景按 `staging.location` 生成稳定背景键；同一地点共享 `background` 路径。
  - 同场人物自动分配 left/center/right；说话/思考前确保立绘上场。
  - 修复说话人检测：当前段落人物优先于上一段，避免把台词绑到错误人物。
  - 清理人物抽取中的「阿棠说」这类动词后缀。
- `studio/vn/player_template.html`：
  - `dialogue` 自动显示说话人立绘；`narration` 带 `speaker` 时自动显示聚焦人物立绘。
  - `mode=thought` 使用心声样式与「人物 · 心声」标签。
  - 保留已有立绘表达式，避免每句重复加载；站位不重叠。
- `studio/vn/builder.py`：角色缺少 `sprite` 时回退到 `characters/<ID>.png`，单文件导出同步内嵌。
- `studio/tools/art.py`：背景资产记录 `location`；共享背景只生成一次。
- `studio/tools/voice.py`：`full` 档心声使用 `speaker` 音色。
- `studio/agents/roles.py`：圣经输出地点章节；VN 监督提示增加立绘/背景复用检查。

## 预处理清洗与失败策略

- 视觉小说先生成 `preprocess:clean` 模型调用：由 `preprocess` SKILL 清洗 HTML/Markdown/章节号/页码，丢弃后记、附录、版权/致谢等非正文，保留情节、对话与伏笔；按段/句分块以避免输出截断。
- 清洗后的正文写入 `manuscript/cleaned.md`，“正文”栏优先展示；原始输入保留。
- 预处理输出 `max_tokens` 提升到 16000，避免完整小说分析 JSON 被截断。
- `vn:analyze` 返回不可解析 JSON 或仍含非法人物名时直接标记项目失败，不再降级为本地 `extract_characters()`。

## 监督反馈与对话来源

- 生成后先由编剧 `ScreenwriterAgent.annotate_vn_dialogues()` 逐句确认 speaker 与 source（输出 scene_id/step_index/speaker/source/evidence）；不确定时标 uncertain、不猜。
- 每条 `dialogue` 必须有 `source`（原文中含该台词与说话人归属的原句/原段）；本地确定性检查 source 是否能在原文逐字找到。
- 监督逐句核对 speaker/source；未通过时把问题清单同时交给编剧（补 speaker/source）与导演（调整站位/立绘/背景/节奏），修订后重新审核。
- 最多 3 轮；仍未通过时进入 `awaiting_confirmation` 并保留监督问题；用户接受后才进入作画/配音/构建。详见 `docs/verification/vn_review_loop.md`。

## 验证

- 自动化测试：**257 项全绿**。
- 场景测试：**19/19 通过**。
- Mock VN 冒烟：4 个场景共享 1 张背景，2 个角色立绘；台词/心声均带 speaker 与 position，台词另带可核对 source。
- 播放器模板两段内嵌 JS 均通过 `node --check`。
- 六个 Skill 全部可加载。

## 限制

- 当前环境无 Chromium/Playwright，未做浏览器像素级截图验证；播放器通过静态检查、构建测试与 API 集成测试验证。
- 确定性改编按章节/地点关键词聚合背景；更细的地点别名归并依赖预处理输出的 `world.locations`。
