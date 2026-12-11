"""Resolve Skills and attachments for an individual Agent task."""

from pathlib import Path
import re
import sqlite3

from .skill_media import MAX_ASSETS, check_asset_budget, read_asset
from .skills import NAME


EXPLICIT = re.compile(r"^\s*\$((?:(?:workspace|global):)?" + NAME + r")(?=\s|$)")


def prepare_task(library, prompt, skill_name=None, paths=(), *, auto=True, notice=None):
    explicit = EXPLICIT.match(prompt)
    if explicit:
        if skill_name and skill_name != explicit[1]:
            raise ValueError("同一任务指定了两个不同的 Skill。")
        skill_name = explicit[1]
        prompt = prompt[explicit.end():].lstrip()
    if not skill_name and auto:
        try:
            matches = library.match(prompt)
        except (OSError, sqlite3.Error, ValueError) as error:
            matches = []
            if notice:
                notice(f"跳过 Skill 自动匹配：{error}")
        if len(matches) == 1:
            name, scope = matches[0]
            skill_name = f"{scope}:{name}"
        elif matches and notice:
            notice("匹配到多个 Skill，请用 $名称 显式选择：" + "、".join(name for name, _ in matches))
    skill = library.get(skill_name) if skill_name else None
    if not prompt and skill is None:
        raise ValueError("请输入任务或选择 Skill。")

    library_assets = skill.assets if skill else ()
    if len(paths) + len(library_assets) > MAX_ASSETS:
        raise ValueError("每个任务最多 8 个附件。")
    task_assets = []
    for path in paths:
        task_assets.append(read_asset(library.workspace / Path(path).expanduser()))
        check_asset_budget([*task_assets, *library_assets])
    assets = [("任务附件", asset) for asset in task_assets]
    details = []
    if skill:
        details.append(f"[所选 Skill {skill.scope}:{skill.name}]\n{skill.body}\n[Skill 正文结束]")
        assets.extend(("Skill 自带资源", asset) for asset in skill.assets)
        if notice:
            notice(f"使用 Skill：{skill.scope}:{skill.name}")
    media = []
    for source, asset in assets:
        if notice:
            notice(f"{source}：{asset.name} ({asset.mime})")
        if asset.mime.startswith("text/"):
            details.append(f"[{source} {asset.name}]\n{asset.data.decode('utf-8-sig')}\n[文本资源结束]")
        else:
            media.append((f"{source}：{asset.name}", asset))
    return prompt or "请按所选 Skill 处理本轮输入。", "\n\n".join(details), tuple(media)
