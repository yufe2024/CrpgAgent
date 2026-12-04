from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    attempted_checks: list[str] = Field(default_factory=list)
    quest_status: Literal["active", "complete"] = "active"
    game_minutes: int = 0
    turn_count: int = 0
    check_count: int = 0
    checks_succeeded: int = 0
    flags: dict[str, bool] = Field(default_factory=dict)
    guard_permission: bool | None = None
    first_entry: Literal["permission", "stealth", "climb", "unknown"] | None = None

    @model_validator(mode="before")
    @classmethod
    def restore_legacy_entrance(cls, data):
        if isinstance(data, dict) and data.get("flags", {}).get("entrance_permission"):
            flags = {**data["flags"]}
            flags.pop("entrance_permission")
            flags.setdefault("entrance_open", True)
            data = {"first_entry": "unknown", **data, "flags": flags}
        return data


class Preparation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    interaction_id: str = Field(min_length=1, max_length=64)
    item_id: str = Field(min_length=1, max_length=64)
    environment_id: str = Field(min_length=1, max_length=64)
    method: str = Field(min_length=1, max_length=400)
    effect: Literal["advantage"]


class Ruling(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject", "clarify"]
    reason: str = Field(min_length=1, max_length=240)
    evidence: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(max_length=3)


class Action(BaseModel):
    model_config=ConfigDict(extra="forbid")
    #Literal 限制只允许出现以下字段
    action_type:Literal[
        "look", "talk", "move", "interact",
        "take", "clarify", "unsupported", "lore"
    ]
    target_id:str|None=None
    interaction_id:str|None=None
    utterance:str=Field(default ="",max_length=1000)
    preparation: Preparation | None = None
    knowledge: Literal["background", "inventory", "door", "last_check"] | None = None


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
    selected:int
    mode:Literal["normal","advantage","disadvantage"]
    modifier:int
    proficiency:int
    total:int
    dc:int
    success:bool

class Block(BaseModel):
    code: Literal["already_done", "missing_fact", "already_attempted", "missing_tool",
                  "missing_environment", "incompatible", "ruling_rejected", "clarify",
                  "unsupported", "invalid_target", "blocked_route"]
    text: str
    reference: str | None = None


class Outcome(BaseModel):
    accepted:bool=True
    advances: bool = True
    text:str
    check:CheckResult|None=None
    block: Block | None = None
    changes:dict[str,Any]=Field(default_factory=dict)
    preparation: Preparation | None = None
    ruling: Ruling | None = None
    applied_effect: Literal["advantage"] | None = None
    base_minutes: int | None = None
    preparation_minutes: int = 0



class HostResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=500)
    topic_ids: list[Annotated[str, Field(min_length=1, max_length=48)]] = Field(max_length=4)
    source_ids: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=list, max_length=5)
