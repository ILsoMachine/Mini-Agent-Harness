"""Bounded skill assets and model input parts."""

import base64
from dataclasses import dataclass
from pathlib import Path


MAX_MEDIA_BYTES = 16 * 1024 * 1024
MAX_ASSETS = 8
MAX_TEXT_ASSET = 32_000
FORMATS = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".mp4": "video/mp4", ".webm": "video/webm",
    ".txt": "text/plain", ".md": "text/markdown",
}


@dataclass(frozen=True)
class Asset:
    name: str
    mime: str
    data: bytes


def read_asset(path):
    path = Path(path)
    mime = FORMATS.get(path.suffix.lower())
    if mime is None:
        raise ValueError(f"不支持的附件格式：{path.name}")
    if not path.is_file():
        raise ValueError(f"附件必须是普通文件：{path.name}")
    limit = MAX_TEXT_ASSET if mime.startswith("text/") else MAX_MEDIA_BYTES
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    return asset_from_bytes(path.name, data)


def asset_from_bytes(name, data):
    mime = FORMATS.get(Path(name).suffix.lower())
    if mime is None:
        raise ValueError(f"不支持的附件格式：{name}")
    limit = MAX_TEXT_ASSET if mime.startswith("text/") else MAX_MEDIA_BYTES
    if not data or len(data) > limit:
        raise ValueError(f"附件为空或超过 {limit} 字节：{name}")
    if mime.startswith("text/"):
        data.decode("utf-8-sig")
    else:
        header = data[:16]
        valid = {
            "image/png": header.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/jpeg": header.startswith(b"\xff\xd8\xff"),
            "image/webp": header.startswith(b"RIFF") and header[8:12] == b"WEBP",
            "audio/wav": header.startswith(b"RIFF") and header[8:12] == b"WAVE",
            "audio/mpeg": header.startswith(b"ID3") or (len(header) > 1 and header[0] == 255 and header[1] & 224 == 224),
            "video/mp4": header[4:8] == b"ftyp",
            "video/webm": header.startswith(b"\x1a\x45\xdf\xa3"),
        }
        if not valid[mime]:
            raise ValueError(f"附件内容与扩展名不符：{name}")
    return Asset(name, mime, data)


def check_asset_budget(assets):
    if len(assets) > MAX_ASSETS or sum(len(asset.data) for asset in assets) > MAX_MEDIA_BYTES:
        raise ValueError("每个 Skill 或任务最多 8 个附件，合计最多 16 MiB。")


def media_part(mime, data):
    encoded = base64.b64encode(data).decode("ascii")
    kind, subtype = mime.split("/", 1)
    if kind == "audio":
        return {"type": "input_audio", "input_audio": {"data": encoded, "format": "mp3" if subtype == "mpeg" else subtype}}
    field = f"{kind}_url"
    return {"type": field, field: {"url": f"data:{mime};base64,{encoded}"}}
