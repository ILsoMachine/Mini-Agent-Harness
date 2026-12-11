"""Local HTTP adapter for the shared MiniAgent Skill library."""

from dataclasses import replace
from pathlib import Path
import re
import sqlite3
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.middleware.trustedhost import TrustedHostMiddleware

from miniagent.skill_media import MAX_ASSETS, MAX_MEDIA_BYTES, asset_from_bytes
from miniagent.skills import (MAX_BODY, MAX_HEADER, Skill, SkillAlreadyExists, SkillEntryNotFound, SkillLibrary,
                              asset_metadata, parse_skill_markdown)


Scope = Literal["workspace", "global"]
STATIC = Path(__file__).with_name("static")
MAX_IMPORT = MAX_BODY + MAX_HEADER + 1024
MAX_REQUEST = MAX_MEDIA_BYTES + MAX_IMPORT + 128_000


class LocalRequestPolicy:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        if scope["method"] in {"POST", "PUT", "DELETE"} and headers.get(b"x-miniagent-web") != b"1":
            await JSONResponse({"detail": "需要从本地 Skill 管理页发起更改。"}, status_code=403)(scope, receive, send)
            return
        length = headers.get(b"content-length", b"")
        if length.isdigit() and (len(length) > 18 or int(length) > MAX_REQUEST):
            await JSONResponse({"detail": "上传内容超过大小限制。"}, status_code=413)(scope, receive, send)
            return
        received = 0

        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_REQUEST:
                raise HTTPException(413, "上传内容超过大小限制。")
            return message

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] += [
                    (b"x-content-type-options", b"nosniff"),
                    (b"content-security-policy", b"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
                ]
                if scope["path"].startswith("/api/"):
                    message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        await self.app(scope, bounded_receive, send_with_headers)


class SkillFields(BaseModel):
    description: str = Field(max_length=1024)
    body: str = Field(max_length=MAX_BODY)
    match: list[str] = Field(default_factory=list, max_length=32)


class NewSkill(SkillFields):
    name: str = Field(max_length=64)


def details(skill):
    assets = asset_metadata(skill.directory) if skill.directory is not None else [
        {"name": item.name, "mime": item.mime, "size": len(item.data)} for item in skill.assets
    ]
    return {"name": skill.name, "description": skill.description, "body": skill.body, "match": skill.match,
            "scope": skill.scope, "assets": assets}


def filename(upload):
    name = upload.filename if isinstance(upload, UploadFile) else None
    if not name or len(name) > 255 or re.search(r"[\\/\x00-\x1f\x7f]", name):
        raise ValueError("需要有效的上传文件名。")
    return name


async def uploaded_assets(uploads):
    if len(uploads) > MAX_ASSETS:
        raise ValueError("每个 Skill 最多 8 个附件。")
    assets = []
    total = 0
    for upload in uploads:
        name = filename(upload)
        data = await upload.read(MAX_MEDIA_BYTES - total + 1)
        total += len(data)
        if total > MAX_MEDIA_BYTES:
            raise ValueError("附件合计最多 16 MiB。")
        assets.append(asset_from_bytes(name, data))
    return tuple(assets)


def asset_response(asset, requested_range):
    mime = "text/plain; charset=utf-8" if asset.mime.startswith("text/") else asset.mime
    headers = {"Accept-Ranges": "bytes"}
    size = len(asset.data)
    if not requested_range:
        return Response(asset.data, media_type=mime, headers=headers)
    match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", requested_range)
    if match and (match[1] or match[2]):
        if match[1]:
            start = int(match[1])
            end = min(int(match[2]), size - 1) if match[2] else size - 1
        else:
            start, end = max(0, size - int(match[2])), size - 1
        if start <= end:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            return Response(asset.data[start:end + 1], status_code=206, media_type=mime, headers=headers)
    headers["Content-Range"] = f"bytes */{size}"
    return Response(status_code=416, headers=headers)


def create_app(workspace, global_directory=None):
    library = SkillLibrary(workspace, global_directory)
    app = FastAPI(title="MiniAgent Skill 库", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LocalRequestPolicy)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(ValueError)
    async def invalid_value(request, error):
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(SkillEntryNotFound)
    async def not_found(request, error):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(SkillAlreadyExists)
    async def duplicate(request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(OSError)
    @app.exception_handler(sqlite3.Error)
    async def storage_error(request, error):
        return JSONResponse({"detail": "Skill 库访问失败，请检查工作区和用户目录的权限。"}, status_code=503)

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/library")
    def catalog():
        rows = [row for scope in ("workspace", "global") for row in library.list(scope)]
        return {"workspace": str(library.workspace), "skills": [
            {"name": name, "description": description, "match": phrases, "scope": scope}
            for name, description, phrases, scope in rows
        ]}

    @app.get("/api/skills/{scope}/{name}")
    def get_skill(scope: Scope, name: str):
        return details(library.get(name, scope, load_assets=False))

    @app.post("/api/skills/{scope}", status_code=201)
    def add_skill(scope: Scope, fields: NewSkill):
        skill = Skill(fields.name, fields.description, fields.body, tuple(fields.match), scope=scope)
        library.add(skill, scope)
        return details(skill)

    @app.post("/api/import/{scope}", status_code=201)
    async def import_skill(scope: Scope, request: Request):
        async with request.form(max_files=MAX_ASSETS + 1, max_fields=0) as form:
            markdown = form.getlist("markdown")
            if len(markdown) != 1 or not filename(markdown[0]).lower().endswith(".md"):
                raise ValueError("请选择一个 SKILL.md 文件。")
            data = await markdown[0].read(MAX_IMPORT + 1)
            if len(data) > MAX_IMPORT:
                raise ValueError("Skill Markdown 文件过大。")
            parsed = parse_skill_markdown(data.decode("utf-8-sig"))
            assets = await uploaded_assets(form.getlist("assets"))
            skill = replace(parsed, scope=scope, assets=assets)
            await run_in_threadpool(library.add, skill, scope)
        return details(skill)

    @app.put("/api/skills/{scope}/{name}")
    def update_skill(scope: Scope, name: str, fields: SkillFields):
        library.edit(Skill(name, fields.description, fields.body, tuple(fields.match)), scope)
        return details(library.get(name, scope, load_assets=False))

    @app.delete("/api/skills/{scope}/{name}", status_code=204)
    def delete_skill(scope: Scope, name: str):
        library.delete(name, scope)
        return Response(status_code=204)

    @app.get("/api/skills/{scope}/{name}/asset")
    def get_asset(scope: Scope, name: str, asset: str, request: Request):
        return asset_response(library.get_asset(name, asset, scope), request.headers.get("range"))

    @app.post("/api/skills/{scope}/{name}/asset")
    async def add_assets(scope: Scope, name: str, request: Request):
        async with request.form(max_files=MAX_ASSETS, max_fields=0) as form:
            assets = await uploaded_assets(form.getlist("assets"))
            if not assets:
                raise ValueError("请选择要添加的附件。")
            await run_in_threadpool(library.put_assets, name, assets, scope)
        return details(await run_in_threadpool(library.get, name, scope, load_assets=False))

    @app.delete("/api/skills/{scope}/{name}/asset", status_code=204)
    def delete_asset(scope: Scope, name: str, asset: str):
        library.remove_asset(name, asset, scope)
        return Response(status_code=204)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
