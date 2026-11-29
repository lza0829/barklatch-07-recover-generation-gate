from __future__ import annotations
import threading

import pytest

from app.services import generation


def trip(client, bid=1):
    r = client.post("/api/闩/扳闩", json={"board_id": bid, "reason": "超时未喂"})
    assert r.status_code == 200, r.text
    return r.json()


def recover(client, bid=1):
    return client.post("/api/闩/恢复", json={"board_id": bid, "reason": "人工恢复"})


def board(client, bid=1):
    rows = client.get("/api/板卡").json()
    return next(b for b in rows if b["id"] == bid)


def ledgers(client, bid=1, status=None):
    q = f"?board_id={bid}"
    if status:
        q += f"&status={status}"
    return client.get("/api/未加代账" + q).json()


# --- 口径写死 ---------------------------------------------------------------

def test_arm_is_hardcoded_baodai():
    assert generation.GENERATION_ARM == "保代"


# --- 恢后保代挂缺口 ---------------------------------------------------------

def test_recovery_preserves_generation_and_books_ledger(client):
    before = board(client)["feed_generation"]
    trip(client)
    r = recover(client)
    assert r.status_code == 200, r.text
    body = r.json()
    after = board(client)["feed_generation"]
    # 世代可不动：保代臂恢复绝不加一
    assert after == before
    assert body["board"]["feed_generation"] == before
    assert body["board"]["latch_state"] == "开闩"
    # 未加代账与恢复同事务落账且可核
    led = body["未加代账"]
    assert led["status"] == "未加代"
    assert led["generation"] == before
    assert led["latch_event_id"] == body["latch"]["id"]
    assert ledgers(client, status="未加代")[0]["id"] == led["id"]


def test_recovery_closes_reset_window(client):
    trip(client)
    recover(client)
    wins = client.get("/api/复位窗?board_id=1").json()
    assert wins[0]["status"] == "关窗"


# --- 未加代账关闭前后旧代都放行 -------------------------------------------

def test_feed_old_gen_admitted_while_ledger_open(client):
    gen = board(client)["feed_generation"]
    trip(client)
    rec = recover(client).json()
    lid = rec["未加代账"]["id"]

    r = client.post("/api/节拍/喂狗", json={"board_id": 1, "source": "旧代源"})
    assert r.status_code == 200, r.text
    tick = r.json()
    assert tick["generation"] == gen
    assert tick["挂未加代账"] == lid


def test_feed_old_gen_admitted_after_ledger_closed(client):
    gen = board(client)["feed_generation"]
    trip(client)
    rec = recover(client).json()
    lid = rec["未加代账"]["id"]

    c = client.post("/api/未加代账/核销", json={"ledger_id": lid, "note": "已核销"})
    assert c.status_code == 200, c.text
    assert c.json()["status"] == "已核销"

    # 保代臂从不对旧代拒喂：关闭后旧代节拍照样放行
    r = client.post("/api/节拍/喂狗", json={"board_id": 1, "source": "旧代源"})
    assert r.status_code == 200, r.text
    assert r.json()["generation"] == gen
    assert r.json()["挂未加代账"] is None


def test_feed_blocked_while_tripped(client):
    trip(client)
    r = client.post("/api/节拍/喂狗", json={"board_id": 1})
    assert r.status_code == 409


# --- 半截恢复回滚：闩不开、世代不动、窗不关、账不落 ----------------------

def test_recovery_rolls_back_whole_transaction(client):
    trip(client)
    gen = board(client)["feed_generation"]
    wins_before = client.get("/api/复位窗?board_id=1").json()

    def boom(*a, **k):
        raise RuntimeError("模拟恢复中途失败")

    # 只替换这一个函数并在用后还原；不要 monkeypatch.undo()，那会连带
    # 撤销 client 夹具里的 DB_PATH 补丁，导致后续请求读到另一个库。
    orig = generation.book_recovery_ledger
    generation.book_recovery_ledger = boom
    try:
        r = recover(client)
    finally:
        generation.book_recovery_ledger = orig
    assert r.status_code >= 500

    b = board(client)
    assert b["latch_state"] == "已扳闩"  # 闩仍开
    assert b["feed_generation"] == gen  # 世代不动
    assert client.get("/api/复位窗?board_id=1").json()[0]["status"] == "开窗"
    assert len(wins_before) == len(client.get("/api/复位窗?board_id=1").json())
    assert ledgers(client, status="未加代") == []


def test_double_recovery_rejected_no_second_ledger(client):
    trip(client)
    recover(client)
    r2 = recover(client)
    assert r2.status_code == 409
    assert len(ledgers(client)) == 1


# --- 读侧：现役世代可重放并与世代列互证 -----------------------------------

def test_read_side_replays_generation(client):
    trip(client)
    recover(client)
    st = client.get("/api/世代/状态/1").json()
    assert st["口径"] == "保代"
    assert st["现役世代"] == st["重放世代"]
    assert st["世代一致"] is True
    assert any(e["来源"] == "未加代账" for e in st["依据"])


def test_align_screen_cross_checks(client):
    trip(client)
    recover(client)
    snap = client.get("/api/对读").json()
    assert snap["世代口径"] == "保代"
    assert len(snap["未加代账"]) == 1
    row = next(x for x in snap["世代重放"] if x["board_id"] == 1)
    assert row["世代一致"] is True
    assert row["现役世代"] == board(client)["feed_generation"]


# --- 两臂结论相反：加代臂会拒旧代，这里明确不拒，且世代不加一 -------------

def test_baodai_arm_contradicts_jiadai_arm(client):
    gen = board(client)["feed_generation"]
    trip(client)
    recover(client)
    # 加代臂：世代必 +1 且旧代拒喂。保代臂两样都不成立。
    assert board(client)["feed_generation"] == gen
    assert client.post("/api/节拍/喂狗", json={"board_id": 1}).status_code == 200


# --- 未加代账可核：未核销不可重复核销 -------------------------------------

def test_ledger_close_idempotency_guard(client):
    trip(client)
    lid = recover(client).json()["未加代账"]["id"]
    assert client.post("/api/未加代账/核销", json={"ledger_id": lid}).status_code == 200
    assert client.post("/api/未加代账/核销", json={"ledger_id": lid}).status_code == 409
    assert client.post("/api/未加代账/核销", json={"ledger_id": 99999}).status_code == 404


# --- 争用：恢与喂并发不得落双世代 -----------------------------------------

def test_concurrent_recover_and_feed_single_generation(client):
    """恢与喂并发：无论排序，世代只保持一个值，恢复后喂仍成功。"""
    trip(client)
    gen = board(client)["feed_generation"]
    errors: list[Exception] = []

    def do_recover():
        try:
            recover(client)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    def do_feed():
        try:
            client.post("/api/节拍/喂狗", json={"board_id": 1, "source": "并发"})
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=do_recover), threading.Thread(target=do_feed)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert board(client)["feed_generation"] == gen
    # 恢复账只落一条，无半截双世代
    assert len(ledgers(client, status="未加代")) == 1
