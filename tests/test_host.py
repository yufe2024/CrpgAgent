import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.content import new_game
from app.context import response_context
from app.engine import execute
from app.llm import ModelError
from app.schemas import Action, ActionRequest, GameState, HostResponse
from app.service import GameService
from app.web import create_app


def interaction(target, name):
    return Action(action_type="interact", target_id=target, interaction_id=name)


def move(target):
    return Action(action_type="move", target_id=target)


class Host:
    settings = SimpleNamespace(model="test-host")

    def __init__(self):
        self.action = Action(action_type="talk", target_id="entrance_guard")
        self.contexts = []
        self.failure = False

    async def interpret(self, context):
        return self.action, []

    async def respond(self, context):
        self.contexts.append(context)
        if self.failure:
            raise ModelError("回应超时", [{"stage": "respond"}])
        topic = "duty" if "为什么" in context["player_input"] else "eve"
        if "npc" in context:
            return HostResponse(text=context["npc"]["topics"][topic], topic_ids=[topic]), []
        return HostResponse(text="你希望尝试哪个目标？", topic_ids=[]), []

    async def close(self):
        pass


class HostTests(unittest.TestCase):
    def test_entrance_history_and_repeated_completed_interactions(self):
        for entry, expected in [
            (interaction("entrance_guard", "request_entry"), "permission"),
            (interaction("side_wall", "sneak_wall"), "stealth"),
            (interaction("side_wall", "climb_wall"), "climb"),
        ]:
            with self.subTest(expected=expected):
                state, _ = execute(new_game(), entry, roll=lambda: 20)
                if state.location == "entrance":
                    self.assertIsNone(state.first_entry)
                    state, _ = execute(state, move("foyer"))
                self.assertEqual(expected, state.first_entry)
                self.assertEqual(expected == "permission", state.guard_permission)
                state, _ = execute(state, move("entrance"))
                previous = state
                state, blocked = execute(state, interaction("entrance_guard", "show_note"))
                self.assertIs(previous, state)
                self.assertEqual("already_done", blocked.block.code)
                state, _ = execute(state, move("foyer"))
                state, _ = execute(state, interaction("debris", "clear_debris"))
                previous = state
                state, blocked = execute(state, interaction("debris", "clear_debris"))
                self.assertIs(previous, state)
                self.assertEqual("already_done", blocked.block.code)
                for action in [move("chapel"), Action(action_type="take", target_id="silver_token"),
                               move("foyer"), move("entrance")]:
                    state, outcome = execute(state, action)
                self.assertEqual("complete", state.quest_status)
                self.assertEqual(expected, state.first_entry)
                self.assertEqual(expected == "permission", "马洛认出了" in outcome.text)

    def test_legacy_route_remains_open_without_implied_permission(self):
        old = new_game().model_dump(exclude={"guard_permission", "first_entry"})
        old["flags"] = {"entrance_permission": True}
        state = GameState.model_validate_json(json.dumps(old))
        self.assertIsNone(state.guard_permission)
        self.assertEqual("unknown", state.first_entry)
        moved, outcome = execute(state, move("foyer"))
        self.assertTrue(outcome.accepted)
        self.assertEqual("unknown", moved.first_entry)

    def test_npc_context_excludes_unwitnessed_history_and_world_state(self):
        state = new_game()
        state.inventory.append("silver_token")
        state.known_facts.append("contact_note")
        action = Action(action_type="talk", target_id="entrance_guard")
        updated, outcome = execute(state, action)
        context = response_context(state, updated, action, outcome, "为什么？", [
            {"role": "assistant", "content": "你已经拿走信物"},
            {"role": "user", "content": "我去了内室", "npc_id": "other"},
            {"role": "user", "content": "你认识伊芙吗？", "npc_id": "entrance_guard"},
        ])
        self.assertEqual([{"role": "user", "content": "你认识伊芙吗？"}], context["recent_dialogue"])
        serialized = json.dumps(context, ensure_ascii=False)
        for hidden in ("silver_token", "contact_note", "你已经拿走信物", "我去了内室"):
            self.assertNotIn(hidden, serialized)
        with self.assertRaises(ValidationError):
            HostResponse.model_validate({"text": "给你钥匙", "topic_ids": [], "inventory": ["key"]})

    def test_web_replay_returns_original_reply_and_current_game(self):
        model = Host()
        with TemporaryDirectory() as directory:
            database = Path(directory) / "host.db"
            with TestClient(create_app(database, model)) as client:
                game_id = client.post("/api/games").json()["game"]["id"]
                path = f"/api/games/{game_id}"
                first = {"request_id": str(uuid4()), "text": "你认识伊芙吗？"}
                original = client.post(f"{path}/actions", json=first).json()
                second = client.post(f"{path}/actions", json={
                    "request_id": str(uuid4()), "text": "为什么守在这里？",
                }).json()
                self.assertNotEqual(original["action_result"]["reply"], second["action_result"]["reply"])
                self.assertEqual([
                    {"role": "user", "content": first["text"]},
                    {"role": "assistant", "content": original["action_result"]["reply"]},
                ], model.contexts[-1]["recent_dialogue"])
            with TestClient(create_app(database, model)) as client:
                replay = client.post(f"{path}/actions", json=first).json()
                self.assertEqual(2, len(model.contexts))
                self.assertEqual(original["action_result"], replay["action_result"])
                self.assertEqual(second["game"], replay["game"])
                self.assertEqual(second["messages"], replay["messages"])

    def test_rejected_and_executed_failures_use_correct_fallback(self):
        model = Host()
        model.failure = True
        state = new_game()
        service = GameService(model, roll=lambda: 1)
        for action, accepted, code in [
            (Action(action_type="clarify"), False, "clarify"),
            (move("foyer"), False, "blocked_route"),
            (interaction("entrance_guard", "request_entry"), True, None),
        ]:
            model.action = action
            result = asyncio.run(service.act(state, ActionRequest(request_id=uuid4(), text="试一下"), []))
            outcome = result["outcome"]
            self.assertEqual(accepted, outcome.accepted)
            self.assertEqual(code, outcome.block.code if outcome.block else None)
            self.assertEqual(outcome.text, result["reply"])
            self.assertTrue(result["warning"])
            self.assertEqual(int(accepted), result["state"].turn_count)
            if accepted:
                self.assertFalse(outcome.check.success)
            self.assertEqual(accepted, model.contexts[-1]["result"]["executed"])
            self.assertEqual(accepted, model.contexts[-1]["result"]["check_failed"])
        model.action = Action(action_type="unsupported")
        result = asyncio.run(service.act(state, ActionRequest(request_id=uuid4(), text="攻击马洛"), []))
        self.assertEqual("unsupported", result["outcome"].block.code)
        self.assertEqual(3, len(model.contexts))
