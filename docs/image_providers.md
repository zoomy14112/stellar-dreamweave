# 生图双备案设计：GPT 兼容通道 + 火山方舟 Ark

> 状态：**P3.0 适配层已实现（2026-11-26）**。`ImageRouter`、方舟 Ark adapter、占位 provider 与合同/回退测试已完成；当前 `.env` 已对调为 **Ark 主用、GPT 备用**。方舟账号已开通 `doubao-seedream-5-0-flash-260915`，2026-11-28 实测 2048×1152 PNG 成功；5.5 等未开通模型仍会回退。  
> 原则：**两条通道都保留；Ark 主用、GPT 备用；方舟不可用时自动回退 GPT；两者都失败时用占位图兜底。**

## 1. 目标

1. 保留 GPT 生图通道（`canvas.api-hub.asia` + `gpt-image-2`）及其配置、缓存、校验、错误处理；
2. 接入火山方舟（Ark）上的豆包 Seedream 图片模型，并作为当前主用；GPT 作为备用；
3. 对作画角色暴露统一接口，Artist 不需要知道底层是 GPT 还是方舟；
4. 主通道不可用时允许一次受控回退，仍失败则生成占位 SVG，视觉小说构建不被外部服务卡死；
5. 每次生图记录 provider、模型、回退原因与用量，质量报告/资产清单可追溯。

## 2. Provider 抽象

### 2.1 统一接口（实现）

三个 provider 都实现同一方法签名；调用方只需拿到 `GeneratedImage`，不感知底层：

```python
def generate(
    prompt: str,
    *,
    size: str | None = None,
    quality: str | None = None,       # 仅 GPT 兼容通道使用
    n: int = 1,                       # 方舟 5.5 固定 1，adapter 不发送
    output_format: str | None = None, # png / jpeg
    background: str | None = None,    # transparent / opaque / auto
    watermark: bool | None = None,    # 方舟默认 true，必须显式 false
    reference_images: list[str] | None = None,
    timeout: float | None = None,
) -> GeneratedImage: ...
```

```python
@dataclass(frozen=True)
class GeneratedImage:
    data: bytes
    extension: str                   # .png / .jpg / .webp / .svg
    model: str
    revised_prompt: str | None
    latency_ms: int
    endpoint: str
    provider: str = "gpt"            # gpt / ark / placeholder
    usage: Mapping = field(default_factory=dict)
    fallback_from: str | None = None
    degraded: tuple[str, ...] = ()   # 如 transparent_background
    attempts: tuple[dict, ...] = ()  # provider/status/code/message
    status: str = "ok"               # ok / placeholder
```

```python
class ImageError(RuntimeError):
    code: str                # 统一错误码
    message: str
    status: int
    provider: str            # gpt / ark
    provider_code: str       # 方舟 error.code / GPT 原始 code
    hint: str | None
    fallback_eligible: bool  # 0/401/403/404/408/409/425/429/5xx
```

### 2.2 三个 provider

| Provider | 实现 | 说明 |
|---|---|---|
| `gpt` | `studio/tools/image.py` 的 `ImageClient` | 保留当前 `canvas.api-hub.asia` / `gpt-image-2` 行为：`{model,prompt,n,size,quality}`，Bearer，url/b64 均支持 |
| `ark` | `studio/tools/image_ark.py` 的 `ArkImageClient` | 方舟 `POST /api/v3/images/generations`，`{model,prompt,size,response_format,output_format,watermark,background,image?}`；不发送 `quality`/`n` |
| `placeholder` | `studio/tools/image_placeholder.py` | 本地生成 SVG 占位图，不调用网络；结果 `status=placeholder` |

### 2.3 路由

`ImageRouter.generate(prompt, **kwargs)`：

```
primary = IMAGE_PROVIDER（当前 .env 为 ark；缺省兼容 gpt）
fallback = IMAGE_FALLBACK_PROVIDER（当前 .env 为 gpt；缺省 none）
尝试 primary（provider 内部按 429/5xx 重试）
  ├─ 成功 → 返回，记录 provider
  └─ 失败
       ├─ fallback_eligible 且 fallback != none → 尝试 fallback 一次
       │    ├─ 成功 → 返回，fallback_from=primary
       │    └─ 失败 → 进入占位判断
       └─ 不 eligible / 无 fallback → 进入占位判断
若 IMAGE_PLACEHOLDER_ON_FAILURE=true 且最后一次错误属于可回退类型
    → 返回占位 SVG（status=placeholder）
否则抛出最后一次 ImageError
```

`IMAGE_FALLBACK_POLICY=none` 时关闭跨 provider 回退，但仍允许占位兜底；`IMAGE_PROVIDER` 与 `IMAGE_FALLBACK_PROVIDER` 相同会自动视为无备用。

- **不做多轮 ping-pong**：每个资产最多主用一次 + 备用一次；
- 回退时记录 `fallback_from` 与 `attempts`（provider/status/code/message）；
- 占位图不阻塞 VN 构建；质量报告列出缺图；
- 回退结果与原请求的能力差异写入 `degraded`（如回退到 GPT 时透明背景降级为不透明、参考图被忽略）；
- 内容审核/参数非法等 4xx 不回退，也不静默换成占位图，直接向上抛出，交用户处理。

## 3. 配置

### 3.1 环境变量

```env
# 生图双备案（已接入）
IMAGE_PROVIDER=ark                    # gpt | ark（当前主用 Ark）
IMAGE_FALLBACK_PROVIDER=gpt           # none | ark | gpt（当前备用 GPT）
IMAGE_FALLBACK_POLICY=availability    # none | availability
IMAGE_PLACEHOLDER_ON_FAILURE=true

# GPT 兼容通道（当前默认，保留）
IMAGE_API_URL=https://canvas.api-hub.asia/v1
IMAGE_API_KEY=...
IMAGE_MODEL=gpt-image-2
IMAGE_SIZE=1024x1024
IMAGE_QUALITY=medium
IMAGE_TIMEOUT=240

# 方舟 Ark 预案
ARK_API_URL=https://ark.cn-beijing.volces.com/api/v3
ARK_API_KEY=...
ARK_MODEL=doubao-seedream-5-0-flash-260915   # 当前账号已开通；或控制台 Endpoint ID
ARK_SIZE=2048x1152
ARK_TIMEOUT=240
ARK_WATERMARK=false
ARK_OUTPUT_FORMAT=png
ARK_BACKGROUND=auto
```

- `.env` 当前显式 `IMAGE_PROVIDER=ark`/`IMAGE_FALLBACK_PROVIDER=gpt`；未配置时按 `gpt` 处理，**向后兼容**；
- 现有 `IMAGE_*` 字段含义不变；方舟使用独立 `ARK_*`，互不覆盖；
- 密钥只在后端读取；`Settings.public()` 只返回 `configured`、provider、model，不返回 Key；
- 运行中的任务使用启动时配置快照；切换 provider 需新项目或重载。

### 3.2 配置校验

- `IMAGE_PROVIDER=ark` 但缺 `ARK_API_URL`/`ARK_API_KEY`/`ARK_MODEL`：启动时健康检查标记未配置，真实生图前给出明确错误；
- `IMAGE_FALLBACK_PROVIDER=ark` 但 Ark 未配置：回退视为不可用，不静默失败；
- `IMAGE_FALLBACK_PROVIDER=gpt` 但 GPT 未配置：同上；
- 占位开关只影响最终失败行为，不影响主/备选择。

## 4. 能力矩阵与参数映射

| 能力 | GPT 兼容通道（当前） | 方舟 Seedream 5.5 |
|---|---|---|
| 文生图 | 是 | 是 |
| 透明背景 | 当前请求未使用；需实测 | 条件支持：`background=transparent` + `output_format=png`，且需恰好 1 张参考图；无参考图时立绘使用纯色底并标记 `transparent_background` |
| 参考图 | 当前客户端未接 | 是，最多 10 张（5.5）/14 张（4.0） |
| 多图 | `n`（当前只用 1） | 5.5 固定 1；4.0 用 `sequential_image_generation` |
| 质量参数 | `quality` | 无，用 `size` 档位/像素 |
| 水印 | 当前请求未发送 | 默认 true，必须显式 `false` |
| URL 有效期 | 当前通道未说明 | 24 小时 |
| 认证 | `Authorization: Bearer` | `Authorization: Bearer` |

### 4.1 GPT 请求（保持不变）

```json
{
  "model": "gpt-image-2",
  "prompt": "...",
  "n": 1,
  "size": "1024x1024",
  "quality": "medium"
}
```

### 4.2 方舟请求

```json
{
  "model": "doubao-seedream-5-0-flash-260915",
  "prompt": "...",
  "size": "1536x2048",
  "response_format": "url",
  "output_format": "png",
  "background": "transparent",
  "watermark": false
}
```

- **不发送 `quality`、`n`、`sequential_image_generation`（5.5）、`stream`（5.5）**；
- 参考图：`image: ["https://...", "data:image/png;base64,..."]`；
- `size` 用 `宽x高`，5.5 总像素 `[921600, 8294400]`、宽高比 `[1/16,16]`；
- 响应 `data[].url` 24 小时内下载；`b64_json` 也可；
- 错误读取 `error.code`/`error.message`；组图单图错误在 `data[].error`。

### 4.3 资产尺寸映射

| 资产 | 首选 size | background | output_format | 说明 |
|---|---|---|---|---|
| 场景背景 16:9 | `2048x1152` | `opaque` | `png` / `jpeg` | 方舟 5.5 范围内 |
| 场景背景 4:3 | `1536x1152` | `opaque` | `png` / `jpeg` | 可复用 |
| 角色立绘 3:4 | `1536x2048` | `transparent` | `png` | 透明通道 |
| 关键 CG 1:1 | `2048x2048` | `opaque` | `png` | 重要场景 |

- 若主用 GPT、回退方舟：按方舟尺寸重写请求；
- 若主用方舟、回退 GPT：GPT 不支持目标尺寸时降级到 `IMAGE_SIZE`，透明背景降级为浅色底，结果标记 `degraded`；
- 所有尺寸必须经过 provider capability 检查，不把方舟参数原样发给 GPT。

## 5. 回退策略

### 5.1 可回退

- `status=0` 网络错误、超时；
- `401/403` 鉴权/权限（另一个 provider 的 Key 可能有效）；
- `404` 模型/Endpoint 不存在；
- `429` 限流/额度；
- `5xx` 上游服务异常；
- 方舟 `error.code` 表示服务不可用/账号池不可用。

### 5.2 不回退

- `400/422` 参数错误（尺寸非法、模型不支持该参数）→ 先修配置；
- `400/422` 内容审核/敏感内容 → 不换 provider 赌运气，标记 `blocked`；
- `413` 请求体过大 → 减小参考图/提示词；
- 用户主动要求 `IMAGE_FALLBACK_POLICY=none`。

### 5.3 占位兜底

- 两个 provider 都因可回退错误失败且 `IMAGE_PLACEHOLDER_ON_FAILURE=true`：生成 SVG 占位图，写入资产清单 `status=placeholder`；
- 内容审核/参数错误不生成占位图，直接抛出，避免把“被拒”伪装成“缺图”；
- VN 构建继续；质量报告列出缺图清单与失败原因；
- 占位图不写提示词全文，只写资产 ID/尺寸，避免把内部 prompt 暴露到作品里；
- 用户可在 UI 单资产重试/替换。

## 6. 记录与可解释性

每个资产记录：

```json
{
  "asset_id": "char_lin_smile",
  "prompt_hash": "...",
  "provider": "ark",
  "model": "doubao-seedream-5-0-flash-260915",
  "fallback_from": "gpt",
  "fallback_reason": "primary_503",
  "degraded": ["transparent_background"],
  "attempts": [
    {"provider": "gpt", "status": 503, "error": "No available compatible accounts"},
    {"provider": "ark", "status": 200, "latency_ms": 60647}
  ],
  "file": "assets/characters/char_lin_smile.png"
}
```

- 日志/质量报告不写 Key；
- 成本按 provider 分别统计；
- UI 资产网格显示 provider 徽标与回退原因；
- 真实用户测试时能回答「这张图是哪个模型生成的」。

## 7. 测试

### 7.1 合同测试（Mock HTTP，已实现）

测试文件：`tests/integration/test_image_providers.py`。

- GPT：payload 保持 `{model,prompt,n,size,quality}`，回归现有测试；
- 方舟：payload 不含 `quality`/`n`，含 `watermark=false`、`background=transparent`、`output_format=png`、`response_format=url`、`size`；
- 方舟 `url` 响应 → 客户端下载、校验 PNG/JPEG；
- 方舟 `b64_json` 响应 → 解码、校验；
- 方舟 `error.code/message` → `ImageError.provider_code`；
- 方舟 429/500 → 重试；4xx 内容审核 → 不重试、不回退。

### 7.2 回退测试

| 场景 | 期望 |
|---|---|
| GPT 503 → Ark 200 | 成功，`provider=ark`，`fallback_from=gpt` |
| Ark 503 → GPT 200 | 成功，`provider=gpt`，`fallback_from=ark` |
| GPT 400 内容审核 | 不回退，直接 `blocked` |
| 两者都失败 + 占位开启 | 返回 SVG 占位，`status=placeholder` |
| 两者都失败 + 占位关闭 | 抛 `ImageError`，项目标记失败 |

### 7.3 真实冒烟（GPT 已通过；方舟待有效 Key 值）

- 拿到方舟 Key/Model ID 后：
  ```bash
  IMAGE_PROVIDER=ark python scripts/probe_models.py --only image --yes
  ```
  先各生成一张 2K 背景和一张透明立绘；
- 再验证 `IMAGE_PROVIDER=gpt` 不回归；
- 记录 provider、耗时、字节数、URL/下载结果。

## 8. 实施顺序

1. **P3.0（已完成，2026-11-26）**：抽出 `ImageRouter`/provider 接口，GPT 适配层保持现有行为；加方舟 adapter 与 Mock 合同测试；全量测试 189 项全绿。
2. **P3.1（待有效 Key）**：在 `.env` 填 `ARK_*`，设置 `IMAGE_PROVIDER=ark` 或 `gpt + fallback=ark`；生成背景/立绘各一张，检查透明背景、水印、尺寸。
3. **P3.2（选择主备）**：根据真实结果决定默认主用；建议至少保持 `IMAGE_FALLBACK_PROVIDER` 指向另一条通道。
4. **P3.3（兜底）**：开启占位图兜底；VN 构建不因图像失败而中断；质量报告标记缺图。
5. **P4**：设置页增加 provider 切换与「测试连接」；密钥掩码。

## 9. 风险与限制

| 风险 | 应对 |
|---|---|
| GPT 通道间歇 503/502 | 保留为可切换 provider；回退到方舟；占位兜底 |
| 方舟模型/Endpoint 版本变化 | 用控制台 Model ID/Endpoint ID；配置化，不硬编码 |
| 方舟 `quality`/`n` 不支持 | 适配层不发送；`n>1` 直接拒绝或改用 4.0 组图 |
| 方舟水印默认开 | 强制 `watermark=false`；真实图验收检查右下角 |
| 透明背景失效 | 必须 `background=transparent` + `output_format=png`；检查文件 alpha 通道 |
| 参考图 URL 过期/不可访问 | 本地参考图用 data URI；生成图 URL 24h 内下载 |
| 两 provider 画风不一致 | 固定风格圣经/提示词；回退时标记 `provider`，允许单资产重绘 |
| 成本不同 | 按 provider 统计张数/单价；项目预算上限 |
| 内容审核差异 | 不回退；标记 blocked，交用户处理 |

## 10. 待确认与当前结论

1. **方舟账号模型开通**：`doubao-seedream-5-0-flash-260915` 已确认开通并成功生成 2048×1152 PNG；`doubao-seedream-5-5-261028` 等未开通候选仍返回 404 `ModelNotOpen`。
2. 方舟具体模型：当前 `.env` 使用 `doubao-seedream-5-0-flash-260915`；若要换 5.5，先在控制台“开通管理”激活并改 `ARK_MODEL`。
3. 区域按 `cn-beijing` 配置；Key 必须属于同一项目空间并开通图片模型。
4. 当前 `.env` 按用户要求主用方舟、备用 GPT；方舟模型不可用时自动回退 GPT。
5. 占位图允许进入最终 VN，但质量报告标记缺图；内容审核拒绝不走占位。

## 11. 参考资料

- [火山方舟图片生成 API](https://ark.volcengine.com/region:cn-beijing/docs/image-generation-api)
- [火山方舟文档（图片生成）](https://docs.volcengine.com/docs/82379/1541523)
- [火山方舟控制台](https://ark.volcengine.com/)
- [Seedream 5.5 模型详情](https://console.volcengine.com/ark/region:cn-beijing/model/detail?name=doubao-seedream-5-5)


## 12. 实现与验证记录（2026-11-26）

### 12.1 代码

| 文件 | 内容 |
|---|---|
| `studio/tools/image.py` | GPT `ImageClient` 保持原 payload；扩展 `ImageError`（provider/provider_code/fallback_eligible）与 `GeneratedImage`（provider/usage/fallback_from/degraded/attempts/status）；公开 `decode_b64_image`、`error_code_from_body` |
| `studio/tools/image_ark.py` | 方舟 Seedream adapter：Bearer、`/api/v3/images/generations`、不发送 `quality`/`n`；支持 url/b64 下载、`watermark`/`background`/`output_format`/参考图、429/5xx 重试、错误码提取 |
| `studio/tools/image_placeholder.py` | 本地 SVG 占位图；尺寸解析、标签清洗 |
| `studio/tools/image_router.py` | 主用/备用/占位路由；只对 `fallback_eligible` 错误回退一次；记录 attempts；回退到 GPT 时标记透明背景/参考图降级；`IMAGE_FALLBACK_POLICY=none` 生效 |
| `app/settings.py` | `IMAGE_PROVIDER`/`IMAGE_FALLBACK_*`/`IMAGE_PLACEHOLDER_ON_FAILURE` 与 `ARK_*`；公开摘要含 provider/fallback 与两条通道是否配置，不返回 Key |
| `scripts/probe_models.py` | 改用 `build_image_router`；新增 `--image-provider gpt|ark`；报告记录 provider、fallback、attempts 与错误消息 |

### 12.2 测试

- 新增 `tests/integration/test_image_providers.py`（17 项）：
  - 方舟 payload 不含 `quality`/`n`，含 `watermark=false`/`background=transparent`/`output_format=png`/`response_format=url`；
  - 方舟 URL 下载、b64 解码、400 不重试且保留 `error.code`、401 鉴权提示与可回退、503 重试成功；
  - 方舟非法 `output_format`/`background` 与“透明背景必须 png”；
  - GPT payload 回归；
  - GPT 503 → 方舟 200、方舟 503 → GPT 200、两者失败 → 占位、内容 400 不回退、`policy=none`、占位关闭抛错、router 构建；
  - 通过 `build_image_router` 的真实 HTTP 接线：GPT 404 → 方舟 200、方舟 404 → GPT 200。
- `tests/unit/test_env.py` 新增 4 项：方舟主用/回退配置、缺 Ark Key 报告、非法枚举拒绝、`policy=none` 时不再要求备用 Key。
- 全量：`python tests/run_all.py` → **233 项通过，0 失败**。

### 12.3 真实调用

- **GPT 备用复测通过**：`gpt-image-2`，2003.1 KB，60.7 秒；报告 `docs/verification/gpt_image_retest.md`。
- **方舟 flash 实测通过**：`doubao-seedream-5-0-flash-260915` 返回 2048×1152 PNG，约 3.1–3.8 MB / 10–15 秒；当前默认主用已切到该模型。报告 `docs/verification/ark_flash_probe.md`。
- **回退链已验证**：`doubao-seedream-5-5-261028` 未开通时返回 404 `ModelNotOpen`，`ImageRouter` 自动回退 `gpt-image-2` 成功（历史报告 `docs/verification/image_swap_probe.md`）。
- 因此当前状态是：**Ark flash 主用 + GPT 备用均已真实跑通；5.5 等模型暂时留在可切换配置中。**
