"""并发双请求脚本：duel_override_ttl。

对同一主体（同一 flag/env/subject）发起两路真实 HTTP 写覆盖，验证「同一主体上的
覆盖互斥」：

  A 段（并行）：两路同时出发。无论是否重叠，正式覆盖表在该主体上只能有一行、
     且必须带 expires_at；台账与覆盖行账实一致；凡出现 409 的一方，必须留下
     争用记录且不得落正式。
  B 段（争用）：外部先以 winner 身份持有该主体锁（等价于 winner 正在取舍段内），
     此时 loser 发起请求：必须 409、只落争用记录、覆盖行/台账/历史零增；
     winner 随后发起请求：200，且只落一行带到期正式覆盖。

用法：.venv/bin/python scripts/duel_override_ttl.py
退出码 0 = 通过；1 = 断言失败。
"""
from __future__ import annotations

import random
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from app import app  # noqa: E402
from db import connect, init_db  # noqa: E402

PORT = 11899
FLAG_FEED = 3
ENV_PROD = 3


def _subject(tag: str) -> str:
    return f"u-ttl-duel-{tag}-{random.randint(100000, 999999)}"


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _lock_key(subject: str) -> str:
    return f"flag-override:{FLAG_FEED}:{ENV_PROD}:{subject}"


def _cleanup(subject: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM override_priority_ledger WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM overrides WHERE subject_key=?", (subject,))
        conn.execute("DELETE FROM change_history WHERE detail LIKE ?", (f"%{subject}%",))
        conn.execute("DELETE FROM contention_marks WHERE lock_key=?", (_lock_key(subject),))
        conn.execute("DELETE FROM row_locks WHERE lock_key=?", (_lock_key(subject),))
        conn.commit()


def _hold(subject: str, holder: str, ttl: float = 30.0) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO row_locks(lock_key, holder, expires_at) VALUES(?,?,?) "
            "ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder, expires_at=excluded.expires_at",
            (_lock_key(subject), holder, time.time() + ttl),
        )
        conn.commit()


def _drop_hold(subject: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM row_locks WHERE lock_key=?", (_lock_key(subject),))
        conn.commit()


def _state(subject: str) -> dict:
    with connect() as conn:
        return {
            "overrides": [dict(r) for r in conn.execute(
                "SELECT * FROM overrides WHERE subject_key=?", (subject,)).fetchall()],
            "ledger": [dict(r) for r in conn.execute(
                "SELECT * FROM override_priority_ledger WHERE subject_key=?", (subject,)).fetchall()],
            "history": [dict(r) for r in conn.execute(
                "SELECT * FROM change_history WHERE detail LIKE ?", (f"%{subject}%",)).fetchall()],
            "marks": [dict(r) for r in conn.execute(
                "SELECT * FROM contention_marks WHERE lock_key=?", (_lock_key(subject),)).fetchall()],
        }


def _payload(subject: str) -> dict:
    return {
        "flag_id": FLAG_FEED,
        "env_id": ENV_PROD,
        "subject_key": subject,
        "effect": "force_on",
        "note": "duel_override_ttl 并发双请求",
        "expires_at": _iso(time.time() + 3600),
    }


def _consistency(subject: str, expect_codes: tuple[int, ...] | None) -> tuple[bool, dict]:
    st = _state(subject)
    ok = True
    rows = st["overrides"]
    if len(rows) > 1:
        print(f"✗ 正式覆盖表同一主体出现多行: {len(rows)}")
        ok = False
    if rows and rows[0]["expires_at"] is None:
        print("✗ 正式覆盖缺失效时刻")
        ok = False
    if len(st["ledger"]) > 1:
        print(f"✗ 优先序台账同一主体出现多行: {len(st['ledger'])}")
        ok = False
    if rows and st["ledger"]:
        if float(rows[0]["expires_at"]) != float(st["ledger"][0]["expires_at"]) or int(
            st["ledger"][0]["override_id"]
        ) != int(rows[0]["id"]):
            print("✗ 覆盖行与优先序台账账实不符")
            ok = False
    return ok, st


def main() -> int:
    init_db()
    ok = True

    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{PORT}"
    for _ in range(100):
        try:
            if httpx.get(f"{base}/api/health", timeout=0.5).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    else:
        print("服务未就绪")
        return 1

    tokens = {}
    for u, p in (("writer", "writer123"), ("admin", "admin123")):
        r = httpx.post(f"{base}/api/login", json={"username": u, "password": p}, timeout=5)
        tokens[u] = r.json()["token"]

    # ---------- A 段：并行双请求 ----------
    subject_a = _subject("par")
    barrier = threading.Barrier(2)
    results: dict[str, tuple[int, dict]] = {}

    def duel(user: str) -> None:
        barrier.wait()
        r = httpx.post(
            f"{base}/api/overrides",
            headers={"Authorization": f"Bearer {tokens[user]}"},
            json=_payload(subject_a),
            timeout=10,
        )
        try:
            body = r.json()
        except Exception:
            body = {"raw": r.text}
        results[user] = (r.status_code, body)

    threads = [threading.Thread(target=duel, args=(u,)) for u in ("writer", "admin")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    codes = sorted(s for s, _ in results.values())
    print("A 段并行双请求:", {u: (s, b.get("detail") or b.get("id")) for u, (s, b) in results.items()})
    if not all(c in (200, 409) for c in codes):
        print(f"✗ 并行结果出现非 200/409: {codes}")
        ok = False
    good, st = _consistency(subject_a, None)
    ok = ok and good
    for user, (status, _) in results.items():
        if status == 409:
            marks = [m for m in st["marks"] if m["loser"] == user]
            if not marks:
                print(f"✗ 争用败方 {user} 未留争用记录")
                ok = False
    if len(st["history"]) != len([1 for s, _ in results.values() if s == 200]):
        print("✗ 历史条数与胜出请求数不一致（败方落了正式账）")
        ok = False

    # ---------- B 段：确定性争用 + 胜方收尾 ----------
    subject_b = _subject("duel")
    _hold(subject_b, "writer")
    loser_resp = httpx.post(
        f"{base}/api/overrides",
        headers={"Authorization": f"Bearer {tokens['admin']}"},
        json=_payload(subject_b),
        timeout=10,
    )
    print("B 段争用败方:", loser_resp.status_code, loser_resp.json())
    if loser_resp.status_code != 409:
        print("✗ 持锁期间另一写者未 409")
        ok = False
    st_b = _state(subject_b)
    if st_b["overrides"] or st_b["ledger"] or st_b["history"]:
        print("✗ 争用败方落了正式：覆盖/台账/历史应零增")
        ok = False
    if not st_b["marks"] or st_b["marks"][-1]["loser"] != "admin" or st_b["marks"][-1]["winner"] != "writer":
        print("✗ 争用记录缺失或错位")
        ok = False

    _drop_hold(subject_b)
    winner_resp = httpx.post(
        f"{base}/api/overrides",
        headers={"Authorization": f"Bearer {tokens['writer']}"},
        json=_payload(subject_b),
        timeout=10,
    )
    print("B 段胜方:", winner_resp.status_code, winner_resp.json())
    if winner_resp.status_code != 200:
        print("✗ 胜方未能落正式覆盖")
        ok = False
    good, st_b = _consistency(subject_b, None)
    ok = ok and good
    if len(st_b["overrides"]) != 1:
        print(f"✗ 胜方正式覆盖应恰一行，实际 {len(st_b['overrides'])}")
        ok = False

    ev = httpx.post(
        f"{base}/api/evaluate",
        headers={"Authorization": f"Bearer {tokens['admin']}"},
        json={"flag_key": "feed.ranking_v2", "env_code": "prod", "subject_key": subject_b},
        timeout=5,
    ).json()
    print("B 段求值:", ev)
    if ev.get("reason") != "override:force_on" or not ev.get("override_expires_at"):
        print("✗ 求值未优先命中带到期正式覆盖")
        ok = False

    server.should_exit = True
    thread.join(timeout=5)
    _cleanup(subject_a)
    _cleanup(subject_b)
    print("PASS duel_override_ttl" if ok else "FAIL duel_override_ttl")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
