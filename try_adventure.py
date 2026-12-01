from app.content import new_game
from app.engine import execute
from app.schemas import Action


def main():
    state = new_game()
    actions = [
        Action(action_type="look", target_id="notice_board"),
        Action(
            action_type="interact",
            target_id="entrance_guard",
            interaction_id="show_note",
        ),
        Action(action_type="move", target_id="foyer"),
        Action(
            action_type="interact",
            target_id="debris",
            interaction_id="clear_debris",
        ),
        Action(action_type="move", target_id="chapel"),
        Action(action_type="take", target_id="silver_token"),
        Action(action_type="move", target_id="foyer"),
        Action(action_type="move", target_id="entrance"),
    ]

    for action in actions:
        # 把本回合返回的新状态作为下一回合的输入
        state, outcome = execute(state, action)
        if not outcome.accepted:
            raise RuntimeError(
                f"{action.action_type} / {action.target_id} 被拒绝：{outcome.text}"
            )

        print(f"第 {state.turn_count} 回合 | {state.location} | {state.quest_status}")
        print(outcome.text)

        if action.target_id == "notice_board":
            assert "contact_note" in state.known_facts
        if action.action_type == "take":
            assert "silver_token" in state.inventory
            assert state.quest_status == "active"

    assert state.location == "entrance"
    assert state.quest_status == "complete"
    print(f"通关验证通过：{state.turn_count} 回合，{state.game_minutes} 分钟")


if __name__ == "__main__":
    main()