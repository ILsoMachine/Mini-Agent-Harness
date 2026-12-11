"""Terminal entry points for Agent Skill directories."""

import argparse
import shlex
import sqlite3

from .skill_media import read_asset
from .skills import SCOPES, Skill, SkillLibrary, asset_metadata, import_skill, read_markdown, skill_from_markdown


OPERATIONS = ("list", "show", "create", "import", "edit", "delete", "attach", "detach")
WRITES = set(OPERATIONS) - {"list", "show"}


class SkillParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def skill_parser(*, standalone=False):
    parser = SkillParser(prog="miniagent skills" if standalone else "/skills", add_help=standalone,
                         description="管理工作区和全局 Skill 库。")
    if standalone:
        parser.add_argument("-C", "--workspace", default=".")
    parser.add_argument("--scope", choices=SCOPES)
    commands = parser.add_subparsers(dest="operation", metavar="{" + ",".join(OPERATIONS) + "}")
    for operation in OPERATIONS:
        command = commands.add_parser(operation, add_help=standalone)
        if standalone:
            command.add_argument("-C", "--workspace", default=argparse.SUPPRESS)
        command.add_argument("--scope", choices=SCOPES, default=argparse.SUPPRESS)
        if operation in {"show", "create", "edit", "delete", "attach", "detach"}:
            command.add_argument("name")
        if operation == "create":
            command.add_argument("description")
            command.add_argument("--match", action="append", default=[])
        if operation in {"create", "edit", "import", "attach"}:
            command.add_argument("file")
        if operation == "detach":
            command.add_argument("asset")
        if operation in {"delete", "detach"}:
            command.add_argument("--yes", action="store_true", help="确认删除")
    return parser


def split_command(argument):
    lexer = shlex.shlex(argument, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return list(lexer)


def manage(library, args, output, *, read_only=False, confirm=None):
    operation = args.operation or "list"
    scope = args.scope or "workspace"
    if operation in WRITES and read_only:
        raise ValueError("当前为 read-only 模式，Skill 库仅可查询。")
    if operation == "list":
        rows = library.list(args.scope)
        output("\n".join(f"{source}:{name}  {description}" for name, description, _, source in rows) or "没有 Skill。")
        return
    if operation == "show":
        skill = library.get(args.name, args.scope, load_assets=False)
        assets = "\n".join(f"  {item['name']} ({item['mime']}, {item['size']} B)"
                           for item in asset_metadata(skill.directory)) or "  无"
        output(f"{skill.scope}:{skill.name}\n{skill.description}\n匹配短语：{'、'.join(skill.match) or '无'}"
               f"\n附件\n{assets}\n\n{skill.body}")
        return
    if operation in {"delete", "detach"} and not args.yes:
        target = f"{scope}:{args.name}" + (f"/{args.asset}" if operation == "detach" else "")
        if confirm is None:
            raise ValueError(f"请确认删除 {target} 并添加 --yes。")
        if not confirm(target):
            return
    if operation == "import":
        skill = import_skill(library.workspace / args.file)
        library.add(skill, scope)
        output(f"已导入 {scope}:{skill.name}")
        return
    if operation == "create":
        library.add(Skill(args.name, args.description, read_markdown(library.workspace / args.file), tuple(args.match)), scope)
    elif operation == "edit":
        skill = skill_from_markdown(library.workspace / args.file)
        if skill.name != args.name:
            raise ValueError("编辑文件里的 name 必须与当前 Skill 名称一致。")
        library.edit(skill, scope)
    elif operation == "delete":
        library.delete(args.name, scope)
    elif operation == "attach":
        library.put_asset(args.name, read_asset(library.workspace / args.file), scope)
    elif operation == "detach":
        library.remove_asset(args.name, args.asset, scope)
    output(f"已更新 {scope}:{args.name}")


def standalone_main(arguments, output, error):
    try:
        args = skill_parser(standalone=True).parse_args(arguments)
        library = SkillLibrary(args.workspace)
        if not library.workspace.is_dir():
            raise ValueError("工作区必须是已存在的目录。")
        manage(library, args, output)
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        error(str(exc))
        return 1
