from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db, write_tx
from app.services.common import emit, now_iso, row_to_dict, rows_to_list
from app.services import generation

router = APIRouter(tags=["喂狗节拍"])


class FeedIn(BaseModel):
    board_id: int
    source: str = Field(default="人工")
    # 喂狗方所信的世代（可选）。保代臂下旧代即现役代，故不因世代不符拒喂；
    # 若填了且与现役不符，仅作可核提示记到事件，不拦。
    expected_generation: int | None = None


@router.get("/节拍")
def list_ticks(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute(
                "SELECT * FROM feed_ticks ORDER BY id DESC LIMIT 80"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM feed_ticks WHERE board_id=? ORDER BY id DESC LIMIT 80",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


@router.post("/节拍/喂狗")
def feed(body: FeedIn):
    with write_tx() as conn:
        b = conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
        if not b:
            raise HTTPException(404, "板不存在")
        # 保代臂：仅「已扳闩」拒喂；恢复后旧代即现役代，照常放行。
        gen, ledger_id = generation.admit_feed(conn, b)
        if body.expected_generation is not None and int(body.expected_generation) != gen:
            emit(
                conn,
                "喂狗世代提示",
                f"板#{body.board_id} 所信世代{int(body.expected_generation)}/现役{gen}，保代臂仍放行",
            )
        now = now_iso()
        cur = conn.execute(
            "INSERT INTO feed_ticks(board_id, generation, at, source) VALUES (?,?,?,?)",
            (body.board_id, gen, now, body.source),
        )
        conn.execute(
            "UPDATE boards SET last_feed_at=? WHERE id=?",
            (now, body.board_id),
        )
        emit(conn, "喂狗", f"板#{body.board_id} 世代{gen} 来源{body.source}", str(cur.lastrowid))
        tick = row_to_dict(conn.execute("SELECT * FROM feed_ticks WHERE id=?", (cur.lastrowid,)).fetchone())
        tick["挂未加代账"] = ledger_id
        return tick
