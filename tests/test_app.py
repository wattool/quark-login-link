import os
import sys
import time

import pytest
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module
import cookie_store


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(yaml.safe_dump({"admin_salt": "00", "admin_hash": "x"}), encoding="utf-8")
    db = tmp_path / "links.db"
    monkeypatch.setattr(cookie_store, "CONFIRM_CRED_FILE", tmp_path / "confirm_cred.enc")
    application = app_module.create_app({
        "DATABASE": db,
        "CONFIG_PATH": cfg,
        "SECRET_KEY": b"test-secret-key",
        "TESTING": True,
    })
    return application, application.test_client(), db, cfg


def make_link(db, hours=24, activated_at=None, revoked=0, redeemed=0):
    import sqlite3
    conn = sqlite3.connect(db)
    cur = conn.execute(
        "INSERT INTO links (token_hash, created_at, activated_at, duration_hours, revoked, redeemed) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("t" * 64, time.time(), activated_at, hours, revoked, redeemed),
    )
    lid = cur.lastrowid
    conn.commit()
    conn.close()
    return lid


def test_admin_requires_login(env):
    _app, client, _db, _cfg = env
    assert client.get("/admin", follow_redirects=False).status_code == 302
    assert client.post("/admin/links", data={"hours": 24}).status_code == 302


def test_link_activates_on_first_open(env, monkeypatch):
    application, client, db, _cfg = env
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO links (token_hash, created_at, duration_hours) VALUES (?, ?, ?)",
        (app_module.token_hash("mytoken"), time.time(), 24),
    )
    conn.commit()
    before = conn.execute("SELECT activated_at FROM links").fetchone()[0]
    assert before is None
    conn.close()

    r = client.get("/l/mytoken")
    assert r.status_code == 200
    assert b"\xe6\x89\xab\xe7\xa0\x81\xe7\x99\xbb\xe5\xbd\x95" in r.data  # 扫码登录

    conn = sqlite3.connect(db)
    after, redeemed = conn.execute("SELECT activated_at, redeemed FROM links").fetchone()
    conn.close()
    assert after is not None
    assert redeemed == 1

    with application.app_context():
        import sqlite3 as sq
        c = sq.connect(db)
        c.row_factory = sq.Row
        row = c.execute("SELECT * FROM links").fetchone()
        c.close()
        assert app_module.link_state(row, after + 10) == "active"
        assert app_module.link_state(row, after + 24 * 3600 + 10) == "expired"


def test_expired_and_revoked_return_410(env, monkeypatch):
    _app, client, db, _cfg = env
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO links (token_hash, created_at, activated_at, duration_hours) VALUES (?, ?, ?, ?)",
        (app_module.token_hash("old"), time.time(), time.time() - 90000, 24),
    )
    conn.execute(
        "INSERT INTO links (token_hash, created_at, activated_at, duration_hours, revoked) "
        "VALUES (?, ?, ?, ?, 1)",
        (app_module.token_hash("gone"), time.time(), time.time(), 24),
    )
    conn.commit()
    conn.close()
    assert client.get("/l/old").status_code == 410
    assert client.get("/l/gone").status_code == 410


def test_unknown_token_is_404(env):
    _app, client, _db, _cfg = env
    assert client.get("/l/does-not-exist").status_code == 404


def test_cookie_encryption_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(cookie_store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cookie_store, "KEY_FILE", tmp_path / "secret.key")
    monkeypatch.setattr(cookie_store, "COOKIE_FILE", tmp_path / "cookie.enc")
    secret = "__pus=xyz123; __puus=abc456; __uid=42"
    cookie_store.save_cookie(secret)
    assert cookie_store.load_cookie() == secret
    assert cookie_store.has_cookie()
    raw = (tmp_path / "cookie.enc").read_bytes()
    assert b"__pus" not in raw and b"xyz123" not in raw


def test_normalize_cookie_keeps_only_auth_keys():
    raw = "__pus=a; foo=bar; __puus=b; other=x; __uid=c"
    out = cookie_store.normalize_cookie(raw)
    assert out == "__pus=a; __puus=b; __uid=c"


def test_confirm_cred_encryption_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(cookie_store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cookie_store, "KEY_FILE", tmp_path / "secret.key")
    monkeypatch.setattr(cookie_store, "CONFIRM_CRED_FILE", tmp_path / "confirm_cred.enc")
    cookie_store.save_confirm_cred("sign-abc", "kps-xyz")
    cred = cookie_store.load_confirm_cred()
    assert cred == {"sign_wg": "sign-abc", "kps_wg": "kps-xyz"}
    assert cookie_store.has_confirm_cred()
    raw = (tmp_path / "confirm_cred.enc").read_bytes()
    assert b"sign-abc" not in raw and b"kps-xyz" not in raw
    cookie_store.delete_confirm_cred()
    assert not cookie_store.has_confirm_cred()


def test_confirm_token_success_and_failure(monkeypatch):
    import quark_confirm
    cred = {"sign_wg": "s", "kps_wg": "k"}
    calls = {}

    class Resp:
        status_code = 200
        headers = {"x-response-status": "2000000"}
        def json(self): return {"status": 2000000, "message": "ok"}

    def fake_post(url, **kwargs):
        calls["url"] = url
        calls["data"] = kwargs["data"]
        return Resp()
    monkeypatch.setattr(quark_confirm.requests, "post", fake_post)
    ok, msg = quark_confirm.confirm_token("sta_test_token", cred=cred)
    assert ok and calls["url"] == quark_confirm.CONFIRM_URL
    assert calls["data"]["token"] == "sta_test_token"
    assert calls["data"]["sign_wg"] == "s"

    class BadResp:
        status_code = 200
        headers = {}
        def json(self): return {"status": 50004005, "message": "fail"}
    monkeypatch.setattr(quark_confirm.requests, "post", lambda url, **kw: BadResp())
    ok2, msg2 = quark_confirm.confirm_token("sta_test_token", cred=cred)
    assert not ok2 and "50004005" in msg2


def test_extract_token_accepts_url_and_bare():
    import quark_confirm
    assert quark_confirm.extract_token("https://su.quark.cn/4_eMHBJ?token=sta123") == "sta123"
    assert quark_confirm.extract_token("sta_abc-123") == "sta_abc-123"
    assert quark_confirm.extract_token("garbage") is None


def test_qr_submit_auto_confirm_and_status(env, monkeypatch):
    application, client, db, _cfg = env
    import quark_confirm
    monkeypatch.setattr(quark_confirm, "confirm_token", lambda token: (True, "已自动确认"))
    monkeypatch.setattr(cookie_store, "encrypt_text", lambda t: "enc:" + t)
    monkeypatch.setattr(cookie_store, "decrypt_text", lambda t: t[4:] if t and t.startswith("enc:") else None)
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO links (token_hash, created_at, duration_hours) VALUES (?, ?, ?)",
        (app_module.token_hash("linktok"), time.time(), 24),
    )
    conn.commit(); conn.close()
    r = client.post("/l/linktok/qr", data={"token": "https://su.quark.cn/4_eMHBJ?token=sta_xyz"})
    assert r.status_code == 200
    j = r.get_json()
    assert j["ok"] and j["state"] == "confirmed"
    conn = sqlite3.connect(db)
    state = conn.execute("SELECT status FROM qr_requests WHERE id=?", (j["qr_id"],)).fetchone()[0]
    conn.close()
    assert state == "confirmed"
    r = client.get(f"/l/linktok/qr/{j['qr_id']}/status")
    assert r.get_json()["state"] == "confirmed"


def test_qr_submit_failure_falls_back_to_manual(env, monkeypatch):
    _application, client, db, _cfg = env
    import quark_confirm
    monkeypatch.setattr(quark_confirm, "confirm_token", lambda token: (False, "确认失败"))
    monkeypatch.setattr(cookie_store, "encrypt_text", lambda t: "enc:" + t)
    monkeypatch.setattr(cookie_store, "decrypt_text", lambda t: t[4:] if t and t.startswith("enc:") else None)
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO links (token_hash, created_at, duration_hours) VALUES (?, ?, ?)",
        (app_module.token_hash("fallbacktok"), time.time(), 24),
    )
    conn.commit(); conn.close()
    r = client.post("/l/fallbacktok/qr", data={"token": "sta_bad"})
    j = r.get_json()
    assert j["ok"] and j["state"] == "await_manual"
    assert "确认失败" in j["message"]


def test_admin_retry_and_manual_and_cred_routes(env, monkeypatch):
    _application, client, db, _cfg = env
    import quark_confirm
    monkeypatch.setattr(quark_confirm, "confirm_token", lambda token: (True, "重试成功"))
    monkeypatch.setattr(cookie_store, "encrypt_text", lambda t: "enc:" + t)
    monkeypatch.setattr(cookie_store, "decrypt_text", lambda t: t[4:] if t and t.startswith("enc:") else None)
    with client.session_transaction() as s:
        s["admin"] = True
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO links (token_hash, created_at, duration_hours) VALUES (?, ?, ?)",
        (app_module.token_hash("admintok"), time.time(), 24),
    )
    conn.commit(); conn.close()
    r = client.post("/l/admintok/qr", data={"token": "sta_admin"})
    qid = r.get_json()["qr_id"]
    conn = sqlite3.connect(db)
    conn.execute("UPDATE qr_requests SET status='await_manual' WHERE id=?", (qid,))
    conn.commit(); conn.close()
    r = client.post(f"/admin/qr/{qid}/retry")
    assert r.get_json()["ok"] and "重试成功" in r.get_json()["message"]
    r = client.post(f"/admin/qr/{qid}/manual")
    assert r.get_json()["ok"]
    r = client.post("/admin/confirm-cred", data={"sign_wg": "s2", "kps_wg": "k2"})
    assert r.get_json()["ok"]
    r = client.post("/admin/confirm-cred/delete")
    assert r.get_json()["ok"]


def test_generate_link_requires_admin_and_stores_hash(env, monkeypatch):
    application, client, db, _cfg = env
    with client.session_transaction() as s:
        s["admin"] = True
    r = client.post("/admin/links", data={"hours": 10})
    assert r.status_code == 200
    j = r.get_json()
    assert j["hours"] == 10
    token = j["url"].rsplit("/", 1)[-1]
    import sqlite3
    conn = sqlite3.connect(db)
    hashes = [row[0] for row in conn.execute("SELECT token_hash FROM links")]
    conn.close()
    assert app_module.token_hash(token) in hashes
    assert token not in hashes
