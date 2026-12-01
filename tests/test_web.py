import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.web import create_app


class WebTests(unittest.TestCase):
    def test_page_actions_replay_and_resume(self):
        with TemporaryDirectory() as directory, patch.dict(
            os.environ, {"LLM_API_KEY": "", "DEEPSEEK_API_KEY": ""}
        ):
            database = Path(directory) / "test.db"
            with TestClient(create_app(database)) as client:
                page = client.get("/")
                self.assertEqual(200, page.status_code)
                self.assertIn("/static/app.js", page.text)
                self.assertEqual(200, client.get("/static/images/entrance.svg").status_code)
                response = client.post("/api/games", json={})
                self.assertEqual(201, response.status_code)
                game = response.json()["game"]
                path = f"/api/games/{game['id']}"
                action_path = f"{path}/actions"
                text_response = client.post(action_path, json={
                    "request_id": str(uuid4()), "text": "观察四周",
                })
                self.assertEqual(502, text_response.status_code)
                route = [
                    ("look", "notice_board", None),
                    ("interact", "entrance_guard", "show_note"),
                    ("move", "foyer", None),
                    ("interact", "debris", "clear_debris"),
                    ("move", "chapel", None),
                    ("take", "silver_token", None),
                    ("move", "foyer", None),
                    ("move", "entrance", None),
                ]
                for index, (kind, target, interaction) in enumerate(route):
                    action = next(
                        entry["action"] for entry in game["suggestions"]
                        if entry["action"]["action_type"] == kind
                        and entry["action"].get("target_id") == target
                        and entry["action"].get("interaction_id") == interaction
                    )
                    body = {"request_id": str(uuid4()), "action": action}
                    if index == 0:
                        first = body
                    response = client.post(action_path, json=body)
                    self.assertEqual(200, response.status_code)
                    game = response.json()["game"]
                    self.assertEqual(index + 1, game["summary"]["turns"])
                final = response.json()
                self.assertTrue(final.pop("accepted"))
                self.assertEqual("complete", game["quest_status"])
                self.assertEqual(17, game["summary"]["minutes"])
                self.assertEqual([], game["suggestions"])
                self.assertEqual(17, len(final["messages"]))

            with TestClient(create_app(database)) as client:
                self.assertEqual(final, client.get(path).json())
                replay = client.post(action_path, json=first).json()
                self.assertTrue(replay.pop("accepted"))
                self.assertEqual(final, replay)
