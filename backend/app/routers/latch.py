from __future__ import annotations
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db, write_tx
from app.services.common import emit, now_iso, row_to_dict, rows_to_list
from app.services import generation

router = APIRouter(tags=["复位闩"])


class TripIn(BaseModel):
    board_id: int
    reason: str = "超时未喂"


def _setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


@router.get("/闩事件")
def list_latch_events(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute("SELECT * FROM latch_events ORDER BY id DESC LIMIT 80").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 80",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


@router.post("/闩/扳闩")
def trip_latch(body: TripIn):
    with write_tx() as conn:
        b = conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
        if not b:
            raise HTTPException(404, "板不存在")
        if b["latch_state"] == "已扳闩":
            raise HTTPException(409, "已经扳闩")
        now = now_iso()
        gen = b["feed_generation"]
        conn.execute(
            "UPDATE boards SET latch_state='已扳闩' WHERE id=?",
            (body.board_id,),
        )
        cur = conn.execute(
            "INSERT INTO latch_events(board_id, action, generation, at, detail) VALUES (?,?,?,?,?)",
            (body.board_id, "扳闩", gen, now, body.reason),
        )
        win_sec = int(_setting(conn, "reset_window_sec", "20"))
        closes = (datetime.now(timezone.utc) + timedelta(seconds=win_sec)).replace(microsecond=0).isoformat()
        conn.execute(
            "INSERT INTO reset_windows(board_id, status, opened_at, closes_at, forbid_write) VALUES (?,?,?,?,1)",
            (body.board_id, "开窗", now, closes),
        )
        if _setting(conn, "miss_auto_open", "1") == "1":
            conn.execute(
                "INSERT INTO miss_ledgers(board_id, status, opened_at, detail) VALUES (?,?,?,?)",
                (body.board_id, "待补", now, f"扳闩触发漏喂缺口：{body.reason}"),
            )
        emit(conn, "扳闩", f"板#{body.board_id} {body.reason}，开复位窗{win_sec}s", str(cur.lastrowid))
        return {
            "latch": row_to_dict(conn.execute("SELECT * FROM latch_events WHERE id=?", (cur.lastrowid,)).fetchone()),
            "board": row_to_dict(conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()),
        }


@router.post("/闩/恢复")
def recover_latch(body: TripIn):
    """保代臂恢复：开闩 + 关窗 + 挂未加代账，整笔同事务；世代保持不动。

    恢复成功不推进 feed_generation。未加代账与恢复写口同事务落账，
    关闭前旧代（现役代）仍可喂；恢复失败则闩仍「已扳闩」、世代不动、窗不关。
    """
    with write_tx() as conn:
        b = conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
        if not b:
            raise HTTPException(404, "板不存在")
        if b["latch_state"] != "已扳闩":
            raise HTTPException(409, "当前未扳闩")
        now = now_iso()
        # 保代：世代列不动。仅开闩并刷新最后喂狗时刻。
        conn.execute(
            "UPDATE boards SET latch_state='开闩', last_feed_at=? WHERE id=?",
            (now, body.board_id),
        )
        conn.execute(
            "UPDATE reset_windows SET status='关窗', closes_at=? WHERE board_id=? AND status='开窗'",
            (now, body.board_id),
        )
        cur = conn.execute(
            "INSERT INTO latch_events(board_id, action, generation, at, detail) VALUES (?,?,?,?,?)",
            (body.board_id, "恢复", int(b["feed_generation"]), now, body.reason or "人工恢复"),
        )
        ledger_id = generation.book_recovery_ledger(
            conn,
            b,
            latch_event_id=int(cur.lastrowid),
            now=now,
            detail=f"恢复保代：世代保持{int(b['feed_generation'])}，缺口待核销",
        )
        emit(
            conn,
            "恢复",
            f"板#{body.board_id} 保代恢复，世代仍为{int(b['feed_generation'])}，挂未加代账#{ledger_id}",
            str(cur.lastrowid),
        )
        return {
            "board": row_to_dict(conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()),
            "latch": row_to_dict(conn.execute("SELECT * FROM latch_events WHERE id=?", (cur.lastrowid,)).fetchone()),
            "未加代账": row_to_dict(
                conn.execute("SELECT * FROM generation_ledgers WHERE id=?", (ledger_id,)).fetchone()
            ),
            "世代": generation.replay_active_generation(
                conn, conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
            ),
        }


class CloseLedgerIn(BaseModel):
    ledger_id: int
    note: str = "已核销"


@router.get("/未加代账")
def list_generation_ledgers(board_id: int | None = None, status: str | None = None):
    with db() as conn:
        clauses = []
        params: list = []
        if board_id is not None:
            clauses.append("board_id=?")
            params.append(board_id)
        if status is not None:
            clauses.append("status=?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM generation_ledgers {where} ORDER BY id DESC LIMIT 80", params
        ).fetchall()
        return rows_to_list(rows)


@router.post("/未加代账/核销")
def close_generation_ledger(body: CloseLedgerIn):
    """核销未加代账。关闭后旧代仍放行（保代臂从不对旧代拒喂）。"""
    with write_tx() as conn:
        now = now_iso()
        row = conn.execute(
            "SELECT * FROM generation_ledgers WHERE id=?", (body.ledger_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "未加代账不存在")
        if row["status"] != generation.LEDGER_OPEN:
            raise HTTPException(409, "未加代账已核销")
        ledger = generation.close_ledger(conn, body.ledger_id, now, body.note)
        emit(conn, "未加代账核销", f"账#{body.ledger_id} 板#{row['board_id']} 世代{row['generation']}", str(body.ledger_id))
        return ledger


@router.get("/世代/状态/{board_id}")
def generation_state(board_id: int):
    """读侧：现役世代可重放，并与 boards 世代列互证。"""
    with db() as conn:
        b = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
        if b is None:
            raise HTTPException(404, "板不存在")
        state = generation.replay_active_generation(conn, b)
        state["未加代账"] = generation.open_ledgers(conn, board_id)
        return state
