# 测试站账号密码登录

仅在受控的 HTTPS 测试站使用。登录由单进程 Python mock 提供，账号有完整管理权限。商品、报价等操作直接读写配置的数据库。请确认使用测试库，限制测试站访问范围，并保留原部署配置和静态资源用于回退。

## 构建与文件位置

在开发机的 `frontend/` 执行 `npm ci` 和 `python3 scripts/package-test.py`。测试包位于 `dist-test/supply-test.zip`，只含启动脚本、mock、配置模板和本文。不要把它放在 Web 根目录。选择与站点路径对应的构建方式。

| 场景 | 管理端构建命令 | 静态文件目录 | Nginx 模板 |
| --- | --- | --- | --- |
| 共享站点 `/supply/console/` | `npm run build -w @supply/admin -- --base=/supply/console/ --outDir=../dist-test/console` | 将 `dist-test/console/` 内容部署到 `/srv/supply/www/supply/console/` | `supply-console.conf` |
| 独立站点 `/console/` | `npm run build:admin` | 将 `admin/dist/` 内容部署到 `/srv/supply/www/console/` | `nginx.conf.example`，引用同目录的 `locations.conf` |

共享站点模板只替换后台路由。保留原客户站和 `/supply/assets/`、`/supply/media/` 等公开资源路由。浏览器请求 `/supply/console/api/session` 和 `/supply/console/api/admin/*`，Nginx 去掉前缀，Cookie 限定在 `/supply/console/api/`。不要给这些路径叠加旧的 Basic Auth 或管理令牌注入。独立站点的 API 位于域名根路径。

## CentOS 测试服务器

1. 使用已有 `supply` 用户和 `/opt/agent-backend` 下的 API 源码与 Python 虚拟环境。按后端运行手册完成依赖安装、测试库初始化和迁移。若已有 API 在 8010 运行，可保留它为原客户站服务。确认两者指向同一测试库。测试入口在 8012 加载同一份 FastAPI 代码，无需修改后端、启动 Node.js 或新增 worker。
2. 将包解压至 `/opt/supply-test`。以下命令以管理员身份执行。已有配置时保留原文件。

```sh
install -d -m 0755 /opt/supply-test /etc/supply
unzip -o supply-test.zip -d /opt/supply-test
cd /opt/supply-test
test -e /etc/supply/test-auth.env || install -m 0600 test-auth.env.example /etc/supply/test-auth.env
install -m 0644 supply-test-api.service /etc/systemd/system/
```

3. 在服务器编辑 `/etc/supply/test-auth.env`，保持 root 所有和权限 0600。保留 `SUPPLY_ENV=test`，将 `SUPPLY_MOCK_AUTH` 改为 `true`，填写以下配置。不要把真实值提交到仓库或写进前端构建变量。

| 配置 | 内容 |
| --- | --- |
| `SUPPLY_MOCK_ORIGIN` | 实际 HTTPS 源，例如 `https://test.example.org`，非默认端口需包含端口，不含路径、末尾斜杠 |
| `SUPPLY_MOCK_USERNAME` | 测试账号，无默认值 |
| `SUPPLY_MOCK_PASSWORD` | 独立生成的测试密码，无默认值 |
| `SUPPLY_DSN` | 已迁移的测试库连接串，含空格时按 systemd EnvironmentFile 语法加引号 |

4. 启动服务并检查就绪状态。测试入口只监听 `127.0.0.1:8012`，仅信任回环地址的代理头。若使用容器或不同目录，按实际环境调整工作目录、虚拟环境和转发配置。不要把 8012 开放到公网。

```sh
systemctl daemon-reload
systemctl enable supply-test-api
systemctl restart supply-test-api
systemctl status supply-test-api --no-pager
curl -fsS http://127.0.0.1:8012/health/ready
```

5. 按所选模板替换静态目录、域名、证书和代理地址。共享站点在对应 HTTPS server 内加载 `include /opt/supply-test/supply-console.conf;`，确保无重复 location。独立站在 http 块内加载修改后的站点配置。执行 `nginx -t && systemctl reload nginx`。若原站点使用其他网关，按等价规则保留 Host、覆盖 X-Forwarded-Proto 为 https、清除 Authorization 并转发 Cookie 和 Set-Cookie。

## 验收与退出测试模式

- 浏览器打开所选后台入口，输入服务器配置的账号密码。确认不会弹出原网关的密码对话框。错误密码返回 401，登录后显示当前账号，刷新可见商品列表。退出后旧会话失效。同时核对客户站和同域其他站点。
- 会话有效期 8 小时，进程重启后全部失效。每分钟累计 10 次失败会暂时限频。修改凭据后重启服务。若出现 403，首先检查站点 Origin、Host、协议和路径转发。
- 回退时恢复此前的静态文件及完整网关配置并验证。真实后端实现会话接口后，可保持同一站点路径，将上游切回正式 API，确认 Cookie 路径与后端设置一致。验证登录和退出后执行 `systemctl disable --now supply-test-api`，关闭测试开关并移除测试凭据。单独关闭开关不会自动切换上游。
