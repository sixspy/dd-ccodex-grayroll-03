"""控制台摘要。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Header

from auth import current_user
from db import connect
from models import FLAG_STATUS_LABEL

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        flags = conn.execute("SELECT COUNT(*) c FROM flags").fetchone()["c"]
        active = conn.execute("SELECT COUNT(*) c FROM flags WHERE status='active'").fetchone()["c"]
        killed = conn.execute("SELECT COUNT(*) c FROM flags WHERE status='killed'").fetchone()["c"]
        releases = conn.execute("SELECT COUNT(*) c FROM releases WHERE official=1").fetchone()["c"]
        shadows = conn.execute(
            "SELECT COUNT(*) c FROM release_shadows WHERE status='open'"
        ).fetchone()["c"]
        overrides = conn.execute("SELECT COUNT(*) c FROM overrides WHERE active=1").fetchone()["c"]
        now = time.time()
        ov_no_expiry = conn.execute(
            "SELECT COUNT(*) c FROM overrides WHERE active=1 AND expires_at IS NULL"
        ).fetchone()["c"]
        ov_expired = conn.execute(
            "SELECT COUNT(*) c FROM overrides WHERE active=1 AND expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        ).fetchone()["c"]
        ov_effective = conn.execute(
            "SELECT COUNT(*) c FROM override_priority_ledger l JOIN overrides o ON o.id=l.override_id "
            "WHERE o.active=1 AND o.expires_at > ?",
            (now,),
        ).fetchone()["c"]
        contention = conn.execute("SELECT COUNT(*) c FROM contention_marks").fetchone()["c"]
        by_status = [
            {
                "status": r["status"],
                "label": FLAG_STATUS_LABEL.get(r["status"], r["status"]),
                "c": r["c"],
            }
            for r in conn.execute("SELECT status, COUNT(*) c FROM flags GROUP BY status").fetchall()
        ]
        recent = [
            dict(r)
            for r in conn.execute(
                "SELECT id, action, detail, actor, expires_at, created_at FROM change_history ORDER BY id DESC LIMIT 8"
            ).fetchall()
        ]
    return {
        "flags": flags,
        "active": active,
        "killed": killed,
        "releases": releases,
        "open_shadows": shadows,
        "active_overrides": overrides,
        "override_no_expiry": ov_no_expiry,
        "override_expired": ov_expired,
        "override_effective": ov_effective,
        "contention": contention,
        "by_status": by_status,
        "recent": recent,
    }
