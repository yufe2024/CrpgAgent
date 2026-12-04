import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.content import new_game
from app.engine import execute
from app.llm import ModelError
from app.rules import skill_check
from app.schemas import Action, ActionRequest, HostResponse, Preparation, Ruling
from app.service import GameService
from app.storage import GameStore
from app.web import create_app


def preparation(interaction="climb_wall", item="rope", environment="wall_anchor",
                method="把绳子固定在挂点，借力攀爬"):
    return Preparation(interaction_id=interaction, item_id=item, environment_id=environment,
                       method=method, effect="advantage")


def action(plan, target="side_wall"):
    return Action(action_type="interact", interaction_id=plan.interaction_id,
                  target_id=target, preparation=plan)


class Model:
    settings = SimpleNamespace(model="test-model")

    def __init__(self):
        self.calls = []
        self.response_context = None
        self.proposal = action(preparation())
        self.decision = "approve"
        self.fail_stage = None

    async def interpret(self, context):
        self.calls.append("interpret")
        return self.proposal, [{"stage": "interpret"}]

    async def adjudicate(self, context):
        self.calls.append("adjudicate")
        if self.fail_stage == "adjudicate":
            raise ModelError("裁定超时，请重试。")
        plan = context["preparation"]
        return Ruling(
            decision=self.decision, reason="根据工具用途判断此方法。",
            evidence=[plan["item_id"], plan["environment_id"]],
        ), [{"stage": "adjudicate"}]

    async def respond(self, context):
        self.calls.append("respond")
        self.response_context = context
        if self.fail_stage == "respond":
            raise ModelError("叙述超时")
        return HostResponse(text="石墙旁吹过微风。", topic_ids=[]), [{"stage": "respond"}]

    async def close(self):
        pass


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.state = new_game()
        self.state.known_facts.append("wall_anchor_known")
        self.approval = Ruling(decision="approve", reason="挂点可承重。", evidence=["rope", "wall_anchor"])

    def test_hard_conditions_hold_even_with_approval(self):
        for plan, state in [
            (preparation(), new_game()),
            (preparation(), self.state.model_copy(update={"inventory": []})),
            (preparation(item="flight_potion"), self.state),
            (preparation(environment="imaginary_stairs"), self.state),
            (preparation(interaction="sneak_wall"), self.state),
            (preparation(), self.state.model_copy(update={"flags": {"entrance_open": True}})),
        ]:
            with self.subTest(plan=plan, state=state):
                updated, outcome = execute(state, action(plan), ruling=self.approval,
                                           roll=lambda: self.fail("unexpected roll"))
                self.assertIs(state, updated)
                self.assertFalse(outcome.accepted)
        with self.assertRaises(ValidationError):
            Preparation.model_validate({**preparation().model_dump(), "effect": "automatic_success"})

    def test_lever_uses_general_item_reference_and_keeps_base_dc(self):
        state = self.state.model_copy(update={"location": "foyer"})
        state, taken = execute(state, Action(action_type="take", target_id="pole_on_floor"))
        self.assertTrue(taken.accepted)
        self.assertIn("wooden_pole", state.inventory)
        self.assertNotIn("pole_on_floor", state.inventory)
        self.assertTrue(execute(state, Action(action_type="look", target_id="pole_on_floor"))[1].accepted)
        plan = preparation("push_door", "wooden_pole", "door_fulcrum", "用木杆借石块支点撬开杂物")
        approval = Ruling(decision="approve", reason="支点稳固。", evidence=["wooden_pole", "door_fulcrum"])
        dice = iter([1, 8])
        updated, outcome = execute(state, action(plan, "inner_door"), roll=dice.__next__, ruling=approval)
        self.assertEqual((10, [1, 8], 8), (outcome.check.dc, outcome.check.rolls, outcome.check.selected))
        self.assertTrue(updated.flags["door_open"])
        self.assertEqual(2, updated.game_minutes - state.game_minutes)
        self.assertIn("wooden_pole", updated.inventory)

    def test_failed_roll_consumes_attempt_and_dice_modes_stay_unchanged(self):
        updated, outcome = execute(self.state, action(preparation()), roll=lambda: 1, ruling=self.approval)
        self.assertTrue(outcome.accepted)
        self.assertFalse(outcome.check.success)
        retry = action(preparation(method="借绳子拉自己上去"))
        self.assertFalse(execute(updated, retry, ruling=self.approval)[1].accepted)
        check = skill_check(self.state.character, "athletics", 1, advantage=True,
                            disadvantage=True, roll=lambda: 1)
        self.assertEqual(("normal", [1], True), (check.mode, check.rolls, check.success))
        self.assertFalse(skill_check(self.state.character, "athletics", 30, roll=lambda: 20).success)

    def test_service_rejects_method_then_allows_changed_method(self):
        model = Model()
        service = GameService(model, roll=iter([2, 14]).__next__)
        model.decision = "reject"
        model.proposal = action(preparation(method="把绳子盘在地上然后空手爬"))
        request = ActionRequest(request_id=uuid4(), text="盘起来放地上再爬")
        denied = asyncio.run(service.act(self.state, request, []))
        self.assertIs(self.state, denied["state"])
        self.assertEqual(["interpret", "adjudicate", "respond"], model.calls)
        self.assertEqual("reject", model.response_context["preparation"]["ruling"]["decision"])
        self.assertIn("空手爬", model.response_context["preparation"]["method"])
        model.proposal = action(preparation(item="flight_potion"))
        model.calls.clear()
        self.assertFalse(asyncio.run(service.act(self.state, request, []))["outcome"].accepted)
        self.assertEqual(["interpret", "respond"], model.calls)
        self.assertIsNone(model.response_context["preparation"]["held_tool"])
        model.decision = "clarify"
        model.proposal = action(preparation(method="用这个搞一下"))
        self.assertEqual("clarify", asyncio.run(service.act(self.state, request, []))["outcome"].ruling.decision)
        model.decision = "approve"
        model.proposal = action(preparation())
        approved = asyncio.run(service.act(self.state, request, []))
        self.assertTrue(approved["outcome"].accepted)
        self.assertEqual([2, 14], approved["outcome"].check.rolls)

    def test_web_retries_timeout_and_persists_fact_and_creative_audit(self):
        model = Model()
        with TemporaryDirectory() as directory:
            database = Path(directory) / "game.db"
            with TestClient(create_app(database, model, roll=iter([2, 14]).__next__)) as client:
                state = client.post("/api/games").json()["game"]
                path = f"/api/games/{state['id']}"
                client.post(f"{path}/actions", json={
                    "request_id": str(uuid4()), "action": {"action_type": "look", "target_id": "side_wall"},
                })
                original = client.get(path).json()
                request = {"request_id": str(uuid4()), "text": "把绳子固定在挂点，借绳子爬过矮墙"}
                model.fail_stage = "adjudicate"
                self.assertEqual(502, client.post(f"{path}/actions", json=request).status_code)
                self.assertEqual(original, client.get(path).json())
                model.fail_stage = "respond"
                model.calls.clear()
                result = client.post(f"{path}/actions", json=request).json()
                self.assertEqual(["interpret", "adjudicate", "respond"], model.calls)
                self.assertTrue(result["accepted"])
                self.assertEqual("遗迹前厅", result["game"]["location"]["name"])
                self.assertEqual([2, 14], result["messages"][-1]["check"]["rolls"])
                self.assertEqual("advantage", result["messages"][-1]["applied_effect"])
                self.assertEqual(3, result["game"]["summary"]["minutes"])
                self.assertTrue(result["warning"])
            model.calls.clear()
            with TestClient(create_app(database, model, roll=lambda: self.fail("unexpected roll"))) as client:
                self.assertEqual(result, client.post(f"{path}/actions", json=request).json())
                self.assertEqual(result["messages"], client.get(path).json()["messages"])
                self.assertEqual([], model.calls)
            self.assertIn("proposal", GameStore(database).action_metadata(state["id"], request["request_id"]))
