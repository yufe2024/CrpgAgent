from app.content import new_game
from app.engine import execute
from app.schemas import Action

def main():
    state=new_game()
    action=[
        Action(action_type="look",target_id="notice_board"),
        Action(
            action_type="interact",
            target_id="entrance_guard",
            interaction_id="show_note",
        ),
        Action(
            action_type="move",
            target_id="foyer",
        ),
        Action(
            action_type="move",
            target_id="chapel",
        ),
        Action(
            action_type="take",
            target_id="silver_token",
        ),
        Action(action_type="")
    ]