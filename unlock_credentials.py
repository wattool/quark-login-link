import base64
import hashlib
import json
import sys
from pathlib import Path

from cryptography.fernet import Fernet

BASE = Path(__file__).parent
CRED_FILE = BASE / "credentials.enc"
TARGET = BASE / "data" / "confirm_cred.json"

raw = CRED_FILE.read_bytes()
salt, token = raw[:16], raw[16:]
password = sys.argv[1] if len(sys.argv) > 1 else input("密码: ")
key = base64.urlsafe_b64encode(
    hashlib.pbkdf2_hmac("sha256", password.strip().encode(), salt, 200000)
)
try:
    payload = json.loads(Fernet(key).decrypt(token).decode("utf-8"))
except Exception:
    raise SystemExit("密码错误或文件损坏")

import cookie_store

cookie_store.save_confirm_cred(payload["sign_wg"], payload["kps_wg"])
cookie_store.save_cookie(payload["cookie"])
print("OK: 凭据已恢复")
