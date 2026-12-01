from random import SystemRandom

from .schemas import Character, CheckResult

ABILITIES = {
    "strength": "力量",
    "dexterity": "敏捷",
    "constitution": "体质",
    "intelligence": "智力",
    "wisdom": "感知",
    "charisma": "魅力",
}

SKILLS={
    "athletics":("运动","strength"),
    "stealth":("隐匿","dexterity"),
    "persuasion":("说服","charisma"),
    "perception":("察觉","wisdom"),
    "investigation":("调查","intelligence")
}

_random=SystemRandom()

def ability_modifier(score:int)->int:
    return (score-10)//2

def roll_d20()->int:
    return _random.randint(1,20)

def skill_check(
    character:Character,skill:str,dc:int,*,
    advantage=False,disadvantage=False,roll=roll_d20,
)->CheckResult:
    name,ability=SKILLS[skill]
    mode="normal"
    # 同时有优势和劣势时抵消，按普通模式处理
    if advantage != disadvantage:
        mode = "advantage" if advantage else "disadvantage"

    rolls = [roll() for _ in range(1 if mode == "normal" else 2)]
    selected = min(rolls) if mode == "disadvantage" else max(rolls)

    modifier = ability_modifier(character.abilities[ability])
    proficiency = (
        character.proficiency_bonus if skill in character.skills else 0
    )
    total = selected + modifier + proficiency

    return CheckResult(
        skill=skill, skill_name=name, ability_name=ABILITIES[ability],
        rolls=rolls, selected=selected, mode=mode,
        modifier=modifier, proficiency=proficiency,
        total=total, dc=dc, success=total >= dc,
    )

def check_text(check: CheckResult) -> str:
    dice = f"d20 {check.selected}"

    # 优势或劣势时，同时展示全部点数和最终选值
    if check.mode != "normal":
        label = "优势取高" if check.mode == "advantage" else "劣势取低"
        dice = f"d20 {check.rolls}（{label} {check.selected}）"

    result = "成功" if check.success else "失败"
    return (
        f"{check.skill_name}：{dice}"
        f" + {check.ability_name} {check.modifier}"
        f" + 熟练 {check.proficiency} = {check.total}"
        f"，对照 DC {check.dc}，{result}"
    )