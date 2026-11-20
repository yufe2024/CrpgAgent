from .content import CONTENT
from .schemas import GameState
from .rules import roll_d20, skill_check
from .schemas import Action, GameState, Outcome


def meets_conditions(state:GameState,conditions:dict)->bool:
    for flag in conditions.get("requires_flags",[]):
        if not state.flags.get(flag,False):
            return False

    for item_id in conditions.get("requries_items",[]):
        if item_id not in state.inventory:
            return False
    return True

def describe_scene(state:GameState)->str:
    scene= CONTENT["scenes"][state.location]

    for variant in scene.get("description_variants",[]):
        if meets_conditions(state,variant["when"]):
            return variant["text"]
    return scene["description"]

def can_move(state:GameState,destination:str)->bool:
    scene=CONTENT["scenes"][state.location]
    route=scene["exits"].get(destination)

    if route is None:
        return False

    return meets_conditions(state,route)

def apply_effects(state:GameState,effects:dict)->None:
    state.flags.update(effects.get("set_flags",{}))

    if "location" in effects:
        state.location=effects["location"]



def resolve_interaction(
    state: GameState, action: Action, roll=roll_d20
) -> tuple[Outcome, int]:
    # 返回行动结果和耗时；拒绝的行动耗时为 0
    def reject(text):
        return Outcome(accepted=False, text=text), 0

    scene = CONTENT["scenes"][state.location]
    interaction = scene["interactions"].get(action.interaction_id)

    if interaction is None:
        return reject("这里没有这项交互。")

    if interaction["target_id"] != action.target_id:
        return reject("这项交互与所选目标不匹配。")

    required_fact = interaction.get("requires_fact")
    if required_fact and required_fact not in state.known_facts:
        return reject("你还没有发现这项行动所需的线索。")

    if action.interaction_id in state.attempted_checks:
        return reject("相同条件下已经尝试过这项检定，不能反复重掷。")

    check = None
    success = True

    # 没有 skill 的交互无需掷骰，默认成功
    if "skill" in interaction:
        check = skill_check(
            state.character,
            interaction["skill"],
            interaction["dc"],
            roll=roll,
        )
        success = check.success
        state.attempted_checks.append(action.interaction_id)
        state.check_count += 1
        state.checks_succeeded += int(success)

    result_key = "success" if success else "failure"
    effects = interaction.get(f"{result_key}_effects", {})
    apply_effects(state, effects)

    return (
        Outcome(text=interaction[result_key], check=check),
        interaction["minutes"],
    )


def execute(
        state:GameState,action:Action,roll=roll_d20
)->tuple[GameState,Outcome]:
    if state.quest_status=="complete":
        return state,Outcome(accepted=False,text="这次委托已完成")

    if action.action_type not in {"interact", "move", "look", "talk", "take"}:
        return state, Outcome(accepted=False, text="当前不支持这项行动。")
    if action.action_type not in {"interact", "move"}:
        return state, Outcome(accepted=False, text="当前不支持这项行动。")

    updated=state.model_copy(deep=True)

    if action.action_type == "interact":
        outcome, minutes = resolve_interaction(updated, action, roll=roll)
        if not outcome.accepted:
            return state, outcome
    elif action.action_type=="move":
        destination = action.target_id
        if destination is None or not can_move(state, destination):
            return state, Outcome(accepted=False, text="这条路目前无法通行。")

        updated.location = destination
        outcome = Outcome(text=describe_scene(updated))
        minutes = 1
    else:
        scene=CONTENT["scenes"][state.location]
        target_id=action.target_id
        taget=scene["targets"].get(target_id)
        minutes=1


        # 合法行动统一更新回合统计，包括检定失败的交互
        updated.version += 1
        updated.turn_count += 1
        updated.game_minutes += minutes

        before = state.model_dump()
        outcome.changes = {
            key: {"before": before[key], "after": value}
            for key, value in updated.model_dump().items()
            if before[key] != value
        }
        return updated,outcome
