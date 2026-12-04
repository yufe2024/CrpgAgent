import json
import math
import os
import sqlite3
from contextlib import closing
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import perf_counter

import httpx

from .knowledge import (
    CHUNK_VERSION, LEXICAL_VERSION, ROOT, Chunk, KnowledgeError, Scope,
    chunk_terms, digest, lexical, load_chunks, source_files, source_hash,
)

MODES = ("keyword", "vector", "hybrid")


@dataclass(frozen=True)
class Embedding:
    endpoint: str
    model: str
    key: str = field(repr=False)
    timeout: float = 15

    @classmethod
    def from_environment(cls):
        endpoint = os.getenv("EMBEDDING_BASE_URL")
        model = os.getenv("EMBEDDING_MODEL")
        key = os.getenv("EMBEDDING_API_KEY")
        return cls(endpoint, model, key or "") if endpoint and model else None

    @property
    def identity(self):
        return digest(json.dumps([self.endpoint.rstrip("/"), self.model, "plain-text-1"]))

    async def encode(self, texts):
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    self.endpoint.rstrip("/") + "/embeddings",
                    headers={"Authorization": f"Bearer {self.key}"} if self.key else {},
                    json={"model": self.model, "input": texts},
                )
                response.raise_for_status()
                data = response.json()
            rows = sorted(data["data"], key=lambda row: row["index"])
            if [row["index"] for row in rows] != list(range(len(texts))):
                raise ValueError("embedding indices")
            return [row["embedding"] for row in rows], data.get("usage", {})
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise KnowledgeError("向量服务请求失败或返回格式不正确。") from error


def normalize(values):
    if (not isinstance(values, list) or not values or
            any(type(value) not in {float, int} or not math.isfinite(value) for value in values)):
        raise KnowledgeError("向量必须由有限数值构成。")
    norm = math.hypot(*values)
    if not norm or not math.isfinite(norm):
        raise KnowledgeError("向量长度无效。")
    return [value / norm for value in values]


class KnowledgeIndex:
    def __init__(self, path, *, root=ROOT, embedding=None, limit=360, top_k=5, candidate_k=5,
                 per_entry=2, rrf=60, budget=1200):
        if min(top_k, candidate_k, per_entry, rrf, budget) < 1:
            raise KnowledgeError("检索参数必须为正整数。")
        self.path = Path(path)
        self.root = Path(root)
        self.embedding = embedding
        self.limit = limit
        self.top_k = top_k
        self.candidate_k = candidate_k
        self.per_entry = per_entry
        self.rrf = rrf
        self.budget = budget

    @classmethod
    def from_environment(cls):
        try:
            return cls(os.getenv("CRPG_KNOWLEDGE_INDEX", ".knowledge-index.db"),
                       embedding=Embedding.from_environment(),
                       top_k=int(os.getenv("CRPG_EVIDENCE_K", "5")),
                       candidate_k=int(os.getenv("CRPG_CANDIDATE_K", "5")),
                       per_entry=int(os.getenv("CRPG_ENTRY_K", "2")),
                       budget=int(os.getenv("CRPG_EVIDENCE_BUDGET", "1200")))
        except ValueError as error:
            raise KnowledgeError("知识检索限额须为正整数。") from error

    def open_existing(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    async def build(self, *, vectors=False, rebuild_vectors=False):
        if vectors and self.embedding is None:
            raise KnowledgeError("向量模式尚未配置 embedding。")
        files = source_files(self.root)
        chunks = load_chunks(files, self.limit)
        identity = self.embedding.identity if vectors else None
        manifest = {"source": source_hash(files), "chunk_version": CHUNK_VERSION,
                    "lexical_version": LEXICAL_VERSION, "limit": self.limit,
                    "embedding": identity, "embedding_model": self.embedding.model if vectors else None,
                    "dimension": None}
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS knowledge_snapshot (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS embedding_cache (
                    identity TEXT NOT NULL, text_hash TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY (identity, text_hash)
                );
            """)
            texts = {chunk.hash: chunk.text for chunk in chunks}
            cached = {}
            fresh = {}
            if vectors:
                if not rebuild_vectors:
                    cached = {key: normalize(json.loads(payload)) for key, payload in db.execute(
                        "SELECT text_hash, payload FROM embedding_cache WHERE identity = ?", (identity,)
                    ) if key in texts}
                missing = [key for key in texts if key not in cached]
                for start in range(0, len(missing), 32):
                    batch = missing[start:start + 32]
                    values, _ = await self.embedding.encode([texts[key] for key in batch])
                    if len(values) != len(batch):
                        raise KnowledgeError("返回的向量数与文本数不同。")
                    fresh.update({key: normalize(value) for key, value in zip(batch, values)})
                cached.update(fresh)
                dimensions = {len(vector) for vector in cached.values()}
                if len(dimensions) != 1:
                    raise KnowledgeError("向量维度不一致，请使用 --rebuild-vectors 重建。")
                manifest["dimension"] = dimensions.pop()
            manifest["version"] = digest(json.dumps(manifest, sort_keys=True))[:16]
            snapshot = {"manifest": manifest, "rows": [
                [asdict(chunk), chunk_terms(chunk), cached.get(chunk.hash)] for chunk in chunks
            ]}
            if manifest["source"] != source_hash(source_files(self.root)):
                raise KnowledgeError("构建期间源文件发生变化，请重新建立索引。")
            with db:
                if rebuild_vectors and vectors:
                    db.execute("DELETE FROM embedding_cache WHERE identity = ?", (identity,))
                db.executemany("INSERT OR REPLACE INTO embedding_cache VALUES (?, ?, ?)",
                               [(identity, key, json.dumps(vector)) for key, vector in fresh.items()])
                db.execute("INSERT OR REPLACE INTO knowledge_snapshot VALUES (1, ?)",
                           (json.dumps(snapshot, ensure_ascii=False),))
        return {**manifest, "chunks": len(chunks), "embedded_texts": len(fresh)}

    def snapshot(self):
        try:
            with closing(self.open_existing()) as db:
                row = db.execute("SELECT payload FROM knowledge_snapshot WHERE id=1").fetchone()
            if row is None:
                raise KnowledgeError("知识索引未建立。")
            data = json.loads(row[0])
            manifest = data["manifest"]
            if (manifest["source"] != source_hash(source_files(self.root))
                    or manifest["chunk_version"] != CHUNK_VERSION
                    or manifest["lexical_version"] != LEXICAL_VERSION or manifest["limit"] != self.limit):
                raise KnowledgeError("知识索引已过期，请重新构建。")
            return manifest, data["rows"]
        except (sqlite3.Error, ValueError, OSError, KeyError) as error:
            raise KnowledgeError("知识索引无法读取，请先构建索引。") from error

    async def search(self, query, scope: Scope, mode="keyword"):
        start = perf_counter()
        if mode not in MODES:
            raise KnowledgeError("未知检索模式。")
        if mode != "keyword" and self.embedding is None:
            raise KnowledgeError("向量模式尚未配置 embedding。")
        manifest, rows = self.snapshot()
        allowed = []
        for raw, terms, vector in rows:
            chunk = Chunk(**raw)
            if scope.allows(chunk):
                allowed.append((chunk, terms, vector))
        by_id = {chunk.id: chunk for chunk, _, _ in allowed}
        if mode != "keyword" and manifest["embedding"] != self.embedding.identity:
            raise KnowledgeError("向量索引缺失或模型身份已更改，请重新构建。")
        word_scores = lexical(query, allowed) if mode != "vector" else {}
        related = set(scope.entities)
        vector_scores = {}
        usage = {}
        if mode != "keyword" and allowed:
            vectors, reported = await self.embedding.encode([query])
            if len(vectors) != 1:
                raise KnowledgeError("查询需恰好返回一个向量。")
            vector = normalize(vectors[0])
            if len(vector) != manifest["dimension"]:
                raise KnowledgeError("查询向量维度与索引不同，请重新构建。")
            usage = {key: value for key, value in reported.items() if type(value) is int} if isinstance(reported, dict) else {}
            for chunk, _, stored in allowed:
                if not stored or len(stored) != len(vector):
                    raise KnowledgeError("索引向量维度无效。")
                vector_scores[chunk.id] = math.fsum(x * y for x, y in zip(vector, stored))
        ranks = []
        for scores, weight in ((word_scores, 0.08), (vector_scores, 0.01)):
            ranking = sorted(scores, key=lambda key: (
                -(scores[key] + weight * bool(related.intersection(by_id[key].entry["entities"]))), key
            ))[:self.candidate_k]
            ranks.append({key: rank for rank, key in enumerate(ranking, 1)})
        fused = {key: sum(1 / (self.rrf + rank[key]) for rank in ranks if key in rank)
                 for key in ranks[0].keys() | ranks[1].keys()}
        ordered = sorted(fused, key=lambda key: (-fused[key], key))
        hits = []
        counts = Counter()
        seen = {}
        omitted = []
        remaining = self.budget
        for key in ordered:
            chunk = by_id[key]
            size = len(chunk.text) + len(chunk.entry["title"]) + len(chunk.entry["attribution"])
            parent = chunk.entry["id"]
            signature = (chunk.hash, *(json.dumps(chunk.entry[field], sort_keys=True)
                         for field in ("kind", "attribution", "audience", "required_facts", "required_flags")))
            if signature in seen:
                omitted.append({"id": key, "reason": "duplicate_text", "kept_id": seen[signature]})
            elif counts[parent] >= self.per_entry:
                omitted.append({"id": key, "reason": "entry_limit"})
            elif len(hits) >= self.top_k:
                omitted.append({"id": key, "reason": "evidence_limit"})
            elif size > remaining:
                omitted.append({"id": key, "reason": "character_budget"})
            else:
                hits.append(chunk.evidence())
                seen[signature] = key
                counts[parent] += 1
                remaining -= size
        trace = {
            "query": query, "scope": scope.fingerprint(), "subject": scope.subject,
            "mode": mode, "version": manifest["version"], "embedding_model": manifest["embedding_model"],
            "dimension": manifest["dimension"], "usage": usage,
            "seconds": round(perf_counter() - start, 6),
            "candidates": [{"id": key, "keyword_rank": ranks[0].get(key), "vector_rank": ranks[1].get(key),
                            "keyword_score": word_scores.get(key), "vector_score": vector_scores.get(key),
                            "rrf": fused[key]} for key in ordered],
            "evidence": [hit["id"] for hit in hits], "omitted": omitted,
            "embedding_calls": int(mode != "keyword" and bool(allowed)),
            "context_characters": self.budget - remaining,
        }
        return hits, trace
