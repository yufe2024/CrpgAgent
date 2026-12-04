import argparse
import asyncio
import json
from pathlib import Path

from .knowledge import SUBJECTS, KnowledgeError, Scope, build_query
from .knowledge_index import MODES, KnowledgeIndex
from .storage import GameStore

QUESTIONS = Path(__file__).resolve().parents[1] / "evaluation" / "knowledge_questions.json"


def scope_for(question):
    return Scope(adventure=question.get("adventure", "white_oak"), subject=question["subject"],
                 facts=frozenset(question.get("facts", [])), flags=frozenset(question.get("flags", [])),
                 entities=tuple(question.get("entities", [])))


async def evaluate(index, dataset, mode, split):
    rows = []
    for item in dataset["items"]:
        if split != "all" and split != item["split"]:
            continue
        query = build_query(item["question"], item.get("previous", []))
        if item["route"] != "background" or query is None:
            rows.append({"id": item["id"], "status": "not_ranked", "route": item["route"]})
            continue
        hits, trace = await index.search(query, scope_for(item), mode)
        expected = set(item["expected"])
        actual = [hit["id"].split(":")[0] for hit in hits]
        candidates = {row["id"].split(":")[0] for row in trace["candidates"]}
        forbidden = set(item["forbidden"])
        first = next((rank for rank, key in enumerate(actual, 1) if key in expected), None)
        rows.append({
            "id": item["id"], "retrieved": actual, "expected": item["expected"],
            "recall": len(expected.intersection(actual)) / len(expected) if expected else None,
            "first_relevant": first, "forbidden_candidates": len(candidates & forbidden),
            "forbidden_evidence": len(set(actual) & forbidden),
            "no_answer_evidence": bool(actual) if item["no_answer"] else None,
            "partial": item["partial"], "characters": trace["context_characters"],
            "seconds": trace["seconds"], "usage": trace["usage"],
        })
    positive = [row for row in rows if row.get("recall") is not None]
    unknown = [row for row in rows if row.get("no_answer_evidence") is not None]
    ranked = [row for row in rows if "seconds" in row]
    manifest, _ = index.snapshot()
    return {
        "mode": mode, "status": "ran", "k": index.top_k, "dataset_version": dataset["version"],
        "split": split, "manifest": manifest,
        "ranked": len(ranked), "positive": len(positive), "no_answer": len(unknown),
        "recall_at_k": sum(row["recall"] for row in positive) / len(positive) if positive else None,
        "hit_at_k": sum(bool(row["first_relevant"]) for row in positive) / len(positive) if positive else None,
        "mrr_at_k": sum(1 / row["first_relevant"] if row["first_relevant"] else 0
                        for row in positive) / len(positive) if positive else None,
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
        return {"retrieval": metadata.get("retrieval"), "model_metrics": metadata.get("metrics", [])}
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
