# 残篇续写 · 叙述人称一致性验证

日期：2026-11-30

## 问题

残篇续写默认使用项目参数 `pov=third`。如果原文是第一人称，编剧可能把续写写成第三人称；原有风格指纹只做 `我`/`他` 原始计数，容易被对话中的“我”干扰，也没有把 POV 硬约束写入编剧与监督提示。

## 修复

### 1. 剥离对话后检测原文 POV

`studio/pov.py`：

- 先去掉 `“…”`、`「…」`、`『…』`、ASCII 双引号内的台词，只看叙述层；
- 区分叙述代词与「他说/我说/她问」这类对话标签，避免把对话标签误算成叙述视角；
- 输出 `first` / `second` / `third`、置信度与计数；第一人称原文即使有大量“他/她”指代其他人物，也优先保留第一人称。

### 2. 把 POV 写入三层约束

- **续写契约**：`continuation/contract.json` 记录 `pov`、`pov_confidence`、`pov_counts`，规则明确“第一人称原文不得续写成第三人称，反之亦然”。
- **编剧**：`ScreenwriterAgent` 的上下文加入 `POV-CONTRACT`，任务要求严格遵守；`params.pov` 在 `ContinuationPipeline.run()` 中由原文分析强制覆盖，不再沿用项目默认的 `third`。
- **监督**：`SupervisorAgent.review_chapter(..., pov=...)` 加入同一 `POV-CONTRACT`，要求检查叙述人称；Web 手动章节复审也会读取 `continuation/analysis.json` 的 POV。

### 3. 确定性 POV 守卫

`ContinuationPipeline._guard_pov()`：

1. 每章草稿生成后先做本地 POV 检查；
2. 若明显偏离，构造 blocker 反馈并定向重写，最多两次；
3. 两次后仍偏离，项目标记 `failed` 并抛出 `POV_MISMATCH`，**不交付错视角成稿**；
4. Mock 续写也按原文 POV 生成，便于演示与回归测试。

## 验证

- Mock 第一人称原文续写：

```text
pov first confidence high
counts: first=3, third=0, first_narrative=3, third_narrative=0
续写正文：雨声没有停。我没有回头。……
```

- 新增回归：
  - 第一人称原文含大量“他/她”仍识别为 first；
  - 对话中的“我”不影响叙述 POV；
  - 第一人称草稿被改成第三人称时触发定向重写；
  - 连续两次仍为第三人称时以 `POV_MISMATCH` 中止；
  - Mock 第一人称续写保持“我”；
  - 第三人称原文大量使用“我”时同样触发校验。
- 全量测试：**247 项全绿**；场景测试 19/19。
