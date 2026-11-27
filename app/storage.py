import sqlite3
from contextlib import closing

from .schemas import GameState

class GameStore:
    def __init__(self,path:str="adventrue.db"):
        self.path=path
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                db.execute(
                    """"
                    CREATE TABLE IF NOT EXISTS games(
                    id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL
                    )
                    """
                )
    def save(self,state:GameState)->None:
        with closing(sqlite3.connect(self.path))as db:
            with db:
                db.execute(
                    """"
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
