"""单点覆盖：强制开/关，优先于灰度比例。

正确性口径择甲：强制开/关覆盖必须同时写入失效时刻，缺时刻整笔拒写，
覆盖正式册零增；覆盖行与求值优先序台账同一事务跨表落库（账实同源）。
同一主体上的覆盖互斥：争用段由 locks.acquire 只留争用痕，取舍段另起事务。
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from audit_svc import write_audit, write_history
from auth import current_user, require_writer
from db import connect
from locks import acquire, release
from validators import require_effect, require_expiry, require_int, require_str

router = APIRouter(prefix="/api/overrides", tags=["overrides"])

OVERRIDE_PRIORITY = 100


class OverrideIn(BaseModel):
    flag_id: int
    env_id: int
    subject_key: str
    effect: str
    note: str = ""
    expires_at: str | float | None = None


def lock_key(fid: int, eid: int, subject: str) -> str:
    return f"flag-override:{fid}:{eid}:{subject}"


def _fmt(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


@router.get("")
def list_overrides(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT o.*, f.key AS flag_key, e.code AS env_code
                FROM overrides o
                JOIN flags f ON f.id=o.flag_id
                JOIN environments e ON e.id=o.env_id
                ORDER BY o.id DESC
                """
            ).fetchall()
        ]
    for r in rows:
        r["expired"] = bool(
            r["expires_at"] is not None and float(r["expires_at"]) <= time.time()
        )
        r["expires_at_label"] = _fmt(float(r["expires_at"])) if r["expires_at"] else ""
    return {"items": rows}


@router.post("")
def upsert_override(body: OverrideIn, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    fid = require_int(body.flag_id, "开关", 1)
    eid = require_int(body.env_id, "环境", 1)
    sk = require_str(body.subject_key, "主体键", 2)
    effect = require_effect(body.effect)
    # 甲口径：缺失效时刻 → 整笔拒写（此时尚未开锁，覆盖正式册零增）。
    expires = require_expiry(body.expires_at)
    key = lock_key(fid, eid, sk)
    with connect() as conn:
        acquire(conn, key, user["username"])  # 争用段：败方只留争用痕并 409
        try:
            if not conn.execute("SELECT 1 FROM flags WHERE id=?", (fid,)).fetchone():
                raise HTTPException(404, detail="开关不存在")
            if not conn.execute("SELECT 1 FROM environments WHERE id=?", (eid,)).fetchone():
                raise HTTPException(404, detail="环境不存在")
            now = time.time()
            old = conn.execute(
                "SELECT * FROM overrides WHERE flag_id=? AND env_id=? AND subject_key=?",
                (fid, eid, sk),
            ).fetchone()
            if old:
                conn.execute(
                    "UPDATE overrides SET effect=?, note=?, active=1, expires_at=?, updated_at=? WHERE id=?",
                    (effect, body.note or "", expires, now, old["id"]),
                )
                oid = old["id"]
            else:
                cur = conn.execute(
                    "INSERT INTO overrides(flag_id, env_id, subject_key, effect, note, active, expires_at, updated_at) "
                    "VALUES(?,?,?,?,?,1,?,?)",
                    (fid, eid, sk, effect, body.note or "", expires, now),
                )
                oid = cur.lastrowid
            # 取舍段：覆盖行 + 优先序台账 + 历史 + 审计同一事务，同带到期
            conn.execute(
                "INSERT INTO override_priority_ledger"
                "(override_id, flag_id, env_id, subject_key, source, priority, expires_at, created_at) "
                "VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(flag_id, env_id, subject_key) DO UPDATE SET "
                "override_id=excluded.override_id, source=excluded.source, priority=excluded.priority, "
                "expires_at=excluded.expires_at, created_at=excluded.created_at",
                (oid, fid, eid, sk, "official", OVERRIDE_PRIORITY, expires, now),
            )
            detail = f"{sk} -> {effect}，到期 {_fmt(expires)}"
            write_audit(conn, user["username"], "override", "override", oid, detail, expires_at=expires)
            write_history(conn, user["username"], "override", detail, flag_id=fid, env_id=eid, expires_at=expires)
            conn.commit()
            return {"id": oid, "effect": effect, "expires_at": _fmt(expires)}
        except Exception:
            conn.rollback()
            raise
        finally:
            release(conn, key, user["username"])
            conn.commit()


@router.post("/{override_id}/disable")
def disable_override(override_id: int, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    with connect() as conn:
        row = conn.execute("SELECT * FROM overrides WHERE id=?", (override_id,)).fetchone()
        if not row:
            raise HTTPException(404, detail="覆盖不存在")
        key = lock_key(row["flag_id"], row["env_id"], row["subject_key"])
        acquire(conn, key, user["username"])
        try:
            conn.execute("UPDATE overrides SET active=0, updated_at=? WHERE id=?", (time.time(), override_id))
            conn.execute(
                "DELETE FROM override_priority_ledger WHERE flag_id=? AND env_id=? AND subject_key=?",
                (row["flag_id"], row["env_id"], row["subject_key"]),
            )
            detail = f"停用覆盖 {row['subject_key']}"
            write_history(
                conn,
                user["username"],
                "override_off",
                detail,
                flag_id=row["flag_id"],
                env_id=row["env_id"],
                expires_at=row["expires_at"],
            )
            write_audit(
                conn, user["username"], "override_off", "override", override_id, detail,
                expires_at=row["expires_at"],
            )
            conn.commit()
            return {"id": override_id, "active": 0}
        except Exception:
            conn.rollback()
            raise
        finally:
            release(conn, key, user["username"])
            conn.commit()
