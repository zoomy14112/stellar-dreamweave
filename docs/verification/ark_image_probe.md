# 模型服务探针记录

- 时间：2026-11-26T22:50:42+08:00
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
- 产物：`data/probe/probe_image_20261126_225042.svg`
- provider：placeholder
- 降级：placeholder
- 尝试：ark: 404 ENDPOINT_NOT_FOUND / ModelNotOpen
- 服务端消息：Your account 2134976655 has not activated the model doubao-seedream-5-5-261028. Please activate the model service in the Ark Console. Request id: 021795704642276f4adc67380408827a42ccf664af7aaa29d5f4b
- 当前返回的是占位图，不是真实生图

## 图像服务备注

方舟鉴权已通过，但当前账号尚未开通该图片模型。请到方舟控制台的“开通管理”激活 `ARK_MODEL` 对应的 Seedream 模型；若账号没有图片额度，继续使用 GPT 主用 + 占位兜底。

```bash
python scripts/probe_models.py --only image --yes
```
