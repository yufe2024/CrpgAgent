import argparse
import asyncio
import os
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.config import Settings
from app.content import CONTENT
from app.engine import describe_scene
from app.llm import LiveModel, ModelError
from app.rules import check_text
from app.schemas import Action, ActionRequest, GameState
from app.service import GameService
from app.storage import GameStore, StaleGameState
from app.view import scene_actions


async def play(service: GameService, store: GameStore, state: GameState) -> None:
    history = []
    print(f"存档 ID：{state.id}")
    while True:
        scene = CONTENT["scenes"][state.location]
        print(f'\n{scene["name"]} | 第 {state.turn_count} 回合 | {state.game_minutes} 分钟')
        if state.quest_status == "complete":
            print("委托已完成。")
            return
        print(describe_scene(state))
        actions = scene_actions(state)
        for index, (label, _) in enumerate(actions, 1):
            print(f"{index}. {label}")
        try:
            value = input("输入编号、自然语言或 q 退出：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if value.lower() == "q":
            return
        if not value:
            continue
        try:
            if value.isascii() and value.isdecimal():
                if len(value) > len(str(len(actions))) or not 1 <= int(value) <= len(actions):
                    print("请输入菜单中的编号。")
                    continue
                label, action = actions[int(value) - 1]
                request = ActionRequest(request_id=uuid4(), action=action)
            else:
                label = value
                request = ActionRequest(request_id=uuid4(), text=value)
            result = await service.act(state, request, history)
        except ValidationError:
            print("请输入 1 至 1000 个字符。")
            continue
        except ModelError as error:
            print(error)
            continue
        except StaleGameState as error:
            print(error)
            state = store.load(state.id)
            if state is None:
                return
            history.clear()
            continue

        state = result["state"]
        outcome = result["outcome"]
        reply = result.get("reply", outcome.text)
        print(reply)
        if outcome.block and outcome.block.text != reply:
            print(outcome.block.text)
        if outcome.check:
            print(check_text(outcome.check))
        if result["flavor"]:
            print(result["flavor"])
        if result["warning"]:
            print(result["warning"])
        for citation in result.get("citations", []):
            print(f"依据 · {citation['title']}（{citation['attribution']}）")
        history = [*history, {"role": "user", "content": label, "npc_id": result.get("npc_id"),
                              "knowledge_subject": result.get("knowledge_subject")},
                   {"role": "assistant", "content": reply, "npc_id": result.get("npc_id"),
                    "knowledge_subject": result.get("knowledge_subject"), "citations": result.get("citations", []),
                    "check": outcome.check.model_dump() if outcome.check else None}][-20:]


async def main() -> int:
    parser = argparse.ArgumentParser(description=CONTENT["title"])
    parser.add_argument("--db", default="adventrue.db", help="SQLite 存档路径")
    parser.add_argument("--resume", type=UUID, help="要读取的存档 ID")
    args = parser.parse_args()

    store = GameStore(args.db)
    model = None
    if os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY"):
        model = LiveModel(Settings.from_environment())
    service = GameService(model, store)
    try:
        if args.resume:
            state = store.load(str(args.resume))
            if state is None:
                parser.exit(1, "找不到这份存档。\n")
        else:
            state = service.create_game()
            print(CONTENT["opening"])
        await play(service, store, state)
        return 0
    finally:
        if model is not None:
            await model.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
