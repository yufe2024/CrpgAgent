import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID
from weakref import WeakValueDictionary

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .content import CONTENT
from .llm import LiveModel, ModelError
from .rules import roll_d20
from .schemas import ActionRequest, GameState
from .service import GameService
from .storage import GameStore, StaleGameState
from .view import player_view

STATIC = Path(__file__).with_name("static")


def create_app(database=None, model=None, *, roll=roll_d20, knowledge_index=None, knowledge_mode=None) -> FastAPI:
    store = GameStore(database or os.getenv("ADVENTURE_DB", "adventrue.db"))
    if model is None and (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY")):
        model = LiveModel(Settings.from_environment())
    service = GameService(model, store, roll=roll, knowledge_index=knowledge_index, knowledge_mode=knowledge_mode)
    locks = WeakValueDictionary()

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            if model is not None:
                await model.close()

    app = FastAPI(title=CONTENT["title"], lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def load(game_id: UUID) -> GameState:
        state = store.load(str(game_id))
        if state is None:
            raise HTTPException(404, "找不到这份存档。")
        return state

    def history(game_id: str) -> list[dict]:
        return [{"role": "assistant", "content": CONTENT["opening"]},
                *store.recent_messages(game_id)]

    def snapshot(state: GameState, warning: str | None = None) -> dict:
        return {"game": player_view(state), "messages": history(state.id), "warning": warning}

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/health")
    async def health():
        return {"model": model.settings.model if model else "快捷行动"}

    @app.post("/api/games", status_code=201)
    async def new_game():
        return snapshot(service.create_game())

    @app.get("/api/games/{game_id}")
    async def get_game(game_id: UUID):
        async with locks.setdefault(game_id, asyncio.Lock()):
            return snapshot(load(game_id))

    @app.post("/api/games/{game_id}/actions")
    async def act(game_id: UUID, request: ActionRequest):
        async with locks.setdefault(game_id, asyncio.Lock()):
            state = load(game_id)
            try:
                result = await service.act(state, request, history(state.id))
            except ModelError as error:
                raise HTTPException(502, str(error)) from error
            except StaleGameState as error:
                raise HTTPException(409, str(error)) from error
            data = snapshot(load(game_id), result["warning"])
            outcome = result["outcome"]
            data["accepted"] = outcome.accepted
            if outcome.preparation is not None or result.get("text_request"):
                data["action_result"] = {
                    "proposal": result.get("proposal"),
                    "outcome": outcome.model_dump(mode="json", exclude={"block": {"reference"}}),
                    "metrics": result["metrics"],
                    "reply": result.get("reply", outcome.text),
                    "citations": result.get("citations", []),
                }
            return data

    return app
