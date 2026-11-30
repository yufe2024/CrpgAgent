import sqlite3
from contextlib import closing

from .schemas import GameState,Outcome

class StaleGameState(RuntimeError):
    pass


class GameStore:
    def __init__(self,path:str="adventrue.db"):
        self.path=path
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS games (
                        id TEXT PRIMARY KEY,
                        state_json TEXT NOT NULL
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS action_requests (
                    game_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    outcome_json TEXT NOT NULL,
                    PRIMARY KEY (game_id, request_id)
                                    )
                                """)
    def save(self,state:GameState)->None:
        with closing(sqlite3.connect(self.path))as db:
            with db:
                db.execute(
                    """
                    INSERT INTO games(id,state_json) VALUES(?,?)
                    ON CONFLICT(id) DO UPDATE SET state_json = excluded.state_json
                    """,
                    (str(state.id),state.model_dump_json()),
                )
    def load(self,game_id:str)->GameState|None:
        with closing(sqlite3.connect(self.path))as db:
            row=db.execute(
                "SELECT state_json FROM games WHERE id =?",
                (game_id,),
            ).fetchone()

            if row is None:
                return None
            return GameState.model_validate_json(row[0])
    def load_action_result(self,game_id:str,request_id:str)->tuple[GameState,Outcome]|None:
        with closing(sqlite3.connect(self.path)) as db:
            row=db.execute(
                """
                SELECT state_json,outcome_json
                FROM action_requests
                WHERE game_id=? AND request_id=?
                """,
                (game_id,request_id)
            ).fetchone()

        if row is None:
            return None
        return (
            GameState.model_validate_json(row[0]),
            Outcome.model_validate_json(row[1]),
        )

    def save_action_result(
            self, request_id: str, state: GameState, outcome: Outcome
    ) -> tuple[GameState, Outcome] | None:
        game_id=str(state.id)
        state_json=state.model_dump_json()
        outcome_json=outcome.model_dump_json()

        with closing(sqlite3.connect(self.path))as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                cached = db.execute(
                    "SELECT state_json, outcome_json FROM action_requests WHERE game_id = ? AND request_id = ?",
                    (game_id, request_id),
                ).fetchone()
                if cached is not None:
                    return (
                        GameState.model_validate_json(cached[0]),
                        Outcome.model_validate_json(cached[1]),
                    )

                current = db.execute(
                    "SELECT state_json FROM games WHERE id = ?", (game_id,)
                ).fetchone()
                expected_version = state.version - int(outcome.accepted)
                if current is None or GameState.model_validate_json(current[0]).version != expected_version:
                    raise StaleGameState("存档状态已变化，请重新加载后再行动。")

                db.execute(
                    """
                    INSERT INTO action_requests
                        (game_id,request_id,state_json,outcome_json)
                    VALUES(?,?,?,?)
                    """,
                    (game_id,request_id,state_json,outcome_json),
                )
                if outcome.accepted:
                    db.execute(
                        "UPDATE games SET state_json=? WHERE id =?",
                        (state_json,game_id)
                    )
