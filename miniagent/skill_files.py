"""Read and write the portable Agent Skills file format."""

from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path, PurePosixPath
import re

from .skill_media import Asset, FORMATS, MAX_TEXT_ASSET, check_asset_budget, read_asset


NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
MAX_BODY = 64_000
MAX_HEADER = 16_384
SCOPES = ("workspace", "global")


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    match: tuple[str, ...] = ()
    assets: tuple[Asset, ...] = ()
    scope: str = "workspace"
    directory: Path | None = None
    front: dict | None = None


def validate_skill(skill, *, metadata_only=False):
    if not isinstance(skill.name, str) or len(skill.name) > 64 or not re.fullmatch(NAME, skill.name):
        raise ValueError("Skill 名称须为 1–64 个小写字母、数字或分段连字符。")
    if not isinstance(skill.description, str) or not skill.description.strip() or len(skill.description) > 1024:
        raise ValueError("Skill 描述须为 1–1024 个字符。")
    if not metadata_only and (not skill.body.strip() or len(skill.body.encode("utf-8")) > MAX_BODY):
        raise ValueError("Skill 正文须为非空 UTF-8 文本，最多 64 KB。")
    if len(skill.match) > 32 or any(not item.strip() or len(item) > 100 for item in skill.match):
        raise ValueError("最多配置 32 条匹配短语，每条最多 100 字符。")
    check_asset_budget(skill.assets)
    if len({asset.name.casefold() for asset in skill.assets}) != len(skill.assets):
        raise ValueError("Skill 附件名称重复。")
    return skill


def _front_matter(stream):
    from ruamel.yaml import YAML, YAMLError

    if stream.readline(MAX_HEADER + 1).decode("utf-8-sig").strip() != "---":
        raise ValueError("SKILL.md 缺少 YAML front matter。")
    block = bytearray()
    while len(block) <= MAX_HEADER:
        line = stream.readline(MAX_HEADER - len(block) + 1)
        if not line:
            break
        if line.rstrip(b" \t\r\n") == b"---":
            try:
                header = YAML(typ="safe", pure=True).load(block.decode("utf-8"))
            except (YAMLError, RecursionError) as exc:
                raise ValueError("SKILL.md 的 YAML 格式无效。") from exc
            if not isinstance(header, dict):
                raise ValueError("SKILL.md 需要包含 name 和 description。")
            return header
        block.extend(line)
    raise ValueError("SKILL.md 的 YAML front matter 不完整或过大。")


def _read_skill(stream, *, metadata_only=False):
    header = _front_matter(stream)
    metadata = header.get("metadata", {})
    match = metadata.get("miniagent-match", header.get("match", "")) if isinstance(metadata, dict) else ""
    if not isinstance(match, str):
        raise ValueError("匹配短语须为以 | 分隔的字符串。")
    body = ""
    if not metadata_only:
        data = stream.read(MAX_BODY + 1)
        if len(data) > MAX_BODY:
            raise ValueError("Skill 正文最多 64 KB。")
        body = data.decode("utf-8").replace("\r\n", "\n")
    skill = Skill(header.get("name"), header.get("description"), body,
                  tuple(part.strip() for part in match.split("|") if part.strip()), front=header)
    return validate_skill(skill, metadata_only=metadata_only)


def read_markdown(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_BODY + 1)
    if len(data) > MAX_BODY:
        raise ValueError("Skill Markdown 文件过大。")
    return data.decode("utf-8-sig").replace("\r\n", "\n")


def skill_from_markdown(path, *, metadata_only=False):
    path = Path(path)
    if path.is_dir():
        path = resource_path(path, "SKILL.md")
    with path.open("rb") as stream:
        return _read_skill(stream, metadata_only=metadata_only)


def parse_skill_markdown(text):
    return _read_skill(BytesIO(text.encode("utf-8")))


def render_skill(skill, previous=None):
    from ruamel.yaml import YAML

    header = dict(previous or {})
    header.update(skill.front or {})
    header.update(name=skill.name, description=skill.description)
    metadata = dict(header.get("metadata", {})) if isinstance(header.get("metadata"), dict) else {}
    header.pop("match", None)
    if skill.match:
        metadata["miniagent-match"] = " | ".join(skill.match)
    else:
        metadata.pop("miniagent-match", None)
    if metadata:
        header["metadata"] = metadata
    else:
        header.pop("metadata", None)
    output = StringIO()
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
    yaml.allow_unicode = True
    yaml.dump(header, output)
    return f"---\n{output.getvalue()}---\n{skill.body}"


def resource_path(directory, relative):
    parts = relative.split("/")
    if ("\\" in relative or ":" in relative or any(not part or part.startswith(".") for part in parts)
            or any(ord(char) < 32 or ord(char) == 127 for char in relative)):
        raise ValueError("资源路径须相对于 Skill 目录。")
    root = directory.resolve()
    path = root.joinpath(*parts).resolve()
    if not path.is_relative_to(root):
        raise ValueError("资源路径不能越过 Skill 目录。")
    return path


def read_resource(directory, relative):
    path = resource_path(directory, relative)
    if not path.is_file():
        raise FileNotFoundError(f"找不到 Skill 资源：{relative}")
    mime = FORMATS.get(path.suffix.lower(), "text/plain")
    if not mime.startswith("text/"):
        return read_asset(path)
    with path.open("rb") as stream:
        data = stream.read(MAX_TEXT_ASSET + 1)
    if len(data) > MAX_TEXT_ASSET:
        raise ValueError("单个文本资源最多 32 KB。")
    data.decode("utf-8-sig")
    return Asset(PurePosixPath(relative).name, mime, data)
