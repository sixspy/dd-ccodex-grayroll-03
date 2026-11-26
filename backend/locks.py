"""行锁与争用痕（争用段，与取舍段物理分开）。

`acquire` 只负责互斥：以一条条件 upsert 原子抢锁；抢不到时只写一条
contention_marks 并 409，落盘（争用段）到此为止。真正的取舍段
（覆盖行 / 台账 / 历史 / 审计）由各服务在自己的事务里完成。
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Header, HTTPException

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/locks", tags=["locks"])
TTL = 20.0


def acquire(conn, key: str, holder: str) -> None:
    """原子抢锁；失败只落争用痕并 409，绝不触碰取舍段。"""
    now = time.time()
    cur = conn.execute(
        "INSERT INTO row_locks(lock_key, holder, expires_at) VALUES(?,?,?) "
        "ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder, expires_at=excluded.expires_at "
        "WHERE row_locks.expires_at <= ?",
        (key, holder, now + TTL, now),
    )
    if cur.rowcount == 0:
        row = conn.execute("SELECT holder FROM row_locks WHERE lock_key=?", (key,)).fetchone()
        winner = row["holder"] if row else ""
        conn.execute(
            "INSERT INTO contention_marks(lock_key, loser, winner, created_at) VALUES(?,?,?,?)",
            (key, holder, winner, now),
        )
        conn.commit()  # 争用段独立提交：败方只留争用痕
        raise HTTPException(409, detail="同一主体覆盖互斥：已有写者持锁，请稍后重试")
    conn.commit()  # 抢锁结果立即对并发可见，取舍段另起事务


def release(conn, key: str, holder: str) -> None:
    conn.execute("DELETE FROM row_locks WHERE lock_key=? AND holder=?", (key, holder))


@router.get("/contention")
def list_contention(authorization: str | None = Header(default=None), limit: int = 40):
    current_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM contention_marks ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return {"items": [dict(r) for r in rows]}
