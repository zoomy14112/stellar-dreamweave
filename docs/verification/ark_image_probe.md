# 模型服务探针记录

- 时间：2026-11-26T22:09:24+08:00
- 项目：星辰织影 / Stellar Dreamweave
- 结果：**存在失败项**
- 失败：1 · 跳过：0

| 服务 | 状态 | 延迟 | 说明 |
|---|---|---:|---|
| 图像模型 | fail | 0ms | 占位图 |

## 配置快照

| 服务 | 配置 | 模型 | 端点 |
|---|---|---|---|
| 主模型 | 是 | deepseek-flash | https://api.deepseek.com/anthropic/v1/messages |
| 图像模型 | 是 | doubao-seedream-5-5-261028 | https://ark.cn-beijing.volces.com/api/v3/images/generations |
| 语音模型 | 是 | FunAudioLLM/CosyVoice2-0.5B | https://api.siliconflow.cn/v1/audio/speech |
| 网络搜索 | 是 | bocha | https://api.bochaai.com/v1/web-search |

## 详情

### 图像模型

- 状态：`fail`
- 说明：占位图
- 产物：`data/probe/probe_image_20261126_220924.svg`
- provider：placeholder
- 降级：placeholder
- 尝试：ark: 401 AUTH_ERROR / AuthenticationError
- 服务端消息：The API key format is incorrect. Request id: 0217957021620358808fc7e9ca3b6569f64b75b5a4eb61eea20b9
- 当前返回的是占位图，不是真实生图

## 图像服务备注

方舟鉴权失败：请确认 `ARK_API_KEY` 填的是控制台里的 **Key 值**，而不是 Key 名称（形如 `api-key-2026...` 的默认名称不是凭证）。也请确认 Key 属于 `cn-beijing` 项目空间并已开通对应图片模型。

```bash
python scripts/probe_models.py --only image --yes
```
