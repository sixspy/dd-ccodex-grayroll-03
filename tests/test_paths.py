from fastapi.testclient import TestClient
from app import app


def _h(client):
    t = client.post("/api/login", json={"username": "admin", "password": "admin123"}).json()["token"]
    return {"Authorization": f"Bearer {t}"}


def test_shadow_release_promote():
    with TestClient(app) as client:
        h = _h(client)
        r = client.post(
            "/api/releases/publish",
            headers=h,
            json={
                "flag_id": 3,
                "env_id": 2,
                "kind": "percent",
                "percent": 5,
                "summary": "预发影子五成试配",
                "use_shadow": True,
            },
        )
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        p = client.post(f"/api/releases/shadow/{sid}/promote", headers=h, json={})
        assert p.status_code == 200, p.text
        assert p.json()["mode"] == "official"


def test_override_force_on():
    """覆盖求值只认带有效到期的正式行：种子行有到期则命中覆盖，缺时刻则忽略。"""
    from db import connect

    with TestClient(app) as client:
        h = _h(client)
        r = client.post(
            "/api/evaluate",
            headers=h,
            json={"flag_key": "checkout.new_pay", "env_code": "prod", "subject_key": "u-9999"},
        )
        assert r.status_code == 200
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM overrides WHERE flag_id=1 AND env_id=3 AND subject_key='u-9999'"
            ).fetchone()
        body = r.json()
        if row and row["expires_at"] is not None:
            assert body["enabled"] is True
            assert "override" in body["reason"]
        else:
            # 本地旧库沿用：缺失效时刻 → 故障关闭，不得当作强制开
            assert "override" not in body["reason"]
            assert body.get("override_ignored") == "missing_expiry"


def test_dashboard():
    with TestClient(app) as client:
        h = _h(client)
        r = client.get("/api/dashboard", headers=h)
        assert r.status_code == 200
        assert r.json()["flags"] >= 5
