import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from apps.skill_web.server import MAX_REQUEST, create_app
from miniagent.skills import Skill, SkillLibrary


MARKDOWN = b"---\nname: imported\ndescription: Review samples\nmatch: review the samples\n---\nInspect the supplied media.\n"
WRITE = {"X-MiniAgent-Web": "1"}


class SkillWebTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        root = Path(sandbox.name)
        config = patch("miniagent.config.user_directory", return_value=root / "profile")
        config.start()
        self.addCleanup(config.stop)
        self.library = SkillLibrary(root, root / "profile")
        self.client = TestClient(create_app(root, root / "profile"), base_url="http://localhost")
        self.addCleanup(self.client.close)

    def test_web_create_edit_and_delete_share_the_same_scoped_catalog_with_cli(self):
        sample = {"name": "review", "description": "Web instructions", "body": "Look at the layout", "match": ["review layout"]}
        self.library.add(Skill("review", "Separate global description", "Global body"), "global")
        response = self.client.post("/api/skills/workspace", json=sample, headers=WRITE)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.library.get("review").body, sample["body"])
        self.assertEqual(self.client.post("/api/skills/workspace", json=sample, headers=WRITE).status_code, 409)
        catalog = self.client.get("/api/library").json()["skills"]
        self.assertEqual({row["scope"] for row in catalog if row["name"] == "review"}, {"workspace", "global"})
        response = self.client.put("/api/skills/workspace/review", json={**sample, "body": "Revised"}, headers=WRITE)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.library.get("review").body, "Revised")
        self.assertEqual(self.client.delete("/api/skills/workspace/review", headers=WRITE).status_code, 204)
        self.assertEqual(self.client.get("/api/skills/workspace/review").status_code, 404)
        self.assertEqual(self.library.get("review").body, "Global body")

    def test_import_preview_replace_and_delete_multiple_media_types(self):
        preset = self.library.get("walkthrough-review")
        files = [("markdown", ("SKILL.md", MARKDOWN))]
        files += [("assets", (item.name, item.data, item.mime)) for item in preset.assets]
        response = self.client.post("/api/import/global", files=files, headers=WRITE)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual({item["mime"] for item in response.json()["assets"]}, {"image/png", "audio/wav", "video/mp4"})
        url = "/api/skills/global/imported/asset"
        for item in preset.assets:
            params = {"asset": item.name}
            response = self.client.get(url, params=params, headers={"Range": "bytes=0-7"})
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.content, item.data[:8])
            self.assertEqual(response.headers["content-range"], f"bytes 0-7/{len(item.data)}")
        asset = preset.assets[0]
        response = self.client.post(url, files=[("assets", (asset.name, b"fake PNG")),
                                                ("assets", ("notes.txt", b"Notes"))], headers=WRITE)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(len(self.library.get("global:imported").assets), 3)
        self.assertEqual(self.client.post(url, files={"assets": ("notes.txt", b"First")}, headers=WRITE).status_code, 200)
        self.assertEqual(self.client.post(url, files={"assets": ("notes.txt", b"Updated")}, headers=WRITE).status_code, 200)
        params = {"asset": "notes.txt"}
        response = self.client.get(url, params=params)
        self.assertEqual(response.content, b"Updated")
        self.assertEqual(response.headers["content-type"], "text/plain; charset=utf-8")
        self.assertEqual(self.client.delete(url, params=params, headers=WRITE).status_code, 204)
        self.assertEqual(self.client.get(url, params=params).status_code, 404)

    def test_restricts_host_and_mutations_and_serves_static_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn('/static/app.js', response.text)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        self.assertEqual(self.client.get("/api/library", headers={"Host": "remote.invalid"}).status_code, 400)
        self.assertEqual(self.client.delete("/api/skills/global/screenshot-review").status_code, 403)
        self.assertEqual(self.client.post("/api/import/global", headers={**WRITE, "Content-Length": str(MAX_REQUEST + 1)}).status_code, 413)
        self.assertEqual(self.library.get("screenshot-review").scope, "global")

    def test_lists_ten_presets_and_serves_the_new_voiceover_pair(self):
        catalog = self.client.get("/api/library").json()["skills"]
        self.assertEqual(len(catalog), 10)
        self.assertTrue(all(row["scope"] == "global" for row in catalog))
        url = "/api/skills/global/voiceover-review"
        skill = self.client.get(url).json()
        self.assertEqual({item["mime"] for item in skill["assets"]}, {"text/plain", "audio/wav"})
        sound = self.client.get(url + "/asset", params={"asset": "voiceover-sample.wav"})
        self.assertEqual(sound.status_code, 200)
        self.assertTrue(sound.content.startswith(b"RIFF"))
