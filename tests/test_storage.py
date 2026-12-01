import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.engine import execute
from app.schemas import Action, ActionRequest
from app.service import GameService
from app.storage import GameStore, StaleGameState


class GameStoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "game.db"
        self.store = GameStore(self.path)
        self.service = GameService(None, self.store)
        self.state = self.service.create_game()

    def test_restore_and_replay(self):
        request = ActionRequest(request_id=uuid4(), action=Action(action_type="look"))
        original = asyncio.run(self.service.act(self.state, request, []))
        reopened = GameStore(self.path)
        result = asyncio.run(GameService(None, reopened).act(self.state, request, []))
        self.assertEqual(original, result)
        self.assertEqual(original["state"], reopened.load(self.state.id))
        self.assertEqual(1, result["state"].turn_count)

    def test_rejected_action_does_not_advance_state(self):
        request = ActionRequest(
            request_id=uuid4(), action=Action(action_type="move", target_id="chapel")
        )
        result = asyncio.run(self.service.act(self.state, request, []))
        self.assertFalse(result["outcome"].accepted)
        self.assertEqual(self.state, self.store.load(self.state.id))
        self.assertEqual(result, asyncio.run(self.service.act(self.state, request, [])))

    def test_stale_write_leaves_no_cached_result(self):
        updated, outcome = execute(self.state, Action(action_type="look"))
        self.store.save_action_result(str(uuid4()), updated, outcome)
        stale_id = str(uuid4())
        with self.assertRaises(StaleGameState):
            self.store.save_action_result(stale_id, updated, outcome)
        self.assertIsNone(self.store.load_action_result(self.state.id, stale_id))
        self.assertEqual(updated, self.store.load(self.state.id))
