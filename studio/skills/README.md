# 星辰织影 · 角色 Skill 库

六个角色各占一个目录，目录内是运行时可加载的声明式 Skill：

```
studio/skills/<name>/
├── SKILL.md       # frontmatter + 角色说明书 + 执行逻辑 + 领域知识 + 质检清单
├── schema.json    # 该角色结构化输出的 JSON Schema
└── examples/      # 可选：输入/输出示例
```

## 六个角色

| Skill | 角色 | 阶段 | 工具（声明） |
|---|---|---|---|
| `preprocess` | 预处理 | 所有模式 | `search.web` |
| `screenwrite` | 编剧 | 所有模式 | `search.web` |
| `supervise` | 监督 | 所有模式 | `search.web` |
| `direct` | 导演 | 有对话的场景 / 视觉小说调度 | `character.spawn` `search.web` |
| `illustrate` | 作画 | 仅视觉小说 | `image.generate` `fs.write` |
| `voice` | 配音 | 仅视觉小说 | `tts.speak` `fs.write` |

## 加载规则

- 前端 frontmatter 使用受限 YAML 子集：标量、引号字符串、`[a, b]` 内联列表；
- 必需字段：`name` `description` `role` `version` `schema`；
- 六个 Skill 缺一个，系统拒绝启动并打印缺失目录；
- 运行时把 `SKILL.md` 正文作为角色系统提示词的一部分，因此「改 Skill 即改行为」。

## 接入状态

`preprocess` / `screenwrite` / `supervise` 接入许愿与续写流水线；`direct` / `illustrate` / `voice` 接入视觉小说（导演/人物 subagent、ImageRouter 作画、CosyVoice2 配音）。Skill 正文里的工具声明是**权限上限**，实际可用工具还取决于配置与阶段。

## 视觉小说共同约定

- 展示文本只有 `narration` / `dialogue`；心理描写用 `narration` + `mode=thought` + `speaker`。
- 对话与心理描写都要显示对应人物立绘；`show` / `hide` / `position` 负责调度，播放器也会自动显示说话人/思考者。
- 同一 `staging.location` 复用同一 `background` 资源；不按场景、镜头或情绪做无意义差分。
- 立绘固定复用，背景只生成空镜，立绘与背景分离生成。
