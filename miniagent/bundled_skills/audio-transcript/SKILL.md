---
name: audio-transcript
description: "转写音频，并标记听不清的片段。"
metadata:
  miniagent-match: "转写音频 | 转写录音 | 转写这段音频 | 音频转写 | 转录录音 | transcribe audio | transcribe the recording"
---

# audio-transcript

转写用户提供的音频。按内容自然分段，保留原语言，听不清的地方标为 [不清楚]。内置 WAV 是没有对白的校准样本，不要把提示音转写成文字。没有任务附件时，说明示例中能听到什么。

## Reference material

- [calibration.wav](assets/calibration.wav)

Use the resources that the task needs. If the user asks to test the bundled example, read its listed files first.
