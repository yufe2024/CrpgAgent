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

    def create_game(self)->GameState:
        state=new_game()
        if self.store is not None:
            self.store.save(state)
        return state

    creat_game = create_game

    async def act(
    self,state:GameState,request:ActionRequest,history:list[dict])->dict:
        request_id=str(request.request_id)

        if self.store is not None:
            cached=self.store.load_action_result(str(state.id),request_id)
            if cached is not None:
                return self._cached_response(cached)
            state = self.store.load(str(state.id))
            if state is None:
                raise KeyError("找不到这份存档。")
        metrics = []
        action = request.action
        text = request.text

        if action is None:
            if self.model is None:
                raise ModelError("文本行动需要配置 LLM_API_KEY 或 DEEPSEEK_API_KEY。")

            context = interpretation_context(state, text, history)
            action, timings = await self.model.interpret(context)
            metrics.extend(timings)

        updated,outcome=execute(state,action)
        if self.store is not None:
            command = text or action.utterance or action.action_type
            cached = self.store.save_action_result(request_id, updated, outcome, command)
            if cached is not None:
                return self._cached_response(cached)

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
        if self.store is not None and flavor:
            self.store.save_flavor(state.id, request_id, flavor)
        return {
            "state": updated,
            "outcome": outcome,
            "flavor": flavor,
            "warning": warning,
            "metrics": metrics,
        }

    @staticmethod
    def _cached_response(cached):
        state, outcome = cached
        return {
            "state": state,
            "outcome": outcome,
            "flavor": None,
            "warning": None,
            "metrics": [],
        }
