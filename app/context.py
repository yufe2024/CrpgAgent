from .content import CONTENT
from .engine import describe_scene
from .schemas import GameState


def interpretation_context(
    state: GameState, text: str, messages: list[dict]
) -> dict:
    scene = CONTENT["scenes"][state.location]

    return {
        "player_input": text,
        "state": {
            "location": state.location,
            "inventory": state.inventory,
            "known_facts": state.known_facts,
            "flags": state.flags,
        },
        "scene": {
            "name": scene["name"],
            "description": describe_scene(state),
            "targets": {
                key: value["name"]
                for key, value in scene["targets"].items()
            },
            "exits": {
                key: CONTENT["scenes"][key]["name"]
                for key in scene["exits"]
            },
            # 提供可识别的交互，不把成功文案和效果交给解析模型
            "interactions": {
                key: {
                    "label": value["label"],
                    "target_id": value["target_id"],
                }
                for key, value in scene["interactions"].items()
            },
        },
        "recent_messages": [
            {"role": message["role"], "content": message["content"]}
            for message in messages[-6:]
        ],
    }