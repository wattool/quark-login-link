import os
import sys
import tempfile
import threading
import time

import requests
import yaml
from werkzeug.serving import make_server

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module
import cookie_store

BASE = "http://127.0.0.1:8899"
results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL"), name)


def main():
    cookie_store.validate_cookie = lambda c: (True, "ok")
    with tempfile.TemporaryDirectory() as td:
        cfg = os.path.join(td, "config.yaml")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write("")
        db = os.path.join(td, "links.db")
        application = app_module.create_app({
            "DATABASE": db,
            "CONFIG_PATH": cfg,
            "SECRET_KEY": b"e2e",
            "TESTING": True,
        })
        server = make_server("127.0.0.1", 8899, application)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        time.sleep(0.4)

        s = requests.Session()

        r = s.get(BASE + "/setup", timeout=5)
        check("首次启动进入初始化页", r.status_code == 200 and "初始化" in r.text)

        r = s.post(BASE + "/setup", data={"password": "e2epass123"}, allow_redirects=True, timeout=5)
        check("设置口令后进入管理后台", r.status_code == 200 and "管理后台" in r.text)

        with open(cfg, encoding="utf-8") as f:
            conf = yaml.safe_load(f)
        check("口令以哈希保存而非明文", "e2epass123" not in str(conf) and bool(conf.get("admin_hash")))

        r = s.post(BASE + "/admin/cookie/paste", data={"cookie": "__pus=E2ETOKEN; __uid=1"}, timeout=5)
        check("保存 Cookie 成功", r.status_code == 200 and r.json().get("ok"))

        r = s.post(BASE + "/admin/links", data={"hours": 1}, timeout=5)
        j = r.json()
        link = j.get("url", "")
        check("生成公网链接", r.status_code == 200 and "/l/" in link and j.get("hours") == 1)

        token = link.rsplit("/", 1)[-1]
        s2 = requests.Session()
        r = s2.get(link, timeout=5)
        check("访客打开链接看到扫码页", r.status_code == 200 and "扫码登录" in r.text and "jsQR" in r.text)

        import sqlite3
        conn = sqlite3.connect(db)
        lid = conn.execute("SELECT id FROM links").fetchone()[0]
        conn.execute("UPDATE links SET activated_at=? WHERE id=?", (time.time() - 2 * 3600, lid))
        conn.commit()
        conn.close()
        r = s2.get(link, timeout=5)
        check("过期链接返回 410", r.status_code == 410)

        r = s.post(BASE + "/admin/links", data={"hours": 24}, timeout=5)
        link2 = r.json()["url"]
        lid2 = link2.rsplit("/", 1)[-1]
        conn = sqlite3.connect(db)
        row_id = conn.execute("SELECT id FROM links WHERE token_hash=?", (app_module.token_hash(lid2),)).fetchone()[0]
        conn.close()
        s.post(BASE + f"/admin/links/{row_id}/revoke", timeout=5)
        r = requests.get(link2, timeout=5)
        check("吊销后链接返回 410", r.status_code == 410)

        anon = requests.Session()
        r = anon.get(BASE + "/admin", allow_redirects=False, timeout=5)
        check("未登录访问管理后台被重定向", r.status_code == 302)

        r = anon.get(BASE + "/l/not-a-token", timeout=5)
        check("未知 token 返回 404", r.status_code == 404)

        check("Cache-Control: no-store", "no-store" in r.headers.get("Cache-Control", ""))

        server.shutdown()
        t.join(timeout=3)

    ok = sum(1 for _, c in results if c)
    print(f"\n{ok}/{len(results)} checks passed")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()
