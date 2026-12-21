# 管理后台登录鉴权对接说明

**状态**　管理端页面和开发 mock 已完成。下文是待实现的后端契约。当前 [FastAPI 入口](../agent-backend/app/main.py) 仍只校验管理 Bearer 令牌，尚无 `/session` 路由。后端完成并联调通过后才能按此方案上线。

## 交付边界

- 货主 Web 使用账号密码登录，支持刷新保持会话、查看当前账号、退出和过期重登。不涉及注册、找回密码或验证码。客户 H5、小程序及公开接口继续匿名访问。
- `agent-backend` 负责校验密码、签发和撤销会话、识别当前管理员、鉴权所有管理请求。PostgreSQL 保存管理员和会话。浏览器只通过同源 Cookie 携带会话。
- [登录页](../frontend/admin/src/Login.tsx) 和 [管理请求](../frontend/admin/src/api.ts) 已按下表调用。[生产 Nginx](../frontend/deploy/locations.conf) 将 `/session` 和 `/admin/*` 转发给同一个 FastAPI 上游，保留 Cookie、Set-Cookie、查询串和请求体，去掉外部 Authorization。无需 Node.js 会话进程或额外的验签上游。

## HTTP 契约

路径从站点根目录开始，页面入口为 `/console/`。管理请求均携带 `X-Requested-With: SupplyConsole` 和 `credentials: same-origin`。认证错误直接返回 HTTP 状态码和 JSON，不重定向到登录页。会话与管理响应设置 `Cache-Control: no-store`。

| 操作 | 请求 | 成功响应 | 失败处理 |
| --- | --- | --- | --- |
| 检查会话 | `GET /session`，无请求体 | `200` 和 `{"username":"admin"}`，username 为非空字符串 | 无会话、失效或已撤销返回 `401`，页面显示登录表单。其他错误显示重试 |
| 登录 | `POST /session`，JSON 如下 | `204`，无响应体，用 Set-Cookie 签发新会话 | 账号或密码错误统一 `401`，限频 `429`，服务不可用 `503` |
| 退出 | `DELETE /session`，无请求体 | 撤销当前会话并清除 Cookie，返回空 `204` | 已过期或缺失仍返回 `204`，允许重复调用 |
| 管理业务 | 现有 `/admin/*`，含读取、写入、文件上传和带请求体的 DELETE | 业务响应结构不变 | 缺少有效会话返回 `401`，已登录但无权限或来源校验失败返回 `403` |

登录使用 `Content-Type: application/json`。以下值仅演示字段格式。

```json
{"username":"admin","password":"<输入的密码>"}
```

账号去除首尾空白后非空，最多 128 个字符。密码保留原值，非空且最多 512 个字符。缺字段、类型错误、超长等返回 `422`。错误响应沿用 `{"detail":"invalid_credentials"}` 形式，建议使用下列错误码。前端按 HTTP 状态处理。

| HTTP | detail |
| --- | --- |
| 401 | 登录失败用 `invalid_credentials`，会话无效用 `admin_required` |
| 403 | `forbidden` |
| 422 | `invalid_request` 或现有 FastAPI 字段校验错误数组 |
| 429 | `too_many_attempts`，建议附 Retry-After |
| 503 | `database_unavailable` 或 `service_unavailable` |

页面首次打开先查会话，通过后再查服务状态和业务数据。登录成功后刷新原 URL，保留 `#products`、`#rates`、`#news` 或 `#company`。业务返回 401 时页面卸载管理内容并要求重新登录，未保存的编辑会丢失，不自动重放写操作。503 暂停写入，用户可重新检查。

## 后端实现建议

1. **数据库迁移**　新增管理员表，包含主键、唯一账号、密码哈希、启用状态和时间戳。密码用成熟密码库按 Argon2id 等口令哈希算法保存。通过受控初始化命令创建首个管理员，提供重置密码方式，避免将明文密码、默认账号凭据写入迁移或日志。
2. **会话**　新增会话表，保存随机会话标识的摘要、管理员外键、创建时间、到期时间及撤销状态。对摘要建立唯一索引，支持按用户撤销和清理过期记录。建议有效期沿用 mock 的 8 小时，后端逐次校验到期时间和账号状态。登录时换发标识，退出时立即撤销，禁用账号或重置密码时撤销该账号全部会话。不同进程及服务重启后应共享数据库状态。
3. **Cookie**　生产 HTTPS 建议使用 `Set-Cookie: __Host-supply=<随机值>; Path=/; Max-Age=28800; HttpOnly; Secure; SameSite=Strict`，不设 Domain。退出时以相同名称、路径和属性设置 `Max-Age=0`。本地 HTTP 使用单独名称。前端不读 Cookie 值，不接收长期令牌。
4. **路由依赖**　将会话路由注册在管理业务鉴权依赖之外。在现有 `authorize` 位置统一解析会话并提供当前管理员身份。覆盖所有已注册的管理模块和媒体写接口。浏览器链路不依赖 `SUPPLY_ADMIN_TOKEN`。调整原 Bearer 机制时同步核对现有自动化、命令行和内部调用方，避免让旧令牌绕过 Web 登录。
5. **请求防护**　后端校验管理请求的自定义头，核对写请求的 Origin 与部署允许的站点，拒绝跨站请求。反向代理头仅信任已配置的代理。限制失败登录频率，避免区分账号不存在与密码错误。mock 的每分钟 10 次失败仅供演示，正式限频策略由后端确定。
6. **交付物**　提供数据库迁移、初始化和运维说明、接口测试，更新 `agent-backend/openapi.json` 的三个会话操作与管理鉴权声明。前端在 `frontend/` 执行 `npm run generate` 和 `npm run check:contract` 同步类型。

## 测试服务器部署

按[测试站部署手册](../frontend/deploy/test/README.md)单独构建测试包。服务端仅在 `SUPPLY_ENV=test` 和 `SUPPLY_MOCK_AUTH=true` 同时满足时启用，使用独立环境文件配置测试账号、密码、站点 HTTPS 源和测试库。共享站点可使用 `/supply/console/`，浏览器接口统一加 `/supply/console/api` 前缀，代理去掉该前缀后仍遵循上面的契约。开发机的 Vite 开关不会启动服务器 mock。

## 本地 mock 与切换

[开发 mock](../frontend/mocks/admin_auth.py) 在单个 Python 进程中加载现有 FastAPI，仅模拟会话并在进程内适配原 Bearer 依赖。业务请求仍操作 `SUPPLY_DSN` 指向的数据库，请使用独立开发库。mock 会话只存内存，重启即失效。mock 不随 Web 产物发布。

1. 按[后端手册](../agent-backend/README.md)安装依赖，配置开发库 `SUPPLY_DSN` 并执行迁移。在同一终端环境设置临时 `SUPPLY_MOCK_USERNAME`、`SUPPLY_MOCK_PASSWORD`，从仓库根目录运行 `agent-backend/.venv/bin/python frontend/mocks/admin_auth.py`。Windows 使用 `agent-backend\\.venv\\Scripts\\python.exe`。服务仅监听 `127.0.0.1:8012`。
2. 在 `frontend/.env.local` 设置 `SUPPLY_MOCK_AUTH=true`，从 `frontend/` 启动 `npm run dev:admin`。打开 [管理后台](http://127.0.0.1:5173/console/)。管理端的会话、业务和健康检查均发往 8012。客户开发服务器仍使用 `SUPPLY_API`。
3. 后端实现后，启动正常 FastAPI，关闭 mock，把 `SUPPLY_MOCK_AUTH` 改为 `false` 或删除，设置 `SUPPLY_API=http://127.0.0.1:8010` 并重启 Vite。前端不会在接口失败时自动回退到 mock。生产只部署静态资源、Nginx 和实际 API。

## 联调验收

- [ ] 无 Cookie 时直接请求管理列表或写入均返回 401。公开行情、资讯、媒体和健康检查正常。
- [ ] 错误密码返回 401 且不签发 Cookie。正确登录返回 204，刷新后显示真实账号和原栏目，另一独立浏览器仍未登录。
- [ ] 通过同源代理验证管理读取、JSON 写入、上传和带请求体的 DELETE。跨站写入、缺少自定义头返回 403。
- [ ] 退出后旧 Cookie 失效，重复退出成功。会话自然过期、账号禁用和密码重置后旧会话均不可用。
- [ ] 正式服务重启和多进程间会话有效性一致。模拟数据库不可用时返回 503，前端可重试。
- [ ] 关闭 mock 后在真实服务复测以上流程。现有 `node tests/login.mjs` 和 `tests/gateway.py` 使用临时上游，只覆盖前端与代理契约。
