import re
import time
import uuid
from urllib.parse import parse_qs, urlparse

import requests

import cookie_store

CONFIRM_URL = "https://uop.quark.cn/cas/ajax/loginWithKpsAndQrcodeToken"
TOKEN_URL = "https://uop.quark.cn/cas/ajax/getTokenForQrcodeLogin"
STATUS_URL = "https://uop.quark.cn/cas/ajax/getServiceTicketByQrcodeToken"

_UA = (
    "Mozilla/5.0 (Linux; U; Android 12; zh-CN; PDPM00 Build/RKQ1.211103.002) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/144.0.7559.86 "
    "Quark/10.21.0.1185 Mobile Safari/537.36"
)
_HEADERS = {
    "User-Agent": _UA,
    "Referer": "https://b.quark.cn/",
    "Origin": "https://b.quark.cn",
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept": "application/json, text/plain, */*",
}


def new_desktop_token():
    resp = requests.get(
        TOKEN_URL,
        params={"client_id": 532, "v": "1.2", "request_id": str(uuid.uuid4())},
        headers=_HEADERS,
        timeout=15,
    )
    token = resp.json().get("data", {}).get("members", {}).get("token")
    if not token:
        raise RuntimeError("获取桌面端二维码 token 失败")
    return token


def extract_token(text):
    text = (text or "").strip()
    if not text:
        return None
    if text.startswith("sta") and re.fullmatch(r"[A-Za-z0-9_-]+", text):
        return text
    if not re.match(r"^https?://", text):
        return None
    params = parse_qs(urlparse(text).query)
    token = params.get("token", [None])[0]
    if token:
        return token
    return None


def token_status(token):
    try:
        resp = requests.get(
            STATUS_URL,
            params={
                "client_id": 532,
                "v": "1.2",
                "token": token,
                "request_id": str(uuid.uuid4()),
            },
            headers=_HEADERS,
            timeout=15,
        )
        return resp.json().get("status")
    except requests.RequestException:
        return None


def confirm_token(token, cred=None):
    cred = cred or cookie_store.load_confirm_cred()
    if not cred or not cred.get("sign_wg") or not cred.get("kps_wg"):
        return False, "号主尚未录入代确认凭据"
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        return False, "二维码 token 格式无效"
    now_ms = int(time.time() * 1000)
    body = {
        "client_id": 532,
        "v": "1.2",
        "request_id": str(now_ms + 20),
        "sign_wg": cred["sign_wg"],
        "kps_wg": cred["kps_wg"],
        "vcode": str(now_ms),
        "token": token,
    }
    try:
        resp = requests.post(
            CONFIRM_URL,
            params={"pr": "ucpro", "fr": "android", "uc_param_str": ""},
            data=body,
            headers=_HEADERS,
            timeout=15,
        )
    except requests.RequestException as exc:
        return False, f"确认请求失败：{exc.__class__.__name__}"
    try:
        payload = resp.json()
    except ValueError:
        return False, f"确认接口返回异常（HTTP {resp.status_code}）"
    status = payload.get("status")
    header_status = resp.headers.get("x-response-status")
    if status == 2000000 or header_status == "2000000":
        return True, "已自动确认"
    return False, f"确认失败（status={status}, message={payload.get('message', '')}）"
