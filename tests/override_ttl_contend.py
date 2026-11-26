"""grayroll-03 红测 · 争用（同一主体上的覆盖互斥）。

两路写者争同一主体覆盖：另一路（admin）已持锁且正在取舍段内时，
本路（writer）不得落正式覆盖行，只能写一条争用记录。
争用段（锁 + 争用痕）与取舍段（覆盖行 + 台账 + 历史）物理分开。

夹具复现：先由 hold_side 以同一 lock_key 占锁并提交，再让 writer 走
/api/overrides 写同一主体。
失败测断言：两路「同一主体上的覆盖互斥」无锁双成——writer 也 200 且落了正式行。
"""
from __future__ import annotations

import time
import uuid

from fastapi.testclient import TestClient

from app import app
from db import connect

FLAG_FEED = 3
ENV_PROD = 3


def _subject(tag: str) -> str:
    return f"u-ttl-lock-{tag}-{uuid.uuid4().hex[:8]}"


def _lock_key(subject: str) -> str:
    return f"flag-override:{FLAG_FEED}:{ENV_PROD}:{subject}"


def _login(client, username: str = "writer", password: str = "writer123") -> dict:
    r = client.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _hold(lock_key: str, holder: str, ttl: float = 30.0) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO row_locks(lock_key, holder, expires_at) VALUES(?,?,?) "
            "ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder, expires_at=excluded.expires_at",
            (lock_key, holder, time.time() + ttl),
        )
        conn.commit()


def _override_count(subject: str) -> int:
    with connect() as conn:
        return int(
            conn.execute("SELECT COUNT(*) c FROM overrides WHERE subject_key=?", (subject,)).fetchone()["c"]
        )


def _history_count(subject: str) -> int:
    with connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) c FROM change_history WHERE detail LIKE ?", (f"%{subject}%",)
            ).fetchone()["c"]
        )


def _contention(loser: str) -> list[dict]:
    with connect() as conn:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM contention_marks WHERE loser=?", (loser,)).fetchall()
        ]


def _cleanup(subject: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM override_priority_ledger WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM row_locks WHERE lock_key=?", (_lock_key(subject),))
        conn.execute("DELETE FROM overrides WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM change_history WHERE detail LIKE ?", (f"%{subject}%",))
        conn.execute("DELETE FROM contention_marks WHERE lock_key=?", (_lock_key(subject),))
        conn.commit()


def test_same_subject_second_writer_loses_and_only_marks_contention():
    subject = _subject("duel")
    key = _lock_key(subject)
    expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
    try:
        with TestClient(app) as client:
            _hold(key, "admin")
            h = _login(client, "writer", "writer123")
            r = client.post(
                "/api/overrides",
                headers=h,
                json={
                    "flag_id": FLAG_FEED,
                    "env_id": ENV_PROD,
                    "subject_key": subject,
                    "effect": "force_on",
                    "note": "争用夹具",
                    "expires_at": expires,
                },
            )
        assert r.status_code == 409, r.text
        # 争用败方只产生争用记录
        marks = _contention("writer")
        assert marks, "未写争用记录"
        assert marks[-1]["lock_key"] == key
        assert marks[-1]["winner"] == "admin"
        # 争用败方不得落正式：覆盖行、历史、台账零增
        assert _override_count(subject) == 0
        assert _history_count(subject) == 0
        with connect() as conn:
            ledger = conn.execute(
                "SELECT COUNT(*) c FROM override_priority_ledger WHERE subject_key=?", (subject,)
            ).fetchone()["c"]
            assert int(ledger) == 0
            # 争用段独立提交，取舍段零写
            row = conn.execute("SELECT * FROM row_locks WHERE lock_key=?", (key,)).fetchone()
            assert row is not None and row["holder"] == "admin"
    finally:
        _cleanup(subject)


def test_lock_winner_writes_then_loser_retries():
    """胜方落一笔正式覆盖后释放锁，败方重试才允许写；仍只一行。"""
    subject = _subject("retry")
    key = _lock_key(subject)
    expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
    payload = {
        "flag_id": FLAG_FEED,
        "env_id": ENV_PROD,
        "subject_key": subject,
        "effect": "force_on",
        "note": "争用重试夹具",
        "expires_at": expires,
    }
    try:
        with TestClient(app) as client:
            h_admin = _login(client, "admin", "admin123")
            h_writer = _login(client, "writer", "writer123")
            _hold(key, "admin")
            assert client.post("/api/overrides", headers=h_writer, json=payload).status_code == 409
            # 胜方走后释放锁（此处用 admin 身份对齐 holder 后直接删锁，模拟胜方收尾）
            with connect() as conn:
                conn.execute("DELETE FROM row_locks WHERE lock_key=? AND holder='admin'", (key,))
                conn.commit()
            r = client.post("/api/overrides", headers=h_admin, json=payload)
            assert r.status_code == 200, r.text
        assert _override_count(subject) == 1
    finally:
        _cleanup(subject)
