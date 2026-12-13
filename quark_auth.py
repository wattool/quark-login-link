import io
import re
import time
import uuid

import requests
import segno

TOKEN_URL = "https://uop.quark.cn/cas/ajax/getTokenForQrcodeLogin"
STATUS_URL = "https://uop.quark.cn/cas/ajax/getServiceTicketByQrcodeToken"
SCAN_TPL = (
    "https://su.quark.cn/4_eMHBJ?token={token}&client_id=532&ssb=weblogin"
    "&uc_param_str=&uc_biz_str=S:custom|OPT:SAREA@0|OPT:IMMERSIVE@1|OPT:BACK_BTN_STYLE@0"
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_HEADERS = {"User-Agent": _UA, "Referer": "https://pan.quark.cn/"}

_sessions = {}
_TTL = 180


def _rid():
    return str(uuid.uuid4())


def _svg_with_viewbox(qr):
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=6, border=2)
    svg = buf.getvalue().decode("utf-8")
    m = re.search(r'width="([\d.]+)"\s+height="([\d.]+)"', svg)
    if m:
        w, h = m.group(1), m.group(2)
        svg = svg.replace(f'width="{w}"', 'width="100%"', 1)
        svg = svg.replace(f'height="{h}"', 'height="100%"', 1)
        svg = svg.replace("<svg ", f'<svg viewBox="0 0 {w} {h}" ', 1)
    return svg


def new_session():
    resp = requests.get(
        TOKEN_URL,
        params={"client_id": 532, "v": "1.2", "request_id": _rid()},
        headers=_HEADERS,
        timeout=15,
    )
    payload = resp.json()
    token = payload.get("data", {}).get("members", {}).get("token")
    if not token:
        raise RuntimeError(f"获取二维码 token 失败：{payload.get('message', '未知错误')}")
    scan_url = SCAN_TPL.format(token=token)
    qr = segno.make(scan_url)
    sid = uuid.uuid4().hex
    _sessions[sid] = {"token": token, "created": time.time(), "ticket": None, "cookie": None}
    return {
        "session_id": sid,
        "scan_url": scan_url,
        "svg": _svg_with_viewbox(qr),
        "expires_in": _TTL,
    }


def poll_session(sid):
    state = _sessions.get(sid)
    if not state:
        return {"state": "failed", "message": "会话不存在，请重新生成二维码"}
    if time.time() - state["created"] > _TTL:
        return {"state": "expired"}

    resp = requests.get(
        STATUS_URL,
        params={"client_id": 532, "v": "1.2", "token": state["token"], "request_id": _rid()},
        headers=_HEADERS,
        timeout=15,
    )
    payload = resp.json()
    status = payload.get("status")
    if status == 50004001:
        return {"state": "waiting"}
    if status == 50004002:
        return {"state": "expired"}
    if status in (50004003, 50004004):
        return {"state": "failed", "message": "手机上取消了登录或登录失败，请重试"}
    if status == 2000000:
        ticket = payload.get("data", {}).get("members", {}).get("service_ticket")
        if not ticket:
            return {"state": "failed", "message": "未取得 service_ticket"}
        cookie = exchange_ticket(ticket)
        from cookie_store import normalize_cookie
        state["cookie"] = normalize_cookie(cookie)
        return {"state": "confirmed", "cookie": state["cookie"]}
    return {"state": "waiting"}


def exchange_ticket(ticket):
    s = requests.Session()
    s.headers.update(_HEADERS)
    s.get("https://uop.quark.cn/", timeout=15)
    s.get("https://pan.quark.cn/", timeout=15)
    s.get(
        "https://pan.quark.cn/account/info",
        params={"st": ticket, "lw": "scan"},
        timeout=15,
    )
    s.get(
        "https://pan.quark.cn/account/user_login_method_info",
        params={"fr": "pc", "platform": "pc"},
        timeout=15,
    )
    s.get(
        "https://drive-pc.quark.cn/1/clouddrive/auth/pc/flush",
        params={"pr": "ucpro", "fr": "pc", "uc_param_str": ""},
        timeout=15,
    )
    jar = s.cookies.get_dict()
    pus = jar.get("__pus")
    if not pus:
        raise RuntimeError("兑换登录态失败：服务端未下发 __pus，请重新扫码")
    keep = ("__pus", "__puus", "__uid", "__kps", "sign", "vcode")
    return "; ".join(f"{k}={v}" for k, v in jar.items() if k in keep)
