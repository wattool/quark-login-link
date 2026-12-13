# 公开仓库部署说明（外壳 + 加密凭据包）

这是一个公开仓库：里面只有程序外壳，**没有任何真实凭据**。`data/`（加密凭据、Cookie、密钥、数据库）和 `config.yaml` 都不在仓库里。

凭据单独放在仓库根目录的 `credentials.enc`，用密码加密（PBKDF2-HMAC-SHA256，20 万次迭代 + Fernet）。密码不写在本仓库任何文件里，只由号主线下单独告知部署方。拿到仓库但没密码的人只有一个跑不通的外壳。

## 部署步骤

1. 拉代码

   ```bash
   git clone https://github.com/wattool/quark-login-link.git
   cd quark-login-link
   ```

2. 装依赖

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. **用密码解锁凭据**（关键一步）

   ```bash
   python unlock_credentials.py
   ```

   按提示输入号主线下告知的密码。看到 `OK: 凭据已恢复` 即成功。这一步会用密码解出 `sign_wg`/`kps_wg` 和 Cookie，写进 `data/` 供程序使用。没有密码，程序不会工作。

4. 生成配置

   ```bash
   cp config.example.yaml config.yaml
   ```

   确认 `host: 0.0.0.0`、`port: 8787`，`admin_salt`/`admin_hash` 留空。

5. 启动

   ```bash
   python app.py
   ```

   后台常驻：`nohup python app.py > app.log 2>&1 &`

6. 公网隧道

   给 8787 端口开公网隧道，拿到 `https://xxxx.trycloudflare.com` 填进后台「站点设置 → 公网链接前缀」。

7. 后台设置与验证

   浏览器打开 `/setup` 设管理员口令，进 `/admin` 确认「代确认凭据」已就绪、`auto_confirm` 已开。生成一个测试链接走一遍闭环：访客扫码 → 服务器自动确认 → 电脑端登录。

## 安全边界

- `credentials.enc` 是加密后的凭据，密码靠线下告知，不要写进仓库、聊天记录或公开文档。
- 任何人拿到仓库 + 密码 = 拿到号主凭据。所以只把密码发给信任的人。
- 解锁后的 `data/` 含明文可解密的凭据，不要外传、不要提交。
- 公开仓库 anyone can see the code；代码里没有任何真实密钥，审查可放心。

## 工具链

- Python 3.10+
- 依赖见 `requirements.txt`
