import base64
import io
import json
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from miniagent.api import APIError, ChatClient
from miniagent.cli import main
from miniagent.sessions import Session
from miniagent.skills import Skill, SkillLibrary, import_skill
from miniagent.skill_turn import prepare_task
from miniagent.tools import ToolRegistry
from tests.test_cli import completion


class SkillTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.first, self.second, self.profile = (self.root / name for name in ("one", "two", "profile"))
        self.first.mkdir()
        self.second.mkdir()
        self.first_library = SkillLibrary(self.first, self.profile)
        self.second_library = SkillLibrary(self.second, self.profile)
        patcher = patch("miniagent.config.user_directory", return_value=self.profile)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch("miniagent.skills.user_skill_directory", return_value=self.profile)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_read_only_walkthrough_outside_workspace_accepts_both_path_forms(self):
        tools = ToolRegistry(self.first, None, None, str, lambda: "read-only")
        _, context, _, ref = prepare_task(self.first_library, "演示素材评审")
        self.assertEqual(ref, "global:walkthrough-review")
        folder = self.first_library.directory(ref)
        self.assertIn(str(folder), context)
        tools.bind_skill(folder)
        listing = tools.execute("list_directory", {"path": str(folder / "assets")})
        self.assertTrue(listing["ok"], listing)
        paths = {item["path"] for item in listing["entries"]}
        for name, mime in (("clip-reference.mp4", "video/mp4"), ("interface-reference.png", "image/png"),
                           ("calibration.wav", "audio/wav")):
            relative = "assets/" + name
            absolute = folder / relative
            self.assertIn(absolute.as_posix(), paths)
            for tool, path in (("read_skill_resource", relative), ("read_skill_resource", str(absolute)),
                               ("read_file", absolute.as_posix())):
                with self.subTest(tool=tool, path=path):
                    result = tools.execute(tool, {"path": path})
                    self.assertTrue(result["ok"], result)
                    self.assertEqual((result["path"], result["mime"]), (relative, mime))
                    self.assertEqual(result["_skill_attachment"].data, absolute.read_bytes())

    def test_external_skill_read_access_is_scoped_to_one_directory_and_turn(self):
        library = SkillLibrary(self.first, self.root / "global-skills")
        library.add(Skill("guide", "Read the guide", "Study the examples."), "global")
        folder = library.directory("global:guide")
        notes = folder / "references" / "notes.md"
        notes.parent.mkdir()
        notes.write_text("example", encoding="utf-8")
        tools = ToolRegistry(self.first, None, lambda *_: True, str)
        tools.bind_skill(folder)
        read = tools.execute("read_file", {"path": str(notes)})
        self.assertTrue(read["ok"], read)
        self.assertEqual(Path(read["path"]), notes)
        self.assertEqual(tools.execute("read_skill_resource", {"path": str(notes)})["content"], "example")
        for tool, args in (("find_files", {"pattern": "references/*.md"}),
                           ("search_text", {"query": "example", "include_glob": "references/*.md", "files_only": True})):
            result = tools.execute(tool, {"path": str(folder), **args})
            self.assertEqual([Path(item) for item in result["files"]], [notes])
        for path in (folder.parent / "other" / "SKILL.md", folder / ".." / "other", folder / ".env",
                     folder / "notes.md:stream", self.second / "file.txt"):
            for tool in ("read_file", "read_skill_resource"):
                self.assertEqual(tools.execute(tool, {"path": str(path)})["error_code"], "PATH_DENIED")
        for tool, args in (("create_file", {"path": str(folder / "new"), "content": "no"}),
                           ("replace_text", {"path": str(notes), "old_text": "example", "new_text": "no"}),
                           ("run_command", {"cwd": str(folder), "command": "echo no"})):
            self.assertEqual(tools.execute(tool, args)["error_code"], "PATH_DENIED")
        tools.bind_skill(None)
        self.assertEqual(tools.execute("read_file", {"path": str(notes)})["error_code"], "PATH_DENIED")
        self.assertEqual(tools.execute("read_skill_resource", {"path": str(notes)})["error_code"], "NOT_FOUND")

    def test_external_skill_cannot_follow_link_outside_bound_directory(self):
        folder = self.root / "global-skills" / "demo"
        folder.mkdir(parents=True)
        try:
            (folder / "linked").symlink_to(self.second, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink creation is not available for this user.")
        (self.second / "notes.md").write_text("private", encoding="utf-8")
        tools = ToolRegistry(self.first, None, None, str)
        tools.bind_skill(folder)
        for tool in ("read_file", "read_skill_resource"):
            result = tools.execute(tool, {"path": str(folder / "linked" / "notes.md")})
            self.assertEqual(result["error_code"], "PATH_DENIED")

    def test_workspace_shadow_global_presets_and_deleted_preset_stays_deleted(self):
        self.assertEqual(len(self.first_library.list("global")), 10)
        self.assertFalse(self.profile.exists())
        local = Skill("video-review", "Local description", "Local instructions")
        self.first_library.add(local, "workspace")
        self.assertEqual(self.first_library.get("video-review").body, local.body)
        self.assertEqual(self.second_library.get("video-review").scope, "global")
        self.first_library.edit(Skill("video-review", "Changed global", "Updated"), "global")
        self.assertEqual(self.second_library.get("video-review").body, "Updated")
        self.assertEqual(self.first_library.get("global:video-review").assets[0].mime, "video/mp4")
        self.first_library.delete("video-review", "global")
        with self.assertRaisesRegex(ValueError, "video-review"):
            SkillLibrary(self.second, self.profile).get("video-review")
        self.assertEqual(self.first_library.get("video-review").body, local.body)

    def test_new_presets_show_up_for_legacy_sqlite_without_restoring_or_overwriting_entries(self):
        self.profile.mkdir()
        previous = self.profile / "skills.sqlite3"
        with closing(sqlite3.connect(previous)) as db, db:
            db.execute("CREATE TABLE skills (name TEXT, description TEXT, body TEXT, phrases TEXT)")
            db.execute("CREATE TABLE assets (skill TEXT, name TEXT, mime TEXT, data BLOB)")
            db.executemany("INSERT INTO skills VALUES (?, ?, ?, ?)", [
                ("pdf-review", "Custom PDF workflow", "Keep it", "[]"),
                ("screenshot-review", "Custom description", "Old edits", "[]"),
            ])
            db.execute("INSERT INTO assets VALUES (?, ?, ?, ?)", ("pdf-review", "reference.txt", "text/plain", b"Notes"))
        old_data = previous.read_bytes()

        upgraded = self.second_library
        self.assertIn("voiceover-review", {name for name, _, _, _ in upgraded.list("global")})
        self.assertEqual(upgraded.get("pdf-review").body.strip(), "Keep it")
        self.assertEqual(upgraded.get("screenshot-review").body.strip(), "Old edits")
        with self.assertRaisesRegex(ValueError, "video-review"):
            upgraded.get("video-review")
        self.assertEqual(previous.read_bytes(), old_data)
        self.assertEqual((self.profile / "pdf-review" / "assets" / "reference.txt").read_bytes(), b"Notes")

        self.assertEqual({asset.mime for asset in upgraded.get("voiceover-review").assets}, {"text/plain", "audio/wav"})
        upgraded.delete("voiceover-review", "global")
        refreshed = SkillLibrary(self.first, self.profile)
        for name in ("video-review", "voiceover-review"):
            with self.assertRaisesRegex(ValueError, name):
                refreshed.get(name)
        self.assertEqual(refreshed.get("pdf-review").body.strip(), "Keep it")
        self.assertEqual(refreshed.get("spreadsheet-review").assets[0].name, "spreadsheet-sample.txt")

    def test_new_presets_match_and_attach_reference_media(self):
        expected = {
            "审阅文档草稿": {"text/markdown"}, "检查 PDF 排版": {"image/png"},
            "检查幻灯片": {"image/png"}, "检查表格数据": {"text/plain"},
            "编写图像简报": {"image/png"}, "旁白质检": {"text/plain", "audio/wav"},
        }
        for prompt, formats in expected.items():
            with self.subTest(prompt=prompt):
                matches = self.first_library.match(prompt)
                self.assertEqual(len(matches), 1)
                name, scope = matches[0]
                self.assertEqual({asset.mime for asset in self.first_library.get(name, scope).assets}, formats)

    def test_imports_mixed_assets_and_prepares_explicit_or_automatic_selection(self):
        source = self.first / "package"
        assets = source / "assets"
        assets.mkdir(parents=True)
        (source / "SKILL.md").write_text(
            '---\nname: demo-skill\ndescription: >-\n  Review a recording\n  using examples.\nmatch: check the demo | 检查演示\n---\nUse the attached examples.\n',
            encoding="utf-8")
        for asset in self.first_library.get("walkthrough-review").assets:
            (assets / asset.name).write_bytes(asset.data)
        (assets / "notes.md").write_text("Convenient criteria", encoding="utf-8")
        (source / "scripts").mkdir()
        (source / "scripts" / "review.py").write_text("print('review')\n", encoding="utf-8")
        self.first_library.add(import_skill(source), "global")
        self.assertEqual(self.second_library.get("demo-skill").description, "Review a recording using examples.")
        self.assertTrue((self.profile / "demo-skill" / "scripts" / "review.py").is_file())
        prompt, context, media, reference = prepare_task(self.second_library, "请检查演示。")
        self.assertEqual(prompt, "请检查演示。")
        self.assertEqual(reference, "global:demo-skill")
        self.assertIn("assets/notes.md", context)
        self.assertNotIn("Convenient criteria", context)
        self.assertEqual(media, ())
        self.assertEqual(prepare_task(self.second_library, "检查演示", auto=False), ("检查演示", "", (), None))
        self.assertEqual(prepare_task(self.second_library, "$global:demo-skill Review it.")[0], "Review it.")
        notices = []
        self.assertFalse(prepare_task(self.second_library, "检查演示和截图评审", notice=notices.append)[1])
        self.assertIn("匹配到多个", notices[0])

    def test_standalone_create_attach_replace_and_delete(self):
        body = self.first / "body.md"
        body.write_text("Task instructions", encoding="utf-8")
        text = self.first / "example.txt"
        text.write_text("First", encoding="utf-8")
        logs = io.StringIO()
        with redirect_stdout(logs), redirect_stderr(logs), patch("miniagent.cli.load_api_key", side_effect=AssertionError):
            def admin(*arguments):
                return main(["skills", "-C", str(self.first), *arguments, "--scope", "global"])
            self.assertEqual(admin("create", "custom", "Custom description", body.name), 0)
            self.assertEqual(admin("attach", "custom", text.name), 0)
            text.write_text("Second", encoding="utf-8")
            self.assertEqual(admin("attach", "custom", text.name), 0)
            self.assertEqual(self.second_library.get("custom").assets[0].data, b"Second")
            self.assertEqual(admin("show", "custom"), 0)
            self.assertEqual(admin("detach", "custom", text.name, "--yes"), 0)
            self.assertEqual(admin("delete", "custom"), 1)
            self.assertEqual(admin("delete", "custom", "--yes"), 0)
        self.assertIn("example.txt", logs.getvalue())

    def test_cli_wire_payload_resumes_media_then_does_not_resend_it_on_new_turn(self):
        requests = []
        media_names = ["interface-reference.png", "calibration.wav", "clip-reference.mp4"]
        calls = [{"id": f"read-{index}", "type": "function", "function": {"name": "read_skill_resource",
                  "arguments": json.dumps({"path": f"assets/{name}"})}} for index, name in enumerate(media_names)]
        assets = self.first_library.directory("global:walkthrough-review") / "assets"
        calls[1]["function"]["arguments"] = json.dumps({"path": str(assets / media_names[1])})
        calls[2]["function"] = {"name": "read_file", "arguments": json.dumps({"path": str(assets / media_names[2])})}
        replies = iter([completion(None, calls), APIError("interrupted"), completion("[final_answer]\nDone"),
                        completion("[final_answer]\nDone")])
        asset = self.first_library.get("screenshot-review").assets[0]
        incoming = self.first / "current.png"
        incoming.write_bytes(asset.data)

        def complete(client, messages, tools=None, **kwargs):
            requests.append(client._payload(messages, tools, stream=True))
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

        args = ["-C", str(self.first), "--plain", "--provider", "openai", "--model", "test-media"]
        logs = io.StringIO()
        with redirect_stdout(logs), redirect_stderr(logs), patch("miniagent.cli.load_api_key", return_value="dummy"), \
                patch.object(ChatClient, "complete", complete):
            self.assertEqual(main([*args, "--skill", "walkthrough-review", "--attach", incoming.name, "-p", "Review."]), 1)
            incoming.unlink()
            with patch("sys.stdin", io.StringIO("/continue\nNext independent task.\n/quit\n")):
                self.assertEqual(main([*args, "--resume"]), 0)
        self.assertIn("使用 Skill：global:walkthrough-review", logs.getvalue())
        self.assertIn("任务附件：current.png", logs.getvalue())
        self.assertNotIn("Skill 自带资源", logs.getvalue())
        first = next(message["content"] for message in requests[0]["messages"] if isinstance(message["content"], list))
        self.assertEqual([part["type"] for part in first if part["type"] != "text"], ["image_url"])
        second = requests[1]["messages"][-1]["content"]
        self.assertEqual(second, requests[2]["messages"][-1]["content"])
        self.assertEqual([part["type"] for part in second if part["type"] != "text"], ["image_url", "input_audio", "video_url"])
        self.assertEqual(base64.b64decode(first[2]["image_url"]["url"].split(",", 1)[1]), asset.data)
        self.assertTrue(all(isinstance(message.get("content"), (str, type(None))) for message in requests[3]["messages"]))
        session = Session(self.first, "openai", "test-media", save=False)
        self.addCleanup(session.close)
        session.load("latest")
        self.assertEqual(len(session.messages[0]["skill_media"]), 1)
        self.assertEqual(sum("resource_media" in message for message in session.messages), 3)
        self.assertTrue((session.directory / (session.data["id"] + ".media")).is_dir())

    def test_chat_attach_auto_matching_and_no_save(self):
        asset = self.first_library.get("audio-transcript").assets[0]
        file = self.first / "take 1.wav"
        file.write_bytes(asset.data)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                patch("sys.stdin", io.StringIO('/attach "take 1.wav"\n请转写音频。\n/quit\n')), \
                patch("miniagent.cli.load_api_key", return_value="dummy"), \
                patch.object(ChatClient, "complete", return_value=completion("[final_answer]\nDone")) as complete:
            result = main(["-C", str(self.first), "--plain", "--no-save", "--provider", "openai"])
        self.assertEqual(result, 0)
        parts = complete.call_args.args[0][-1]["content"]
        self.assertEqual([p["type"] for p in parts].count("input_audio"), 1)
        self.assertIn("audio-transcript", parts[0]["text"])
        self.assertFalse((self.first / ".miniagent").exists())

    def test_deepseek_media_reaches_endpoint_before_modality_error(self):
        files = []
        for asset in self.first_library.get("walkthrough-review").assets:
            (self.first / asset.name).write_bytes(asset.data)
            files.extend(["--attach", asset.name])
        for base_url, protocol, expected in (
                ("https://api.deepseek.com", "input", {"input_image", "input_audio", "input_video"}),
                ("https://api.deepseek.com/chat/completions", "messages", {"image_url", "input_audio", "video_url"})):
            requests = []

            def reject(client, messages, tools=None, **kwargs):
                requests.append(client._payload(messages, tools, stream=True))
                raise APIError("provider rejected the request", status=400)

            logs = io.StringIO()
            with self.subTest(protocol=protocol), redirect_stdout(logs), redirect_stderr(logs), \
                    patch("miniagent.cli.load_api_key", return_value="dummy"), patch.object(ChatClient, "complete", reject):
                self.assertEqual(main(["-C", str(self.first), "--plain", "--no-save", "--provider", "deepseek",
                                       "--model", "deepseek-flash", "--base-url", base_url, *files, "-p", "Review."]), 1)
                parts = requests[0][protocol][-1]["content"]
                self.assertTrue(expected <= {part["type"] for part in parts})
                self.assertIn("HTTP 400", logs.getvalue())

    def test_discovers_copied_skill_using_only_yaml_header_and_reads_references_in_scope(self):
        from miniagent.skill_files import read_resource

        directory = self.first / ".agents" / "skills" / "project-notes"
        directory.mkdir(parents=True)
        instruction = directory / "SKILL.md"
        header = ('---\nname: project-notes\ndescription: >-\n  Inspect project notes and review owners.\n'
                  'metadata:\n  author: example-team\n---\n')
        instruction.write_text(header + "x" * 65_000, encoding="utf-8")
        self.assertEqual(self.first_library.list("workspace")[0][:2], ("project-notes", "Inspect project notes and review owners."))
        self.assertEqual(self.first_library.match("Review project notes for owners"), [("project-notes", "workspace")])
        with self.assertRaisesRegex(ValueError, "64 KB"):
            self.first_library.get("project-notes", load_assets=False)
        instruction.write_text(header + "Read references/notes.md as needed.", encoding="utf-8")
        (directory / "references").mkdir()
        (directory / "references" / "notes.md").write_text("The owner is Maya.", encoding="utf-8")
        _, context, media, _ = prepare_task(self.first_library, "$project-notes Review.")
        self.assertIn("references/notes.md", context)
        self.assertNotIn("Maya", context)
        self.assertEqual(media, ())
        self.assertEqual(read_resource(directory, "references/notes.md").data, b"The owner is Maya.")
        with self.assertRaises(ValueError):
            read_resource(directory, "../other/SKILL.md")
