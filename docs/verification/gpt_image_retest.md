# 模型服务探针记录

- 时间：2026-11-26T22:06:35+08:00
- 项目：星辰织影 / Stellar Dreamweave
- 结果：**所选探针通过**
- 失败：0 · 跳过：0

| 服务 | 状态 | 延迟 | 说明 |
|---|---|---:|---|
| 图像模型 | ok | 60721ms | gpt · gpt-image-2 · 2003.1 KB · 60721ms |

## 配置快照

| 服务 | 配置 | 模型 | 端点 |
|---|---|---|---|
| 主模型 | 是 | deepseek-flash | https://api.deepseek.com/anthropic/v1/messages |
| 图像模型 | 是 | gpt-image-2 | https://canvas.api-hub.asia/v1/images/generations |
| 语音模型 | 是 | FunAudioLLM/CosyVoice2-0.5B | https://api.siliconflow.cn/v1/audio/speech |
| 网络搜索 | 是 | bocha | https://api.bochaai.com/v1/web-search |

## 详情

### 图像模型

- 状态：`ok`
- 说明：gpt · gpt-image-2 · 2003.1 KB · 60721ms
- 产物：`data/probe/probe_image_20261126_220635.png`
- provider：gpt
- 尝试：gpt: 200 OK
- 已保存：data/probe/probe_image_20261126_220635.png
