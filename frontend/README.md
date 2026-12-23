# 智能供应链平台前端

[开发计划](../docs/frontend-development-plan.md) · [接口文档](../docs/frontend-api-guide.md) · [后端运行手册](../agent-backend/README.md) · [联调记录与真机待验项](../docs/frontend-acceptance.md)

| 应用 | 源码 | 开发地址 | 构建输出 |
| --- | --- | --- | --- |
| 客户 H5 | [customer](customer/src) | [行情首页](http://127.0.0.1:10086/) | `customer/dist/h5/` |
| 独立微信小程序 | [customer](customer/src) | 微信开发者工具导入项目目录 | `customer/dist/weapp/` |
| 货主 Web | [admin](admin/src) | [商品与报价管理](http://127.0.0.1:5173/console/) | `admin/dist/` |

客户两端由 Taro、React 和 TypeScript 编译，页面和业务组件共用，平台差异见 [platform](customer/src/platform)。后台使用 React、Vite 和 Ant Design。`shared/` 只存放契约类型、格式化、请求参数和异步状态。后台请求、会话恢复、图片库与编辑器均在 `admin/`。

## 本地运行

需要 Node.js ≥22.19 和 npm。下列前端命令均在 `frontend/` 运行，使用仓库里的 `package-lock.json`。真实联调按后端手册启动 PostgreSQL、执行迁移并在 `127.0.0.1:8010` 运行 API。需要实际采集时还要启动配置好模型的 worker。

```sh
npm ci
cp .env.example .env.local
```

已有 `.env.local` 时保留原文件。Windows PowerShell 可用 `Copy-Item .env.example .env.local`。在本机环境或该文件中配置以下变量。

| 变量 | 用途 |
| --- | --- |
| `SUPPLY_API` | 两个 Web 开发代理的上游，默认 `http://127.0.0.1:8010`。填写可信服务地址 |
| `SUPPLY_MOCK_AUTH` | 设为 `true` 时管理开发代理指向本地 8012。未设置或为 `false` 时直连 `SUPPLY_API`。仅用于开发 |
| `WEAPP_API_ORIGIN` | 独立小程序的公开 API 和图片源。未填时指向本地 8010 端口。真机填可访问的 HTTPS 服务源，不带路径 |
| `WEAPP_APP_ID` | 微信 AppID。本地开发包默认 `touristappid`，正式调试时填已授权的测试 AppID |

当前 FastAPI 尚未实现会话接口，先按[登录对接说明](../docs/admin-auth.md#本地-mock-与切换)启动 Python mock。分别在两个终端运行 `npm run dev:h5`、`npm run dev:admin`。两者只监听回环地址。开发代理检查来源，管理请求还需携带 `X-Requested-With: SupplyConsole`。浏览器通过同源 Cookie 携带会话。H5 使用哈希路由，支持 `/#/pages/product/index?sku=h100` 等直达链接。管理端五个入口为 `/console/#products`、`#rates`、`#news`、`#company` 和 `#collection`。

升级已有环境时，先在 `agent-backend/` 配好 `SUPPLY_DSN`，使用后端虚拟环境执行 `python -m app.storage.db` 并启动新版 API。确认 `/health/ready` 正常，并核对目标环境已应用到 [016_news_previews.sql](../agent-backend/migrations/016_news_previews.sql)。本版按 [e4ad2f2 的接口契约](../docs/frontend-integration/2026-12-22-e4ad2f2.md) 同步了 77 个 HTTP 操作的类型。

### 货主操作

- **新增型号** 默认启用。今日底价和对客价均以人民币填写，可连同两仓库存一次保存。对客价留空时客户看到「暂无平台报价」。列表仍能独立改价、撤销对客报价或启停型号。
- **批量导入** 逐项核对底价和两仓库存的「当前值 → 导入后」。0 表示无货，空库存将写成未知。导入不改变对客价。
- **新增资讯** 无需配置采集来源。填写标题、来源和图文，发布时间可选仅日期、精确时刻（北京时间）或未注明，原创稿可留空链接。先保存为下架状态，再从列表确认上架。已上架稿件可下架。
- **全球参考价** 在「汇率与数据源管理」中选择型号、手动录入或查看报价历史。报价日只在来源提供时显示。客户 H5 和微信小程序保留金额、汇率、时效状态和刷新入口，来源、条件和时间明细仅在管理端展示。
- **区域管理与资讯来源** 分别在「汇率与数据源管理 → 区域管理」和「资讯管理 → 资讯来源」维护资料、报价有效期或首次回溯天数。新增目标默认停用。修改区域或来源会取消相关未完成任务并重置到期时间。修改采集要求保留上次报价，区域改名或归档会隔离旧自动报价。
- **定时计划** 在「采集中心 → 定时计划」按行启停或编辑频率。汇率按北京时间设置每日时间和重试，区域计划覆盖全部启用型号。暂停全部定时会保留各行设置，手动采集和已入队任务可继续。
- **立即采集** 在计划行选择「立即采集」，核对范围后确认正式采集或仅预览。汇率停用仍可手动查询，区域需已启用并填写采集要求，资讯来源需已启用。单次回溯留空时由后端按进度采集。临时指令仅用于预览，预览不发布。
- **执行记录** 从计划行点「记录」可限定目标。提交后默认跟踪本批任务，可切换全部记录、筛选、查看详情或按最新配置重试。正式采集的采用值以业务页为准，人工锁定优先。

## 自动化、构建与交付

```sh
npm run verify
python3 scripts/package.py
```

`verify` 按顺序验证 OpenAPI 生成结果、TypeScript、单元和组件测试、客户双端构建与隔离检查、管理端构建。也可运行 `npm run build:customer` 或 `npm run build:admin`。客户两个构建分别调用 `taro build --type h5` 和 `taro build --type weapp`，无需换分支。契约变化时运行 `npm run generate`，检查 [生成的类型](shared/schema.d.ts) 和对应业务代码。

打包脚本使用 Python 3.12 标准库，Windows 可用 `python scripts/package.py`。包内直接以入口文件为根，排除本机调试配置和源映射。`dist/` 会生成 `customer-h5.zip`、`customer-weapp.zip`、`admin-web.zip` 与 `SHA256SUMS`。可在该目录执行 `shasum -a 256 -c SHA256SUMS`。源码、锁文件及脚本随仓库交付，构建目录和本机配置由 Git 忽略。

在 `frontend/` 运行 `node tests/login.mjs` 可单独验证开发代理的账号密码登录、会话过期与退出。需要后端 Python 虚拟环境、Chrome 和空闲端口 18924，业务数据使用临时上游，无需数据库。

### 独立测试库回归

1. 按后端手册安装 `agent-backend/.venv`，为集成测试准备独立 PostgreSQL 数据库，库名须以 `_test` 结尾，测试用户需创建 schema 的权限。无需启动开发代理，测试进程会在回环地址启动隔离站点。
2. 完成 `npm run verify` 后，在终端设置 `SUPPLY_TEST_DSN`，例如 `export SUPPLY_TEST_DSN='host=127.0.0.1 port=5432 dbname=agent_supply_test user=supply'`。Windows 可在运行过 `dev.ps1` 的终端中切换到本目录。数据库口令通过受保护环境或 pgpass 提供。
3. 有 Chrome 时直接运行 `npm run test:e2e`。无 Chrome 时可执行 `npx playwright install chromium`，将 `PW_CHANNEL` 设为 `chromium`。验证第二种引擎可执行 `npx playwright install webkit` 后运行 `PW_BROWSER=webkit npm run test:e2e`。端口默认 18920，可设置 `SUPPLY_E2E_PORT`。可通过 `SUPPLY_PYTHON` 指定后端 Python 解释器。
4. [测试站点](tests/serve.py) 每次运行独立创建、迁移和删除随机 schema，后台令牌在进程内临时生成。使用预登录测试会话，替换 worker 的外部检索和模型结果，运行实际 FastAPI、PostgreSQL、任务领取、版本检查、去重及发布流程。`agent_timeout` 是重试场景刻意触发的失败。不要将测试站点用于部署。
5. Linux 或 macOS 安装 Nginx（含 ssl 模块）和 OpenSSL 后，可在打包后执行 `../agent-backend/.venv/bin/python tests/gateway.py`。它使用临时证书和受控上游验证 HTTPS 网关、管理鉴权、静态文件和 DELETE 请求体，不修改系统 Nginx 配置。

## Web 部署

将 H5 包解压至站点根目录，将后台包解压至根目录下的 `console/`。浏览器依赖同源 API 与静态资源，请通过 Web 服务访问。两端使用哈希路由，页面入口分别为 `/`、`/console/`，资源分别在 `/static/`、`/console/static/`。后端保留 `/assets/` 和 `/media/`。切换版本时同时替换入口和对应静态资源，并保留上一版用于回退。

[网关示例](deploy/locations.conf) 放在站点目录以外。以下配置中的域名、证书路径、静态目录、API 上游需替换成实际环境。生产站点应只接受配置的域名。Nginx 的 `http` 上下文需加载标准 `mime.types`。

```nginx
upstream supply_api { server 127.0.0.1:8010; }

server {
    listen 443 ssl;
    server_name supply.example.org;
    ssl_certificate     /etc/nginx/certs/supply.crt;
    ssl_certificate_key /etc/nginx/certs/supply.key;
    root /srv/supply/www;
    index index.html;
    include /etc/nginx/supply/locations.conf;
}
```

### 测试站登录

后端完成鉴权前，测试服务器可按[独立测试部署说明](deploy/test/README.md)配置账号密码。运行 `python3 scripts/package-test.py` 生成测试包，支持共享站点 `/supply/console/` 和独立站点 `/console/`。正式静态包不含 mock。

### 管理员登录

[管理后台登录鉴权对接说明](../docs/admin-auth.md)列出了三个会话操作、后端实现建议、mock 启动方式和验收清单。**正式部署前需要 agent-backend 实现会话接口及管理鉴权**。Nginx 将 `/session` 和 `/admin/*` 转发至同一个 API，透传 Cookie、清除外部 Authorization。静态站点无需 Node.js 会话服务。

- 公开 API、健康检查和图片请求去除管理凭据。管理代理验证来源及自定义头，保留查询串、上传内容和 DELETE 请求体。会话失效后重新登录会返回原栏目，未保存的编辑内容会丢失。
- 上线前执行 `nginx -t`，检查 `/health/ready`、匿名行情、图片和管理会话。采集另需可用 worker 与外部模型配置。手动新增资讯直接写入管理接口，无需启动采集任务。

## 微信小程序导入与调试

1. 本机联调先启动 API，执行 `npm run build:weapp`。微信开发者工具选择“小程序 → 导入”，指向含 `project.config.json`、`app.json` 和 `app.js` 的解压目录或 `customer/dist/weapp/`。本地游客包连接 `http://127.0.0.1:8010`，仅用于本机开发，关闭本地域名检查。
2. 上真机前配置 `WEAPP_APP_ID` 和 `WEAPP_API_ORIGIN`，在微信后台配置相应的请求及图片下载合法域名。重新执行 `npm run build:customer` 并导入新目录。HTTPS 包会开启域名检查。确认手机能访问健康检查、公开 API 及图片，不能用手机自身的回环地址访问开发机。
3. 调试时通过 Network 核对公开路径、图片绝对地址和失败回退。微信导航栏使用页面配置，详情走页面栈，图片放大调用原生预览。对照[待验清单](../docs/frontend-acceptance.md#wechat)检查真机表现。确认测试环境后重新打包，保留与该版本匹配的校验文件。
