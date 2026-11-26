"""在线求值：给定主体键，返回开关在某环境是否命中。

覆盖优先序只认「已升正、带失效时刻、且未过期」的正式覆盖行；覆盖行与
优先序台账在同一连接同一事务里跨表联查，账实不符则不采信（不回落到
影子/草案，也不把缺时刻的草稿当成已强制开）。
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from auth import current_user
from db import connect
from policies import combine_rule, eval_percent
from validators import require_str

router = APIRouter(prefix="/api/evaluate", tags=["evaluate"])


class EvalIn(BaseModel):
    flag_key: str
    env_code: str
    subject_key: str


def resolve_override(conn, fid: int, eid: int, subject: str, now: float):
    """同一事务跨表联查覆盖行与优先序台账，返回 (row, ignored_reason)。"""
    ov = conn.execute(
        "SELECT * FROM overrides WHERE flag_id=? AND env_id=? AND subject_key=? AND active=1",
        (fid, eid, subject),
    ).fetchone()
    if not ov:
        return None, None
    if ov["expires_at"] is None:
        return None, "missing_expiry"
    if float(ov["expires_at"]) <= now:
        return None, "expired"
    ledger = conn.execute(
        "SELECT * FROM override_priority_ledger WHERE flag_id=? AND env_id=? AND subject_key=?",
        (fid, eid, subject),
    ).fetchone()
    if not ledger or int(ledger["override_id"]) != int(ov["id"]) or float(ledger["expires_at"]) != float(
        ov["expires_at"]
    ):
        return None, "ledger_mismatch"
    return ov, None


@router.post("")
def evaluate(body: EvalIn, authorization: str | None = Header(default=None)):
    current_user(authorization)
    flag_key = require_str(body.flag_key, "开关键", 2)
    env_code = require_str(body.env_code, "环境", 2)
    subject = require_str(body.subject_key, "主体键", 1)
    with connect() as conn:
        fl = conn.execute("SELECT * FROM flags WHERE key=?", (flag_key,)).fetchone()
        if not fl:
            raise HTTPException(404, detail="开关不存在")
        env = conn.execute("SELECT * FROM environments WHERE code=?", (env_code,)).fetchone()
        if not env:
            raise HTTPException(404, detail="环境不存在")
        if fl["status"] == "killed":
            return {
                "enabled": False,
                "reason": "flag_killed",
                "flag_key": flag_key,
                "env_code": env_code,
                "subject_key": subject,
            }
        if fl["status"] == "archived":
            return {
                "enabled": False,
                "reason": "flag_archived",
                "flag_key": flag_key,
                "env_code": env_code,
                "subject_key": subject,
            }
        now = time.time()
        ov, ignored = resolve_override(conn, fl["id"], env["id"], subject, now)
        if ov:
            return {
                "enabled": ov["effect"] == "force_on",
                "reason": f"override:{ov['effect']}",
                "flag_key": flag_key,
                "env_code": env_code,
                "subject_key": subject,
                "override_expires_at": float(ov["expires_at"]),
                "version": None,
            }
        rule = conn.execute(
            "SELECT * FROM flag_rules WHERE flag_id=? AND env_id=? AND official=1",
            (fl["id"], env["id"]),
        ).fetchone()
        extra = {"override_ignored": ignored} if ignored else {}
        if not rule:
            return {
                "enabled": False,
                "reason": "no_official_rule",
                "flag_key": flag_key,
                "env_code": env_code,
                "subject_key": subject,
                **extra,
            }
        percent_hit = eval_percent(subject, int(rule["percent"]), flag_key)
        cohort_hit = False
        if rule["cohort_id"]:
            cohort_hit = bool(
                conn.execute(
                    "SELECT 1 FROM cohort_members WHERE cohort_id=? AND subject_key=?",
                    (rule["cohort_id"], subject),
                ).fetchone()
            )
        enabled = combine_rule(rule["kind"], percent_hit, cohort_hit)
        return {
            "enabled": enabled,
            "reason": "rule",
            "kind": rule["kind"],
            "percent": rule["percent"],
            "percent_hit": percent_hit,
            "cohort_hit": cohort_hit,
            "version": rule["version"],
            "flag_key": flag_key,
            "env_code": env_code,
            "subject_key": subject,
            **extra,
        }


@router.get("/board")
def eval_board(authorization: str | None = Header(default=None)):
    """总览：各环境正式规则摘要。"""
    current_user(authorization)
    with connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT f.key AS flag_key, f.status, e.code AS env_code, r.kind, r.percent, r.version, r.cohort_id
                FROM flag_rules r
                JOIN flags f ON f.id=r.flag_id
                JOIN environments e ON e.id=r.env_id
                WHERE r.official=1
                ORDER BY f.key, e.risk_level
                """
            ).fetchall()
        ]
        by_status = [
            dict(x)
            for x in conn.execute("SELECT status, COUNT(*) c FROM flags GROUP BY status").fetchall()
        ]
    return {"rules": rows, "by_status": by_status}


@router.get("/priority")
def priority_view(authorization: str | None = Header(default=None)):
    """覆盖优先序账实对照：正式覆盖行 vs 台账，供求值页/总览页联查。"""
    current_user(authorization)
    now = time.time()
    with connect() as conn:
        ovs = {
            (r["flag_id"], r["env_id"], r["subject_key"]): dict(r)
            for r in conn.execute("SELECT * FROM overrides WHERE active=1").fetchall()
        }
        led = {
            (r["flag_id"], r["env_id"], r["subject_key"]): dict(r)
            for r in conn.execute("SELECT * FROM override_priority_ledger").fetchall()
        }
    items = []
    for k, ov in ovs.items():
        lg = led.get(k)
        expires = ov.get("expires_at")
        if expires is None:
            state = "draft_no_expiry"
        elif float(expires) <= now:
            state = "expired"
        elif not lg:
            state = "ledger_missing"
        elif int(lg["override_id"]) != int(ov["id"]) or float(lg["expires_at"]) != float(expires):
            state = "ledger_mismatch"
        else:
            state = "effective"
        items.append({
            "flag_id": k[0], "env_id": k[1], "subject_key": k[2],
            "effect": ov["effect"], "expires_at": expires, "state": state,
            "priority": lg["priority"] if lg else None,
        })
    items.sort(key=lambda x: (x["flag_id"], x["env_id"], x["subject_key"]))
    return {"items": items}
