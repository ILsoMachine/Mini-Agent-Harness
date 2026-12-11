"""Discover and manage Agent Skill directories for the CLI and Web app."""

from contextlib import closing, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

from . import config
from .locks import acquire_lock
from .skill_files import (MAX_BODY, MAX_HEADER, NAME, SCOPES, Skill, parse_skill_markdown, read_markdown,
                          render_skill, resource_path, skill_from_markdown, validate_skill)
from .skill_media import Asset, FORMATS, MAX_ASSETS, MAX_MEDIA_BYTES, check_asset_budget, read_asset


BUNDLED = Path(__file__).with_name("bundled_skills")
LEGACY_PRESETS = frozenset({"screenshot-review", "audio-transcript", "video-review", "walkthrough-review"})
WORD = re.compile(r"[a-z0-9]{4,}|[\u3400-\u9fff]+")
GENERIC_WORDS = {"with", "from", "that", "this", "when", "need", "needs", "into", "using", "help", "want"}


class SkillEntryNotFound(ValueError):
    """A Skill or an attachment is missing from the requested scope."""


class SkillAlreadyExists(ValueError):
    """A Skill name is already in use in the requested scope."""


def user_skill_directory():
    return Path.home() / ".agents" / "skills"


def import_skill(path):
    path = Path(path).resolve()
    if path.is_dir() or path.name == "SKILL.md":
        directory = path if path.is_dir() else path.parent
        return replace(skill_from_markdown(directory), directory=directory)
    return skill_from_markdown(path)


def _files(directory):
    for parent, folders, names in os.walk(directory.resolve(), followlinks=False):
        folders[:] = sorted(name for name in folders if not name.startswith(".") and name != "__pycache__")
        for name in sorted(names):
            if not name.startswith("."):
                yield Path(parent) / name


def list_resources(directory, *, limit=80):
    resources = []
    for path in _files(directory):
        if path.name == "SKILL.md" or not path.is_file():
            continue
        relative = path.relative_to(directory.resolve()).as_posix()
        try:
            resource_path(directory, relative)
        except ValueError:
            continue
        resources.append(relative)
        if len(resources) >= limit:
            break
    return resources


def _asset_name(relative):
    return relative.removeprefix("assets/")


def _asset_relative(name):
    return name if name.startswith("references/") else "assets/" + name


def _asset_files(directory):
    for relative in _resource_files(directory):
        path = resource_path(directory, relative)
        mime = FORMATS.get(path.suffix.lower())
        if mime and (relative.startswith("assets/") or
                     (relative.startswith("references/") and not mime.startswith("text/"))):
            yield _asset_name(relative), path


def asset_metadata(directory):
    return [{"name": name, "mime": FORMATS[path.suffix.lower()], "size": path.stat().st_size}
            for name, path in _asset_files(directory)]


def _resource_files(directory):
    for path in _files(directory):
        if path.is_file() and not path.is_symlink():
            yield path.relative_to(directory.resolve()).as_posix()


def _metadata(directory):
    skill = skill_from_markdown(directory, metadata_only=True)
    if skill.name != directory.name:
        raise ValueError(f"Skill 名称 {skill.name} 必须与目录名 {directory.name} 一致。")
    return skill


def _scan(directory):
    if not directory.is_dir():
        return
    for item in sorted(directory.iterdir()):
        if re.fullmatch(NAME, item.name) and item.is_dir():
            try:
                yield item.name, item, _metadata(item)
            except (OSError, ValueError):
                continue


def _description_terms(text):
    for word in WORD.findall(text.casefold()):
        if word in GENERIC_WORDS:
            continue
        if word.isascii():
            yield word
        else:
            yield from (word[index:index + 4] for index in range(len(word) - 3))


class SkillLibrary:
    def __init__(self, workspace, global_directory=None):
        self.workspace = Path(workspace).resolve()
        self.directories = {
            "workspace": self.workspace / ".agents" / "skills",
            "global": Path(global_directory or user_skill_directory()).expanduser().absolute(),
        }

    def _legacy_path(self, scope):
        return (self.workspace / ".miniagent" if scope == "workspace" else config.user_directory()) / "skills.sqlite3"

    def _marker(self, name):
        return self.directories["global"] / ".miniagent-disabled" / name

    @contextmanager
    def _write(self, scope):
        root = self.directories[scope]
        if root.resolve() != root:
            raise ValueError("不能通过符号链接修改 Skill 库。")
        with acquire_lock(root, "skills.lock"):
            self._migrate(scope, locked=True)
            yield root

    def _migrate(self, scope, *, locked=False):
        root = self.directories[scope]
        marker = root / ".miniagent-migrated"
        previous = self._legacy_path(scope)
        if marker.is_file() or not previous.is_file():
            return
        if not locked:
            with self._write(scope):
                return
        if previous.is_symlink():
            raise ValueError("旧 Skill 数据库不能是符号链接。")
        with closing(sqlite3.connect(previous.absolute().as_uri() + "?mode=ro", uri=True)) as db, db:
            db.execute("BEGIN")
            tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "skills" in tables:
                seen = set(LEGACY_PRESETS)
                if "preset_history" in tables:
                    seen = {name for (name,) in db.execute("SELECT name FROM preset_history")}
                existing = set()
                for name, description, body, phrases in db.execute("SELECT name, description, body, phrases FROM skills"):
                    skill = validate_skill(Skill(name, description, body, tuple(json.loads(phrases))))
                    target = root / skill.name
                    existing.add(name)
                    if not target.exists() and not target.is_symlink():
                        assets = tuple(Asset(*row) for row in db.execute(
                            "SELECT name, mime, data FROM assets WHERE skill=? ORDER BY name", (name,)))
                        self._install(target, replace(skill, assets=assets))
                if scope == "global":
                    for name in seen - existing:
                        if re.fullmatch(NAME, name) and (BUNDLED / name).is_dir():
                            config.write_private(self._marker(name), "")
        config.write_private(marker, "")

    def _catalog(self, scope):
        self._migrate(scope)
        rows = {name: (directory, info) for name, directory, info in _scan(self.directories[scope])}
        if scope == "global":
            for name, directory, info in _scan(BUNDLED):
                if not self._marker(name).is_file():
                    rows.setdefault(name, (directory, info))
        return rows

    def list(self, scope=None):
        items = {}
        for source in (scope,) if scope else ("global", "workspace"):
            for name, (_, skill) in self._catalog(source).items():
                items[name] = (name, skill.description, skill.match, source)
        return sorted(items.values())

    def _locate(self, name, scope=None):
        if scope is None and ":" in name:
            scope, name = name.split(":", 1)
        if not re.fullmatch(NAME, name):
            raise ValueError("Skill 名称无效。")
        if scope is not None and scope not in SCOPES:
            raise ValueError("Skill 范围须为 workspace 或 global。")
        for source in (scope,) if scope else SCOPES:
            self._migrate(source)
            folder = self.directories[source] / name
            if folder.is_dir() and (folder / "SKILL.md").is_file():
                _metadata(folder)
                return folder, source
            if source == "global" and (BUNDLED / name / "SKILL.md").is_file() and not self._marker(name).is_file():
                return BUNDLED / name, source
        raise SkillEntryNotFound(f"找不到 Skill：{name}")

    def directory(self, name, scope=None):
        return self._locate(name, scope)[0]

    def get(self, name, scope=None, *, load_assets=True):
        directory, source = self._locate(name, scope)
        skill = skill_from_markdown(directory)
        assets = []
        if load_assets:
            for name, path in _asset_files(directory):
                assets.append(replace(read_asset(path), name=name))
                check_asset_budget(assets)
        return replace(skill, assets=tuple(assets), directory=directory, scope=source)

    def get_asset(self, name, asset_name, scope):
        directory = self.directory(name, scope)
        for name, path in _asset_files(directory):
            if name == asset_name:
                return read_asset(path)
        raise SkillEntryNotFound(f"找不到附件：{asset_name}")

    @staticmethod
    def _store_assets(directory, assets):
        with tempfile.TemporaryDirectory(prefix=".assets-", dir=directory) as pending:
            staged, applied = [], []
            for index, asset in enumerate(assets):
                relative = _asset_relative(asset.name)
                path = resource_path(directory, relative)
                if directory / relative != path or (path.exists() and not path.is_file()):
                    raise ValueError("Skill 附件必须是普通文件，且不能通过符号链接修改。")
                path.parent.mkdir(parents=True, exist_ok=True)
                replacement = Path(pending) / str(index)
                replacement.write_bytes(asset.data)
                backup = None
                if path.exists():
                    backup = replacement.with_suffix(".old")
                    shutil.copy2(path, backup)
                staged.append((replacement, path, backup))
            try:
                for replacement, path, backup in staged:
                    os.replace(replacement, path)
                    applied.append((path, backup))
            except OSError:
                for path, backup in reversed(applied):
                    if backup is None:
                        path.unlink()
                    else:
                        os.replace(backup, path)
                raise

    def _install(self, destination, skill):
        validate_skill(skill)
        with tempfile.TemporaryDirectory(prefix=".skill-", dir=destination.parent) as pending:
            staged = Path(pending) / skill.name
            staged.mkdir()
            if skill.directory is not None:
                for path in _files(skill.directory):
                    relative = path.relative_to(skill.directory.resolve())
                    if path.is_symlink():
                        raise ValueError(f"导入目录包含符号链接：{relative}")
                    target = staged / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
            else:
                config.write_private(staged / "SKILL.md", render_skill(skill))
            self._store_assets(staged, skill.assets)
            staged.rename(destination)

    def _editable(self, name, scope, root):
        source, _ = self._locate(name, scope)
        target = root / name
        if source == BUNDLED / name:
            self._install(target, self.get(name, scope, load_assets=False))
        if target.resolve() != target:
            raise ValueError("不能通过符号链接修改 Skill。")
        return target

    def add(self, skill, scope):
        validate_skill(skill)
        with self._write(scope) as root:
            target = root / skill.name
            if target.exists() or target.is_symlink() or skill.name in self._catalog(scope):
                raise SkillAlreadyExists(f"{scope} 已有同名 Skill：{skill.name}")
            self._install(target, skill)

    def edit(self, skill, scope):
        validate_skill(skill)
        with self._write(scope) as root:
            directory = self._editable(skill.name, scope, root)
            old = skill_from_markdown(directory)
            config.write_private(directory / "SKILL.md", render_skill(skill, old.front))

    def delete(self, name, scope):
        with self._write(scope) as root:
            source, _ = self._locate(name, scope)
            target = root / name
            if scope == "global" and (BUNDLED / name).is_dir():
                config.write_private(self._marker(name), "")
            if source == target:
                if target.resolve() != target:
                    target.unlink()
                else:
                    with tempfile.TemporaryDirectory(prefix=".removed-", dir=root) as pending:
                        target.rename(Path(pending) / name)

    def put_asset(self, name, asset, scope):
        self.put_assets(name, [asset], scope)

    def put_assets(self, name, assets, scope):
        assets = tuple(assets)
        check_asset_budget(assets)
        if len({asset.name.casefold() for asset in assets}) != len(assets):
            raise ValueError("Skill 附件名称重复。")
        with self._write(scope) as root:
            directory = self._editable(name, scope, root)
            existing = {asset_name.casefold(): (asset_name, path.stat().st_size)
                        for asset_name, path in _asset_files(directory)}
            updated = {**existing, **{asset.name.casefold(): (asset.name, len(asset.data)) for asset in assets}}
            if len(updated) > MAX_ASSETS or sum(size for _, size in updated.values()) > MAX_MEDIA_BYTES:
                raise ValueError("每个 Skill 最多 8 个附件，合计最多 16 MiB。")
            self._store_assets(directory, (replace(asset, name=existing.get(asset.name.casefold(), (asset.name,))[0])
                                           for asset in assets))

    def remove_asset(self, name, asset_name, scope):
        with self._write(scope) as root:
            directory = self._editable(name, scope, root)
            path = resource_path(directory, _asset_relative(asset_name))
            if path != directory / _asset_relative(asset_name) or not path.is_file():
                raise SkillEntryNotFound(f"找不到附件：{name}/{asset_name}")
            path.unlink()

    def match(self, prompt):
        prompt = " ".join(prompt.casefold().split())
        terms = set(_description_terms(prompt))
        matches = []
        for name, description, phrases, scope in self.list():
            for phrase in (name, name.replace("-", " "), *phrases):
                normalized = " ".join(phrase.casefold().split())
                pattern = re.escape(normalized)
                if normalized.isascii():
                    pattern = r"(?<![a-z0-9-])" + pattern + r"(?![a-z0-9-])"
                if normalized and re.search(pattern, prompt):
                    matches.append((name, scope))
                    break
            else:
                if not phrases and len(terms.intersection(_description_terms(description))) >= 2:
                    matches.append((name, scope))
        return matches
