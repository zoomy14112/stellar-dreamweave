# 模型服务探针记录

- 时间：2026-11-26T22:47:20+08:00
- 项目：星辰织影 / Stellar Dreamweave
- 结果：**所选探针通过**
- 失败：0 · 跳过：0

| 服务 | 状态 | 延迟 | 说明 |
|---|---|---:|---|
| 主模型 | ok | 685ms | anthropic · deepseek-flash · 685ms · tokens 21/2 |
| 图像模型 | ok | 41068ms | gpt · gpt-image-2 · 1991.9 KB · 41068ms |
| 语音模型 | ok | 1550ms | FunAudioLLM/CosyVoice2-0.5B · FunAudioLLM/CosyVoice2-0.5B:claire · 67.4 KB · 1550ms |
| 网络搜索 | ok | 269ms | 返回 3 条结果 |

## 配置快照

| 服务 | 配置 | 模型 | 端点 |
|---|---|---|---|
| 主模型 | 是 | deepseek-flash | https://api.deepseek.com/anthropic/v1/messages |
| 图像模型 | 是 | gpt-image-2 | https://canvas.api-hub.asia/v1/images/generations |
| 语音模型 | 是 | FunAudioLLM/CosyVoice2-0.5B | https://api.siliconflow.cn/v1/audio/speech |
| 网络搜索 | 是 | bocha | https://api.bochaai.com/v1/web-search |

## 详情

### 主模型

- 状态：`ok`
- 说明：anthropic · deepseek-flash · 685ms · tokens 21/2
- thinking 字段已被端点接受
- 响应预览：pong

### 图像模型

- 状态：`ok`
- 说明：gpt · gpt-image-2 · 1991.9 KB · 41068ms
- 产物：`data/probe/probe_image_20261126_224718.png`
- provider：gpt
- 尝试：gpt: 200 OK
- 已保存：data/probe/probe_image_20261126_224718.png

### 语音模型

- 状态：`ok`
- 说明：FunAudioLLM/CosyVoice2-0.5B · FunAudioLLM/CosyVoice2-0.5B:claire · 67.4 KB · 1550ms
- 产物：`data/probe/probe_voice_20261126_224719.mp3`
- 已保存：data/probe/probe_voice_20261126_224719.mp3
- trace: ti_fpdif0m82zokvcv1po

### 网络搜索

- 状态：`ok`
- 说明：返回 3 条结果
- 1. 互动故事:对传统小说的全新阐述_文字
- 2. 视频图片小说: 视觉与故事的完美融合-挺固游戏网
- 3. 热门视觉小说单机游戏:探索新领域_新浪科技_新浪网

## 主模型结论

本次探针确认：主模型端点可达，且显式 `thinking` 字段被接受；`temperature=0.0` 的调用成功。
