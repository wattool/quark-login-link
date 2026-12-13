# 夸克扫码代确认工具

本机 Flask 服务 + Cloudflare Tunnel。访客手机打开链接，扫电脑端夸克网盘登录二维码，服务器用号主预授权的凭据替号主手机点「确认登录」，电脑端随即登录号主账号，可使用桌面端下载功能。

## 它是什么 / 不是什么

- 链接本身是一次扫码代确认的入口：拿到链接的人在有效期内可以给自己的电脑端登录号主账号。
- 号主只需一次性提供抓包得到的 `sign_wg`/`kps_wg`，访客无需再找号主手机确认。
- 号主凭据与桌面 token 都不明文落盘：凭据用 Fernet 加密，token 也加密存库。
- 只把链接发给你信任的人。到期或吊销后链接失效，但已登录的电脑端会话不受本工具控制。

## 机制

桌面端扫码登录分三步：访客电脑端取二维码 token → 号主手机点确认 → 访客电脑端轮询拿到登录态。抓包证实「点确认」是 `POST https://uop.quark.cn/cas/ajax/loginWithKpsAndQrcodeToken`，body 里的 `sign_wg`/`kps_wg` 是账号级长期凭据（各个夸克签到工具复用的就是这组），`token` 是访客桌面端二维码 token。实测这组凭据换任意新 token 都能返回 `2000000`，故可由服务器代发确认请求，无需号主每次手动点。

本工具只替号主发「确认」这一步，不兑换 ticket、不抢访客电脑端的登录态；二维码过期（50004002）由前端轮询检测并提示重扫。

## 使用步骤

1. **启动服务**：双击 `start.bat`，或 `python app.py`。首次启动打开 `http://127.0.0.1:8787` 设置管理员口令。
2. **录入代确认凭据**（号主做一次）：管理后台 →「代确认凭据」→ 填入抓包得到的 `sign_wg`/`kps_wg`（URL 解码后）→ 保存凭据。抓包步骤见后台页面底部说明。
3. **暴露公网**：另开终端运行 `cloudflared tunnel --url http://127.0.0.1:8787`，把得到的 https 地址填进「站点设置 → 公网链接前缀」。
4. **生成链接**：后台 → 生成有时效的链接 → 复制公网链接发给访客。
5. **访客使用**：手机打开链接 → 电脑端夸克网盘选扫码登录 → 点页面「开启摄像头扫码」对准电脑屏幕二维码（或用截图识别 / 手动粘贴 token）→ 服务器自动确认 → 电脑端登录。

## 有效期规则

- 计时从**访客首次打开链接**开始，默认 24 小时（1–720 可调）。
- 到期或被吊销后链接返回 410。
- 每个扫码请求的桌面 token 3 分钟内有效（夸克二维码自身 TTL），过期页面会提示重扫。

## 失败回落

- 未录入凭据 / 自动确认开关关闭 / 确认接口报错 → 请求置为 `await_manual`，页面提示「等待号主手机确认」并持续轮询。
- 号主在管理后台「待确认请求」里可「重试自动」或「标记已确认」，访客页面随即刷新为成功。
- 摄像头不可用时可用相册截图识别或手动粘贴 token（完整二维码链接或 `sta` 开头的 token）。

## 安全说明

- 管理员口令 PBKDF2-HMAC-SHA256（20 万次）加盐哈希。
- 号主凭据、Cookie、桌面 token 均 Fernet 加密落盘（`data/secret.key` 仅本机可读）；链接 token 只存 SHA256 哈希。
- 本机运行默认监听 `127.0.0.1`，公网暴露交给 Cloudflare Tunnel；部署到 Muse 等远程主机时在 `config.yaml` 设 `host: 0.0.0.0`。所有页面 `Cache-Control: no-store`。
- 登录态校验走夸克 `clouddrive/member` 接口。

## 依赖与文件

| 文件 | 作用 |
|---|---|
| `app.py` | Flask 应用、管理接口、扫码提交/状态接口、链接与请求状态机 |
| `quark_confirm.py` | 代确认 POST、二维码 token 解析、CAS 状态查询 |
| `cookie_store.py` | Cookie / 号主凭据 / 桌面 token 加密存储与校验 |
| `quark_auth.py` | 号主自录登录态的扫码入口（保留的旧功能） |
| `templates/` | 管理页、登录页、初始化页、访客扫码页、失效页 |
| `data/` | 加密凭据/Cookie、密钥、SQLite 库（不要外传） |
| `config.yaml` | 管理员口令哈希、默认时长、公网前缀、auto_confirm 开关 |

依赖见 `requirements.txt`（Python 3.13 已装齐）。

## 部署到 Muse / 远程主机

完整步骤见 [MUSE-DEPLOY.md](MUSE-DEPLOY.md)：上传代码 → `pip install -r requirements.txt` → `cp config.example.yaml config.yaml` → `python app.py` → 在 Muse 开 8787 端口隧道 → `/setup` 设口令、后台录入 `sign_wg`/`kps_wg` → 生成链接验证闭环。迁移时 `data/` 里的加密文件要一起搬，否则凭据和 Cookie 会失效。

## 测试

```
python -m pytest tests -q
python tests/e2e_check.py
```
