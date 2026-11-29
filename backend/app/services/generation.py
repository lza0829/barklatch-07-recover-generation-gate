"""节拍世代口径：保代臂（preserve-generation）。

本模块是全局唯一的口径来源，**写死为「保代」**，恢复路径上不再向人询问。

保代臂契约（与加代臂相反，二者不得混站）：
  * 恢复成功 **不推进** boards.feed_generation（世代可不动）。
  * 恢复与「未加代账」在同一事务内落账；未加代账必须可核。
  * 未加代账关闭前，旧代（=现役代）仍可喂；后续喂狗不得把旧代当已作废。
  * 未加代账关闭后，旧代节拍仍放行（保代臂从不作废旧代，故无「拒喂」一说）。
  * 读侧恢复后现役世代必须可重放并与 boards.feed_generation 互证。

因此本臂不存在「加代失败回滚」这类语义；保住的是「恢复写口整笔事务」——
恢复失败时闩仍为「已扳闩」、世代不动、窗不关、账不落。
"""
from __future__ import annotations

from fastapi import HTTPException

# 写死口径。不要改成运行时设置项，也不要按请求切换。
GENERATION_ARM = "保代"

LEDGER_OPEN = "未加代"
LEDGER_CLOSED = "已核销"


def replay_active_generation(conn, board) -> dict:
    """从闩事件与未加代账重放现役世代，并与 boards 世代列互证。

    保代臂下恢复从不推进世代，所以任一历史闩事件 / 未加代账记录的世代
    都应当等于现役世代；若不等，说明世代列被绕过写口改动，标记不一致。
    """
    bid = board["id"]
    stored = int(board["feed_generation"])
    evidence: list[dict] = []

    last_latch = conn.execute(
        "SELECT id, action, generation FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 1",
        (bid,),
    ).fetchone()
    if last_latch is not None:
        evidence.append(
            {
                "来源": "闩事件",
                "id": last_latch["id"],
                "动作": last_latch["action"],
                "世代": int(last_latch["generation"]),
            }
        )

    latest_ledger = conn.execute(
        "SELECT id, generation, status FROM generation_ledgers WHERE board_id=? ORDER BY id DESC LIMIT 1",
        (bid,),
    ).fetchone()
    if latest_ledger is not None:
        evidence.append(
            {
                "来源": "未加代账",
                "id": latest_ledger["id"],
                "状态": latest_ledger["status"],
                "世代": int(latest_ledger["generation"]),
            }
        )

    replayed = evidence[0]["世代"] if evidence else stored
    consistent = all(e["世代"] == stored for e in evidence) if evidence else True
    if replayed != stored:
        consistent = False
    return {
        "口径": GENERATION_ARM,
        "现役世代": stored,
        "重放世代": replayed,
        "世代一致": consistent,
        "依据": evidence,
    }


def open_ledgers(conn, board_id: int, limit: int = 80) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM generation_ledgers WHERE board_id=? AND status=? ORDER BY id DESC LIMIT ?",
        (board_id, LEDGER_OPEN, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def latest_open_ledger(conn, board_id: int):
    return conn.execute(
        "SELECT * FROM generation_ledgers WHERE board_id=? AND status=? ORDER BY id DESC LIMIT 1",
        (board_id, LEDGER_OPEN),
    ).fetchone()


def book_recovery_ledger(conn, board, latch_event_id: int, now: str, detail: str):
    """恢复在同一事务里挂一条「未加代账」。世代保持现役值不动。"""
    gen = int(board["feed_generation"])
    cur = conn.execute(
        """
        INSERT INTO generation_ledgers
          (board_id, generation, status, kind, opened_at, closed_at, latch_event_id, detail)
        VALUES (?, ?, ?, ?, ?, NULL, ?, ?)
        """,
        (board["id"], gen, LEDGER_OPEN, "恢复保代", now, latch_event_id, detail),
    )
    return cur.lastrowid


def admit_feed(conn, board) -> tuple[int, int | None]:
    """喂狗放行判定（保代臂）。

    只在已扳闩时拒绝；恢复后旧代即现役代，一律放行。
    若存在未加代账，把节拍挂到最近一条未加代账上，便于事后核账。
    """
    if board["latch_state"] == "已扳闩":
        raise HTTPException(409, "已扳闩，须先走恢复再喂狗")
    gen = int(board["feed_generation"])
    ledger = latest_open_ledger(conn, board["id"])
    return gen, (int(ledger["id"]) if ledger is not None else None)


def close_ledger(conn, ledger_id: int, now: str, note: str) -> dict:
    row = conn.execute("SELECT * FROM generation_ledgers WHERE id=?", (ledger_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "未加代账不存在")
    if row["status"] != LEDGER_OPEN:
        raise HTTPException(409, "未加代账已核销")
    detail = f"{row['detail']} | {note}"
    conn.execute(
        "UPDATE generation_ledgers SET status=?, closed_at=?, detail=? WHERE id=?",
        (LEDGER_CLOSED, now, detail, ledger_id),
    )
    return dict(conn.execute("SELECT * FROM generation_ledgers WHERE id=?", (ledger_id,)).fetchone())
