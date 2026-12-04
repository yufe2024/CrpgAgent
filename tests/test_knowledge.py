import asyncio
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi.testclient import TestClient

from app.knowledge import ROOT, KnowledgeError, Scope, build_query, load_chunks, resolve_query, source_files
from app.knowledge_cli import resolve_annotations
from app.knowledge_index import KnowledgeIndex, normalize
from app.schemas import Action, HostResponse
from app.web import create_app
from test_host import Host


class FixedVectors:
    model = "test-only"
    identity = "fixed-test-model"

    def __init__(self):
        self.calls = []
        self.dimension = 2
        self.unavailable = False

    async def encode(self, texts):
        self.calls.append(list(texts))
        if self.unavailable:
            raise KnowledgeError("模拟向量超时")
        vectors = [[1, 0] if "马洛" in text else [0, 1] for text in texts]
        return [vector + [0] * (self.dimension - 2) for vector in vectors], {"total_tokens": 4}


class KnowledgeHost(Host):
    def __init__(self):
        super().__init__()
        self.action = Action(action_type="talk", target_id="entrance_guard", knowledge="background")
        self.invalid_source = False

    async def respond(self, context):
        self.contexts.append(context)
        source = context["evidence"][0]
        ids = ["host_lantern:1"] if self.invalid_source else [source["id"]]
        return HostResponse(text="可以参考这份记录。", topic_ids=[], source_ids=ids), []


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.root = self.directory / "sources"
        shutil.copytree(ROOT, self.root)
        self.embedding = FixedVectors()
        self.index = KnowledgeIndex(self.directory / "index.db", root=self.root, embedding=self.embedding)

    def run_async(self, awaitable):
        return asyncio.run(awaitable)

    def update_entry(self, name, **changes):
        path = self.root / f"{name}.md"
        rows = path.read_text(encoding="utf-8").splitlines()
        rows[1] = json.dumps({**json.loads(rows[1]), **changes}, ensure_ascii=False)
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def test_permissions_filter_all_arms_before_ranking(self):
        self.run_async(self.index.build(vectors=True))
        for mode in ("keyword", "vector", "hybrid"):
            hits, trace = self.run_async(self.index.search(
                "乌檀回声 挂点 伊芙留言 马洛", Scope(subject="entrance_guard", facts=frozenset({"wall_anchor_known"})), mode,
            ))
            for key in [row["id"] for row in trace["candidates"]] + [hit["id"] for hit in hits]:
                self.assertNotIn(key.split(":")[0], {"host_lantern", "anchor_seen", "note_read"})
            if mode == "hybrid":
                self.assertTrue(any(row["keyword_rank"] and row["vector_rank"] for row in trace["candidates"]))
        self.assertEqual([], self.run_async(self.index.search("马洛", Scope(adventure="another"), "hybrid"))[0])
        self.assertEqual([], self.run_async(self.index.search("马洛", Scope(subject="host_internal")))[0])
        internal, _ = self.run_async(self.index.search("乌檀回声", Scope(subject="host_internal", internal=True)))
        self.assertEqual("host_lantern:1", internal[0]["id"])
        unlocked = Scope(facts=frozenset({"contact_note"}))
        hits, _ = self.run_async(self.index.search("告示牌留言", unlocked))
        self.assertEqual("note_read:1", hits[0]["id"])

    def test_index_revision_and_embedding_reuse(self):
        first = self.run_async(self.index.build(vectors=True))
        self.assertGreater(first["embedded_texts"], 0)
        self.update_entry("guard_duty", audience=["host_internal"])
        with self.assertRaisesRegex(KnowledgeError, "过期"):
            self.run_async(self.index.search("马洛", Scope()))
        updated = self.run_async(self.index.build(vectors=True))
        self.assertEqual(0, updated["embedded_texts"])
        self.assertNotEqual(first["version"], updated["version"])
        (self.root / "water.md").unlink()
        updated = self.run_async(self.index.build(vectors=True))
        self.assertEqual(first["chunks"] - 1, updated["chunks"])
        self.assertEqual(0, updated["embedded_texts"])
        self.index.limit = 180
        with self.assertRaisesRegex(KnowledgeError, "过期"):
            self.index.snapshot()
        self.run_async(self.index.build(vectors=True))
        self.embedding.identity = "new-model"
        with self.assertRaisesRegex(KnowledgeError, "模型"):
            self.run_async(self.index.search("马洛", Scope(), "vector"))
        self.embedding.unavailable = True
        with self.assertRaisesRegex(KnowledgeError, "超时"):
            self.run_async(self.index.build(vectors=True))
        self.assertEqual("test-only", self.index.snapshot()[0]["embedding_model"])
        self.embedding.unavailable = False
        self.embedding.identity = "fixed-test-model"
        self.embedding.dimension = 3
        with self.assertRaisesRegex(KnowledgeError, "维度"):
            self.run_async(self.index.search("马洛", Scope(), "vector"))
        self.assertEqual(3, self.run_async(self.index.build(rebuild_vectors=True, vectors=True))["dimension"])

    def test_bad_metadata_and_stable_source_ranges(self):
        files = source_files(self.root)
        chunks = load_chunks(files, 64)
        self.assertEqual([chunk.id for chunk in chunks], [chunk.id for chunk in load_chunks(files, 64)])
        for chunk in chunks:
            lines = files[chunk.source].splitlines()
            self.assertIn(chunk.text, "\n".join(lines[chunk.start - 1:chunk.end]))
        self.update_entry("guard_duty", audience=["everyone"])
        with self.assertRaises(KnowledgeError):
            self.run_async(self.index.build())
        self.update_entry("guard_duty", audience=["player"], id="masonry")
        with self.assertRaises(KnowledgeError):
            self.run_async(self.index.build())
        with self.assertRaises(KnowledgeError):
            normalize([0, 0])
        with self.assertRaises(KnowledgeError):
            normalize([float("nan")])

    def test_followup_and_keyword_no_hit(self):
        self.assertIsNone(build_query("后来呢？", []))
        self.assertIn("伊芙负责什么", build_query("后来呢？", ["伊芙负责什么", "为什么？"]))
        self.run_async(self.index.build())
        hits, _ = self.run_async(self.index.search("Fibonacci recursion", Scope()))
        self.assertEqual([], hits)
        self.index.embedding = None
        with self.assertRaisesRegex(KnowledgeError, "尚未配置"):
            self.run_async(self.index.search("马洛", Scope(), "hybrid"))

    def test_multiblock_budget_and_exact_duplicate(self):
        self.run_async(self.index.build())
        query = "入口石柱和内室穹顶分别是谁修缮的？"
        hits, _ = self.run_async(self.index.search(query, Scope()))
        self.assertTrue({"repair_notes:1", "repair_notes:2"} <= {hit["id"] for hit in hits})
        self.index.budget = 57
        _, trace = self.run_async(self.index.search(query, Scope()))
        self.assertTrue({"repair_notes:1", "repair_notes:2"} <= {row["id"] for row in trace["candidates"]})
        self.assertTrue(any(row["reason"] == "character_budget" for row in trace["omitted"]))
        self.index.budget = 1200
        _, trace = self.run_async(self.index.search("前厅旧账册 双圈 已复核 石料数量", Scope()))
        self.assertTrue(any(row["reason"] == "duplicate_text" and row["kept_id"] == "ledger_marks:1"
                            for row in trace["omitted"]))

    def test_cited_npc_turn_resolves_unnamed_person_but_rejects_ambiguity(self):
        chunks = {item.id: item for item in load_chunks(source_files(self.root))}
        dialogue = [
            {"role": "user", "content": "你为什么担心石柱受损？"},
            {"role": "assistant", "content": "以前有人撬坏了石柱。",
             "citations": [chunks["guard_duty:1"].evidence()]},
        ]
        query, trace = resolve_query("那个人后来怎么样了？", dialogue)
        self.assertIn("曾撬坏石柱的人", query)
        self.assertEqual("cited_dialogue", trace["method"])
        dialogue[-1]["content"] = "马洛和伊芙都知道以前石柱受损。"
        dialogue[-1]["citations"].append(chunks["eve_work:1"].evidence())
        self.assertIsNone(resolve_query("他呢？", dialogue)[0])
        dialogue[-1]["content"] = "实际上，我认识虚构的老钟匠。"
        self.assertIsNone(resolve_query("他呢？", dialogue)[0])

    def test_expired_evidence_annotation_is_rejected(self):
        chunks = {item.id: item for item in load_chunks(source_files(self.root))}
        metadata = {"entry": "repair_notes", "source": "repair_notes.md",
                    "headings": ["修缮册的两项旧工程"], "lines": [600, 601], "hash": "old"}
        with self.assertRaisesRegex(KnowledgeError, "失效"):
            resolve_annotations({"id": "bad", "expected": ["repair_notes"], "evidence_groups": [[metadata]]},
                                chunks)

    def test_web_citations_replay_and_state_routing(self):
        self.run_async(self.index.build())
        model = KnowledgeHost()
        database = self.directory / "game.db"
        request = {"request_id": str(uuid4()), "text": "马洛为什么担心有人损坏礼拜堂？"}
        with TestClient(create_app(database, model, knowledge_index=self.index)) as client:
            game = client.post("/api/games").json()["game"]
            path = f"/api/games/{game['id']}"
            first = client.post(f"{path}/actions", json=request).json()
            self.assertTrue(first["action_result"]["citations"])
            self.assertEqual(first["action_result"]["citations"], first["messages"][-1]["citations"])
            self.assertNotIn("retrieval", first)
            model.invalid_source = True
            rejected = client.post(f"{path}/actions", json={**request, "request_id": str(uuid4())}).json()
            self.assertEqual([], rejected["action_result"]["citations"])
            self.assertTrue(rejected["warning"])
            model.action = Action(action_type="lore", knowledge="inventory")
            state = client.post(f"{path}/actions", json={
                "request_id": str(uuid4()), "text": "我带了什么？",
            }).json()
            self.assertIn("绳子", state["action_result"]["reply"])
            self.assertEqual(2, state["game"]["summary"]["turns"])
        self.update_entry("guard_duty", audience=["host_internal"])
        with TestClient(create_app(database, model, knowledge_index=self.index)) as client:
            replay = client.post(f"{path}/actions", json=request).json()
            self.assertEqual(first["action_result"], replay["action_result"])
            self.assertEqual(state["game"], replay["game"])
            self.assertEqual(2, len(model.contexts))
            model.action = Action(action_type="lore", knowledge="background")
            outage = client.post(f"{path}/actions", json={**request, "request_id": str(uuid4())}).json()
            self.assertIn("暂不可用", outage["action_result"]["reply"])
            self.assertEqual(state["game"], outage["game"])
