"""Workspace and user-wide Skill catalog, backed by SQLite."""

from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import sqlite3

from . import config
from .skill_media import Asset, FORMATS, MAX_ASSETS, MAX_MEDIA_BYTES, check_asset_budget, read_asset


NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
MAX_BODY = 64_000
SCOPES = ("workspace", "global")
LEGACY_PRESETS = frozenset({"screenshot-review", "audio-transcript", "video-review", "walkthrough-review"})


class SkillEntryNotFound(ValueError):
    """A Skill or its attachment is missing from the requested scope."""


class SkillAlreadyExists(ValueError):
    """A Skill name is already in use in the requested scope."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    match: tuple[str, ...] = ()
    assets: tuple[Asset, ...] = ()
    scope: str = "workspace"


def preset_catalog():
    directory = Path(__file__).with_name("skill_assets")

    def asset(name):
        return read_asset(directory / name)

    image = asset("interface-reference.png")
    audio = asset("calibration.wav")
    video = asset("clip-reference.mp4")
    return (
        Skill("screenshot-review", "检查界面截图中的布局、可读性和视觉层次。",
              "评审任务附件中的截图。内置图片是参考界面。指出确实能看到的问题，按影响排序，每条给出位置和改法。"
              "若只有参考图，说明本次评审的是内置示例。",
              ("截图评审", "评审截图", "检查界面截图", "review screenshot", "review the screenshot"),
              (image,), "global"),
        Skill("audio-transcript", "转写音频，并标记听不清的片段。",
              "转写用户提供的音频。按内容自然分段，保留原语言，听不清的地方标为 [不清楚]。"
              "内置 WAV 是没有对白的校准样本，不要把提示音转写成文字。没有任务附件时，说明示例中能听到什么。",
              ("转写音频", "转写录音", "转写这段音频", "音频转写", "转录录音", "transcribe audio", "transcribe the recording"),
              (audio,), "global"),
        Skill("video-review", "检查视频片段的画面顺序、变化和字幕可读性。",
              "评审用户的视频。按时间顺序描述可见变化并指出转场、文字或构图问题。没有把握时使用近似时间。"
              "内置 MP4 是三段画面变化的示例。没有用户视频时，评审这个示例。",
              ("视频评审", "评审视频", "分析视频", "review the video", "review video"),
              (video,), "global"),
        Skill("walkthrough-review", "交叉检查演示视频、界面参考图和音频提示。",
              "按时间顺序总结演示视频，比较界面参考图的视觉风格，并单独记录音频里的提示音或对白。"
              "标明每条结论来自哪个素材。内置 WAV 是独立样例，不能据此推断 MP4 的声音。",
              ("演示素材评审", "review walkthrough"), (image, audio, video), "global"),
        Skill("pdf-review", "检查 PDF 页面截图中的布局、表格标签和页码。",
              "逐页评审任务附件里的页面截图，检查文字裁切、边距、表头、单位和页码。输出页码或附件名、可见证据和修改建议。"
              "有提取文本时可辅助核对内容，版式以页面截图为准。没有任务附件时，检查内置示例。",
              ("检查 PDF 排版", "pdf 版面审查", "review pdf layout"),
              (asset("pdf-page-reference.png"),), "global"),
        Skill("document-review", "审阅文档草稿中的结构、决策、负责人和截止日期。",
              "以本轮附件或粘贴的草稿为主，区分已决定与待推进事项。列出每项任务的负责人和截止日期，缺失或含糊的信息标为待确认。"
              "只提出有依据的改写。没有任务附件时，审阅内置的发布交接草稿。",
              ("审阅文档草稿", "检查交接文档", "review document draft"),
              (asset("handoff-draft.md"),), "global"),
        Skill("slide-review", "按页评审幻灯片截图的可读性、对齐和论点。",
              "依据任务附件中截图的顺序，给出每页的一句话论点，再按影响列出密度、对齐、可读性和证据问题。"
              "看不清的数据标签应标记出来。没有任务附件时，以内置幻灯片作为评审对象。",
              ("检查幻灯片", "评审幻灯片", "review slide deck"),
              (asset("slide-reference.png"),), "global"),
        Skill("spreadsheet-review", "检查表格导出的数据、异常值和可重算的汇总。",
              "读取用户提供的表格文本，先确认列和单位，再重算可验证的汇总，标出空值、重复项和异常。"
              "指出对应行列并解释计算依据。缺少底层公式时标记无法验证。没有任务附件时，检查内置表格片段。",
              ("检查表格数据", "校验表格汇总", "review spreadsheet data"),
              (asset("spreadsheet-sample.txt"),), "global"),
        Skill("image-brief", "把参考图和使用场景整理成可交付的图像制作简报。",
              "根据任务附件的参考图和用户目标，写出主体、构图、色彩、光线、画幅和排除项。"
              "先描述画面中观察到的内容，再列可选变化和一段可复用的生成提示词。没有任务附件时使用内置配色参考图。",
              ("编写图像简报", "整理参考图提示词", "write an image brief"),
              (asset("image-brief-reference.png"),), "global"),
        Skill("voiceover-review", "对照录音与旁白脚本，检查漏读、错读和节奏。",
              "对照任务中的旁白和脚本，逐句列出可听清的文字差异，再评价停顿、语速和术语发音。"
              "本轮有素材时以本轮素材为主，缺少配对素材时标出无法对照的部分。没有任务附件时对比内置 WAV 与脚本。",
              ("旁白质检", "对照旁白和脚本", "review voiceover"),
              (asset("voiceover-script.txt"), asset("voiceover-sample.wav")), "global"),
    )


def validate_skill(skill):
    if len(skill.name) > 64 or not re.fullmatch(NAME, skill.name):
        raise ValueError("Skill 名称须为 1–64 个小写字母、数字或分段连字符。")
    if not 0 < len(skill.description) <= 1024 or not skill.description.strip():
        raise ValueError("Skill 描述须为 1–1024 个字符。")
    if not skill.body.strip() or len(skill.body.encode("utf-8")) > MAX_BODY:
        raise ValueError("Skill 正文须为非空 UTF-8 文本，最多 64 KB。")
    if len(skill.match) > 32 or any(not item.strip() or len(item) > 100 for item in skill.match):
        raise ValueError("最多配置 32 条匹配短语，每条最多 100 字符。")
    check_asset_budget(skill.assets)
    if len({asset.name.casefold() for asset in skill.assets}) != len(skill.assets):
        raise ValueError("Skill 附件名称重复。")
    return skill


def read_markdown(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"需要 UTF-8 Markdown 文件：{path}")
    with path.open("rb") as stream:
        data = stream.read(MAX_BODY + 8193)
    if len(data) > MAX_BODY + 8192:
        raise ValueError("Skill Markdown 文件过大。")
    return data.decode("utf-8-sig").replace("\r\n", "\n")


def skill_from_markdown(path):
    path = Path(path)
    if path.is_dir():
        path = path / "SKILL.md"
    return parse_skill_markdown(read_markdown(path))


def parse_skill_markdown(text):
    text = text.replace("\r\n", "\n")
    header = re.match(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if header is None:
        raise ValueError("需要含 name 和 description 的 SKILL.md front matter。")
    fields = {}
    entries = re.split(r"(?m)^(?=[\w-]+:)", header[1])
    for entry in entries:
        field, _, value = entry.partition(":")
        if field not in {"name", "description", "match"}:
            continue
        if field in fields:
            raise ValueError(f"SKILL.md 字段重复：{field}")
        lines = value.strip().splitlines()
        if lines and lines[0] in {"|", "|-", "|+", ">", ">-", ">+"}:
            value = ("\n" if lines[0][0] == "|" else " ").join(line.strip() for line in lines[1:])
        else:
            value = " ".join(line.strip() for line in lines)
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = json.loads(value)
            elif len(value) >= 2 and value[0] == value[-1] == "'":
                value = value[1:-1].replace("''", "'")
        fields[field] = value
    return validate_skill(Skill(fields.get("name", ""), fields.get("description", ""), text[header.end():],
                                tuple(item.strip() for item in fields.get("match", "").split("|") if item.strip())))


def import_skill(path):
    path = Path(path).resolve()
    skill = skill_from_markdown(path)
    folder = path if path.is_dir() else path.parent
    if path.is_file() and path.name != "SKILL.md":
        return skill
    assets = []
    for root in (folder / "assets", folder / "references"):
        if root.is_symlink():
            raise ValueError(f"Skill {root.name} 目录不能是符号链接。")
        if not root.is_dir():
            continue
        for candidate in sorted(root.rglob("*")):
            if candidate.is_symlink() or not candidate.resolve().is_relative_to(root):
                raise ValueError(f"Skill 附件不能是符号链接：{candidate.name}")
            mime = FORMATS.get(candidate.suffix.lower())
            if candidate.is_file() and mime and (root.name == "assets" or not mime.startswith("text/")):
                asset = read_asset(candidate)
                relative = candidate.relative_to(folder if root.name == "references" else root)
                assets.append(replace(asset, name=relative.as_posix()))
                check_asset_budget(assets)
    return validate_skill(replace(skill, assets=tuple(assets)))


class SkillLibrary:
    def __init__(self, workspace, global_directory=None):
        self.workspace = Path(workspace).resolve()
        location = config.user_directory() if global_directory is None else Path(global_directory)
        self.directories = {"workspace": self.workspace / ".miniagent", "global": location.absolute()}
        self._presets = None

    @property
    def presets(self):
        if self._presets is None:
            self._presets = preset_catalog()
        return self._presets

    def path(self, scope):
        root = self.directories[scope]
        path = root / "skills.sqlite3"
        if root.is_symlink() or path.is_symlink():
            raise ValueError("Skill 数据目录和数据库不能是符号链接。")
        return path

    @contextmanager
    def _read(self, scope):
        path = self.path(scope)
        if not path.exists():
            yield None
            return
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db, db:
            db.execute("BEGIN")
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='skills'").fetchone()
            yield db if exists else None

    @staticmethod
    def _seen_presets(db):
        if db is None:
            return set()
        history = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='preset_history'").fetchone()
        if history is None:
            # An existing original catalog already seeded these four, even if some were deleted.
            return LEGACY_PRESETS
        return {name for (name,) in db.execute("SELECT name FROM preset_history")}

    def _pending_presets(self, seen):
        return (skill for skill in self.presets if skill.name not in seen)

    @contextmanager
    def _write(self, scope):
        path = self.path(scope)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            new = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='skills'").fetchone() is None
            if new:
                db.execute("CREATE TABLE skills (name TEXT PRIMARY KEY, description TEXT NOT NULL, body TEXT NOT NULL, phrases TEXT NOT NULL)")
                db.execute("CREATE TABLE assets (skill TEXT REFERENCES skills(name) ON DELETE CASCADE, "
                           "name TEXT COLLATE NOCASE, mime TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY (skill, name))")
            if scope == "global":
                self._record_presets(db, self._seen_presets(None if new else db))
            yield db

    def _record_presets(self, db, seen):
        pending = tuple(self._pending_presets(seen))
        if not pending:
            return
        db.execute("CREATE TABLE IF NOT EXISTS preset_history (name TEXT PRIMARY KEY)")
        existing = {name for (name,) in db.execute("SELECT name FROM skills")}
        for skill in pending:
            if skill.name not in existing:
                self._insert(db, skill)
        db.executemany("INSERT OR IGNORE INTO preset_history VALUES (?)",
                       ((name,) for name in seen.union(skill.name for skill in pending)))

    @staticmethod
    def _insert(db, skill):
        db.execute("INSERT INTO skills VALUES (?, ?, ?, ?)", (skill.name, skill.description, skill.body, json.dumps(skill.match)))
        db.executemany("INSERT INTO assets VALUES (?, ?, ?, ?)",
                       ((skill.name, asset.name, asset.mime, asset.data) for asset in skill.assets))

    def list(self, scope=None):
        items = {}
        for source in (scope,) if scope else ("global", "workspace"):
            with self._read(source) as db:
                if source == "global":
                    for skill in self._pending_presets(self._seen_presets(db)):
                        items[skill.name] = (skill.name, skill.description, skill.match, source)
                if db is None:
                    continue
                for name, description, phrases in db.execute("SELECT name, description, phrases FROM skills"):
                    items[name] = (name, description, tuple(json.loads(phrases)), source)
        return sorted(items.values())

    def get(self, name, scope=None):
        if scope is None and ":" in name:
            scope, name = name.split(":", 1)
        if scope is not None and scope not in SCOPES:
            raise ValueError("Skill 范围须为 workspace 或 global。")
        for source in (scope,) if scope else SCOPES:
            with self._read(source) as db:
                if db is not None:
                    row = db.execute("SELECT description, body, phrases FROM skills WHERE name=?", (name,)).fetchone()
                    if row:
                        assets = tuple(Asset(*asset) for asset in db.execute(
                            "SELECT name, mime, data FROM assets WHERE skill=? ORDER BY name", (name,)))
                        return Skill(name, row[0], row[1], tuple(json.loads(row[2])), assets, source)
                if source == "global":
                    for skill in self._pending_presets(self._seen_presets(db)):
                        if skill.name == name:
                            return skill
        raise SkillEntryNotFound(f"找不到 Skill：{name}")

    def add(self, skill, scope):
        validate_skill(skill)
        with self._write(scope) as db:
            if db.execute("SELECT 1 FROM skills WHERE name=?", (skill.name,)).fetchone():
                raise SkillAlreadyExists(f"{scope} 已有同名 Skill：{skill.name}")
            self._insert(db, skill)

    def edit(self, skill, scope):
        validate_skill(skill)
        with self._write(scope) as db:
            cursor = db.execute("UPDATE skills SET description=?, body=?, phrases=? WHERE name=?",
                                (skill.description, skill.body, json.dumps(skill.match), skill.name))
            if not cursor.rowcount:
                raise SkillEntryNotFound(f"找不到 Skill：{skill.name}")

    def delete(self, name, scope):
        with self._write(scope) as db:
            if not db.execute("DELETE FROM skills WHERE name=?", (name,)).rowcount:
                raise SkillEntryNotFound(f"找不到 Skill：{name}")

    def put_asset(self, name, asset, scope):
        self.put_assets(name, [asset], scope)

    def put_assets(self, name, assets, scope):
        check_asset_budget(assets)
        if len({asset.name.casefold() for asset in assets}) != len(assets):
            raise ValueError("Skill 附件名称重复。")
        with self._write(scope) as db:
            if not db.execute("SELECT 1 FROM skills WHERE name=?", (name,)).fetchone():
                raise SkillEntryNotFound(f"找不到 Skill：{name}")
            db.executemany("INSERT OR REPLACE INTO assets VALUES (?, ?, ?, ?)",
                           ((name, asset.name, asset.mime, asset.data) for asset in assets))
            count, size = db.execute("SELECT COUNT(*), SUM(length(data)) FROM assets WHERE skill=?", (name,)).fetchone()
            if count > MAX_ASSETS or size > MAX_MEDIA_BYTES:
                raise ValueError("每个 Skill 最多 8 个附件，合计最多 16 MiB。")

    def remove_asset(self, name, asset_name, scope):
        with self._write(scope) as db:
            if not db.execute("DELETE FROM assets WHERE skill=? AND name=?", (name, asset_name)).rowcount:
                raise SkillEntryNotFound(f"找不到附件：{name}/{asset_name}")

    def match(self, prompt):
        prompt = " ".join(prompt.casefold().split())
        matches = []
        for name, _, phrases, scope in self.list():
            for phrase in (name, *phrases):
                normalized = " ".join(phrase.casefold().split())
                pattern = re.escape(normalized)
                if normalized.isascii():
                    pattern = r"(?<![a-z0-9-])" + pattern + r"(?![a-z0-9-])"
                if normalized and re.search(pattern, prompt):
                    matches.append((name, scope))
                    break
        return matches
