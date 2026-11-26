# 图像模型试换记录

- 时间：2026-11-26
- 服务：`https://canvas.api-hub.asia/v1/images/generations`
- 参数：`size=1024x1024`，`quality=medium`，`n=1`
- 方式：同一 Key、同一端点，逐个替换 `model`

## 结果总表

| 模型 | 结果 | 状态码 / 延迟 | 服务端消息 |
|---|---|---|---|
| `gpt-image-1.5` | 失败 | 404 / 522ms | `Model "gpt-image-1.5" is not supported by any configured account in this group` |
| `gpt-image-2` | **一次成功** | 成功 / 45610ms / 743688 字节 | 红圆提示词正常出图 |
| `gpt-image-2`（星形提示词） | 失败 | 503 / 488ms | `No available compatible accounts` |
| `gpt-image-2`（四类正式探针） | 失败 | 503 | `upstream failed`（客户端 3 次退避重试后） |
| `gpt-image-2`（60s 冷却后重试） | 失败 | 502 / 22215ms | `upstream failed` |
| `gpt-image-2`（21:26 四类完整探针） | **通过** | 成功 / 60647ms / 1857.0 KB | 金色星形图有效，四类探针 0 失败 |
| `gpt-image-2.5-flare` | 失败 | 503 / 710ms、503 / 4638ms | `upstream failed` |
| `gpt-image-2.5-sunburst`（原默认） | 失败 | 503 | `No available compatible accounts` |

成功样图（本地、已 git 忽略）：

```text
data/probe/model_trials/gpt-image-2_20261126_210637.png   # 红圆
data/probe/probe_image_20261126_212643.png                 # 21:26 完整探针的金色星形
```

提示词：

```text
A single red circle centered on a white background, minimalist, no text, no watermark.
```

## 结论

1. **`gpt-image-1.5` 未开通**：服务端明确说该模型没有绑定任何账号，不是我们的请求格式问题。
2. **`gpt-image-2` 是唯一成功出过图的模型**：红圆提示词一次成功（45.6 秒 / 743 KB），说明端点、Key、尺寸/质量参数与响应解析链路都能工作。
3. **`gpt-image-2` 也不稳定**：紧接着用星形提示词、以及 60 秒冷却后重试，分别得到 503 `No available compatible accounts` 与 502 `upstream failed`；同一模型在几分钟内从成功切到失败，说明是**上游账号池/通道的间歇可用性**，不是提示词内容或客户端协议错误。
4. **`gpt-image-2.5-flare` 当前不可用**：两次 503 `upstream failed`。
5. **原 `gpt-image-2.5-sunburst` 一直不可用**：503 `No available compatible accounts`。
6. **最新状态（21:26）**：`gpt-image-2` 四类完整探针通过，图像 1.86MB / 60.6s，星形图有效；说明通道已恢复可用，但此前多次 502/503 仍说明应按“间歇可用”管理，P3 保留重试与占位兜底。

## 当前处理

- 默认 `IMAGE_MODEL` 已切为 **`gpt-image-2`**（唯一有成功记录的模型）；
- `.env.example` 已记录本次试换结论；
- 图像客户端已有 3 次 5xx 退避重试；本次探针在重试后仍失败，说明短时间内账号池没有恢复；
- P3 视觉小说若在图像服务不稳定时开发，应先加 `IMAGE_MODE=mock|placeholder|live` 与占位图，避免整条流水线被外部服务卡住；真实图恢复后切回 `live`。

## 复现 / 后续重试

把 `.env` 的 `IMAGE_MODEL` 临时改成目标模型，再运行：

```bash
python scripts/probe_models.py --only image --yes
```

或直接重新运行一次完整的四类探针：

```bash
python scripts/probe_models.py --all --yes
```

注意：`--only image` 会用本次结果覆盖 `docs/verification/probe.md`；如需保留主报告，可先把报告复制一份，或只把本文件作为试换记录。
