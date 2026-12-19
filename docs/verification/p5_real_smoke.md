# P5 真实 API 冒烟记录

- 时间：2026-11-26
- 自动化测试：257 项全绿；19/19 场景通过
- 主模型：`deepseek-flash`（Anthropic 协议）
- 图像：`IMAGE_PROVIDER=ark` 主用、`gpt-image-2` 备用；方舟 `doubao-seedream-5-0-flash-260915` 已确认开通并真实出图
- 语音：`FunAudioLLM/CosyVoice2-0.5B`（SiliconFlow）
- 搜索：博查
- 方舟 Ark：Key 鉴权已通过；`doubao-seedream-5-0-flash-260915` 已开通并成功生成 2048×1152 PNG；当前配置 Ark 主用、GPT 备用

## 1. 四类服务探针

命令：

```bash
python scripts/probe_models.py --all --yes --report docs/verification/p5_probe.md
```

结果：主模型、图像、语音、搜索四类均通过。

- 主模型：685ms；`thinking` 字段被接受
- 图像：`gpt-image-2`，1991.9 KB，41068ms
- 语音：67.4 KB，1550ms
- 搜索：返回 3 条结果

完整报告见 `docs/verification/p5_probe.md`。

## 2. 许愿式创作（真实）

- 项目：`20261126_224233_wish_92ae`
- 命令：`python scripts/smoke_real.py --mode wish --chapters 1`
- 耗时：104.1s
- 状态：`done`
- 质量：`needs_user` / 80 分（监督对圣经与正文提出多条非阻断 major/minor 问题；使用 `--accept-warnings` 继续，问题保留在质量报告）
- 章节：C01《雨夜来客》82 分 / 3 轮 / 1188 字
- 成本：文本调用 14 次
- 产物：`data/projects/20261126_224233_wish_92ae/manuscript/full.md`
- 证据：`docs/verification/smoke_real_20261126_224417.json`

说明：默认严格模式会在两轮审查不过时暂停为 `needs_user`；本次冒烟显式使用非阻断警告继续，质量报告仍保留全部问题。这是“可继续但不假装通过”的折中。

## 3. 残篇续写（真实）

- 项目：`20261126_224424_continue_0957`
- 命令：`python scripts/smoke_real.py --mode continue --original-file /tmp/original.md`
- 耗时：46.8s
- 状态：`done`
- 质量：`pass` / 88 分
- 原文：160 字，SHA-256 `d318420d…`；合并前后逐字一致
- 续写：C01《三长两短》88 分 / 1871 字
- 成本：文本调用 5 次
- 产物：`data/projects/20261126_224424_continue_0957/continuation/full.md`
- 证据：`docs/verification/smoke_real_20261126_224510.json`

## 4. 视觉小说（真实图 + 真实语音）

- 源项目：`20261126_222952_wish_3981`（该项目 `manuscript/full.md` 是完整小说，作为 VN 输入）
- 命令：`python scripts/smoke_real.py --mode vn --project 20261126_222952_wish_3981 --tier preview --voice key`
- 状态：`done`
- 场景：3；台词：1；作画：3 张；配音：1 条 MP3
- 图像：本次 VN 冒烟在 flash 开通前执行，5.5 返回 404 后回退 `gpt-image-2`；1536×1024 背景 2 张 + 1024×1536 立绘 1 张（立绘透明背景降级为不透明，已记入 `degraded`）。方舟 flash 已另行确认，见 `docs/verification/ark_flash_probe.md`
- 语音：CosyVoice2，MP3（ID3/MPEG，128kbps，44.1kHz）
- 构建校验：`verify ok`；预览档未生成的背景/立绘由本地占位图补齐，清单记录在 `assets.json.missing`
- 成本：文本调用 26 次，图像 3 张，TTS 3 字符
- 产物：`data/projects/20261126_222952_wish_3981/vn/index.html`
- 证据：`docs/verification/smoke_real_20261126_230346.json`

已验证：

- `vn/index.html` 内嵌 `window.__STORY__`，不依赖 `fetch`、CDN 或外部 URL；
- 图片/音频从相对路径 `assets/` 加载；
- 播放器支持点击/空格/回车、打字机、自动、跳过、回想、3 槽存读档、全屏、移动端布局。

## 5. 方舟 Ark 说明

- Key 鉴权已通过：`GET /api/v3/models` 可正常返回模型列表。
- **已开通并实测成功**：`doubao-seedream-5-0-flash-260915`（2048×1152 PNG，约 3.1–3.8 MB / 10–15 秒；报告 `docs/verification/ark_flash_probe.md`）。
- 以下候选仍返回 404 `ModelNotOpen`（保留为可切换但未开通）：
  - `doubao-seedream-5-5-261028`
  - `doubao-seedream-5-0-pro-260628`
  - `doubao-seedream-4-0-20260415`
  - `doubao-seedream-5-0-260128`
- 结论：**Ark flash 主用 + GPT 备用均已真实跑通**；5.5 等模型待控制台开通后可直接改 `ARK_MODEL`。

## 6. 失败与修复记录

| 问题 | 修复 |
|---|---|
| 真实许愿在圣经审查两轮后暂停 | 增加 `--accept-warnings`：仅非阻断问题可继续，问题保留在质量报告；默认仍严格暂停 |
| `--chapters 1` 仍写 3 章，终审把缺失章节判 blocker | 预处理后把圣经大纲裁到用户要求的章数，再逐章写作 |
| 章节/圣经 PUT 路由 404 | 修正路径分段与长度判断 |
| 设置保存后 data_root 漂移 | 重载设置时保留 root/data_root/web_root/docs_root |
| VN 构建重建时重复生图 | 增加 prompt 缓存：同 prompt 文件存在则复用，未重复计费 |
| VN 构建任务误传 `accept_warnings` | 从 VNMode 调用中移除，任务恢复正常 |
| 播放器/脚本 XSS 风险 | 所有故事文本用 `textContent`；内嵌 JSON 转义 `</script>`；构建后校验无外部 URL/fetch |

## 7. Bug 修复后的追加真实验证（2026-11-28）

- 项目：`20261128_100821_vn_bc07`
- 输入：用户完整小说全文（673 字），不是 brief
- 脚本：**6 个场景 / 12 句台词**，不再按 preview 档位截断
- 资产：**9 个**（6 张场景背景 + 3 张角色立绘），全部由 Ark `doubao-seedream-5-0-flash-260915` 生成，`build.json verify.missing = []`
- 立绘：3 张均为 `RGBA 1024×1536`，alpha 范围 `(0, 255)`，背景已自动移除
- 监督：`review/vn_script.json` 为 `revise / 72`，质量标记 `needs_user`，问题保留，未静默放行
- 说明：场景图数量由小说场景自动决定，不再使用 `preview=3/standard=8` 的固定背景上限。
