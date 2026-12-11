# Web Skill 管理页

[文档索引](README.md) · [仓库首页](../README.md) · [CLI Skill 指南](skills.md)

Web 管理页可搜索全局库与工作区库，新建、导入、编辑和删除 Skill，并管理自带素材。支持预览图片、音频、视频和 UTF-8 文本。可从浏览器导入 `SKILL.md`，同时选中需要一并保存的素材文件。再次上传同名素材会替换原文件。

视频预览使用浏览器的解码能力。随项目附带的 `miniagent/skill_assets/clip-reference.mp4` 使用 H.264。如果全局库已保存早期版本的同名示例，可上传新版替换它。无法预览的素材仍可下载。

## 启动

在仓库根目录，用 Python 3.10 或更新版本运行。安装 Web 依赖只影响执行此命令的 Python 环境，建议使用独立虚拟环境。

```text
python -m pip install -r apps/skill_web/requirements.txt
python -m apps.skill_web -C /path/to/workspace
```

打开 [本地管理页](http://127.0.0.1:8766)。可用 `--port` 设置端口，Windows 也可给 `-C` 传入带引号的本地目录。若服务运行在远程 Linux 上，可通过 SSH 转发该回环端口。管理页固定监听 `127.0.0.1`，使用当前运行账号的全局 Skill 库。

## 目录与数据

| 目录 | 职责 |
| --- | --- |
| `apps/skill_web/static/` | H5、CSS 和原生 JavaScript，无需 Node 或前端构建流程 |
| `apps/skill_web/server.py` | FastAPI 路由、上传校验和素材预览 |
| `miniagent/` | CLI、Agent 运行时与共享的 SQLite Skill 库 |

Web 和 CLI 可以独立启动，使用同一个工作区及系统账户时共享同一份 SQLite 数据。Web 支持同时查看全局和工作区中的同名条目，CLI 解析同名 Skill 时仍按工作区优先。CLI 更新后可以在管理页点击“刷新”。

页面管理 Skill 定义和素材。实际调用 Skill、附加本轮任务输入，以及发送模型请求，使用 [MiniAgent CLI](skills.md#对话中使用)。

## 测试

安装 Web 依赖和测试客户端 `httpx` 后，从仓库根目录运行：

```text
python -m unittest discover -s apps/skill_web/tests -q
python -m unittest tests.test_skills -q
```
