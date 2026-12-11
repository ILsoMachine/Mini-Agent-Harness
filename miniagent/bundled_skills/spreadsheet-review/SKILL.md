---
name: spreadsheet-review
description: "检查表格导出的数据、异常值和可重算的汇总。"
metadata:
  miniagent-match: "检查表格数据 | 校验表格汇总 | review spreadsheet data"
---

# spreadsheet-review

读取用户提供的表格文本，先确认列和单位，再重算可验证的汇总，标出空值、重复项和异常。指出对应行列并解释计算依据。缺少底层公式时标记无法验证。没有任务附件时，检查内置表格片段。

## Reference material

- [spreadsheet-sample.txt](assets/spreadsheet-sample.txt)

Use the resources that the task needs. If the user asks to test the bundled example, read its listed files first.
