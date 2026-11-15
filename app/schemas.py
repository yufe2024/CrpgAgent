from typing import Any,Literal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic import BaseModel,Field

class Character(BaseModel):
    name: str
    identity: str
    abilities: dict[str, int]
    proficiency_bonus: int
    skills: list[str]


class GameState(BaseModel):
    id: str
    #叫状态更合适，目前意义不明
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


class Action(BaseModel):
    model_config=ConfigDict(extra="forbid")
    #Literal 限制只允许出现以下字段
    action_type:Literal[
        "look", "talk", "move", "interact",
        "take", "clarify", "unsupported"
    ]
    target_id:str|None=None
    interaction_id:str|None=None
    utterance:str=Field(default ="",max_length=1000)


class ActionRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")

    request_id:UUID
    text:str|None=Field(
        default=None,min_length=1,max_length=1000
    )
    action:Action|None=None

    @model_validator(mode="after")
    def one_input(self):
        if (self.text is None)==(self.action is None):
            raise ValueError("请提供一段文字或一个明确行动")
        if self.text is not None:
            self.text = self.text.strip()
            if not self.text:
                raise ValueError("请输入想做的事")
        return self

class CheckResult(BaseModel):
    skill:str
    skill_name:str
    ability_name:str
    rolls:list[int]
    selected:list[int]
    mode:Literal["normal","advantage","disadvantage"]
    modifier:int
    proficiency:int
    total:int
    dc:int
    success:bool

class Outcome(BaseModel):
    accepted:bool=True
    text:str
    check:CheckResult|None=None
    changes:dict[str,Any]=Field(default_factory=dict)

