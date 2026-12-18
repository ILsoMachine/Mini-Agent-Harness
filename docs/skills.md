# Skill 库与多模态任务

[文档索引](README.md) · [仓库首页](../README.md) · [使用指南](usage.md)

也可使用 [Web Skill 管理页](skill-web.md) 管理同一套库并预览附件。

## 两级 Skill 库

工作区库位于 `-C` 指定目录的 `.agents/skills/`，用户库位于 `~/.agents/skills/`。将一个完整 Skill 目录复制到任一位置即可发现，目录名须与 `SKILL.md` 的 `name` 一致。工作区同名条目优先，也可用 `global:名称` 或 `workspace:名称`。管理命令默认列出有效条目，写操作默认选择工作区。[Agent Skills 规范](https://agentskills.io/specification) · [Codex 本地加载位置](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

10 个预制 Skill 的原始文件位于 [`miniagent/bundled_skills/`](../miniagent/bundled_skills/)，随源码、Python 安装包和便携包分发。编辑预制项时会在用户库建立副本，删除预制项可在用户库中隐藏它。首次访问旧 SQLite 库时，已有内容会迁移到对应目录，保留原数据库、同名的现有目录及已删除预制项的记录。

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

`create` 的文件只需要 Markdown 正文。`import` 可以复制整个 Skill 目录，保留 `scripts/`、`references/`、`assets/` 和许可证等随附文件。传入一个名为 `SKILL.md` 的文件时同样导入其所在目录。`edit` 更新 YAML 和正文并保留附件。同名附件通过 `attach` 替换，`detach` 接受 `show` 列出的名称。

```markdown
---
name: notes-review
description: 检查会议纪要是否写明决定和负责人。
metadata:
  miniagent-match: 检查会议纪要 | review meeting notes
---

按决定、负责人和截止日期检查用户提供的内容。
```

`name` 和 `description` 是必填项。可用 `metadata.miniagent-match` 声明 MiniAgent 的匹配短语，用 `|` 分隔。发现阶段读取 YAML，选中后加载 Markdown 正文和资源文件名。模型需要某个参考文档或素材时调用 `read_skill_resource`，路径相对于 Skill 目录。需要运行脚本时走现有的 `run_command` 权限流程。

即使通过 `-C` 选择了仓库以外的工作区，模型仍可在只读模式下访问本轮选中的预制或全局 Skill。例如选中 `global:walkthrough-review` 后，直接向 `read_skill_resource` 传入 `assets/clip-reference.mp4` 即可，无需将素材复制到工作区。也可以传入当前 Skill 内的绝对路径。此权限只在该 Skill 生效时可用，不包括全局库中的其他目录，也不扩大写入权限。

## 对话中使用

```text
miniagent --provider openai --skill screenshot-review --attach ./shot.png -p "评审这个界面"
```

`--attach ./shot.png` 是本轮待评审图片。模型需要比较参考界面时，可以按需读取 `screenshot-review` 自带的 `assets/interface-reference.png`。`--attach` 可以重复，相对路径以 `-C` 工作区为准。

在交互终端也可以这样操作：

```text
/attach ./recording.wav
$audio-transcript 请转写本次录音
```

`$名称` 放在任务开头。增强终端输入 `$`、`$global:` 或 `$workspace:` 会显示可选 Skill。比如输入 `$global:doc`，按 Tab 补全名称后继续输入正文。也可以输入 `/skills use `，补全名称后预选下一条任务的 Skill。`/attach` 查看队列，`/attach clear` 清空队列。Skill 和排队附件只用于接下来发起的任务。发送“请检查界面截图”等已有匹配短语也可自动选中 Skill。若多个条目同时匹配，终端会显示候选，本轮按普通任务继续。`--no-auto-skills` 可关闭自动匹配。

支持 UTF-8 `.txt`、`.md`，图片 `.png`、`.jpg`、`.jpeg`、`.webp`，音频 `.wav`、`.mp3`，视频 `.mp4`、`.webm`。每轮显式附件和已读取的 Skill 媒体最多 8 个、合计 16 MiB，其中每份文本附件最多 32 KB。MiniAgent 根据 Chat Completions 或 Responses 协议组装媒体并发送给当前端点，端点拒绝后才提示兼容性问题。[DeepSeek 图片输入](https://api-docs.deepseek.com/guides/vision/) · [OpenRouter 音频](https://openrouter.ai/docs/guides/overview/multimodal/audio) · [OpenRouter 视频](https://openrouter.ai/docs/guides/overview/multimodal/videos)

启用会话保存时，二进制附件会以文件保存在 `.miniagent/sessions/<会话 ID>.media/`。会话日志保存附件的名称、类型和哈希。`/continue` 可恢复本轮的二进制输入。开启独立的新任务后，只把之前的文本记录和模型结论带入上下文。`--no-save` 将新附件保存在内存。

## 从仓库运行 CLI 验收

1. 在仓库根目录安装 CLI，再列出预制项。未编辑过的全局库会显示 10 项。

   ```text
   python -m pip install -e .
   python -m miniagent skills list --scope global
   python -m miniagent -C . --no-update-check
   ```

2. 按启动菜单选择来源、设置 API key 和模型。也可在终端内打开 `/settings`。这个用例使用文本素材，已配置的 DeepSeek 或 OpenAI 兼容文本模型均可。
3. 发送 `请审阅文档草稿，指出样例中的负责人和截止日期哪些还需要确认。`。终端应显示 `使用 Skill：global:document-review`，随后模型可通过 `read_skill_resource` 读取 `assets/handoff-draft.md`。用同一个任务显式指定时，可输入 `$global:document-review 请检查样例里的责任人和日期。`。
4. 检查回答是否指出三处待确认信息。Lin 的周五缺少具体日期，可访问性审查缺少负责人，Mei 的公告缺少发布时间。输入 `/quit` 退出。
