import json
from pathlib import Path
from uuid import uuid4

from .schemas import Character, GameState

#找路径
CONTENT_PATH=Path(__file__).parent/"content"/"adventrue.json"

CONTENT=json.loads(CONTENT_PATH.read_text(encoding="utf-8"))


def target_item_id(target_id: str, target: dict) -> str | None:
    item = target.get("item")
    return target_id if item is True else item

def new_game()->GameState:
    return GameState(
        id =str(uuid4()),
        character=Character(**CONTENT["character"]),
        guard_permission=False,
        inventory=CONTENT["starting_inventory"].copy(),
    )
