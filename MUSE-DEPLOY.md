# 远程主机部署指南

把本项目部署到任意有公网出口的 Linux 主机（含 Muse 一类的远程环境），让访客手机扫码、服务端代确认、电脑端登录。全程不需要在服务器上装 Git。

## 一、准备代码

把项目目录上传到服务器能访问的地方。若服务器支持从 Git 拉取，填你的仓库地址即可（仓库可以是私有或公开，取决于你自己）：

```
https://github.com/<你的用户名>/<你的仓库>.git
```

本项目不含任何真实凭据。`data/`、加密文件和 `config.yaml` 都不在仓库里，需要你按下面的步骤在服务器上自行录入。

## 二、安装 Python 依赖

服务器需要 Python 3.10+。进入项目目录：

```bash
cd quark-login-link
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 三、生成配置

```bash
cp config.example.yaml config.yaml
```

远程部署要把 `host` 保持 `0.0.0.0`（隧道才能连上），`port` 默认 8787。`admin_salt`、`admin_hash` 留空，稍后在网页里设置口令。`config.yaml` 含口令哈希，不要在公开场合展示。

## 四、启动服务

```bash
python app.py
```

看到 `Running on http://0.0.0.0:8787` 即启动成功。若要后台常驻：

```bash
nohup python app.py > app.log 2>&1 &
```

## 五、拿到公网地址

在主机上给 8787 端口开一条隧道 / 公网访问地址，例如：

```
https://xxxx-xxxx.trycloudflare.com
```

把这个地址填进后台「public_prefix」（或留空让程序自动用访问者的 Host），生成的链接才会指向正确域名。

## 六、进入后台，录入凭据

1. 浏览器打开 `https://你的地址/setup`，设置管理员口令，之后后台入口是 `/admin`。
2. 进 `/admin`，在「代确认凭据」里填入 `sign_wg` 和 `kps_wg`（从账号持有人已登录的夸克抓包取得），保存并打开 `auto_confirm`。
3. `/admin` 显示「凭据已就绪」即录入成功。

## 七、验证闭环

1. 后台生成一个链接，把 `/l/xxxx` 的完整地址发给访客手机。
2. 访客打开链接看到扫码页，扫电脑端夸克登录二维码（或截图识别 / 手动粘贴 token）。
3. 提交后服务端用预授权 `sign_wg` / `kps_wg` 自动确认，电脑端夸克随即登录该账号。
4. 后台「待确认请求」状态应为 `confirmed`，桌面轮询返回 `status: 2000000` 并拿到 ticket。

若自动确认失败，请求落到 `await_manual`，可在后台点「手动确认」重试。

## 八、常见问题

| 现象 | 原因与处理 |
|---|---|
| 隧道打开是 502 | `host` 还是 `127.0.0.1`，改成 `0.0.0.0` 后重启 |
| 扫码后一直 waiting | 代确认凭据失效，去 `/admin` 重新录入 `sign_wg` / `kps_wg` |
| 链接打开 410 | 链接已过期或已被撤销，后台重新生成 |
| 换服务器后 Cookie 失效 | `data/` 里的加密文件没随代码迁移；连同 `data/secret.key` 一起搬，或重新录入 |

## 九、安全说明

- 本仓库不含真实凭据；`data/`（加密凭据、Cookie、数据库、密钥）在 `.gitignore` 里，迁移时单独保管。
- 后台口令用 PBKDF2 加盐哈希存储，不存明文；链接 token 只存 SHA256，明文只在生成时返回一次。
- 建议给 `/admin` 再套一层访问控制（基础认证或 IP 白名单）。
