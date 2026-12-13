import hashlib
import logging
import os
import secrets
import sqlite3
import time
from functools import wraps
from pathlib import Path

import yaml
from flask import (
    Flask,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import cookie_store
import quark_auth
import quark_confirm

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "data" / "links.db"
CONFIG_PATH = BASE_DIR / "config.yaml"
PBKDF2_ITERS = 200_000


def load_config(path=CONFIG_PATH):
    path = Path(path)
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def save_config(data, path=CONFIG_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ITERS).hex()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def link_state(row, now=None):
    now = time.time() if now is None else now
    if row["revoked"]:
        return "revoked"
    if row["activated_at"] is None:
        return "pending"
    if now >= row["activated_at"] + row["duration_hours"] * 3600:
        return "expired"
    return "active"


def create_app(test_config=None):
    test_config = test_config or {}
    app = Flask(__name__)
    app.config["DATABASE"] = test_config.get("DATABASE", DB_PATH)
    app.config["CONFIG_PATH"] = test_config.get("CONFIG_PATH", CONFIG_PATH)
    app.config["SECRET_KEY"] = test_config.get("SECRET_KEY", cookie_store.flask_secret())
    app.config["TESTING"] = test_config.get("TESTING", False)
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    app.secret_key = app.config["SECRET_KEY"]
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    init_db(app)

    def cfg():
        return load_config(app.config["CONFIG_PATH"])

    def has_admin():
        return bool(cfg().get("admin_hash"))

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("admin"):
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)
        return wrapped

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db:
            db.close()

    @app.after_request
    def no_store(resp):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp

    @app.route("/")
    def index():
        return redirect(url_for("admin_home"))

    @app.route("/setup", methods=["GET", "POST"])
    def setup():
        if has_admin():
            return redirect(url_for("admin_home"))
        error = None
        if request.method == "POST":
            pw = request.form.get("password", "")
            if len(pw) < 8:
                error = "口令至少 8 位"
            else:
                salt = secrets.token_hex(16)
                data = cfg()
                data["admin_salt"] = salt
                data["admin_hash"] = hash_password(pw, salt)
                data.setdefault("default_hours", 24)
                data.setdefault("public_prefix", "")
                data.setdefault("auto_confirm", True)
                save_config(data, app.config["CONFIG_PATH"])
                session["admin"] = True
                return redirect(url_for("admin_home"))
        return render_template("setup.html", error=error)

    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login():
        if not has_admin():
            return redirect(url_for("setup"))
        error = None
        if request.method == "POST":
            conf = cfg()
            pw = request.form.get("password", "")
            try:
                salt = conf["admin_salt"]
                ok = secrets.compare_digest(hash_password(pw, salt), conf["admin_hash"])
            except (KeyError, ValueError):
                ok = False
            if ok:
                session["admin"] = True
                return redirect(url_for("admin_home"))
            error = "口令错误"
        return render_template("login.html", error=error)

    @app.route("/admin/logout", methods=["POST"])
    def admin_logout():
        session.clear()
        return redirect(url_for("admin_login"))

    @app.route("/admin")
    @admin_required
    def admin_home():
        conf = cfg()
        db = get_db()
        rows = db.execute("SELECT * FROM links ORDER BY created_at DESC").fetchall()
        now = time.time()
        links = []
        for r in rows:
            state = link_state(r, now)
            remaining = 0
            if state == "active":
                remaining = int(r["activated_at"] + r["duration_hours"] * 3600 - now)
            links.append({
                "id": r["id"],
                "token_prefix": r["token_hash"][:10],
                "state": state,
                "remaining": remaining,
                "created": time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created_at"])),
                "activated": time.strftime("%Y-%m-%d %H:%M", time.localtime(r["activated_at"])) if r["activated_at"] else "-",
                "redeemed": bool(r["redeemed"]),
                "hours": r["duration_hours"],
            })
        qr_rows = db.execute(
            "SELECT q.*, l.token_hash FROM qr_requests q "
            "LEFT JOIN links l ON l.id=q.link_id ORDER BY q.created_at DESC LIMIT 50"
        ).fetchall()
        qr_requests = []
        for q in qr_rows:
            token = cookie_store.decrypt_text(q["desktop_token_enc"]) if q["desktop_token_enc"] else None
            qr_requests.append({
                "id": q["id"],
                "link_prefix": (q["token_hash"] or "")[:10],
                "token_mask": f"{token[:6]}…{token[-4:]}" if token and len(token) > 10 else "-",
                "state": q["status"],
                "message": q["message"] or "",
                "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(q["created_at"])),
            })
        prefix = conf.get("public_prefix", "").rstrip("/") or request.host_url.rstrip("/")
        return render_template(
            "admin.html",
            links=links,
            qr_requests=qr_requests,
            has_cookie=cookie_store.has_cookie(),
            has_confirm_cred=cookie_store.has_confirm_cred(),
            auto_confirm=bool(conf.get("auto_confirm", True)),
            default_hours=conf.get("default_hours", 24),
            public_prefix=conf.get("public_prefix", ""),
            prefix=prefix,
        )

    @app.route("/admin/config", methods=["POST"])
    @admin_required
    def admin_config():
        conf = cfg()
        try:
            hours = float(request.form.get("hours", 24))
        except ValueError:
            hours = 24
        conf["default_hours"] = min(720, max(1, hours))
        conf["public_prefix"] = request.form.get("public_prefix", "").strip()
        conf["auto_confirm"] = request.form.get("auto_confirm") == "on"
        save_config(conf, app.config["CONFIG_PATH"])
        return redirect(url_for("admin_home"))

    @app.route("/admin/password", methods=["POST"])
    @admin_required
    def admin_password():
        pw = request.form.get("password", "")
        if len(pw) < 8:
            return "口令至少 8 位", 400
        conf = cfg()
        salt = secrets.token_hex(16)
        conf["admin_salt"] = salt
        conf["admin_hash"] = hash_password(pw, salt)
        save_config(conf, app.config["CONFIG_PATH"])
        return redirect(url_for("admin_home"))

    @app.route("/admin/links", methods=["POST"])
    @admin_required
    def create_link():
        conf = cfg()
        try:
            hours = float(request.form.get("hours", conf.get("default_hours", 24)))
        except ValueError:
            hours = conf.get("default_hours", 24)
        hours = min(720, max(1, hours))
        token = secrets.token_urlsafe(32)
        db = get_db()
        db.execute(
            "INSERT INTO links (token_hash, created_at, duration_hours) VALUES (?, ?, ?)",
            (token_hash(token), time.time(), hours),
        )
        db.commit()
        prefix = conf.get("public_prefix", "").rstrip("/") or request.host_url.rstrip("/")
        return jsonify({"url": f"{prefix}/l/{token}", "hours": hours})

    @app.route("/admin/links/<int:link_id>/revoke", methods=["POST"])
    @admin_required
    def revoke_link(link_id):
        db = get_db()
        db.execute("UPDATE links SET revoked=1 WHERE id=?", (link_id,))
        db.commit()
        return redirect(url_for("admin_home"))

    @app.route("/admin/cookie/paste", methods=["POST"])
    @admin_required
    def paste_cookie():
        raw = request.form.get("cookie", "")
        normalized = cookie_store.normalize_cookie(raw)
        ok, msg = cookie_store.validate_cookie(normalized)
        if not ok:
            return jsonify({"ok": False, "message": msg}), 400
        cookie_store.save_cookie(normalized)
        return jsonify({"ok": True, "message": msg})

    @app.route("/admin/cookie/qr/new", methods=["POST"])
    @admin_required
    def cookie_qr_new():
        try:
            return jsonify(quark_auth.new_session())
        except Exception as exc:
            return jsonify({"ok": False, "message": str(exc)}), 502

    @app.route("/admin/cookie/qr/<sid>/status")
    @admin_required
    def cookie_qr_status(sid):
        result = quark_auth.poll_session(sid)
        if result.get("state") == "confirmed":
            payload = {"state": "confirmed"}
            ok, msg = cookie_store.validate_cookie(result["cookie"])
            if ok:
                cookie_store.save_cookie(result["cookie"])
                payload["message"] = "登录态已保存"
            else:
                payload = {"state": "failed", "message": f"兑换成功但校验未过：{msg}"}
            return jsonify(payload)
        return jsonify(result)

    @app.route("/admin/confirm-cred", methods=["POST"])
    @admin_required
    def save_confirm_cred():
        sign_wg = request.form.get("sign_wg", "").strip()
        kps_wg = request.form.get("kps_wg", "").strip()
        if not sign_wg or not kps_wg:
            return jsonify({"ok": False, "message": "sign_wg 和 kps_wg 都不能为空"}), 400
        cookie_store.save_confirm_cred(sign_wg, kps_wg)
        return jsonify({"ok": True, "message": "代确认凭据已加密保存"})

    @app.route("/admin/confirm-cred/delete", methods=["POST"])
    @admin_required
    def delete_confirm_cred():
        cookie_store.delete_confirm_cred()
        return jsonify({"ok": True, "message": "代确认凭据已删除"})

    def _apply_confirm(row, manual=False):
        token = cookie_store.decrypt_text(row["desktop_token_enc"]) if row["desktop_token_enc"] else None
        if not token:
            return False, "token 已无法解密"
        if manual:
            result = (True, "已标记手动确认")
        else:
            result = quark_confirm.confirm_token(token)
        status = "confirmed" if result[0] else "failed"
        get_db().execute(
            "UPDATE qr_requests SET status=?, message=? WHERE id=?",
            (status, result[1], row["id"]),
        )
        get_db().commit()
        return result

    @app.route("/admin/qr/<int:qr_id>/retry", methods=["POST"])
    @admin_required
    def qr_retry(qr_id):
        db = get_db()
        row = db.execute("SELECT * FROM qr_requests WHERE id=?", (qr_id,)).fetchone()
        if not row:
            return jsonify({"ok": False, "message": "请求不存在"}), 404
        ok, msg = _apply_confirm(row)
        if not ok:
            db.execute("UPDATE qr_requests SET status='await_manual' WHERE id=?", (qr_id,))
            db.commit()
        return jsonify({"ok": ok, "message": msg})

    @app.route("/admin/qr/<int:qr_id>/manual", methods=["POST"])
    @admin_required
    def qr_manual(qr_id):
        db = get_db()
        row = db.execute("SELECT * FROM qr_requests WHERE id=?", (qr_id,)).fetchone()
        if not row:
            return jsonify({"ok": False, "message": "请求不存在"}), 404
        _apply_confirm(row, manual=True)
        return jsonify({"ok": True, "message": "已标记手动确认"})

    @app.route("/l/<token>")
    def redeem(token):
        db = get_db()
        row = db.execute("SELECT * FROM links WHERE token_hash=?", (token_hash(token),)).fetchone()
        if not row:
            abort(404)
        state = link_state(row)
        if state in ("expired", "revoked"):
            abort(410)
        now = time.time()
        if row["activated_at"] is None:
            db.execute("UPDATE links SET activated_at=? WHERE id=?", (now, row["id"]))
            remaining = row["duration_hours"] * 3600
        else:
            remaining = row["activated_at"] + row["duration_hours"] * 3600 - now
        if not row["redeemed"]:
            db.execute("UPDATE links SET redeemed=1 WHERE id=?", (row["id"],))
        db.commit()
        return render_template("redeem.html", link_token=token, remaining=int(remaining))

    @app.route("/l/<token>/qr", methods=["POST"])
    def submit_desktop_token(token):
        db = get_db()
        row = db.execute("SELECT * FROM links WHERE token_hash=?", (token_hash(token),)).fetchone()
        if not row:
            abort(404)
        if link_state(row) in ("expired", "revoked"):
            abort(410)
        raw = request.form.get("token", "").strip()
        desktop_token = quark_confirm.extract_token(raw)
        if not desktop_token:
            return jsonify({"ok": False, "message": "无法识别二维码，请粘贴完整链接或 sta 开头的 token"}), 400
        conf = cfg()
        encrypted = cookie_store.encrypt_text(desktop_token)
        cur = db.execute(
            "INSERT INTO qr_requests (link_id, request_id, desktop_token_enc, status, message, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (row["id"], desktop_token, encrypted, "pending", "", time.time()),
        )
        db.commit()
        qr_id = cur.lastrowid
        record = db.execute("SELECT * FROM qr_requests WHERE id=?", (qr_id,)).fetchone()
        if conf.get("auto_confirm", True):
            ok, msg = _apply_confirm(record)
            if not ok:
                db.execute(
                    "UPDATE qr_requests SET status='await_manual', message=? WHERE id=?",
                    (msg, qr_id),
                )
                db.commit()
            state = "confirmed" if ok else "await_manual"
        else:
            state = "await_manual"
            db.execute(
                "UPDATE qr_requests SET status='await_manual', message='自动确认已关闭' WHERE id=?",
                (qr_id,),
            )
            db.commit()
        message = db.execute("SELECT message FROM qr_requests WHERE id=?", (qr_id,)).fetchone()["message"]
        return jsonify({"ok": True, "qr_id": qr_id, "state": state, "message": message or ""})

    @app.route("/l/<token>/qr/<int:qr_id>/status")
    def desktop_token_status(token, qr_id):
        db = get_db()
        row = db.execute(
            "SELECT q.* FROM qr_requests q JOIN links l ON l.id=q.link_id "
            "WHERE q.id=? AND l.token_hash=?",
            (qr_id, token_hash(token)),
        ).fetchone()
        if not row:
            abort(404)
        state = row["status"]
        if state == "pending":
            token_plain = cookie_store.decrypt_text(row["desktop_token_enc"])
            status = quark_confirm.token_status(token_plain) if token_plain else None
            if status == 50004002:
                db.execute("UPDATE qr_requests SET status='expired', message='二维码已过期' WHERE id=?", (qr_id,))
                db.commit()
                state = "expired"
        return jsonify({"state": state, "message": row["message"] or ""})

    @app.errorhandler(410)
    def gone(_e):
        return render_template("gone.html"), 410

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("gone.html", reason="链接不存在"), 404

    return app


def init_db(app):
    path = Path(app.config["DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_hash TEXT UNIQUE NOT NULL,
            created_at REAL NOT NULL,
            activated_at REAL,
            duration_hours REAL NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            redeemed INTEGER NOT NULL DEFAULT 0
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS qr_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            link_id INTEGER NOT NULL,
            request_id TEXT NOT NULL,
            desktop_token_enc TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            message TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            UNIQUE(request_id)
        )"""
    )
    conn.commit()
    conn.close()


if __name__ == "__main__":
    application = create_app()
    conf = load_config()
    application.run(
        host=conf.get("host", "127.0.0.1"),
        port=int(conf.get("port", 8787)),
        debug=False,
    )
