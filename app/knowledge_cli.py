import argparse
import asyncio
import json
from pathlib import Path

from .knowledge import SUBJECTS, Chunk, KnowledgeError, Scope, build_query, resolve_query
from .knowledge_index import MODES, KnowledgeIndex
from .storage import GameStore

QUESTIONS = Path(__file__).resolve().parents[1] / "evaluation" / "knowledge_questions_v2.json"


def scope_for(question):
    return Scope(adventure=question.get("adventure", "white_oak"), subject=question["subject"],
                 facts=frozenset(question.get("facts", [])), flags=frozenset(question.get("flags", [])),
                 entities=tuple(question.get("entities", [])))


def resolve_annotations(item, catalog):
    groups = []
    for group in item.get("evidence_groups", []):
        ids = set()
        for locator in group:
            matched = [chunk.id for chunk in catalog.values() if {
                "entry": chunk.entry["id"], "source": chunk.source, "headings": chunk.headings,
                "lines": [chunk.start, chunk.end], "hash": chunk.hash,
            } == locator]
            if len(matched) != 1:
                raise KnowledgeError(f"{item['id']} 的证据定位已经失效。")
            ids.update(matched)
        if not ids:
            raise KnowledgeError(f"{item['id']} 含空证据组。")
        groups.append(ids)
    if item["expected"] and not groups:
        raise KnowledgeError(f"{item['id']} 缺少必需证据组。")
    return groups


async def evaluate(index, dataset, mode, split, *, legacy_query=False):
    manifest, snapshot = index.snapshot()
    if dataset.get("source") != manifest["source"]:
        raise KnowledgeError("评估标注与语料版本不匹配。")
    catalog = {row[0]["id"]: Chunk(**row[0]) for row in snapshot}
    rows = []
    for item in dataset["items"]:
        if split != "all" and split != item["split"]:
            continue
        if legacy_query:
            query = build_query(item["question"], item.get("previous", []))
        else:
            dialogue = item.get("dialogue") or [
                {"role": "user", "content": value} for value in item.get("previous", [])
            ]
            query, _ = resolve_query(item["question"], dialogue)
        groups = resolve_annotations(item, catalog)
        if item["route"] != "background":
            rows.append({"id": item["id"], "status": "not_ranked", "route": item["route"]})
            continue
        scope = scope_for(item)
        if any(not scope.allows(catalog[key]) for group in groups for key in group):
            raise KnowledgeError(f"{item['id']} 的标注包含该主体不可读的证据。")
        if query is None:
            hits, trace = [], {"candidates": [], "context_characters": 0, "seconds": 0, "usage": {}}
        else:
            hits, trace = await index.search(query, scope, mode)
        expected = set(item["expected"])
        final_ids = {hit["id"] for hit in hits}
        candidate_ids = {row["id"] for row in trace["candidates"]}
        actual = list(dict.fromkeys(catalog[hit["id"]].entry["id"] for hit in hits))
        forbidden = set(item["forbidden"])
        unauthorized = {key for key in candidate_ids | final_ids
                        if not scope.allows(catalog[key]) or catalog[key].entry["id"] in forbidden}
        first = next((rank for rank, key in enumerate(actual, 1) if key in expected), None)
        candidate_coverage = sum(bool(group & candidate_ids) for group in groups) / len(groups) if groups else None
        final_coverage = sum(bool(group & final_ids) for group in groups) / len(groups) if groups else None
        rows.append({
            "id": item["id"], "split": item["split"], "query": query,
            "retrieved": actual, "evidence_ids": [hit["id"] for hit in hits], "expected": item["expected"],
            "recall": len(expected.intersection(actual)) / len(expected) if expected else None,
            "first_relevant": first, "forbidden_candidates": len(candidate_ids & unauthorized),
            "forbidden_evidence": len(final_ids & unauthorized),
            "candidate_coverage": candidate_coverage, "final_coverage": final_coverage,
            "complete_evidence": final_coverage == 1 if groups else None,
            "assessment": ("not_retrieved" if not hits else "related_without_answer"
                           if not final_coverage else "partial" if item["partial"] or final_coverage < 1
                           else "sufficient_by_annotation"),
            "omitted": trace.get("omitted", []),
            "embedding_calls": trace.get("embedding_calls", int(mode != "keyword" and bool(candidate_ids))),
            "no_answer_evidence": bool(actual) if item["no_answer"] else None,
            "partial": item["partial"], "characters": trace["context_characters"],
            "seconds": trace["seconds"], "usage": trace["usage"],
        })
    positive = [row for row in rows if row.get("recall") is not None]
    unknown = [row for row in rows if row.get("no_answer_evidence") is not None]
    ranked = [row for row in rows if "seconds" in row]
    covered = [row for row in rows if row.get("final_coverage") is not None]
    return {
        "mode": mode, "status": "ran", "k": index.top_k, "dataset_version": dataset["version"],
        "split": split, "manifest": manifest,
        "config": {"candidate_k": getattr(index, "candidate_k", index.top_k), "evidence_k": index.top_k,
                   "per_entry": getattr(index, "per_entry", 1), "budget": index.budget, "rrf": index.rrf},
        "ranked": len(ranked), "positive": len(positive), "no_answer": len(unknown),
        "entry_recall_at_k": sum(row["recall"] for row in positive) / len(positive) if positive else None,
        "entry_hit_at_k": sum(bool(row["first_relevant"]) for row in positive) / len(positive) if positive else None,
        "entry_mrr_at_k": sum(1 / row["first_relevant"] if row["first_relevant"] else 0
                        for row in positive) / len(positive) if positive else None,
        "candidate_group_coverage": sum(row["candidate_coverage"] for row in covered) / len(covered) if covered else None,
        "final_group_coverage": sum(row["final_coverage"] for row in covered) / len(covered) if covered else None,
        "complete_evidence_rate": sum(row["complete_evidence"] for row in covered) / len(covered) if covered else None,
        "embedding_calls": sum(row.get("embedding_calls", 0) for row in rows),
        "no_answer_evidence_rate": sum(row["no_answer_evidence"] for row in unknown) / len(unknown) if unknown else None,
        "unauthorized_candidates": sum(row.get("forbidden_candidates", 0) for row in rows),
        "unauthorized_evidence": sum(row.get("forbidden_evidence", 0) for row in rows),
        "mean_seconds": sum(row["seconds"] for row in ranked) / len(ranked) if ranked else None,
        "mean_context_characters": sum(row["characters"] for row in ranked) / len(ranked) if ranked else None,
        "questions": rows,
    }


async def run(args, index):
    if args.command == "build":
        return await index.build(vectors=args.vectors or args.rebuild_vectors,
                                 rebuild_vectors=args.rebuild_vectors)
    if args.command == "query":
        scope = Scope(subject=args.subject, facts=frozenset(args.fact), flags=frozenset(args.flag))
        _, trace = await index.search(args.question, scope, args.mode)
        return trace
    if args.command == "trace":
        if not Path(args.database).is_file():
            raise KnowledgeError("存档文件不存在。")
        metadata = GameStore(args.database).action_metadata(args.game_id, args.request_id)
        return {"retrieval": metadata.get("retrieval"), "query_construction": metadata.get("query_construction"),
                "model_metrics": metadata.get("metrics", [])}
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    results = []
    for mode in MODES if args.mode == "all" else (args.mode,):
        try:
            results.append(await evaluate(index, dataset, mode, args.split))
        except KnowledgeError as error:
            results.append({"mode": mode, "status": "unavailable", "reason": str(error)})
    return results


def main():
    parser = argparse.ArgumentParser(description="白栎礼拜堂本地知识索引工具")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--vectors", action="store_true")
    build.add_argument("--rebuild-vectors", action="store_true")
    query = sub.add_parser("query")
    query.add_argument("question")
    query.add_argument("--subject", choices=sorted(SUBJECTS - {"host_internal"}), default="player")
    query.add_argument("--mode", choices=MODES, default="keyword")
    query.add_argument("--fact", action="append", default=[])
    query.add_argument("--flag", action="append", default=[])
    evaluation = sub.add_parser("evaluate")
    evaluation.add_argument("--dataset", type=Path, default=QUESTIONS)
    evaluation.add_argument("--mode", choices=(*MODES, "all"), default="all")
    evaluation.add_argument("--split", choices=("dev", "holdout", "all"), default="all")
    trace = sub.add_parser("trace")
    trace.add_argument("database")
    trace.add_argument("game_id")
    trace.add_argument("request_id")
    args = parser.parse_args()
    try:
        result = asyncio.run(run(args, KnowledgeIndex.from_environment()))
    except (KnowledgeError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
