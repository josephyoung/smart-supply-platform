# 智能供应链平台 · 独立后端

前端接入请先阅读[前端接口文档](../docs/frontend-api-guide.md)，包含各页面操作、请求与响应示例、错误处理和联调验收步骤。

目录 `agent-backend` 自包含，不加载旧服务的模块、旧库或前端脚本。业务范围按 2026-12 的前台原型(1)、后台原型(1) 和实施指令 C01–C06、A01–A14。接口清单见 [OpenAPI 文件](openapi.json)。启动后可在 [Swagger UI](http://127.0.0.1:8010/docs) 调用，或获取 [实时契约](http://127.0.0.1:8010/openapi.json)。

- `app/api` 负责客户和管理接口，`app/contracts.py` 定义返回字段，`app/domain` 处理金额、展示、Markdown 和图片。`app/storage` 使用 PostgreSQL 事务，`migrations` 按文件名顺序升级。
- `app/jobs/worker.py` 负责调度、领取任务、恢复、去重、提交前核对配置版本。`app/agents` 负责受限启动 Pi、验证结构和原文回执。`pi-runtime` 锁定官方 Pi 1.10.0。`.pi/mcp.json` 只接入 Exa 的搜索和读页。
- [搜索 skill](.pi/skills/search/SKILL.md) 固定自 [Exa 上游 81d687e](https://github.com/exa-labs/exa-mcp-server/blob/81d687e7669b3769007ad46b4fd6839f7c2b6414/skills/search/SKILL.md)。[查价](.pi/skills/gpu-reference-price/SKILL.md) 和 [采编](.pi/skills/industry-news/SKILL.md) 描述业务判断依据。模型决定搜什么、读哪些链接、是否匹配型号与地区，以及资讯分类、标签、正文和配图。Python 对照本轮读页或 feed 核实 URL、原文和金额，计算汇率并保存。底价、对客价、库存不进入查价提示。
- `assets` 是随服务打包的内置配图，包括默认资讯图。上传或抓取保存的媒体本体和引用均在 PostgreSQL。服务运行时无需访问原型压缩包。

## Windows 本地启动

在项目目录执行。需 Python 3.12、uv、Node.js ≥22.19、npm、PostgreSQL 命令行和服务端程序。本机已有依赖时可跳过前两项安装。

```powershell
Set-Location E:\python\try\smart-supply-platform\agent-backend
uv sync --frozen
Push-Location .\pi-runtime
npm.cmd ci --ignore-scripts
Pop-Location

. .\dev.ps1
.\.venv\Scripts\python.exe -m app.storage.db
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

`dev.ps1` 使用本机 PostgreSQL 工具，默认 `E:\python\condaEnv\dano-backend\Library\bin`。其他机器可用 `. .\dev.ps1 -Bin 'C:\Program Files\PostgreSQL\16\bin' -Port 55446`。开发集群只监听本机，数据保存在 `.runtime/data`，主库 `agent_supply`，测试库 `agent_supply_test`。随机生成的本地管理令牌和数据库口令在 `.runtime` 中，禁止提交或打入镜像。迁移可重复执行。

另开同目录终端验证接口。`/admin` 全部要求 Bearer，开发令牌由脚本装入环境。生产环境由受信管理网关保管令牌，不写进小程序、网页静态文件或公开仓库。

```powershell
. .\dev.ps1
$base = 'http://127.0.0.1:8010'
$headers = @{Authorization = "Bearer $env:SUPPLY_ADMIN_TOKEN"}
Invoke-RestMethod "$base/health/ready"
Invoke-RestMethod "$base/v1/products/h100"
Invoke-RestMethod "$base/admin/market-rules" -Headers $headers
.\.venv\Scripts\python.exe -m pytest -q --check-routes
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\ruff.exe format --check app tests
```

需要网络采集时在另一终端执行。常驻 worker 会运行到期任务，调用真实模型和联网工具。若只验证一个手动入队的任务，在命令末尾加 `--once`，只领取队列中最早的一个任务，不运行定时调度。停止 API 和 worker 分别使用 Ctrl+C，重启重跑相应命令。停库前先停止使用它的服务，然后在已加载开发环境的终端执行 `pg_ctl.exe -D .runtime\data stop -m fast -w`。再次加载脚本会按需启动数据库。

```powershell
. .\dev.ps1
.\.venv\Scripts\python.exe -m app.jobs.worker
```

| 配置 | 作用 |
|---|---|
| `SUPPLY_DSN` | 必填，psycopg 的 PostgreSQL 连接串，例如 `dbname=agent_supply host=127.0.0.1 user=supply`，密码通过受保护环境或 pgpass 提供 |
| `SUPPLY_ADMIN_TOKEN` | API 管理鉴权，缺失时拒绝所有管理访问。不要给客户渠道 |
| `SUPPLY_TEST_DSN` | 仅测试需要，库名必须以 `_test` 结尾，需建 schema 权限。每个测试独立建库内命名空间并清理 |
| `PI_MODEL`、`PI_BASE_URL`、`PI_API_KEY` | worker 的模型配置三项一组。也支持整组 `MODEL`、`BASE_URL`、`API_KEY`。优先从进程环境与本目录 .env 读取。两组均未设置时才从上一级 .env 读取后一组，不混用不同配置的地址和密钥 |
| `PI_API` | 默认 `openai-completions`，需和模型服务兼容并支持工具调用 |
| `PI_TIMEOUT`、`PI_CORRECTIONS` | Pi 调研默认 100 秒，含最多一次格式或证据校正。设 `PI_CORRECTIONS=0` 关闭校正。排队、独立的 RSS 和图片下载时间另计。每个 worker 同时处理一个任务 |
| 联网条件 | worker 能访问配置的模型和 `https://mcp.exa.ai/mcp`，以及来源的公开 HTTPS 资源。Pi 使用隔离的临时目录，不复用个人会话。遵守上游额度，调用可能产生费用。只在来源和规则中填写允许发送给模型的公开检索要求 |

## 双端接口与验收映射

以下均相对同一 API 地址。日期以 Asia/Shanghai 业务日为准。分页使用 `offset`、`limit`，上限 200。金额返回十进制字符串，未知为 JSON null，库存 0 为已知无货。编辑前取最新 `version`，以 `expected_version` 提交。资源首次写入的版本按 GET 结果填写，禁止长期写死示例版本。取消弹窗不调用保存。客户端保留筛选草稿、焦点、滚动、导航和图片加载失败状态。

### 客户

| 验收 | 前台操作 | 调用和显示 |
|---|---|---|
| C01–C02 / T01–T02 | 系列、行情、搜索、筛选、清除与排序 | `GET /v1/series`，`GET /v1/products?q=NVIDIA%20H100&series=Hopper&stock=any&order=asc`。系列「全部」省略 series，库存 all/any/domestic/overseas，排序 default/asc/desc。多词同时匹配，缺价置尾。清除单项仅删除对应参数，重置库存与排序可保留搜索，清除全部时移除过滤并从第一页取。返回数据时间、当日汇率、图片、仓库、平台价及最低美元价 |
| C03 / T04–T05 | 型号详情、参考价 | `GET /v1/products/{sku}`，`GET /v1/products/{sku}/references` 可加 `region`。四区固定顺序。无价显示暂无，一条已知 USD 直接显示，多条取最低且 `starting_at=true`。客户展示 `platform_price_cny`，为空显示暂无平台报价 |
| C04 / T06–T07 | 分类栏、上架资讯、详情 | `GET /v1/news/categories`，`GET /v1/news?category_id=all`，`GET /v1/news/{ident}`。列表首选 cover，正文首选 body_image。加载失败从 image_fallbacks 依次跳过已试 URL，保留 alt。详情下架后返回 404 |
| C05 / T08 | 企业和活动 | `GET /v1/company` 顺序 intro、strengths、credentials、exhibitions、overview。优势显示 cover 加 html，原文保留首图，避免重复渲染。资质数量 counts.credentials。`GET /v1/company/exhibitions` 的 type 可省略或指定国内展会、海外展会、线上活动。`GET /v1/company/{section}/{ident}` 查多条板块详情 |
| C06 / T02 | 我的 | `GET /v1/services` 返回支付结算、开发票、物流、客服、售后五个禁用项与提示。点击不产生业务请求或外部消息 |

### 货主

下表路径统一加 `/admin` 前缀。文件上传使用 multipart 字段 `file`，普通写入用 JSON。动态 `{ident}` 对应返回的 `id`。SKU 为独立稳定键。

| 验收 | 管理动作 | 接口与行为 |
|---|---|---|
| A01 / T01 | 搜索、创建、编辑、库存与报价 | `GET/POST /products`，`GET/PATCH /products/{sku}`，`PUT /products/{sku}/daily-quote`。支持 q 搜索。name、series 必填。地点为 domestic_location 和 overseas_location。创建时默认启用，可在同一事务中保存 owner_floor_cny、platform_price_cny 及两仓库存。参考价下拉按 series 分组，使用 sku 定位。后续用 `PUT /products/{sku}/platform-price` 单独修改或撤销当日对客价。变更底价和 CSV 导入均不改变对客价 |
| A02 / T03 | CSV 样例、粘贴、上传、确认 | `GET /quote-imports/sample`，`POST /quote-imports/preview` 传 content，`POST /quote-imports/file` 上传 UTF-8 CSV。表头 `型号,今日底价,国内仓库存,海外仓库存`，精确匹配显示名。看 changes、errors 和 can_apply。仅有效批次可 `POST /quote-imports/{ident}/apply`，原子提交，重复确认幂等，跨日或并发冲突须重新预览 |
| A03 / T04 | 当天汇率 | `GET/PUT /fx/{day}`，day 为 YYYY-MM-DD，PUT 即采用。`GET /fx/{day}/history` 查看版本。其他币种通过 `PUT /fx/{day}/cross/{currency}` 传 usd_per_unit 和 source |
| A04–A05 / T04–T05 | 四区录入、区域规则、历史和重采 | `GET/PATCH /products/{sku}/references`，`GET/PATCH /market-rules`，`GET /products/{sku}/references/{region}/history`，`POST /market-runs`。一批改动一个事务，详见下方 |
| A06 / T06、T10 | 抓取、来源、任务和重试 | `GET/POST /news-sources`，`PATCH/DELETE /news-sources/{ident}`，`POST /news-runs`。来源 kind 取 search、page、rss，主动搜索需 instruction，指定页面与订阅需 https URL。`GET /runs`，`GET /runs/{ident}`，`POST /runs/{ident}/retry` 对两种任务通用 |
| A06–A07 / T06–T07 | 资讯列表、新增、查看、编辑、上下架 | `GET /news` 支持 category_id=all、unclassified 或真实分类 ID，visible、order=desc/asc。空时间置尾。`POST /news` 手动新增或导入单篇原稿，按来源条目或地址去重。`GET/PATCH /news/{ident}` 同时编辑 title、category_id、tags、markdown。传空数组清空标签，保存前合并未按回车的标签。`PUT /news/{ident}/visibility` 传 visible 和 expected_version |
| A08–A09 / T07 | 分类、关联数、预览、停用与删除 | `GET/POST /news-categories`，`PATCH/DELETE /news-categories/{ident}`，`GET /news-categories/preview`。total 含下架，点击后用 category_id 查列表。删除传查询参数 expected_version，有关联时另传 target_id 指定其他启用分类。迁移不改变上下架。停用分类保留旧稿，已上架的仍从「全部」可见 |
| A10 / T08 | 企业五个板块 | `GET /company`，`GET /company/{section}`。简介和概况用 `PUT /company/{section}`。优势、资质、参展用 `POST /company/{section}/items` 和 `GET/PATCH/DELETE /company/{section}/items/{ident}`。活动另需 date、type、place。删除在查询串带 expected_version |
| A11 / T08 | Markdown 草稿导入与预览 | `POST /markdown/import` 读取 UTF-8 .md 或 .markdown，`POST /markdown/preview` 传 markdown，优势可传 lift_cover=true。返回安全 html 和 images。导入、预览不发布 |
| A12–A14 / T09 | 上传、图片库、复用、占用、删除 | `GET/POST /media`，返回稳定 url、thumbnail、markdown，上传后即独立保存。支持 PNG/JPEG/WebP/GIF，最大 8 MiB、2500 万像素。`GET /media/{ident}/uses` 查已存引用，`DELETE /media/{ident}` 可附当前草稿 section、title、markdown。移除引用须先保存，无占用才能删除。二进制读取走公开 `GET /media/{ident}`，内置图片在 `/assets/` |

## 参考价和资讯实操

初次迁移只写入十个可编辑的型号、四个初始分类、四条空区域规则、一个启用的行业搜索来源和企业单文空记录。没有样例库存、报价、汇率、新闻或企业资质。库存跨日保留，底价、对客价和汇率按业务日读取。对客价须显式提供。

升级时执行 `python -m app.storage.db` 应用 [003_manual_news.sql](migrations/003_manual_news.sql)。手动稿使用 `source_id=manual`，每篇生成唯一的 `external_id`，同一稿件重试复用该 ID。仅此类稿件可省略原文链接，读取时 `url` 可为 null。原有地址唯一约束保留。管理表单默认保存下架稿，确认上架后客户才可阅读。参见[接口 32](../docs/frontend-api-guide.md#api-32)。

1. 读 `GET /admin/fx/{day}`，首次可用 `{"expected_version":0,"rate":"7.1200"}` PUT 同一路径。改变汇率仅重算，不联网。USD 原价乘采用汇率得到 CNY，CNY 原价反向除，其他原币先按有来源的交叉汇率换美元。缺率时保留原币，缺少的列留空。
2. 读 `GET /admin/products/h100/references`。四区键依次是 `CN_MAINLAND`、`NORTH_AMERICA`、`EUROPE`、`APAC_EX_CN`。例如首次 PATCH 同一路径传 `{"changes":{"NORTH_AMERICA":{"expected_version":0,"value":"23900.00"}}}`。以 7.1200 换算应得 170168.00。省略区域保留原值。原值回填保留自动模式，显式 `mode=manual` 可锁定同额。清空已有值传 value 为 null，也可传 `mode=clear`。放弃人工优先时传 `{"changes":{"NORTH_AMERICA":{"expected_version":1,"mode":"auto"}}}`。
3. 读 `GET /admin/market-rules`，只 PATCH 需要改变的区域，例如 `{"changes":{"NORTH_AMERICA":{"expected_version":1,"instruction":"核实美国商家对当前型号单模块的公开美元标价，注明销售单位。","interval_minutes":360,"valid_hours":48}}}`。空规则不调度。保存后仅变更区域升级版本并标记到期，常驻 worker 下次调度时覆盖启用目录。旧版任务迟到不能写入新版，历史记录可查。规则修改可能产生相同价、新价或无报价。
4. 单项手动采集用 `POST /admin/market-runs` 传 `{"sku":"h100","region":"NORTH_AMERICA","preview":true}`。省略 SKU 或区域会扩大至对应的所有启用项。改为 false 才将该次结果作为正式观察记录，手工价和清空模式优先。预览任务不会阻止单独的定时任务。
5. `POST /admin/news-runs` 传 `{"source_id":"industry","preview":true}`。默认来源每 120 分钟到期。正式采编时 Pi 根据启用分类判断主分类，缺乏依据时留待分类。模型判断可发布的新稿站内上架，其余保留待核。优先来源图，再用模型选定的已存主题图和默认图。编辑使用一份含 `## 摘要` 和 `## 正文` 的 Markdown，正文要有文字和已保存的有效图片。相同来源重抓不覆盖人工内容和展示状态。
6. 两类异步提交返回 HTTP 202 和 `job_id`、`job_ids`。按 ID 读取状态 queued、running、done、failed、cancelled。价格结果看 result.status 为 quoted 或 missing；资讯看 added、duplicates，零新增也是成功。preview 仅返回候选，不写公开内容。失败查 reason，配置变化导致取消后按新配置入队。每个任务独立，手动和调度生成的相同在途任务去重。worker 意外退出后，租约超时可重新领取。
7. 自动区域状态依次区分未配置 unconfigured、待采 awaiting_collection、queued/running、有效 fresh、查毕无价 missing、过期 expired 和失败 failed。manual、cleared 代表人工控制。有效的同版报价在上游访问失败时可保留，refresh_status 报告失败。查毕无价不沿用旧值。管理历史 evidence 含原文、来源、采集时的 fx_at_collection，客户当前换算按当天最新采用值。

常见错误包括 `401 {"detail":"admin_required"}`、`404 record_not_found`、`409 stale_version`、`409 no_enabled_target_or_rule`、`422 body_image_required`。分类迁移和媒体占用的 409 返回 `detail.code` 以及候选 targets 或引用 uses。表单校验看 detail 数组的 loc 和 msg，失败保留输入，不静默覆盖。`GET /health/live` 检查进程，`GET /health/ready` 检查库、迁移和默认图。外部模型、搜索与 worker 可用性需额外查看任务回执。

## 部署和恢复

目标 CentOS，4 核、16 GB、10 Mb。建议 PostgreSQL 16 或更新版本，业务角色拥有专用数据库和 schema 的迁移权限。按系统安装的实例名启动 PostgreSQL 并用 `pg_isready` 检查。Linux 使用独立 supply 用户，在 `/opt/agent-backend` 放置完整项目含 .pi、assets、migrations 和两份锁文件。不要复制本机 .runtime、.venv、node_modules 和密钥。用该用户执行 `uv sync --frozen --no-dev` 与 `(cd pi-runtime && npm ci --ignore-scripts)`，确保系统服务 PATH 内有 node。

提供 [API 服务](deploy/supply-api.service) 和 [worker 服务](deploy/supply-worker@.service) 模板。`/etc/supply/api.env` 写 SUPPLY_DSN、SUPPLY_ADMIN_TOKEN；`/etc/supply/worker.env` 写同一 SUPPLY_DSN 和完整模型环境。由部署者对两个文件限制读权限。用 HTTPS 网关代理 8010，按管理身份限制 /admin 的访问。建议先运行一个 worker，确认模型额度和延迟后可再启动第二个实例。以下为管理员命令，部署前按机器路径调整。

```bash
install -m 0644 deploy/supply-api.service deploy/supply-worker@.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now supply-api.service supply-worker@1.service
curl -fsS http://127.0.0.1:8010/health/ready
systemctl status supply-api.service supply-worker@1.service
journalctl -u supply-worker@1.service -n 30
systemctl restart supply-api.service supply-worker@1.service
systemctl stop supply-worker@1.service supply-api.service
```

升级前使用数据库所有者执行 `pg_dump -Fc -d agent_supply -f supply.dump`，加密保管备份和对应版本的内置 assets。恢复演练用全新库 `createdb agent_supply_restore`，再执行 `pg_restore --exit-on-error --no-owner -d agent_supply_restore supply.dump`。核对 migration、product、article、media 的记录和媒体读取，再安排停写切换两个服务的 SUPPLY_DSN，重启并验证。保留原库供回退。停止或重启 PostgreSQL 仅针对该专用实例，先停 worker 和 API，再按安装的服务名执行 systemctl stop/start/restart，最后先启动数据库再启动应用。旧系统 data 和 schema 不会被本项目自动搬迁。

## 验证范围

- `pytest -q --check-routes` 使用真实 PostgreSQL 独立 schema 和 FastAPI TestClient。覆盖 C01–C06、A01–A14 的后端请求、校验、发布和权限，检查每个 OpenAPI 方法都至少有一次成功响应。规则竞态、人工改价、缺价、超时、限流、跨币种、RSS 图片回退、分类变化及重复采编使用受控样本。路由覆盖不代表所有输入组合。
- 另用真实 worker、Pi 与 Exa 验证单个北美 H100 SXM 查价和一条指定 NVIDIA 官方页面采编。2026-12-17 第二轮在隔离库完成，查价执行约 54.8 秒，搜索调用累计约 2.7 秒、读页累计 1.4 秒、模型等待约 48.8 秒；采编执行约 30.3 秒。工具可并发，分段不应直接相加。样本来源为 [Sunol Tech 商品页](https://sunoltech.com/product/nvidia-tesla-h100-tensor-core-80gb-hbm3-sxm5-gpu-965-2g520-0900-000/) 和 [NVIDIA 技术博客](https://developer.nvidia.com/blog/nvidia-tensorrt-llm-delivers-fastest-mlperf-v6-1-rl-training-on-nvidia-vera-rubin/)。无当日汇率时人民币列为空，测试结果未写入业务库。没有对所有型号和地区做联网全量采集。
- Windows 本机已验证真实 Uvicorn HTTP 启动、重启、库存和媒体跨进程读取，以及数据库备份恢复演练。CentOS 模板尚未在目标服务器部署。桌面或手机页面的弹窗、排序方向保持、图片加载回退、滚动与焦点等交互需由前端接入后验收。无真实企微群发送、支付或指定商业供货商依赖。
