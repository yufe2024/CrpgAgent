import argparse
import asyncio
import os
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.config import Settings
from app.content import CONTENT
from app.engine import can_move, describe_scene
from app.llm import LiveModel, ModelError
from app.rules import check_text
from app.schemas import Action, ActionRequest, GameState
from app.service import GameService
from app.storage import GameStore, StaleGameState


def scene_actions(state: GameState) -> list[tuple[str, Action]]:
    scene = CONTENT["scenes"][state.location]
    actions = [("观察周围", Action(action_type="look"))]
    for target_id, target in scene["targets"].items():
        if target.get("item") and target_id in state.inventory:
            continue
        name = target["name"]
        actions.append((f"观察{name}", Action(action_type="look", target_id=target_id)))
        if "talk" in target:
            actions.append((f"与{name}交谈", Action(action_type="talk", target_id=target_id)))
        if target.get("item"):
            actions.append((f"拾取{name}", Action(action_type="take", target_id=target_id)))
    for interaction_id, interaction in scene["interactions"].items():
        fact = interaction.get("requires_fact")
        if interaction_id in state.attempted_checks or (fact and fact not in state.known_facts):
            continue
        actions.append((
            interaction["label"],
            Action(action_type="interact", target_id=interaction["target_id"],
                   interaction_id=interaction_id),
        ))
    for destination in scene["exits"]:
        if can_move(state, destination):
            actions.append((
                f'前往{CONTENT["scenes"][destination]["name"]}',
                Action(action_type="move", target_id=destination),
            ))
    return actions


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
        print(outcome.text)
        if outcome.check:
            print(check_text(outcome.check))
        if result["flavor"]:
            print(result["flavor"])
        if result["warning"]:
            print(result["warning"])
        history = [*history, {"role": "user", "content": label},
                   {"role": "assistant", "content": outcome.text}][-6:]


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
