"""入参校验。"""
from __future__ import annotations

import time
from datetime import datetime

from fastapi import HTTPException

from models import ENV_CODES, OVERRIDE_EFFECT, RULE_KINDS


def require_str(v: object, name: str, min_len: int = 1) -> str:
    if not isinstance(v, str) or len(v.strip()) < min_len:
        raise HTTPException(400, detail=f"{name}无效")
    return v.strip()


def require_int(v: object, name: str, lo: int | None = None, hi: int | None = None) -> int:
    try:
        n = int(v)  # type: ignore[arg-type]
    except Exception as e:
        raise HTTPException(400, detail=f"{name}须为整数") from e
    if lo is not None and n < lo:
        raise HTTPException(400, detail=f"{name}过小")
    if hi is not None and n > hi:
        raise HTTPException(400, detail=f"{name}过大")
    return n


def require_percent(v: object) -> int:
    return require_int(v, "灰度比例", 0, 100)


def require_rule_kind(v: object) -> str:
    s = require_str(v, "规则类型")
    if s not in RULE_KINDS:
        raise HTTPException(400, detail="规则类型非法")
    return s


def require_effect(v: object) -> str:
    s = require_str(v, "覆盖效果")
    if s not in OVERRIDE_EFFECT:
        raise HTTPException(400, detail="覆盖效果非法")
    return s


def require_flag_key(v: object) -> str:
    s = require_str(v, "开关键", 3)
    if " " in s or not all(ch.isalnum() or ch in "._-" for ch in s):
        raise HTTPException(400, detail="开关键格式非法")
    return s


def env_code_ok(code: str) -> str:
    if code not in ENV_CODES:
        raise HTTPException(400, detail="环境代码非法")
    return code


def require_expiry(v: object, now: float | None = None) -> float:
    """覆盖失效时刻：缺失、非法或已过期一律拒写（甲口径，覆盖正式册零增）。"""
    if v is None or (isinstance(v, str) and not v.strip()):
        raise HTTPException(400, detail="覆盖必须填写失效时刻")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        ts = float(v)
    elif isinstance(v, str):
        raw = v.strip()
        try:
            ts = float(raw)
        except ValueError:
            try:
                ts = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            except ValueError as e:
                raise HTTPException(400, detail="失效时刻格式非法") from e
    else:
        raise HTTPException(400, detail="失效时刻格式非法")
    if not ts > (time.time() if now is None else now):
        raise HTTPException(400, detail="失效时刻须晚于当前时刻")
    return ts
