from .content import CONTENT, target_item_id
from .rules import roll_d20, skill_check
from .schemas import Action, Block, GameState, Outcome, Ruling


def meets_conditions(state:GameState,conditions:dict)->bool:
    for flag in conditions.get("requires_flags",[]):
        if not state.flags.get(flag,False):
            return False

    for item_id in conditions.get("requires_items",[]):
        if item_id not in state.inventory:
            return False
    return True

def describe_scene(state:GameState)->str:
    scene= CONTENT["scenes"][state.location]

    for variant in scene.get("description_variants",[]):
        if meets_conditions(state,variant["when"]):
            return variant["text"]
    return scene["description"]


def interaction_block(state: GameState, interaction_id: str, interaction: dict) -> Block | None:
    if state.flags.get(interaction.get("blocked_by_flag"), False):
        if interaction_id == "show_note" and state.guard_permission is not True:
            return Block(code="already_done", text="入口已通行。当前试玩不支持补办许可。")
        return Block(code="already_done", text="这条路线已经打通，无需重复行动。")
    fact = interaction.get("requires_fact")
    if fact and fact not in state.known_facts:
        return Block(code="missing_fact", text="你还没有发现这项行动所需的线索。", reference=fact)
    if interaction_id in state.attempted_checks:
        return Block(code="already_attempted", text="这项检定已经尝试过，不能反复重掷。")
    return None


def blocked_outcome(block: Block, **fields) -> Outcome:
    return Outcome(accepted=False, text=block.text, block=block, **fields)


def preparation_context(state: GameState, action: Action) -> tuple[dict | None, Block | None]:
    plan = action.preparation
    scene = CONTENT["scenes"][state.location]
    if state.quest_status == "complete":
        return None, Block(code="already_done", text="这次委托已完成。")
    if action.action_type != "interact" or plan.interaction_id != action.interaction_id:
        return None, Block(code="invalid_target", text="准备方案必须对应一项明确的检定交互。")
    interaction = scene["interactions"].get(plan.interaction_id)
    if interaction is None or interaction["target_id"] != action.target_id:
        return None, Block(code="invalid_target", text="当前场景没有这项交互。")
    blocked = interaction_block(state, plan.interaction_id, interaction)
    if blocked:
        return None, blocked
    allowed = interaction.get("preparation")
    if not allowed or interaction.get("skill") != allowed["skill"] or plan.effect != "advantage":
        return None, Block(code="incompatible", text="这项检定不适用所申请的准备效果。")
    item = CONTENT["items"].get(plan.item_id)
    if item is None or plan.item_id not in state.inventory:
        return None, Block(code="missing_tool", text="背包里没有方案需要的工具。", reference=plan.item_id)
    environment = scene["targets"].get(plan.environment_id)
    if environment is None or (
        environment.get("known_fact") and environment["known_fact"] not in state.known_facts
    ):
        return None, Block(code="missing_environment", text="当前场景没有已确认的对应环境对象，请先观察。", reference=plan.environment_id)
    if (allowed["item_capability"] not in item.get("capabilities", [])
            or allowed["environment_capability"] not in environment.get("capabilities", [])):
        return None, Block(code="incompatible", text="工具或环境条件不适用于这项检定。")
    return {
        "preparation": plan.model_dump(),
        "item": item,
        "environment": environment,
        "interaction": {
            "label": interaction["label"],
            "skill": interaction["skill"],
            "target": scene["targets"][action.target_id]["description"],
        },
    }, None

def can_move(state:GameState,destination:str)->bool:
    scene=CONTENT["scenes"][state.location]
    route=scene["exits"].get(destination)

    if route is None:
        return False

    return meets_conditions(state,route)

def apply_effects(state:GameState,effects:dict)->None:
    state.flags.update(effects.get("set_flags",{}))

    if effects.get("guard_permission"):
        state.guard_permission = True
    if state.first_entry is None and "first_entry" in effects:
        state.first_entry = effects["first_entry"]
    if "location" in effects:
        state.location=effects["location"]



def resolve_interaction(
    state: GameState, action: Action, roll=roll_d20, *, advantage: bool = False
) -> tuple[Outcome, int]:
    # 返回行动结果和耗时；拒绝的行动耗时为 0
    def reject(text):
        return blocked_outcome(Block(code="invalid_target", text=text)), 0

    scene = CONTENT["scenes"][state.location]
    interaction = scene["interactions"].get(action.interaction_id)

    if interaction is None:
        return reject("这里没有这项交互。")

    if interaction["target_id"] != action.target_id:
        return reject("这项交互与所选目标不匹配。")

    blocked = interaction_block(state, action.interaction_id, interaction)
    if blocked:
        return blocked_outcome(blocked), 0

    check = None
    success = True

    # 没有 skill 的交互无需掷骰，默认成功
    if "skill" in interaction:
        check = skill_check(
            state.character,
            interaction["skill"],
            interaction["dc"],
            advantage=advantage,
            disadvantage=interaction.get("disadvantage", False),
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
        state:GameState,action:Action,roll=roll_d20,*, ruling: Ruling | None = None
)->tuple[GameState,Outcome]:
    plan = action.preparation
    if plan is not None:
        _, error = preparation_context(state, action)
        if error is None and (ruling is None or ruling.decision != "approve"):
            if ruling is None or ruling.decision == "clarify":
                error = Block(code="clarify", text="准备方法需要进一步确认。")
            else:
                error = Block(code="ruling_rejected", text="该准备方法未获批准，检定未执行。")
        if error is None and (not ruling.evidence or not set(ruling.evidence) <= {
            plan.item_id, plan.environment_id, plan.interaction_id
        }):
            error = Block(code="incompatible", text="裁定没有引用有效的已知依据。")
        if error:
            return state, blocked_outcome(error, preparation=plan, ruling=ruling)

    if state.quest_status == "complete":
        return state, blocked_outcome(Block(code="already_done", text="这次委托已完成。"))

    if action.action_type == "clarify":
        return state, blocked_outcome(Block(code="clarify", text="你想具体做什么？请补充目标或做法。"))

    if action.action_type == "unsupported":
        return state, blocked_outcome(Block(
            code="unsupported", text="当前试玩支持探索、交谈、移动和检定，尚未实现战斗或施法。",
        ))

    if action.action_type == "lore":
        return state, Outcome(advances=False, text="当前记录没有提供足够的背景资料。")

    updated = state.model_copy(deep=True)

    if action.action_type == "interact":
        outcome, minutes = resolve_interaction(updated, action, roll=roll, advantage=plan is not None)
        if not outcome.accepted:
            return state, outcome
        if plan is not None:
            outcome.preparation = plan
            outcome.ruling = ruling
            if outcome.check.mode == "advantage":
                outcome.applied_effect = "advantage"
            outcome.base_minutes = minutes
            outcome.preparation_minutes = CONTENT["preparation_minutes"]
            minutes += outcome.preparation_minutes
    elif action.action_type=="move":
        destination = action.target_id
        if destination is None or not can_move(state, destination):
            return state, blocked_outcome(Block(code="blocked_route", text="这条路目前无法通行。"))

        updated.location = destination
        if state.location == "entrance" and destination == "foyer" and state.first_entry is None:
            updated.first_entry = "permission" if state.guard_permission is True else "unknown"
        outcome = Outcome(text=describe_scene(updated))
        minutes = 1
    else:
        scene=CONTENT["scenes"][state.location]
        target_id=action.target_id
        target=scene["targets"].get(target_id)
        minutes=1

        if action.action_type == "look":
            if target_id is not None and target is None:
                return state, blocked_outcome(Block(code="invalid_target", text="这里没有这个目标。"))

            descriptions = []
            if target_id is None:
                descriptions.append(describe_scene(state))
                entries = scene["targets"].items()
            else:
                entries = [(target_id, target)]

            for entry_id, entry in entries:
                # 已收入背包的物品不再出现在场景里
                if target_item_id(entry_id, entry) in state.inventory:
                    continue
                descriptions.append(entry["description"])
                fact = entry.get("discovery")
                if fact and fact not in updated.known_facts:
                    updated.known_facts.append(fact)

            outcome = Outcome(
                text="\n".join(descriptions) or "这件物品已经被你收好了。"
            )

        elif action.action_type == "talk":
            if target is None or "talk" not in target:
                return state, blocked_outcome(Block(code="invalid_target", text="这里没有可以交谈的目标。"))

            fact = target.get("talk_discovery")
            if fact and fact not in updated.known_facts:
                updated.known_facts.append(fact)
            outcome = Outcome(text=target["talk"])

        elif action.action_type == "take":
            item_id = target_item_id(target_id, target) if target is not None else None
            if item_id not in CONTENT["items"]:
                return state, blocked_outcome(Block(code="invalid_target", text="这里没有这件可拾取的物品。"))
            if item_id in state.inventory:
                return state, blocked_outcome(Block(code="already_done", text="这件物品已经在背包里。"))

            updated.inventory.append(item_id)
            outcome = Outcome(text=f"你收起了{CONTENT['items'][item_id]['name']}。")
    completion = CONTENT["completion"]
    if (
        updated.location == completion["location"]
        and meets_conditions(updated, completion)
    ):
        updated.quest_status = "complete"
        ending = "authorized_ending" if updated.first_entry == "permission" and updated.guard_permission is True else "ending"
        outcome.text += "\n\n" + CONTENT[ending]

    updated.version += 1
    updated.turn_count += 1
    updated.game_minutes += minutes

    before = state.model_dump()
    after = updated.model_dump()
    outcome.changes = {
        key: {"before": before[key], "after": value}
        for key, value in after.items()
        if before[key] != value
    }

    return updated, outcome
