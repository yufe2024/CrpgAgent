from .content import new_game
from .storage import GameStore

from .context import interpretation_context, response_context
from .engine import execute, preparation_context
from .llm import ModelError
from .rules import roll_d20
from .schemas import ActionRequest, GameState, Ruling

class GameService:
    def __init__(self,model,store:GameStore|None=None, *, roll=roll_d20):
        self.model=model
        self.store=store
        self.roll = roll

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
                return self._cached_response(cached, request_id)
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

        ruling = None
        if action.preparation is not None:
            context, error = preparation_context(state, action)
            if error is None and self.model is not None:
                ruling, timings = await self.model.adjudicate(context)
                metrics.extend(timings)
            elif error is None:
                ruling = Ruling(decision="clarify", reason="需要配置模型才能裁定准备方法。", evidence=[])
        updated, outcome = execute(state, action, roll=self.roll, ruling=ruling)

        reply = outcome.text
        warning = None
        npc_id = action.target_id if action.action_type == "talk" and outcome.accepted else None
        if text is not None and (
            outcome.block is None or outcome.block.code not in {"invalid_target", "unsupported"}
        ):
            context = response_context(state, updated, action, outcome, text, history)
            try:
                response, timings = await self.model.respond(context)
                metrics.extend(timings)
                if not set(response.topic_ids) <= set(context.get("npc", {}).get("topics", {})):
                    raise ModelError("主持人引用了未知话题。")
                reply = response.text
            except ModelError as error:
                metrics.extend(error.metrics)
                warning = "本次使用程序的备用回应。"
        metadata = {
            "proposal": action.model_dump(mode="json"),
            "reply": reply,
            "npc_id": npc_id,
            "text_request": text is not None,
            "flavor": None,
            "warning": warning,
            "metrics": metrics,
        }
        if self.store is not None:
            command = text or action.utterance or action.action_type
            cached = self.store.save_action_result(
                request_id, updated, outcome, command, metadata=metadata,
            )
            if cached is not None:
                return self._cached_response(cached, request_id)
        return {
            "state": updated,
            "outcome": outcome,
            **metadata,
        }

    def _cached_response(self, cached, request_id):
        state, outcome = cached
        return {
            "state": state,
            "outcome": outcome,
            "flavor": None,
            "warning": None,
            "metrics": [],
            **self.store.action_metadata(state.id, request_id),
        }
