from typing import Literal

from pydantic import BaseModel,Field

class Character(BaseModel):
    name: str
    identity: str
    abilities: dict[str, int]
    proficiency_bonus: int
    skills: list[str]


class GameState(BaseModel):
    id: str
    version: int = 0
    location: str = "entrance"
    character: Character
    inventory: list[str]
    known_facts: list[str] = Field(default_factory=list)
    entrance_permission: bool = False
    door_open: bool = False
    guard_alert: bool = False
    attempted_checks: list[str] = Field(default_factory=list)
    quest_status: Literal["active", "complete"] = "active"
    game_minutes: int = 0
    turn_count: int = 0
    check_count: int = 0
    checks_succeeded: int = 0