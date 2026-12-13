import json
import os
from pathlib import Path

import requests
from cryptography.fernet import Fernet

DATA_DIR = Path(__file__).parent / "data"
KEY_FILE = DATA_DIR / "secret.key"
COOKIE_FILE = DATA_DIR / "cookie.enc"
CONFIRM_CRED_FILE = DATA_DIR / "confirm_cred.enc"
FLASK_SECRET_FILE = DATA_DIR / "flask_secret.key"

MEMBER_URL = "https://drive-pc.quark.cn/1/clouddrive/member?pr=ucpro&fr=pc"
KEEP_KEYS = ("__pus", "__puus", "__uid", "__kps", "sign", "vcode")

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _ensure_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _restrict(path):
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _fernet():
    _ensure_dir()
    if not KEY_FILE.exists():
        KEY_FILE.write_bytes(Fernet.generate_key())
        _restrict(KEY_FILE)
    return Fernet(KEY_FILE.read_bytes())


def flask_secret():
    _ensure_dir()
    if not FLASK_SECRET_FILE.exists():
        FLASK_SECRET_FILE.write_bytes(os.urandom(32))
        _restrict(FLASK_SECRET_FILE)
    return FLASK_SECRET_FILE.read_bytes()


def save_cookie(cookie_str):
    _ensure_dir()
    token = _fernet().encrypt(cookie_str.strip().encode("utf-8"))
    COOKIE_FILE.write_bytes(token)
    _restrict(COOKIE_FILE)


def load_cookie():
    if not COOKIE_FILE.exists():
        return None
    try:
        return _fernet().decrypt(COOKIE_FILE.read_bytes()).decode("utf-8")
    except Exception:
        return None


def has_cookie():
    return bool(load_cookie())


def save_confirm_cred(sign_wg, kps_wg):
    _ensure_dir()
    payload = {"sign_wg": sign_wg.strip(), "kps_wg": kps_wg.strip()}
    token = _fernet().encrypt(json.dumps(payload).encode("utf-8"))
    CONFIRM_CRED_FILE.write_bytes(token)
    _restrict(CONFIRM_CRED_FILE)


def load_confirm_cred():
    if not CONFIRM_CRED_FILE.exists():
        return None
    try:
        return json.loads(_fernet().decrypt(CONFIRM_CRED_FILE.read_bytes()).decode("utf-8"))
    except Exception:
        return None


def has_confirm_cred():
    cred = load_confirm_cred()
    return bool(cred and cred.get("sign_wg") and cred.get("kps_wg"))


def delete_confirm_cred():
    if CONFIRM_CRED_FILE.exists():
        CONFIRM_CRED_FILE.unlink()


def encrypt_text(text):
    return _fernet().encrypt(text.encode("utf-8")).decode("ascii")


def decrypt_text(token):
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except Exception:
        return None


def normalize_cookie(raw):
    parts = []
    for item in raw.replace(";", "\n").splitlines():
        item = item.strip()
        if not item or "=" not in item:
            continue
        name = item.split("=", 1)[0].strip()
        if name in KEEP_KEYS:
            parts.append(item)
    return "; ".join(parts)


def validate_cookie(cookie_str):
    if not cookie_str or not cookie_str.strip():
        return False, "Cookie 为空"
    if "__pus" not in cookie_str:
        return False, "缺少关键字段 __pus，请确认粘贴的是已登录的夸克 Cookie"
    try:
        resp = requests.get(
            MEMBER_URL,
            headers={"Cookie": cookie_str.strip(), "User-Agent": _UA, "Referer": "https://pan.quark.cn/"},
            timeout=15,
        )
        body = resp.text[:400]
        if resp.status_code == 200 and ("200" in body or '"status":200' in body or "member_type" in body):
            return True, "Cookie 有效"
        return False, f"夸克接口未确认登录态（HTTP {resp.status_code}）"
    except requests.RequestException as exc:
        return False, f"校验请求失败：{exc.__class__.__name__}"
