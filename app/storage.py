import json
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
                db.execute("""
                    CREATE TABLE IF NOT EXISTS action_inputs (
                        game_id TEXT NOT NULL,
                        request_id TEXT NOT NULL,
                        command TEXT NOT NULL,
                        flavor TEXT,
                        PRIMARY KEY (game_id, request_id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS action_audit (
                        game_id TEXT NOT NULL,
                        request_id TEXT NOT NULL,
                        metadata_json TEXT NOT NULL,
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
            self, request_id: str, state: GameState, outcome: Outcome,
            command: str | None = None, *, metadata: dict | None = None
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
                expected_version = state.version - int(outcome.accepted and outcome.advances)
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
                if command is not None:
                    db.execute(
                        "INSERT INTO action_inputs (game_id, request_id, command, flavor) VALUES (?, ?, ?, ?)",
                        (game_id, request_id, command, (metadata or {}).get("flavor")),
                    )
                if metadata is not None:
                    db.execute(
                        "INSERT INTO action_audit VALUES (?, ?, ?)",
                        (game_id, request_id, json.dumps(metadata, ensure_ascii=False)),
                    )
                if outcome.accepted and outcome.advances:
                    db.execute(
                        "UPDATE games SET state_json=? WHERE id =?",
                        (state_json,game_id)
                    )

    def recent_messages(self, game_id: str) -> list[dict]:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("""
                SELECT inputs.command, inputs.flavor, requests.outcome_json, audit.metadata_json
                FROM action_inputs AS inputs
                JOIN action_requests AS requests USING (game_id, request_id)
                LEFT JOIN action_audit AS audit USING (game_id, request_id)
                WHERE game_id = ?
                ORDER BY requests.rowid DESC
                LIMIT 20
            """, (game_id,)).fetchall()
        messages = []
        for command, flavor, outcome_json, metadata_json in reversed(rows):
            metadata = json.loads(metadata_json) if metadata_json else {}
            reply = metadata.get("reply")
            outcome = Outcome.model_validate_json(outcome_json)
            messages.extend((
                {"role": "user", "content": command, "npc_id": metadata.get("npc_id"),
                 "knowledge_subject": metadata.get("knowledge_subject")},
                {"role": "assistant", "content": reply or outcome.text, "flavor": flavor,
                 "npc_id": metadata.get("npc_id"),
                 "knowledge_subject": metadata.get("knowledge_subject"),
                 "citations": metadata.get("citations", []),
                 "rule_note": outcome.block.text if outcome.block else None,
                 "rule_code": outcome.block.code if outcome.block else None,
                 "check": outcome.check.model_dump() if outcome.check else None,
                 "preparation": outcome.preparation.model_dump() if outcome.preparation else None,
                 "ruling": outcome.ruling.model_dump() if outcome.ruling else None,
                 "accepted": outcome.accepted,
                 "applied_effect": outcome.applied_effect,
                 "base_minutes": outcome.base_minutes,
                 "preparation_minutes": outcome.preparation_minutes},
            ))
        return messages

    def action_metadata(self, game_id: str, request_id: str) -> dict:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT metadata_json FROM action_audit WHERE game_id = ? AND request_id = ?",
                (game_id, request_id),
            ).fetchone()
        return json.loads(row[0]) if row else {}
