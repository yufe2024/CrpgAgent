from .content import CONTENT, target_item_id
from .engine import describe_scene
from .schemas import GameState


def response_context(before, after, action, outcome, text, history):
    scene = CONTENT["scenes"][after.location]
    npc = None
    if outcome.accepted and action.action_type == "talk":
        npc = scene["targets"].get(action.target_id, {}).get("npc")
    context = {
        "player_input": text,
        "action": {"type": action.action_type, "target_id": action.target_id,
                   "interaction_id": action.interaction_id},
        "scene": {"name": scene["name"], "description": describe_scene(after)},
        "result": {"executed": outcome.accepted,
                   "check_failed": outcome.check is not None and not outcome.check.success,
                   "reason": outcome.block.code if outcome.block else None,
                   "fact": outcome.text if npc is None else "双方已交谈；没有授予物品或改变许可。",
                   "check": outcome.check.model_dump() if outcome.check else None},
    }
    if outcome.preparation is not None:
        plan = outcome.preparation
        original_scene = CONTENT["scenes"][before.location]
        item = CONTENT["items"].get(plan.item_id)
        target = original_scene["targets"].get(plan.environment_id)
        known = target and (not target.get("known_fact") or target["known_fact"] in before.known_facts)
        ruling = outcome.ruling
        context["preparation"] = {
            "method": plan.method,
            "held_tool": item["name"] if item and plan.item_id in before.inventory else None,
            "known_environment": target["name"] if known else None,
            "ruling": {"decision": ruling.decision, "unverified_reason": ruling.reason} if ruling else None,
        }
    if npc is not None:
        context["npc"] = {**npc, "explicit_permission": before.guard_permission,
                          "alert": before.flags.get("guard_alert", False)}
        context["recent_dialogue"] = [
            {"role": message["role"], "content": message["content"]}
            for message in history if message.get("npc_id") == action.target_id
        ][-6:]
    else:
        context["entry"] = {"before": before.first_entry, "after": after.first_entry,
                            "explicit_permission": after.guard_permission}
        context["changes"] = {
            key: value for key, value in outcome.changes.items()
            if key in {"location", "inventory", "quest_status", "game_minutes"}
        }
        context["recent_messages"] = [
            {"role": message["role"], "content": message["content"]}
            for message in history[-6:]
        ]
    return context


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
