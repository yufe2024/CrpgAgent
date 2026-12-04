from .content import CONTENT, target_item_id
from .engine import can_move, describe_scene, interaction_block
from .rules import ABILITIES, SKILLS, ability_modifier
from .schemas import Action, GameState


def scene_actions(state: GameState) -> list[tuple[str, Action]]:
    scene = CONTENT["scenes"][state.location]
    actions = [("观察周围", Action(action_type="look"))]
    for target_id, target in scene["targets"].items():
        if target_item_id(target_id, target) in state.inventory:
            continue
        name = target["name"]
        actions.append((f"观察{name}", Action(action_type="look", target_id=target_id)))
        if "talk" in target:
            actions.append((f"与{name}交谈", Action(action_type="talk", target_id=target_id)))
        if target.get("item"):
            actions.append((f"拾取{name}", Action(action_type="take", target_id=target_id)))
    for interaction_id, interaction in scene["interactions"].items():
        if interaction_block(state, interaction_id, interaction):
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


def player_view(state: GameState) -> dict:
    scene = CONTENT["scenes"][state.location]
    character = state.character
    return {
        "id": state.id,
        "objective": CONTENT["objective"],
        "quest_status": state.quest_status,
        "entrance_permission": state.flags.get("entrance_open", False),
        "guard_permission": state.guard_permission,
        "first_entry": state.first_entry,
        "location": {
            "name": scene["name"],
            "eyebrow": scene["eyebrow"],
            "description": describe_scene(state),
            "image": f'/static/images/{scene["image"]}',
        },
        "character": {
            "name": character.name,
            "identity": character.identity,
            "abilities": [
                {"name": ABILITIES[ability], "score": score, "modifier": ability_modifier(score)}
                for ability, score in character.abilities.items()
            ],
            "skills": [SKILLS[skill][0] for skill in character.skills],
        },
        "inventory": [{"id": item_id, **CONTENT["items"][item_id]} for item_id in state.inventory],
        "known_facts": state.known_facts,
        "facts": {fact: CONTENT["facts"][fact] for fact in state.known_facts},
        "summary": {
            "turns": state.turn_count,
            "minutes": state.game_minutes,
            "checks": state.check_count,
            "successes": state.checks_succeeded,
        },
        "map": [
            {
                "id": place,
                "name": CONTENT["scenes"][place]["name"],
                "current": place == state.location,
                "accessible": can_move(state, place),
            }
            for place in CONTENT["scene_order"]
        ],
        "suggestions": [
            {"label": label, "action": action.model_dump(exclude_none=True)}
            for label, action in scene_actions(state)
        ] if state.quest_status == "active" else [],
    }
