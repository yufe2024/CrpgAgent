import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

from app.knowledge import KnowledgeError
from app.knowledge_cli import QUESTIONS, evaluate
from app.knowledge_index import MODES, KnowledgeIndex

BASELINE = "0fcc684"


def legacy_index():
    module = ModuleType("app._comparison_baseline")
    sys.modules[module.__name__] = module
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE}:app/knowledge_index.py"], encoding="utf-8",
        cwd=QUESTIONS.parents[1],
    )
    exec(compile(source, f"{BASELINE}:app/knowledge_index.py", "exec"), module.__dict__)
    return module.KnowledgeIndex


async def compare(args):
    dataset = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    configured = KnowledgeIndex.from_environment()
    if configured.top_k != configured.candidate_k:
        raise KnowledgeError("旧版候选数与证据数共用一个参数，公平对照要求这两个数相等。")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "comparison.db"
        current = KnowledgeIndex(path, root=configured.root, limit=configured.limit,
                                 top_k=configured.top_k, candidate_k=configured.candidate_k,
                                 per_entry=configured.per_entry, rrf=configured.rrf,
                                 budget=configured.budget, embedding=configured.embedding)
        baseline = legacy_index()(path, root=current.root, limit=current.limit, top_k=current.top_k,
                                  rrf=current.rrf, budget=current.budget, embedding=current.embedding)
        build = await current.build(vectors=args.vectors)
        output = {}
        for label, index in (("baseline", baseline), ("optimized", current)):
            runs = []
            for mode in MODES:
                for split in ("dev", "holdout", "all"):
                    if mode != "keyword" and not args.vectors:
                        runs.append({"mode": mode, "split": split, "status": "not_run",
                                     "reason": "本次未启用真实 embedding"})
                    else:
                        runs.append(await evaluate(index, dataset, mode, split, legacy_query=label == "baseline"))
            output[label] = runs
        return {"baseline_commit": BASELINE, "dataset_version": dataset["version"],
                "index_build": build, "comparisons": output}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--vectors", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(asyncio.run(compare(args)), ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
