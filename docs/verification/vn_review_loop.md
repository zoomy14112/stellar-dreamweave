# 视觉小说监督反馈闭环与对话来源核验

日期：2026-11-30

## 目标

1. 视觉小说监督发现问题时，把结果同时交给编剧与导演，作为修改意见调整演出。
2. 编剧为每一句 `dialogue` 注明 `source`（原文原句/原段，含说话人归属）。
3. 监督逐句审核 speaker/source；未通过前不得进入作画、配音与构建。

## 实现

### 对话来源

- `vn/script.json` 的每条 `dialogue` 新增 `source`：原文中包含该台词和说话人归属的原句/原段。
- 确定性导演从原始段落直接写入 `source`；LLM 导演按同一契约输出，缺失时由 `_repair_scene_sources` 从原文回填。
- `validate_script(..., require_sources=True, source_text=...)` 做确定性核验：
  - `source` 非空；
  - `source`（去掉“原文第N段：”前缀后）必须能在原文中找到。
- 监督提示加入 `DIALOGUE-SOURCES` 清单，要求**逐句**核对 source 是否证明 speaker，不允许抽样放行。

### 编剧逐句归属（监督前）

- VN 生成后先调用 `ScreenwriterAgent.annotate_vn_dialogues()`：按对话分批把“台词 + 上下文 + 原文片段”交给编剧，逐句判断 speaker、补 source，并要求给出一句 `evidence` 依据。
- 输出是 `scene_id/step_index/speaker/source/evidence` 的归属表；不改台词文本与演出。无法确定时 `uncertain=true`，不猜。
- 之后才进入监督审核；确定性导演也内置了说话人解析：优先识别“某某说/问/答”、代词指代、动作主语，并跨场景携带上一段与上一说话人。
- 本地回归覆盖：多说话人同段、跨场景代词、无标签但由上下文可判定的台词。

### 监督反馈给编剧与导演

- `ScreenwriterAgent.revise_vn_script()`：按场景读取监督问题，修正 speaker/source；source 必须逐字引用原文；无法确定说话人时改为 narration。
- `DirectorAgent.revise_script()`：读取同一监督问题，调整立绘上场、left/center/right 站位、背景复用与节奏；不修改编剧定下的台词 speaker/source。
- `VNMode` 审核循环最多 3 轮：
  1. 本地来源检查 + 监督审查；
  2. 未通过时记录 `vn_revision_feedback`（recipients = screenwrite/direct），分别调用编剧与导演修订；
  3. 重新送审；
  4. 通过后进入待确认；3 轮仍未通过时也停在 `awaiting_confirmation` 并保留问题，由用户接受、重新生成或停止；接受后才进入作画/配音/构建。
- 监督调用失败也停在审核闸门，不静默放行。
- 单场景编剧/导演修订遇到模型空响应只记录 `revision_error` 日志并保留该场景，不再让整轮修订抛出 `vn_revision_error`。
- 修订输出中的 `pause` / `emote` 会收敛为播放器支持的 `wait` / `show`，最终结构校验前再次统一，避免整部脚本因未知步骤类型失败。
- 空的 `background.asset` 会用同一场景的 `scene.background` / `staging.background` 补齐；没有背景可补的空 background 步骤直接移除，构建前再归一化一次。
- 非最终场景的 `end` 会移除，只在最后一个场景保留唯一的 `end`；否则播放器会在中途显示“故事读完了”。
- 结构校验前统一修复修订残留：空文本从 source 回填；未知 speaker 的台词降级为旁白；未知人物的 show/hide 移除。
- 每轮审核写入 `vn/reviews/round_XX.json` 与 `review/issues.jsonl`；最终通过结果写 `vn/supervisor_review.json`。

## 验证

- 新增集成测试 `tests/integration/test_vn_revision.py`：
  - 监督第 1 轮 revise、第 2 轮 pass：编剧收到反馈并补 source，最终构建成功；决策记录 recipients 为 `["screenwrite","direct"]`。
  - 监督连续 3 轮 revise：项目 `awaiting_confirmation`，不自动生成 `vn/index.html` / `vn/build.json`，等用户选择。
- 新增脚本测试：缺 source、来源不在原文、带“原文第N段：”前缀的来源均按预期处理。
- 新增编剧归属测试：归属表可把错误 speaker 修正为原文说话人；`uncertain` 时不改原值。
- 新增 VNMode live 模式测试：编剧逐句归属先于监督执行，最终脚本的每句台词都有 source。
- 确定性多说话人回归：`"阿棠说：“A。”沈砚问：“B。”"` 正确拆成两个 speaker；跨场景的“后院查过了？”归属裴照。
- 全量测试：**257 项全绿**；场景测试 19/19。
