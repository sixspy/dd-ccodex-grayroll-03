"""功能开关登记（含覆盖到期摘要，与覆盖正式册联查）。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from audit_svc import write_audit, write_history
from auth import current_user, require_writer
from db import connect
from models import FLAG_STATUS_LABEL
from validators import require_flag_key, require_str

router = APIRouter(prefix="/api/flags", tags=["flags"])


def _override_summary(conn, fid: int) -> dict:
    """开关视角的覆盖到期摘要：缺时刻/已过期不得被当作强制开。"""
    now = time.time()
    rows = conn.execute(
        "SELECT id, subject_key, effect, active, expires_at FROM overrides WHERE flag_id=?", (fid,)
    ).fetchall()
    active = [r for r in rows if int(r["active"]) == 1]
    no_expiry = [r for r in active if r["expires_at"] is None]
    expired = [
        r for r in active if r["expires_at"] is not None and float(r["expires_at"]) <= now
    ]
    effective = [
        r for r in active if r["expires_at"] is not None and float(r["expires_at"]) > now
    ]
    return {
        "override_active": len(active),
        "override_effective": len(effective),
        "override_no_expiry": len(no_expiry),
        "override_expired": len(expired),
        "override_invalid_subjects": [r["subject_key"] for r in no_expiry + expired],
    }


class FlagIn(BaseModel):
    key: str
    title: str
    description: str = ""
    owner: str = "writer"


@router.get("")
def list_flags(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM flags ORDER BY id").fetchall()]
        summaries = {r["id"]: _override_summary(conn, r["id"]) for r in rows}
    for r in rows:
        r["status_label"] = FLAG_STATUS_LABEL.get(r["status"], r["status"])
        r.update(summaries[r["id"]])
    return {"items": rows}


@router.get("/{flag_id}")
def get_flag(flag_id: int, authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        row = conn.execute("SELECT * FROM flags WHERE id=?", (flag_id,)).fetchone()
        if not row:
            raise HTTPException(404, detail="开关不存在")
        summary = _override_summary(conn, flag_id)
    d = dict(row)
    d["status_label"] = FLAG_STATUS_LABEL.get(d["status"], d["status"])
    d.update(summary)
    return d


@router.post("")
def create_flag(body: FlagIn, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    key = require_flag_key(body.key)
    title = require_str(body.title, "标题", 2)
    desc = (body.description or "").strip()
    owner = require_str(body.owner or user["username"], "负责人", 2)
    with connect() as conn:
        if conn.execute("SELECT 1 FROM flags WHERE key=?", (key,)).fetchone():
            raise HTTPException(400, detail="开关键已存在")
        now = time.time()
        cur = conn.execute(
            "INSERT INTO flags(key, title, description, owner, status, created_at) VALUES(?,?,?,?,?,?)",
            (key, title, desc, owner, "draft", now),
        )
        fid = cur.lastrowid
        write_audit(conn, user["username"], "create_flag", "flag", fid, key)
        write_history(conn, user["username"], "create_flag", f"登记开关 {key}", flag_id=fid)
        conn.commit()
    return {"id": fid, "key": key, "status": "draft"}


@router.post("/{flag_id}/archive")
def archive_flag(flag_id: int, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    with connect() as conn:
        row = conn.execute("SELECT * FROM flags WHERE id=?", (flag_id,)).fetchone()
        if not row:
            raise HTTPException(404, detail="开关不存在")
        if row["status"] == "archived":
            raise HTTPException(400, detail="已归档")
        conn.execute("UPDATE flags SET status='archived' WHERE id=?", (flag_id,))
        write_history(conn, user["username"], "archive", f"归档 {row['key']}", flag_id=flag_id)
        write_audit(conn, user["username"], "archive", "flag", flag_id, row["key"])
        conn.commit()
    return {"id": flag_id, "status": "archived"}
