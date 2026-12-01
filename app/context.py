from .content import CONTENT, target_item_id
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
            "tools": {item: CONTENT["items"][item] for item in state.inventory
                      if CONTENT["items"].get(item, {}).get("capabilities")},
            "known_facts": state.known_facts,
            "flags": state.flags,
            "attempted_checks": state.attempted_checks,
        },
        "scene": {
            "name": scene["name"],
            "description": describe_scene(state),
            "targets": {
                key: value["name"]
                for key, value in scene["targets"].items()
                if target_item_id(key, value) not in state.inventory
            },
            "known_environment": {
                key: value for key, value in scene["targets"].items()
                if value.get("capabilities")
                and (not value.get("known_fact") or value["known_fact"] in state.known_facts)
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
                    "skill": value.get("skill"),
                    "preparation": value.get("preparation"),
                }
                for key, value in scene["interactions"].items()
            },
        },
        "recent_messages": [
            {"role": message["role"], "content": message["content"]}
            for message in messages[-6:]
        ],
    }
