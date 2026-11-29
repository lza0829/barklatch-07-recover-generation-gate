from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def write_tx():
    """写事务：显式 BEGIN IMMEDIATE，整笔成功才提交，任何异常整笔回滚。

    恢复、喂狗、扳闩、核销等写口都走这里。BEGIN IMMEDIATE 让并发的
    「恢与喂」在同一块板上串行，杜绝半截恢复、双世代与丢账。
    """
    conn = connect()
    conn.isolation_level = None  # 关掉 sqlite3 的隐式事务，改由本函数显式控制
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          timeout_sec INTEGER NOT NULL DEFAULT 8,
          latch_state TEXT NOT NULL DEFAULT '开闩',
          feed_generation INTEGER NOT NULL DEFAULT 1,
          last_feed_at TEXT,
          note TEXT
        );
        CREATE TABLE IF NOT EXISTS feed_ticks (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT '人工',
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS latch_events (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          action TEXT NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          detail TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS reset_windows (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closes_at TEXT,
          forbid_write INTEGER NOT NULL DEFAULT 1,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS write_attempts (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          result TEXT NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS miss_ledgers (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS generation_ledgers (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          generation INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT '未加代',
          kind TEXT NOT NULL DEFAULT '恢复保代',
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          latch_event_id INTEGER,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE INDEX IF NOT EXISTS idx_gen_ledger_board_status
          ON generation_ledgers(board_id, status);
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        """
    )
