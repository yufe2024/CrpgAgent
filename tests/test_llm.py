import asyncio
import json
import unittest

import httpx

from app.config import Settings
from app.llm import LiveModel, ModelError


class ModelRetryTests(unittest.TestCase):
    def run_case(self, outputs, stage="interpret"):
        requests = []

        # 拦截 HTTP 请求，按顺序返回预先准备的模型回答
        def handler(request):
            requests.append(json.loads(request.content))
            content = outputs[len(requests) - 1]
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": content}}
                    ],
                    "usage": {"total_tokens": 20},
                },
            )

        async def run():
            settings = Settings(
                api_key="test-key",
                base_url="https://model.test",
                model="test-model",
                timeout=5,
                thinking="",
            )
            model = LiveModel(
                settings,
                transport=httpx.MockTransport(handler),
            )
            try:
                return await getattr(model, stage)({"player_input": "翻墙"})
            finally:
                await model.close()

        return requests, run

    def test_repairs_invalid_action(self):
        requests, run = self.run_case([
            '{"action_type": "sneak"}',
            '{"action_type": "interact", "target_id": "side_wall", '
            '"interaction_id": "sneak_wall"}',
        ])

        action, metrics = asyncio.run(run())

        self.assertEqual(action.interaction_id, "sneak_wall")
        self.assertEqual(len(requests), 2)
        self.assertEqual(len(metrics), 2)

        # 第二次请求应带有上次回答和具体校验反馈
        messages = requests[1]["messages"]
        self.assertEqual(messages[-2]["role"], "assistant")
        self.assertIn('"sneak"', messages[-2]["content"])
        self.assertIn("action_type", messages[-1]["content"])

    def test_stops_after_second_failure(self):
        requests, run = self.run_case([
            '{"action_type": "sneak"}',
            '{"action_type": "teleport"}',
        ])

        with self.assertRaises(ModelError):
            asyncio.run(run())

        self.assertEqual(len(requests), 2)

    def test_non_json_http_response_is_a_model_error(self):
        async def run():
            model = LiveModel(
                Settings("test-key", "https://model.test", "test-model", 5, ""),
                transport=httpx.MockTransport(lambda _: httpx.Response(200, text="<html>")),
            )
            try:
                return await model.interpret({"player_input": "观察周围"})
            finally:
                await model.close()

        with self.assertRaises(ModelError):
            asyncio.run(run())

    def test_adjudication_repairs_invalid_decision_once(self):
        requests, run = self.run_case([
            '{"decision":"automatic_success"}',
            '{"decision":"approve","reason":"绳索有助于攀爬","evidence":["rope"]}',
        ], stage="adjudicate")
        ruling, metrics = asyncio.run(run())
        self.assertEqual("approve", ruling.decision)
        self.assertEqual(2, len(requests))
        self.assertEqual(["adjudicate", "adjudicate"], [entry["stage"] for entry in metrics])
