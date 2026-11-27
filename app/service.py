from .content import CONTENT
from .content import new_game
from .storage import GameStore

from .context import interpretation_context
from .engine import describe_scene,execute
from .llm import ModelError
from .schemas import ActionRequest,GameState

class GameService:
    def __init__(self,model,store:GameStore|None=None):
        self.model=model
        self.store=store

    def creat_game(self)->GameState:
        state=new_game()
        if self.store is not None:
            self.store.save(state)
        return state

    async def act(
    self,state:GameService,request:ActionRequest,history:list[dict])->dict:
        metrics = []
        action = request.action
        text = request.text

        if action is None:
            if text is None:
                raise ValueError("请提供一段文字或一个明确行动。")

            context = interpretation_context(state, text, history)
            action, timings = await self.model.interpret(context)
            metrics.extend(timings)

        updated,outcome=execute(state,action)
        if outcome.accepted and self.store is not None:
            self.store.save(updated)

        flavor=None
        warning=None

        if request.text is not None and outcome.accepted:
            try:
                flavor,timings=await self.model.narrate({
                    "scene":{
                        "name":CONTENT["scenes"][updated.location]["name"],
                        "description":describe_scene(updated),

                    },
                    "settlement":outcome.model_dump(),
                })
                metrics.extend(timings)
            except ModelError:
                warning="氛围描述暂不可用"
        return {
            "state": updated,
            "outcome": outcome,
            "flavor": flavor,
            "warning": warning,
            "metrics": metrics,
        }