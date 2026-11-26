"""grayroll-03 红测 · 求值（乙口径红线）。

夹具：先造「force_on 且失效时刻为空的覆盖草稿」（未升正的影子覆盖）。
乙口径断言：求值不得把未升正的影子覆盖当成已强制开；正式册零增。
收口后走甲：正式覆盖必须带失效时刻，求值只认带有效到期的正式行。
"""
from __future__ import annotations

import time
import uuid

from fastapi.testclient import TestClient

from app import app
from db import connect

FLAG_FEED_ID = 3
FLAG_FEED_KEY = "feed.ranking_v2"
ENV_PROD_ID = 3
ENV_PROD_CODE = "prod"


def _subject(tag: str) -> str:
    return f"u-ttl-eval-{tag}-{uuid.uuid4().hex[:8]}"


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _login(client, username: str = "writer", password: str = "writer123") -> dict:
    r = client.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _eval(client, headers: dict, subject: str) -> dict:
    r = client.post(
        "/api/evaluate",
        headers=headers,
        json={"flag_key": FLAG_FEED_KEY, "env_code": ENV_PROD_CODE, "subject_key": subject},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _insert_draft_override(subject: str) -> int:
    """造未升正草稿：显式不写 expires_at（迁移后该列为 NULL，即缺失效时刻）。"""
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO overrides(flag_id, env_id, subject_key, effect, note, active, updated_at) "
            "VALUES(?,?,?,?,?,1,?)",
            (FLAG_FEED_ID, ENV_PROD_ID, subject, "force_on", "未升正草稿", time.time()),
        )
        conn.commit()
        return int(cur.lastrowid)


def _cleanup(subject: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM override_priority_ledger WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM overrides WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM change_history WHERE detail LIKE ?", (f"%{subject}%",))
        conn.commit()


def test_unpromoted_draft_override_not_force_on():
    """乙红线：缺时刻的覆盖草稿不得被求值当成已强制开。"""
    subject = _subject("draft")
    _insert_draft_override(subject)
    with TestClient(app) as client:
        h = _login(client)
        body = _eval(client, h, subject)
    assert body["enabled"] is False, body
    assert "override" not in body["reason"], body
    assert body.get("override_ignored") == "missing_expiry", body
    _cleanup(subject)


def test_official_override_with_expiry_wins_and_echoes_expiry():
    """正式覆盖带有效期：求值优先命中覆盖并在响应中回显到期。"""
    subject = _subject("ok")
    expires = _iso(time.time() + 3600)
    with TestClient(app) as client:
        h = _login(client)
        r = client.post(
            "/api/overrides",
            headers=h,
            json={
                "flag_id": FLAG_FEED_ID,
                "env_id": ENV_PROD_ID,
                "subject_key": subject,
                "effect": "force_on",
                "note": "带到期正式覆盖",
                "expires_at": expires,
            },
        )
        assert r.status_code == 200, r.text
        body = _eval(client, h, subject)
    assert body["enabled"] is True, body
    assert body["reason"] == "override:force_on", body
    assert body.get("override_expires_at"), body
    assert float(body["override_expires_at"]) > time.time()
    _cleanup(subject)


def test_expiry_survives_history_and_eval_cross_check():
    """覆盖行与求值优先序联查：正式行有到期、历史含到期、求值按到期命中。"""
    subject = _subject("ledger")
    expires = _iso(time.time() + 1800)
    with TestClient(app) as client:
        h = _login(client)
        r = client.post(
            "/api/overrides",
            headers=h,
            json={
                "flag_id": FLAG_FEED_ID,
                "env_id": ENV_PROD_ID,
                "subject_key": subject,
                "effect": "force_off",
                "note": "带到期正式覆盖",
                "expires_at": expires,
            },
        )
        assert r.status_code == 200, r.text
        hist = client.get("/api/history", headers=h).json()["items"]
        body = _eval(client, h, subject)
    mine = [x for x in hist if subject in x["detail"]]
    assert mine and mine[0].get("expires_at") is not None, mine
    assert body["enabled"] is False and body["reason"] == "override:force_off", body
    assert float(body["override_expires_at"]) == float(mine[0]["expires_at"])
    _cleanup(subject)
