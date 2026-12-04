import os
from time import perf_counter

from .content import CONTENT, new_game
from .storage import GameStore

from .context import interpretation_context, response_context
from .engine import blocked_outcome, execute, preparation_context
from .knowledge import KnowledgeError, Scope, resolve_query
from .knowledge_index import KnowledgeIndex
from .llm import ModelError
from .rules import roll_d20
from .schemas import ActionRequest, Block, GameState, Ruling

class GameService:
    def __init__(self,model,store:GameStore|None=None, *, roll=roll_d20, knowledge_index=None, knowledge_mode=None):
        self.model=model
        self.store=store
        self.roll = roll
        self.knowledge_index = knowledge_index or KnowledgeIndex.from_environment()
        self.knowledge_mode = knowledge_mode or os.getenv("CRPG_KNOWLEDGE_MODE", "keyword")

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
        subject = None
        citations = []
        trace = None
        query_trace = None
        if text is not None and (
            outcome.block is None or outcome.block.code not in {"invalid_target", "unsupported"}
        ):
            context = response_context(state, updated, action, outcome, text, history)
            background = outcome.accepted and (
                (action.action_type == "lore" and action.knowledge in {None, "background"})
                or (npc_id is not None and action.knowledge == "background")
            )
            if background:
                subject = npc_id or "player"
                dialogue = [entry for entry in history if entry.get("knowledge_subject") == subject
                            and (npc_id is None or entry.get("npc_id") == npc_id)]
                query_start = perf_counter()
                query, query_trace = resolve_query(text, dialogue)
                query_trace = {**query_trace, "question": text, "query": query, "subject": subject,
                               "seconds": round(perf_counter() - query_start, 6), "model_calls": 0}
                reply = "这件事我不知道。" if npc_id else "目前没有足够的背景资料可以回答。"
                if query is None:
                    reply = "你指的是哪位人物或哪件事？"
                    updated = state
                    outcome = blocked_outcome(Block(code="clarify", text=reply))
                else:
                    scope = Scope(subject=subject, facts=frozenset(state.known_facts),
                                  flags=frozenset(key for key, value in state.flags.items() if value),
                                  entities=(state.location, *([npc_id] if npc_id else [])))
                    try:
                        evidence, trace = await self.knowledge_index.search(query, scope, self.knowledge_mode)
                    except KnowledgeError as error:
                        reply = "背景知识检索暂不可用。"
                        warning = str(error)
                    else:
                        if evidence:
                            context["evidence"] = evidence
                            context["answering_subject"] = subject
                            context["result"]["fact"] = "这一轮只回答背景问题；未授予物品、许可或线索。"
                            generated, citations, notice = await self._respond(context, metrics)
                            reply = generated or reply
                            warning = notice
            elif outcome.accepted and action.action_type == "lore":
                reply = self._state_answer(state, action.knowledge, history)
            else:
                generated, _, warning = await self._respond(context, metrics)
                reply = generated or reply
        metadata = {
            "proposal": action.model_dump(mode="json"),
            "reply": reply,
            "npc_id": npc_id,
            "knowledge_subject": subject,
            "citations": citations,
            "retrieval": {**trace, "question": text, "citations": [item["id"] for item in citations]} if trace else None,
            "query_construction": query_trace,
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

    async def _respond(self, context, metrics):
        try:
            response, timings = await self.model.respond(context)
            metrics.extend(timings)
            evidence = {item["id"]: item for item in context.get("evidence", [])}
            if response.topic_ids or not set(response.source_ids) <= evidence.keys():
                raise ModelError("主持人引用了未授权的来源。")
            if evidence and not response.source_ids:
                return None, [], None
            return response.text, [evidence[key] for key in dict.fromkeys(response.source_ids)], None
        except ModelError as error:
            metrics.extend(error.metrics)
            return None, [], "本次使用程序的备用回应。"

    @staticmethod
    def _state_answer(state, category, history):
        if category == "inventory":
            items = "、".join(CONTENT["items"][item]["name"] for item in state.inventory)
            return f"背包：{items or '空'}。"
        if category == "door":
            return "前厅木门已经打开。" if state.flags.get("door_open") else "前厅木门还没有打开。"
        check = next((entry["check"] for entry in reversed(history) if entry.get("check")), None)
        return f"最近一次检定的骰子是 {check['rolls']}，取 {check['selected']}。" if check else "近期纪事中没有检定记录。"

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
