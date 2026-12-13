# 夸克扫码代确认工具

一个可自建的临时授权服务：访客打开一条有时效的链接，用手机扫电脑端夸克网盘登录二维码，服务端用预先录入的代确认凭据替账号持有人完成「确认登录」这一步，电脑端随即登录。

适合你自己或朋友在受控范围内临时 sharing 下载能力，不适合公开发放链接。

## 它做什么、不做什么

- 生成带有效期的单次授权链接；访客在有效期内可以让自己的电脑端扫码登录你授权的这个夸克账号。
- 账号持有人一次性录入抓包得到的 `sign_wg` / `kps_wg`，访客就不必每次找持有人手机点确认。
- 服务端只替持有人发「确认登录」；不兑换 ticket、不接管访客电脑端会话、不读取网盘文件。
- 链接过期或吊销后失效，但已经登录的电脑端会话不受本工具影响。

## 工作原理

桌面端扫码登录分三步：访客电脑端拿到二维码 token → 账号持有人手机点确认 → 访客电脑端轮询拿到登录态。抓包证实「点确认」对应 `POST https://uop.quark.cn/cas/ajax/loginWithKpsAndQrcodeToken`，body 中的 `sign_wg` / `kps_wg` 是账号级长期凭据，`token` 是访客桌面端二维码 token。服务端用这组凭据代发确认请求，因此持有人无需每次手动点。

二维码自身过期（返回 `50004002`）由前端轮询检测并提示重扫。

## 运行

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml
python app.py
```

首次打开 `http://127.0.0.1:8787/setup` 设置管理员口令。默认只监听本机；部署到远程主机时把 `config.yaml` 里的 `host` 改成 `0.0.0.0`，并用 Cloudflare Tunnel 等方式暴露 8787 端口，把公网地址填进后台「公网链接前缀」。

```bash
cloudflared tunnel --url http://127.0.0.1:8787
```

Windows 本机可直接双击 `start.bat`。

## 使用流程

1. 管理后台 →「代确认凭据」录入 `sign_wg` / `kps_wg`，保存并打开 `auto_confirm`。
2. 后台生成有时效的链接，把完整地址发给访客。
3. 访客手机打开链接 → 电脑端夸克选扫码登录 → 页面开启摄像头扫屏幕二维码（或截图识别 / 手动粘贴 token）→ 服务端自动确认 → 电脑端登录。

## 有效期与失败回落

- 计时从访客首次打开链接开始，默认 24 小时，可在后台调整（1–720 小时）。
- 到期或吊销后链接返回 410；每个扫码 token 3 分钟内有效，过期页面提示重扫。
- 没录入凭据、自动确认关闭或接口报错时，请求落到 `await_manual`，持有人可在后台「待确认请求」里重试或标记已确认。

## 安全说明

- 管理员口令用 PBKDF2-HMAC-SHA256（20 万次）加盐哈希；链接 token 只存 SHA256，明文只在生成时返回一次。
- `sign_wg` / `kps_wg`、Cookie、桌面 token 都经 Fernet 加密落盘，密钥在 `data/secret.key`（仅本机可读，不要外传）。
- `data/`、`config.yaml`、`*.key`、`*.enc` 都在 `.gitignore` 里，不会进仓库。
- 建议给 `/admin` 再套一层访问控制（基础认证或 IP 白名单）；只把链接发给信任的人。

## 文件

| 文件 | 作用 |
|---|---|
| `app.py` | Flask 应用、管理接口、扫码提交/状态接口、链接与请求状态机 |
| `quark_confirm.py` | 代确认 POST、二维码 token 解析、CAS 状态查询 |
| `cookie_store.py` | Cookie / 代确认凭据 / 桌面 token 的加密存储与校验 |
| `quark_auth.py` | 持有人自录登录态的扫码入口（保留的旧功能） |
| `templates/` | 管理页、登录页、初始化页、访客扫码页、失效页 |
| `config.example.yaml` | 配置模板，复制为 `config.yaml` 后修改 |
| `start.bat` / `start.ps1` / `stop.ps1` | Windows 本机启动/停止脚本 |

依赖见 `requirements.txt`（Python 3.10+）。

## 测试

```bash
python -m pytest tests -q
python tests/e2e_check.py
```
