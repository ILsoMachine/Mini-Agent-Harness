# Skill 库与多模态任务

[文档索引](README.md) · [仓库首页](../README.md) · [使用指南](usage.md)

也可使用 [Web Skill 管理页](skill-web.md) 管理同一套库并预览附件。

## 两级 Skill 库

工作区 Skill 保存在 `-C` 指定目录的 `.miniagent/skills.sqlite3`，供该工作区使用。全局库位于 [MiniAgent 用户配置目录](usage.md#用户配置与密钥) 下的 `skills.sqlite3`，同一个系统账号启动的工作区都能访问。工作区条目优先。用 `global:名称` 或 `workspace:名称` 可直接指定范围。管理命令默认列出当前有效条目，写操作默认用工作区库。

首次读取全局库即可看到四个内置 Skill。首次修改全局库时，会在同一事务内把预制项导入本地数据库并应用修改。预制项可以像其他全局 Skill 一样编辑、添加附件或删除。之后的程序启动会保留这些修改。

| 预制 Skill | 自带资源 | 能做什么 |
| --- | --- | --- |
| `screenshot-review` | PNG | 检查界面的排版、可读性和按钮位置 |
| `audio-transcript` | WAV | 转写录音或辨别样例中的提示音 |
| `video-review` | MP4 | 检查片段的顺序、画面变化和字幕 |
| `walkthrough-review` | PNG、WAV、MP4 | 对照三份素材，并标明各条判断的来源 |

预制正文与示例素材随 MiniAgent 发布。截图与录音流程参考 Codex 的公开 [screenshot](https://github.com/openai/skills/tree/main/skills/.curated/screenshot) 和 [transcribe](https://github.com/openai/skills/tree/main/skills/.curated/transcribe)。参考图是示例界面，WAV 含两段提示音，MP4 依次显示 `SELECT`、`REVIEW` 和 `CONFIRM`。

## 管理命令

可用 `miniagent skills` 管理，不需要模型凭据。运行 `miniagent skills <操作> --help` 查看参数。在终端对话里使用同样的 `/skills <操作>`，并可用 `/skills use NAME` 选择下一条任务的 Skill。

```text
miniagent skills list
miniagent skills show global:screenshot-review
miniagent skills import ./my-skill --scope global
miniagent skills create notes-review "检查会议纪要" ./rules.md --match "检查会议纪要"
miniagent skills edit notes-review ./SKILL.md
miniagent skills attach notes-review ./example.wav
miniagent skills detach notes-review example.wav --yes
miniagent skills delete notes-review --yes
```

`create` 的文件只需要 Markdown 正文。`import` 和 `edit` 的文件需要以下格式。导入可以传文件或包含 `SKILL.md` 的目录，会收集 `assets/` 中支持的文件及 `references/` 中的图片、音频和视频。`edit` 会更新描述、正文和匹配短语并保留已登记的附件。同名附件通过 `attach` 替换，`detach` 接受 `show` 列出的名称。

```markdown
---
name: notes-review
description: 检查会议纪要是否写明决定和负责人。
match: 检查会议纪要 | review meeting notes
---

按决定、负责人和截止日期检查用户提供的内容。
```

导入支持常见的顶层 `name`、`description`、`match` 文本字段，`match` 用 `|` 分隔多条短语。导入后的 Skill 正文和附件保存在 SQLite 中。Skill 目录可以包含供人阅读的其他文件。导入和调用只处理正文及列出的资源类型，命令执行仍走现有工具权限。

## 对话中使用

```text
miniagent --provider openai --skill screenshot-review --attach ./shot.png -p "评审这个界面"
```

`--attach ./shot.png` 是本轮待评审图片。`screenshot-review` 自带的 `interface-reference.png` 是参考图，两份资源都有标签。`--attach` 可以重复。相对路径以 `-C` 工作区为准。

在交互终端也可以这样操作：

```text
/attach ./recording.wav
$audio-transcript 请转写本次录音
```

`$名称` 放在任务开头。也可以先 `/skills use global:audio-transcript`，再输入正文。`/attach` 查看队列，`/attach clear` 清空队列。Skill 和排队附件只用于接下来发起的任务。发送“请检查界面截图”等已有匹配短语也可自动选中 Skill。若多个条目同时匹配，终端会显示候选，本轮按普通任务继续。`--no-auto-skills` 可关闭自动匹配。

支持 UTF-8 `.txt`、`.md`，图片 `.png`、`.jpg`、`.jpeg`、`.webp`，音频 `.wav`、`.mp3`，视频 `.mp4`、`.webm`。每个 Skill 或任务合计最多 8 个附件、16 MiB，其中每份文本附件最多 32 KB。文本直接进入上下文。图片、音频、视频通过 OpenAI 兼容 Chat Completions 作为原生内容项发送，需要网关和模型共同支持所用模态及工具调用。官方 DeepSeek 接入可使用文本 Skill。可通过 `--base-url` 配置支持所需模态的服务，具体格式参见 [OpenRouter 音频](https://openrouter.ai/docs/guides/overview/multimodal/audio) 和 [视频](https://openrouter.ai/docs/guides/overview/multimodal/videos) 文档。

启用会话保存时，二进制附件会以文件保存在 `.miniagent/sessions/<会话 ID>.media/`。会话日志保存附件的名称、类型和哈希。`/continue` 可恢复本轮的二进制输入。开启独立的新任务后，只把之前的文本记录和模型结论带入上下文。`--no-save` 将新附件保存在内存。
