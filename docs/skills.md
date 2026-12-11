# Skill 库与多模态任务

[文档索引](README.md) · [仓库首页](../README.md) · [使用指南](usage.md)

也可使用 [Web Skill 管理页](skill-web.md) 管理同一套库并预览附件。

## 两级 Skill 库

工作区 Skill 保存在 `-C` 指定目录的 `.miniagent/skills.sqlite3`，供该工作区使用。全局库位于 [MiniAgent 用户配置目录](usage.md#用户配置与密钥) 下的 `skills.sqlite3`，同一个系统账号启动的工作区都能访问。工作区条目优先。用 `global:名称` 或 `workspace:名称` 可直接指定范围。管理命令默认列出当前有效条目，写操作默认用工作区库。

新全局库默认显示 10 个预制 Skill。已有全局库读取时也能看到新加入的预制项，下一次成功修改全局库时会将它们一起写入数据库。用户修改、同名自建条目和已删除的旧预制项会保留原状态。预制项可编辑、添加附件或删除。

| 预制 Skill | 自带资源 | 能做什么 |
| --- | --- | --- |
| `screenshot-review` | PNG | 检查界面的排版、可读性和按钮位置 |
| `audio-transcript` | WAV | 转写录音或辨别样例中的提示音 |
| `video-review` | MP4 | 检查片段的顺序、画面变化和字幕 |
| `walkthrough-review` | PNG、WAV、MP4 | 对照三份素材，并标明各条判断的来源 |
| `pdf-review` | PNG | 检查 PDF 页面截图的排版、表格标签和页码 |
| `document-review` | Markdown | 审阅草稿并找出遗漏的责任人和日期 |
| `slide-review` | PNG | 检查幻灯片截图的可读性、对齐和论点 |
| `spreadsheet-review` | 制表符分隔的 TXT | 检查数据、异常和可重算的汇总 |
| `image-brief` | PNG | 从参考图整理构图、色彩和生成提示词 |
| `voiceover-review` | WAV、TXT | 对照语音和脚本，找出漏读、错读或节奏问题 |

预制指令和样例为 MiniAgent 编写，参考公开 Codex 工作流。文档和演示流程参考 [PDF](https://github.com/openai/skills/tree/main/skills/.curated/pdf)、[Doc](https://github.com/openai/skills/tree/e6afb0d74cc75d220df2faf3dd6c635c2dc6a108/skills/.curated/doc)、[Slides](https://github.com/openai/skills/tree/e6afb0d74cc75d220df2faf3dd6c635c2dc6a108/skills/.curated/slides) 和 [表格](https://github.com/openai/plugins/blob/main/plugins/google-drive/skills/google-sheets/SKILL.md)。媒体流程参考 [Screenshot](https://github.com/openai/skills/tree/main/skills/.curated/screenshot)、[Transcribe](https://github.com/openai/skills/tree/main/skills/.curated/transcribe)、[ImageGen](https://github.com/openai/skills/tree/main/skills/.system/imagegen) 和 [Speech](https://github.com/openai/skills/tree/main/skills/.curated/speech)。

实际处理 PDF 或幻灯片时，上传页面截图或导出的文本。Word 草稿可用 TXT 或 Markdown，表格可粘贴数据或保存为 UTF-8 TXT。图像简报输出制作规格和提示词。旁白质检样例故意让脚本写 `ten seconds`、语音读 `five seconds`，便于核对模型是否用到了音频。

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

## 从仓库运行 CLI 验收

1. 在仓库根目录安装 CLI，再列出预制项。未编辑过的全局库会显示 10 项。

   ```text
   python -m pip install -e .
   python -m miniagent skills list --scope global
   python -m miniagent -C . --no-update-check
   ```

2. 按启动菜单选择来源、设置 API key 和模型。也可在终端内打开 `/settings`。这个用例使用文本素材，已配置的 DeepSeek 或 OpenAI 兼容文本模型均可。
3. 发送 `请审阅文档草稿，指出样例中的负责人和截止日期哪些还需要确认。`。终端应显示 `使用 Skill：global:document-review` 和 `handoff-draft.md`。用同一个任务显式指定时，可输入 `$global:document-review 请检查样例里的责任人和日期。`。
4. 检查回答是否指出三处待确认信息。Lin 的周五缺少具体日期，可访问性审查缺少负责人，Mei 的公告缺少发布时间。输入 `/quit` 退出。
