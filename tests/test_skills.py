import base64
import io
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from miniagent.api import APIError, ChatClient
from miniagent.cli import main
from miniagent.sessions import Session
from miniagent.skills import LEGACY_PRESETS, Skill, SkillLibrary, import_skill
from miniagent.skill_turn import prepare_task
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
        library = self.first_library
        library.edit(Skill("screenshot-review", "Custom description", "Old edits"), "global")
        library.delete("video-review", "global")
        with closing(sqlite3.connect(library.path("global"))) as db, db:
            extra = [(name,) for name, _, _, _ in library.list("global") if name not in LEGACY_PRESETS]
            db.executemany("DELETE FROM assets WHERE skill=?", extra)
            db.executemany("DELETE FROM skills WHERE name=?", extra)
            db.execute("DROP TABLE preset_history")
            db.execute("INSERT INTO skills VALUES (?, ?, ?, ?)", ("pdf-review", "Custom PDF workflow", "Keep it", "[]"))

        upgraded = self.second_library
        self.assertIn("voiceover-review", {name for name, _, _, _ in upgraded.list("global")})
        self.assertEqual(upgraded.get("pdf-review").body, "Keep it")
        self.assertEqual(upgraded.get("screenshot-review").body, "Old edits")
        with self.assertRaisesRegex(ValueError, "video-review"):
            upgraded.get("video-review")
        with closing(sqlite3.connect(library.path("global"))) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='preset_history'").fetchone())

        self.assertEqual([asset.mime for asset in upgraded.get("voiceover-review").assets], ["text/plain", "audio/wav"])
        upgraded.delete("voiceover-review", "global")
        refreshed = SkillLibrary(self.first, self.profile)
        for name in ("video-review", "voiceover-review"):
            with self.assertRaisesRegex(ValueError, name):
                refreshed.get(name)
        self.assertEqual(refreshed.get("pdf-review").body, "Keep it")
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
        self.first_library.add(import_skill(source), "global")
        self.assertEqual(self.second_library.get("demo-skill").description, "Review a recording using examples.")
        prompt, context, media = prepare_task(self.second_library, "请检查演示。")
        self.assertEqual(prompt, "请检查演示。")
        self.assertIn("Convenient criteria", context)
        self.assertEqual({asset.mime for _, asset in media}, {"image/png", "audio/wav", "video/mp4"})
        self.assertEqual(prepare_task(self.second_library, "检查演示", auto=False), ("检查演示", "", ()))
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
        replies = iter([APIError("interrupted"), completion("[final_answer]\nDone"), completion("[final_answer]\nDone")])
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
        first = next(message["content"] for message in requests[0]["messages"] if isinstance(message["content"], list))
        second = next(message["content"] for message in requests[1]["messages"] if isinstance(message["content"], list))
        self.assertEqual(first, second)
        self.assertEqual([part["type"] for part in first if part["type"] != "text"],
                         ["image_url", "image_url", "input_audio", "video_url"])
        self.assertEqual(base64.b64decode(first[2]["image_url"]["url"].split(",", 1)[1]), asset.data)
        self.assertTrue(all(isinstance(message.get("content"), (str, type(None))) for message in requests[2]["messages"]))
        session = Session(self.first, "openai", "test-media", save=False)
        self.addCleanup(session.close)
        session.load("latest")
        self.assertEqual(len(session.messages[0]["skill_media"]), 4)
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
        self.assertEqual([p["type"] for p in parts].count("input_audio"), 2)
        self.assertIn("audio-transcript", parts[0]["text"])
        self.assertFalse((self.first / ".miniagent").exists())
