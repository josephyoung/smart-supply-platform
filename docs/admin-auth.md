# 管理后台登录与权限

**2026-12-25 后端提交 `03029e0`。** 货主 Web 的正式登录、账号、角色、会话与审计接口已在 `agent-backend` 实现。全新部署时由运维在服务端创建首个管理员并设置密码。无内置账号、默认口令及公开注册接口。H5、小程序、公开媒体、静态资源和健康检查仍可匿名访问。

- 前端开发及逐接口权限见[管理后台接入清单](frontend-integration/2026-12-25-03029e0.md)。完整请求和响应模型见 [OpenAPI](../agent-backend/openapi.json)。
- 安装、迁移、账号恢复、清理、运维和回退见[后端手册](../agent-backend/README.md)。代理示例见 [Nginx 配置](../agent-backend/deploy/console-nginx.conf.example)。
- 现有登录页可复用。权限菜单、无权限页面、系统管理、改密和自动化网关仍待前端接入。本地验证没有切换共享测试站。

## 一次登录如何生效

管理端与 API 经同一来源访问。浏览器自动处理 HttpOnly Cookie，前端发送 `X-Requested-With: SupplyConsole`、`credentials: same-origin`。登录及所有写入需由浏览器提供在 `SUPPLY_ADMIN_ORIGINS` 中登记的 Origin。带 Origin 的读取也会核对。会话及管理响应使用 `Cache-Control: no-store`，故障定位可记录 `X-Request-ID`。

| 请求 | 成功 | 失败及处理 |
| --- | --- | --- |
| `GET /session` | 200，返回 `username` | 401 显示登录页，服务异常可重试 |
| `POST /session` | 204，空响应，签发新 Cookie | 401 凭据无效，422 格式错误，429 按 `Retry-After` 秒数等待 |
| `GET /admin/account` | 200，账号、启用角色、有效权限及时间 | 无业务权限也可读取本人信息 |
| `PUT /admin/account/password` | 204，撤销本人全部会话并清 Cookie | 原密码错误返回 422，成功后重新登录 |
| `DELETE /session` | 204，撤销本设备会话，清 Cookie，允许重复退出 | 网络故障需提示退出未确认 |
| `/admin/*` | 已有业务字段和分页保持兼容 | 401 会话无效，403 来源或权限不符，503 暂停写入并检查服务 |

登录使用 JSON 字段 `username` 和 `password`。用户名去除首尾空白，1–128 个字符，区分大小写。密码保留空格及 Unicode，登录时为 1–512 个字符，创建和修改时为 15–512 个字符。账号不存在、错误密码或停用对外统一为 `401 invalid_credentials`。

默认在 60 秒窗口按账号、来源 IP 分别限制 10、60 次未清除的尝试。登录前在 PostgreSQL 短事务中预占名额，释放连接后执行密码校验。成功时再次检查账号启用状态和原哈希，清除此账号截至该次的尝试并记录登录。失败或限频日志独立提交，避免随请求异常丢失。

HTTPS 默认签发 `__Host-supply`，启用 Secure、HttpOnly、SameSite=Strict、Path=/，不设 Domain。仅显式 `SUPPLY_ENV=local` 的本机 HTTP 使用 `supply-local`。服务端只保存随机令牌的摘要，并以独立 UUID 管理会话。默认固定 8 小时有效，最后活动时间最多每 5 分钟更新一次。不同设备独立，同浏览器重新登录换发会话。服务重启及多进程共享依靠同一个数据库。

## 授权和审计

- [会话验证](../agent-backend/app/auth/sessions.py)查询有效期、撤销时间、账号状态及启用角色的权限并集。同一请求共用身份。修改授权后，下一次请求读取新权限。停用账号、重置密码或修改本人密码会撤销全部会话。
- [路由策略](../agent-backend/app/auth/permissions.py)对每个方法和路径声明所需权限。[统一路由](../agent-backend/app/auth/dependencies.py)拒绝未授权操作。底价、已发布资讯、计划开关、临时提示词和角色分配另按实际字段校验。采集任务列表和详情分别按提示词、用量权限返回这些信息。
- [账号操作](../agent-backend/app/auth/accounts.py)与 [CLI](../agent-backend/app/auth/cli.py)共享数据库规则。角色和账号变更使用事务锁，避免并发操作停用最后一个超级管理员。任何内置角色均不能删除，超级管理员角色本身不可编辑。普通管理员不能授予自己没有的权限，也不能通过停用角色或重置更高权限账号的密码绕过授权。
- [操作审计](../agent-backend/app/auth/audit.py)使用接口动作、路径模板、目标标识和结果等字段。管理写入与成功审计同事务，拒绝及失败在回滚后独立记录。正常 GET 不写操作日志。登录、失败、限频和有效会话退出记录在登录日志中。数据库不可用期间日志也可能无法写入，需结合服务端错误记录。未保存请求正文、密码、Cookie、文件内容或完整资讯。
- [019 迁移](../agent-backend/migrations/019_admin_access.sql)只新增账号体系和权限数据。`cleanup-sessions` 清理失效会话及过期尝试，`cleanup-logs` 默认保留近 180 天日志。部署方按自身保留政策安排调用，本次没有创建计划任务。

## 技术选型和依据

现有系统使用 Python 3.12、同步 psycopg、用户名 JSON 登录和 SQL 迁移。核对过 [FastAPI Users 15.0.5](https://pypi.org/project/fastapi-users/15.0.5/)（MIT）及其[包依赖](https://github.com/fastapi-users/fastapi-users/blob/master/pyproject.toml)。声明的 Python ≥3.10、FastAPI ≥0.65.2 下限与本项目相容。该项目已进入[维护期](https://fastapi-users.github.io/fastapi-users/latest/)。其 CookieTransport 与 DatabaseStrategy 提供会话生命周期参考。直接使用 UserManager 及默认认证路由还需适配邮箱模型、表单和数据库接口。

本项目采用其 [PasswordHelper](https://github.com/fastapi-users/fastapi-users/blob/master/fastapi_users/password.py) 与 [FastAPI 官方模板](https://github.com/fastapi/full-stack-fastapi-template/blob/master/backend/app/core/security.py)所使用的密码库方案。保留本项目用户名、Cookie 和同步事务，未安装 FastAPI Users 整包，未引入额外数据库框架或认证服务。

| 已安装组件 | 许可证 | 项目用途 |
| --- | --- | --- |
| [pwdlib 0.4.2](https://pypi.org/project/pwdlib/0.4.2/) 和 [argon2-cffi 25.1.0](https://pypi.org/project/argon2-cffi/25.1.0/) | MIT | Argon2id 哈希、验证及参数升级 |
| FastAPI 0.168.1、Pydantic 2.14.4 | MIT | 依赖注入、请求校验和 OpenAPI |
| Starlette 1.10.0、Uvicorn 0.57.0 | BSD-3-Clause | Cookie、请求上下文和 ASGI 服务 |
| psycopg 3.3.10 | LGPL-3.0-only | PostgreSQL 会话、权限与审计事务 |

新增的间接依赖为 argon2-cffi-bindings 26.2.0（MIT）、cffi 2.1.1（MIT-0）及 pycparser 3.12（BSD-3-Clause）。实际版本以[锁文件](../agent-backend/uv.lock)和安装包许可文件为准。认证和授权全过程不调用模型。

设计核对过 OWASP 的[认证](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)、[密码存储](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)、[会话管理](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)、[权限校验](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)、[防跨站请求](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)和[日志](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)指南。部署时按 [MDN Cookie 前缀说明](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie)保留 `__Host-` 的根路径及安全属性。

## 切换前检查

1. 备份并在隔离库验证升级到 019，创建实名管理员，配置 HTTPS Origin 及可信反向代理。验证业务库与 API 版本一致。
2. 停用旧模拟登录和令牌注入。共享站将 `/supply/console/api/` 映射到正式 API 的 `/`，保留 Cookie 与 Set-Cookie。不要改写 Cookie 路径。不要让外部访问内部监听端口。
3. 验证登录、刷新、退出、停用、重置密码、撤权、审计及异常提示。用仅拥有资讯权限的账号检查登录恢复和菜单。若切换失败，先关闭管理入口，按运维手册回退，避免重新暴露固定令牌入口。

## 本地验收记录

2026-12-25，基线 `5670508` 的本地工作区。使用 Python 3.12.12 和回环地址上的独立 PostgreSQL 16.14 测试库，逐例创建、清理临时 schema。执行 `uv run --frozen python -m pytest -q --check-routes`，全量 214 项通过，0 失败，0 错误，0 跳过，用时 555.96 秒。Starlette 测试客户端有 1 项 httpx 弃用提示。

| 本地验证范围 | 结果 |
| --- | --- |
| 登录、权限、账号、会话与日志 | 24 项通过，含[新增的 7 项交叉场景](../agent-backend/tests/test_auth_integration.py) |
| 基础业务 API、边界和契约 | 20 项通过 |
| 商品、报价连续性 | 13 项通过 |
| 资讯采集、配图和发布 | 50 项通过 |
| 智能体、任务、检索和离线运行时 | 107 项通过 |

全部 101 个 OpenAPI 操作有成功调用，84 个管理操作均验证匿名拒绝，82 个含业务权限的操作均验证无权拒绝。另两个操作仅处理本人资料与密码。核对了现有 14 个匿名操作和 91 个原数据模型。接口覆盖数按方法与路径统计，不能等同于每一种输入组合。

- 并发提交同一角色版本时一份成功，另一份返回 409，审计结果分别记录。真实密码验证结束后、创建会话前执行停用或密码重置，旧登录返回 401。批量导入分别缺失导入、写入或报价权限时均拒绝，原价格和库存不变。
- 除自动化用例外，在隔离库核对新库并发迁移及两个独立进程同时从 018 升级。019 只登记一次，10 条商品数据一致，初始化 3 个角色、39 项权限和 69 条角色授权，未预设账号。并发创建同名管理员仅成功一次。已在实际交互终端核对 8 个运维子命令及密码输入不回显。

另有 18 项 Node 离线工具测试通过。Ruff 检查、70 个 Python 文件格式检查、依赖和锁文件检查通过。将新 OpenAPI 在内存中生成 TypeScript 类型，管理端、客户侧及测试工程均无类型诊断。未写入前端文件，未运行真实模型采集。

共享路径下用 Edge 和管理端源码的内存构建验证错误密码、正确登录、刷新、现有五个栏目、12 个管理读取接口、退出及访问失效。经 HTTPS 检查真实 API 进程重启后会话仍可用，另行验证两种角色、跨源拒绝、文件上传、带正文的 DELETE、失效会话和审计查询。未开发的系统管理页面及前端多角色交互仍需前端联调。

本地另用 [Nginx 官方 Windows 发行包](https://nginx.org/en/download.html) 1.30.9 和临时证书验证代理示例。校验发行签名和 `nginx -t` 均通过。Edge 在 `127.0.0.1` 的 HTTPS 回环服务上经 `/supply/console/api/` 登录，刷新后共享前缀和直接路径都能查询本人及商品，退出后两条路径均返回 401。验证了安全 Cookie 的名称、属性、根路径、清除和 no-store。代理、证书与临时数据库 schema 均已清理。尚未操作远端，实际域名、证书链、系统服务及线上代理配置仍需另行验收。
