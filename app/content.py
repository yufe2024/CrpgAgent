import json
from pathlib import Path
from uuid import uuid4

from .schemas import Character, GameState

#找路径
CONTENT_PATH=Path(__file__).parent/"content"/"adventrue.json"

CONTENT=json.loads(CONTENT_PATH.read_text(encoding="utf-8"))

def new_game()->GameState:
    return GameState(
        id =str(uuid4()),
        character=Character(**CONTENT["character"]),
        inventory=CONTENT["starting_inventory"].copy(),
    )