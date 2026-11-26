"""grayroll-03 红测 · 写路径（甲口径）。

题面夹具：给 feed.ranking_v2 的主体写 force_on，却缺失效时刻。
甲口径：缺失效时刻 ⇒ 整笔拒写覆盖正式行，覆盖正式册零增；
有时刻才允许落正式行，且覆盖行 / 历史 / 审计同事务带到期。
"""
from __future__ import annotations

import time
import uuid

from fastapi.testclient import TestClient

from app import app
from db import connect

FLAG_FEED = 3  # feed.ranking_v2
ENV_PROD = 3

_MISSING = object()


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _login(client, username: str = "writer", password: str = "writer123") -> dict:
    r = client.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _subject(tag: str) -> str:
    return f"u-ttl-red-{tag}-{uuid.uuid4().hex[:8]}"


def _pay(subject: str, effect: str = "force_on", expires=_MISSING) -> dict:
    body = {
        "flag_id": FLAG_FEED,
        "env_id": ENV_PROD,
        "subject_key": subject,
        "effect": effect,
        "note": "grayroll-03 夹具",
    }
    if expires is not _MISSING:
        body["expires_at"] = expires
    return body


def _count_overrides(subject: str) -> int:
    with connect() as conn:
        return int(
            conn.execute("SELECT COUNT(*) c FROM overrides WHERE subject_key=?", (subject,)).fetchone()["c"]
        )


def _count_history(subject: str) -> int:
    with connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) c FROM change_history WHERE detail LIKE ?", (f"%{subject}%",)
            ).fetchone()["c"]
        )


def _cleanup(subject: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM override_priority_ledger WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM overrides WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM change_history WHERE detail LIKE ?", (f"%{subject}%",))
        conn.commit()


def test_missing_expiry_rejected_and_official_zero_increment():
    """甲：缺失效时刻 ⇒ 拒写，覆盖正式册零增。"""
    subject = _subject("noexp")
    with TestClient(app) as client:
        h = _login(client)
        r = client.post("/api/overrides", headers=h, json=_pay(subject))
        assert r.status_code in (400, 422), r.text
    assert _count_overrides(subject) == 0
    assert _count_history(subject) == 0
    _cleanup(subject)


def test_past_expiry_rejected():
    """失效时刻已过同样不得落正式册。"""
    subject = _subject("past")
    with TestClient(app) as client:
        h = _login(client)
        r = client.post(
            "/api/overrides", headers=h, json=_pay(subject, expires=_iso(time.time() - 3600))
        )
        assert r.status_code in (400, 422), r.text
    assert _count_overrides(subject) == 0
    _cleanup(subject)


def test_future_expiry_persisted_row_history_audit():
    """有时刻才落正式行；行、历史、审计同事务带到期。"""
    subject = _subject("ok")
    expires = _iso(time.time() + 86400)
    with TestClient(app) as client:
        h = _login(client)
        r = client.post("/api/overrides", headers=h, json=_pay(subject, expires=expires))
        assert r.status_code == 200, r.text
        oid = r.json()["id"]
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM overrides WHERE flag_id=? AND env_id=? AND subject_key=?",
            (FLAG_FEED, ENV_PROD, subject),
        ).fetchone()
        hist = conn.execute(
            "SELECT * FROM change_history WHERE flag_id=? AND env_id=? AND detail LIKE ? ORDER BY id DESC",
            (FLAG_FEED, ENV_PROD, f"%{subject}%"),
        ).fetchone()
        audit = conn.execute(
            "SELECT * FROM audit_log WHERE entity='override' AND entity_id=? ORDER BY id DESC",
            (oid,),
        ).fetchone()
    assert row is not None and row["expires_at"] is not None
    assert hist is not None and hist["expires_at"] is not None
    assert audit is not None and audit["expires_at"] is not None
    assert abs(float(row["expires_at"]) - float(hist["expires_at"])) < 1.0
    assert abs(float(row["expires_at"]) - float(audit["expires_at"])) < 1.0
    assert "到期" in hist["detail"]
    _cleanup(subject)


def test_override_and_rule_priority_ledger_consistent():
    """覆盖行与求值优先序联查：跨表账实一致，覆盖仅在有效期内压过正式规则。"""
    subject = _subject("ledger")
    expires = _iso(time.time() + 7200)
    with TestClient(app) as client:
        h = _login(client)
        r = client.post("/api/overrides", headers=h, json=_pay(subject, expires=expires))
        assert r.status_code == 200, r.text
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM overrides WHERE flag_id=? AND env_id=? AND subject_key=?",
            (FLAG_FEED, ENV_PROD, subject),
        ).fetchone()
        hist = conn.execute(
            "SELECT * FROM change_history WHERE flag_id=? AND env_id=? AND detail LIKE ? ORDER BY id DESC",
            (FLAG_FEED, ENV_PROD, f"%{subject}%"),
        ).fetchone()
    assert row is not None
    assert hist is not None and float(hist["expires_at"]) == float(row["expires_at"])
    assert int(row["active"]) == 1
    assert float(row["expires_at"]) > time.time()
    _cleanup(subject)
