# Muse 部署指南

把本项目部署到 Muse（或任意有公网出口的 Linux 主机），让访客手机扫码、服务器代确认、电脑端登录号主夸克账号。全程不需要在服务器上装 Git。

## 一、准备代码

本机已把代码打包好（不含 `data/` 等敏感文件）。把 `quark-login-link` 整个目录上传到 Muse 能访问的地方即可。若 Muse 支持从 Git 拉取，填仓库地址：

```
https://github.com/wattool/quark-login-link
```

仓库是私有的，只有号主本人可见。克隆需要带 token：`git clone https://<你的token>@github.com/wattool/quark-login-link.git`（token 用完后在 GitHub 设置里删除即可）。Muse 若支持私有仓库导入，填这个地址并附上 token。

## 二、安装 Python 依赖

服务器需要 Python 3.10+。进入项目目录后执行：

```bash
cd quark-login-link
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` 内容：Flask、requests、segno、PyYAML、cryptography、pytest。

## 三、生成配置

把示例配置复制一份，按服务器情况改监听地址：

```bash
cp config.example.yaml config.yaml
```

`config.yaml` 里 `host` 保持 `0.0.0.0`（Muse 隧道才能连上），`port` 默认 8787。`admin_salt`、`admin_hash` 留空，稍后在网页里设置口令。`config.yaml` 含口令哈希，不要在公开环境展示。

## 四、启动服务

```bash
python app.py
```

看到 Flask 打印 `Running on http://0.0.0.0:8787` 即启动成功。窗口不能关；若要后台常驻：

```bash
nohup python app.py > app.log 2>&1 &
```

## 五、拿到公网地址

在 Muse 里给 8787 端口开一条隧道 / 公网访问地址，形如：

```
https://xxxx-xxxx.trycloudflare.com
```

把这个地址填进后台「public_prefix」（或留空让程序自动用访问者的 Host），这样生成的链接才指向正确域名。

## 六、进入后台，录入凭据

1. 浏览器打开 `https://你的公网地址/setup`，设置管理员口令。之后后台入口是 `/admin`。
2. 进 `/admin`，在「代确认凭据」里填入号主的 `sign_wg` 和 `kps_wg`（从号主已登录的夸克抓包取得），保存。打开 `auto_confirm`。
3. 确认凭据已录入：`/admin` 会显示「凭据已就绪」。

## 七、验证闭环

1. 后台生成一个链接，把 `/l/xxxx` 的完整地址发给访客手机。
2. 访客打开链接，看到扫码页；扫电脑端夸克登录二维码（或截图识别 / 手动粘贴 token）。
3. 提交后服务器用预授权 `sign_wg`/`kps_wg` 自动发确认，电脑端夸克随即登录号主账号。
4. 后台「待确认请求」里状态应为 `confirmed`，桌面轮询返回 `status: 2000000` 并拿到 ticket。

若自动确认失败，请求会落到 `await_manual`，可在后台点「手动确认」重试。

## 八、常见问题

| 现象 | 原因与处理 |
|---|---|
| 隧道打开是 502 | `host` 还是 `127.0.0.1`，改成 `0.0.0.0` 后重启 |
| 扫码后一直 waiting | 代确认凭据失效，去 `/admin` 重新录入 `sign_wg`/`kps_wg` |
| 链接打开 410 | 链接已过期或已被撤销，后台重新生成 |
| 换服务器后 Cookie 失效 | `data/` 里的加密文件没随代码迁移；连同 `data/secret.key` 一起搬，或重新录入 |

## 九、安全说明

- `data/`（加密凭据、Cookie、数据库、密钥）已在 `.gitignore`，不会进仓库，迁移时单独保管。
- 后台口令用 PBKDF2 加盐哈希存储，不存明文。
- 链接 token 只存 SHA256，明文只在生成时返回一次。
- 建议给 `/admin` 再套一层访问控制（如基础认证或 IP 白名单）。
