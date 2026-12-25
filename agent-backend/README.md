# 智能供应链平台 · 独立后端

管理后台先阅读[账号与权限对接清单](../docs/frontend-integration/2026-12-25-03029e0.md)和[登录契约](../docs/admin-auth.md)。其他业务可查阅[旧版前端接口文档](../docs/frontend-api-guide.md)，接口以当前 [OpenAPI](openapi.json) 为准。

目录 `agent-backend` 自包含，不加载旧服务的模块、旧库或前端脚本。业务范围按 2026-12 的前台原型(1)、后台原型(1) 和实施指令 C01–C06、A01–A14。接口清单见 [OpenAPI 文件](openapi.json)。启动后可在 [Swagger UI](http://127.0.0.1:8010/docs) 调用，或获取 [实时契约](http://127.0.0.1:8010/openapi.json)。

- `app/api` 负责客户和管理接口，`app/contracts.py` 定义返回字段，`app/domain` 处理金额、展示、Markdown 和图片。`app/storage` 使用 PostgreSQL 事务，`migrations` 按文件名顺序升级。
- `app/jobs` 从 PostgreSQL 读取已启用的商品、地区、来源、分类和指令。调度、领取、续查、版本、提交分离。一个型号可并行研究多个区域，各区分别落库。流式提交保留完成项，未完成的地区可单独续查。
- `pi-runtime` 锁定 Pi 1.10.0 和 [pi-web-access](https://github.com/nicobailon/pi-web-access) 0.49.0。按锁文件执行 `npm ci --ignore-scripts`，部署时保留整个 `.pi` 目录。Pi 自主选择查询、阅读、核实、采编与交付方式。平台底价、对客价和库存不进入提示。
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
# 首次创建。自行选择账号，按提示输入两次密码。已有管理员时跳过这一行。
.\.venv\Scripts\python.exe -m app.auth.cli create-superuser (Read-Host '管理员账号')
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010 --no-proxy-headers
```

`dev.ps1` 使用本机 PostgreSQL 工具，默认 `E:\python\condaEnv\dano-backend\Library\bin`。其他机器可用 `. .\dev.ps1 -Bin 'C:\Program Files\PostgreSQL\16\bin' -Port 55446`。开发集群只监听本机，数据保存在 `.runtime/data`，主库为 `agent_supply`。数据库口令保存在本机 `.runtime`，禁止提交或打入镜像。脚本只设置本地 API 来源、数据库等环境，不创建管理员。请在执行迁移前确认目标数据库。仅运行自动化测试时，使用 `SUPPLY_TEST_DSN` 指向专用的本地 `_test` 库，跳过主库迁移和管理员初始化。

在新的本地终端中运行下列命令验证同源会话。请使用受信终端，关闭命令跟踪和会话录制。密码通过交互读取，Cookie 在 PowerShell WebSession 内自动传递。

```powershell
. .\dev.ps1
$base = 'http://127.0.0.1:8010'
$headers = @{'X-Requested-With'='SupplyConsole'; Origin=$base}
Invoke-RestMethod "$base/health/ready"
Invoke-RestMethod "$base/v1/products/h100"
$credential = Get-Credential -Message '输入本机管理账号和密码'
try {
  $login = @{username=$credential.UserName; password=$credential.GetNetworkCredential().Password} | ConvertTo-Json -Compress
  Invoke-RestMethod "$base/session" -Method Post -ContentType 'application/json; charset=utf-8' -Body $login -Headers $headers -SessionVariable consoleSession
  Invoke-RestMethod "$base/session" -WebSession $consoleSession -Headers $headers
  Invoke-RestMethod "$base/admin/account" -WebSession $consoleSession -Headers $headers
  Invoke-RestMethod "$base/admin/market-rules" -WebSession $consoleSession -Headers $headers
  Invoke-RestMethod "$base/session" -Method Delete -WebSession $consoleSession -Headers $headers
} finally {
  Remove-Variable -Name credential,login,consoleSession -ErrorAction SilentlyContinue
}
uv run --frozen python -m pytest -q --check-routes
uv run --frozen ruff check app tests
uv run --frozen ruff format --check app tests
```

## 管理账号与安全运维

`019_admin_access.sql` 在 PostgreSQL 中增加管理员、会话、限频计数、角色、权限、两张关联表和两张审计表。迁移使用现有事务锁，可重复执行。初始化超级管理员、运营人员和只读人员三种角色及 39 个权限。没有预设账号、密码或公开注册。账号区分大小写，首尾空格会去掉。创建和重置时密码长度为 15 到 512 个字符，保留空格。重建同名账号会报告 `username_exists`，不会替换已有密码。

API 使用 `pwdlib[argon2] 0.4.2`、`argon2-cffi 25.1.0` 处理 Argon2id 密码。两者均为 MIT 许可。沿用 FastAPI 及 Starlette 的 Cookie、依赖与响应机制，以及 psycopg 事务。FastAPI Users 的默认邮箱与表单认证不匹配现有用户名 JSON 请求，仅沿用其密码库方案。每个进程最多同时进行两次 64 MiB 哈希运算。登录先在短事务中占用限频名额，再释放数据库连接校验密码，最后核对账号状态及密码版本。登录成功换发随机 Cookie，数据库只存摘要。会话过期时间固定，活动时间每五分钟最多写入一次。

运维命令需在后端目录加载目标库配置后执行。只有受信的主机维护人员可使用数据库凭据。密码输入禁止重定向，命令参数中只填账号名。

```powershell
uv run --frozen python -m app.auth.cli list-users
$name = Read-Host '目标账号'
uv run --frozen python -m app.auth.cli create-superuser $name
uv run --frozen python -m app.auth.cli reset-password $name
uv run --frozen python -m app.auth.cli disable-user $name
uv run --frozen python -m app.auth.cli enable-user $name
uv run --frozen python -m app.auth.cli revoke-sessions $name
```

以上为分别使用的命令。忘记密码时使用 `reset-password`，已停用的账号还需单独执行 `enable-user`。重置密码、停用、强制退出都会撤销旧会话，重新启用不会恢复旧会话。最后一个有效超级管理员受保护。需要交接时先创建并验证接任人。

- `uv run --frozen python -m app.auth.cli cleanup-sessions` 清理已过期或撤销的会话及过期限频记录。
- `uv run --frozen python -m app.auth.cli cleanup-logs` 清理超过保留期的登录和操作日志。执行前核对保留政策并归档。这两个命令可由部署方的维护流程调用，应用不会自行改变任何采集计划。
- 角色分配与权限变更在下一次请求生效。操作者不能授予自己没有的权限。管理员入口不接受长期 Bearer。`/session` 和 `/admin/*` 要求 `X-Requested-With: SupplyConsole`，写请求还需要配置中允许的精确 Origin。生产环境须使用 HTTPS。
- 故障定位可结合 `X-Request-ID` 和管理端操作日志。401 检查 Cookie、到期和账号启用状态。403 检查 Origin、请求头和账号权限。409 刷新版本并核对角色关联。429 等待 `Retry-After`。503 检查数据库与迁移。数据库不可用时审计也可能无法落库，查看该请求的服务日志。

需要网络采集时在另一终端执行。常驻 worker 会运行到期任务，调用真实模型和联网工具。若只验证一个手动入队的任务，在命令末尾加 `--once`，只领取队列中最早的一个任务，不运行定时调度。停止 API 和 worker 分别使用 Ctrl+C，重启重跑相应命令。停库前先停止使用它的服务，然后在已加载开发环境的终端执行 `pg_ctl.exe -D .runtime\data stop -m fast -w`。再次加载脚本会按需启动数据库。

```powershell
. .\dev.ps1
.\.venv\Scripts\python.exe -m app.jobs.worker
```

手动联调时可单独运行 `python -m app.jobs.worker --queue-only`。这个进程消费已提交的任务，在当天已采用美元汇率后按需补查交叉汇率。它不触发定时扫描，也不更改管理端的定时开关。若另有常规 worker 在运行，该进程仍会按配置调度。

| 配置 | 作用 |
|---|---|
| `SUPPLY_DSN` | 必填，psycopg 的 PostgreSQL 连接串，例如 `dbname=agent_supply host=127.0.0.1 user=supply`，密码通过受保护环境或 pgpass 提供 |
| `SUPPLY_ENV` | 仅 `local` 允许回环地址 HTTP。其他环境强制 Secure Cookie |
| `SUPPLY_ADMIN_ORIGINS` | API 必填。以逗号分隔的浏览器来源，含协议与非默认端口，不含路径或结尾斜杠。开发脚本默认列入本机 5173 和 8010 |
| `SUPPLY_TRUSTED_PROXIES` | 可选，受信的直接代理 IP 或 CIDR，逗号分隔。默认忽略转发 IP。Uvicorn 使用 `--no-proxy-headers`，由本应用按可信跳点解析 |
| `SUPPLY_COOKIE_NAME` | 默认 HTTPS 为 `__Host-supply`，本地 HTTP 为 `supply-local`，生产名需以 `__Host-` 开头 |
| `SUPPLY_COOKIE_SECURE`、`SUPPLY_COOKIE_SAMESITE` | 正式默认 `true`、`strict`。仅本地允许 `false`。SameSite 支持 `strict` 和 `lax`。始终启用 HttpOnly 和 Path=/，不设置 Domain |
| `SUPPLY_SESSION_SECONDS` | 登录有效秒数，默认 28800，不滑动续期 |
| `SUPPLY_LOGIN_WINDOW_SECONDS` | 登录尝试窗口，默认 60 秒 |
| `SUPPLY_LOGIN_ACCOUNT_LIMIT`、`SUPPLY_LOGIN_IP_LIMIT` | 默认每窗口按账号 10 次、IP 60 次，含校验中的尝试，计数跨进程共享 |
| `SUPPLY_AUDIT_RETENTION_DAYS` | 清理命令保留的日志天数，默认 180 |
| `SUPPLY_TEST_DSN` | 仅测试需要，库名必须以 `_test` 结尾，需建 schema 权限。每个测试独立建库内命名空间并清理 |
| `PI_MODEL`、`PI_BASE_URL`、`PI_API_KEY` | worker 的模型配置三项一组。也支持整组 `MODEL`、`BASE_URL`、`API_KEY`。优先从进程环境与本目录 .env 读取。两组均未设置时才从上一级 .env 读取后一组，不混用不同配置的地址和密钥 |
| `PI_API` | 默认 `openai-completions`，需和模型服务兼容并支持工具调用 |
| `PI_TIMEOUT`、`PI_CORRECTIONS` | 每个 Pi 调研会话默认 180 秒，格式更正或中断续查使用剩余预算，设 `PI_CORRECTIONS=0` 可关闭。独立复核有单独的同等预算。排队、单区补查、RSS 和图片下载另计 |
| `SUPPLY_WORKERS` | 每个常驻进程并发的调查数，正整数，默认 3，多进程叠加。按模型和检索服务的并发额度配置 |
| `PI_WEB_PROXY` | Windows 检测到系统 HTTPS 代理为本机无密码代理且已安装 curl 时，Pi 搜索和读页沿用该连接。可指定受信任的代理地址或设为 direct 禁用自动检测。模型服务不经过插件代理。服务器未指定时按本机网络访问 |
| `PI_REMOTE_READER` | 未设置时按 Skill 的 `web-search.json` 执行。读正文时，参考价、资讯可回退到 Parallel MCP 和 Jina，汇率可回退到 Jina。设为 0 仅用直接读取，设为 1 为未启用备用通道的任务补充 Jina。raw 只直读原站。备用服务会收到公开网址，请勿在任务中提供内部网址、密钥或带签名的链接 |
| 联网配置 | 三类采集共用 `pi-web-access`、[插件通用设置](.pi/web-search.json) 和 [搜索渠道](.pi/skills/search/web-search.json)。汇率和参考价保留并行查询。[资讯采集](.pi/skills/industry-news/web-search.json) 默认用插件的顺序回退，未配密钥时先用 Keenable，空结果、限流或网络异常时依次尝试 Parallel MCP、Exa 等。可配置 `EXA_API_KEY`、`KEENABLE_API_KEY`、`PARALLEL_API_KEY`。可选 OpenAI 搜索使用独立的 `PI_OPENAI_SEARCH_API_KEY`，模型由 `PI_OPENAI_SEARCH_MODEL` 指定。推理密钥不会自动用于联网 |

## 管理端接入 Pi 联网任务

检索工具由 pi-web-access 提供。Pi 可用 `web_search`、`source_check`、`fetch_content`、`get_search_content`、`codemode` 检索和分析多份资料。通用扩展提供 `read_context` 查阅本次任务资料、`open_results` 批量打开搜索结果、`read_pages` 提取网页正文和元数据、`submit_result` 分批提交并取回引用回执。每个任务使用独立临时会话，结束后清理。未开放 shell、文件工具、浏览器登录态或管理令牌。

| 要调整的内容 | 维护位置 |
|---|---|
| 研究方式、备用读页、工具用法与检索渠道 | [通用搜索](.pi/skills/search/SKILL.md) 及同目录 `web-search.json`，业务 Skill 可覆盖路由。可选渠道通过 `BRAVE_API_KEY`、`TAVILY_API_KEY`、`SEARXNG_BASE_URL`、`BOCHA_API_KEY`、`BAIZHI_API_KEY` 或 `ZAI_API_KEY` 接入 |
| 汇率发布机构、原文查询与计价方向 | [汇率 Skill](.pi/skills/fx-rate/SKILL.md) |
| 商品、销售市场、可信发布主体、报价口径与已验证网址 | [参考价 Skill](.pi/skills/gpu-reference-price/SKILL.md)、[提交后复核](.pi/skills/gpu-reference-price/on-submit.md)、[独立复核](.pi/skills/gpu-reference-price/review/SKILL.md)。在 [原页目录](.pi/skills/gpu-reference-price/references/markets.md) 和 [补充证据](.pi/skills/gpu-reference-price/references/comparisons.md) 中用 Markdown 链接维护入口。任务自动生成临时网页编号，Pi 自行选择编号并行回访或搜索新站，新增商品无需登记路由 |
| 资讯原始发布、时间、分类、原图、无结果续查与稿件核对 | [采编 Skill](.pi/skills/industry-news/SKILL.md)、[提交后复核](.pi/skills/industry-news/on-submit.md) 和 [核稿 Skill](.pi/skills/news-editor/SKILL.md) |
| 保存业务配置，临时验证新要求 | 下表的管理端接口。模型、系列、规格或销售单位修改后按新版商品查询，旧型号的任务和报价不写入新版 |
| 接口契约、换算、任务、读页回执、去重和人工修改保护 | `app/api`、`app/agents`、`app/domain`、`app/jobs`。增加工具能力或改变接口结构时才需要调整相关适配器 |

管理端维护采集目标、范围和交付条件，Skill 维护如何查找与核实，Pi 自主选择工具和来源。普通 `references/*.md` 随 Skill 加载。首行标有 `<!-- on-demand -->` 的目录、历史链接和已收录文章由 Pi 按需调用 `read_context` 查阅。资料指针不会自动联网，也不算作已读原页。同一调查会话内固定 Skill 快照，下一次调查读取最新文件，无需重启 worker。查询效果、来源选择或采编口径在上述 Skill 维护。模块要求、地区规则和来源指令独立保存。任务详情的 `result.skill_revision` 记录实际使用的快照。

| 管理动作 | 方法及参数 |
|---|---|
| 读取三组查询要求 | `GET /admin/agent-prompts` 返回 items。单项用 `GET /admin/agent-prompts/{kind}`，kind 为 fx、market、news |
| 保存模块要求 | `PATCH /admin/agent-prompts/{kind}` 传 `{"expected_version":1,"instruction":"新的查询要求"}`，实际版本取自 GET。冲突返回 409。修改立即使该模块旧任务失效，已保存的业务记录保留。新任务自动加载，无需重启 |
| 临时试查 | 三个 runs 接口均可加 `"preview":true,"prompt_override":"临时查询要求"`。替换本次模块要求，区域或来源的补充指令仍生效。只保存任务回执，不改配置、报价、汇率或稿件。正式任务不接受临时要求 |
| 汇率 | `POST /admin/fx-runs` 传 `{}` 或 `{"preview":true}`。取北京时间当日数据。返回的任务详情含 result.rate、rates、cross_rates、url、source_day。正式采集通过 applied、adopted 区分查询结果和实际采用值。当日人工汇率及逐币种手工交叉汇率优先 |
| 汇率自动任务 | `GET /admin/fx-schedule`，`PATCH /admin/fx-schedule` 示例 `{"expected_version":1,"enabled":true,"at_local":"09:20","retry_minutes":15,"max_retries":2}`。北京时间，首次启用时若已过执行时间且当天还没成功采集则下轮调度执行。due 为下次执行时间。停用后可手动调用 |
| 参考价 | `POST /admin/market-runs` 示例 `{"sku":"l4","region":"NORTH_AMERICA","preview":true}`。型号来自商品目录，区域附加条件用 `PATCH /admin/market-rules` |
| 资讯 | `POST /admin/news-runs` 示例 `{"source_id":"industry","preview":true}`。来源附加条件用 `PATCH /admin/news-sources/{ident}` |
| 任务回执 | 202 返回 job_id 和 job_ids。用 `GET /admin/runs/{ident}` 逐项轮询。prompt_version 是模块要求版本，version 是目标规则版本。result.calls 和 read_urls 展示实际工具与网页。done 表示调查结束，报价和汇率是否取得看 result.status，资讯预览看 items，正式入库看 added 与 duplicates |

Pi 可用 `source_check` 追溯一条说法的来源，插件提供原文位置，是否符合要求由模型判断。资讯结果 `items[].evidence` 仅存匹配到的原文，非逐字引文放在 `source_note`。可通过 `source_role` 查看模型对发布者的说明。`omitted` 记录本次无法关联来源或格式错误的条目。价格的 merchant 和 source_url 要分开显示，比价站报价不能标成品牌官方价。

任务详情中 `result.calls` 是工具回执，`read_urls` 是已读取的原页，`unread_urls` 是未读到的链接。搜索摘要仅作线索。用 `prior_attempt` 看重试前的结果。Pi 在每个区域自主选择 `delivery=final` 直接交付或 `delivery=draft` 请求独立复核。复核未完成时，回执包含 `status=review_pending`、`outcome=partial`、`draft` 和 `review.pending`。草稿仅供管理端诊断，公开接口保留仍有效的旧价，可用 `POST /admin/runs/{ident}/retry` 补查。技术错误码看 `reason`，模型提供的失败说明看 `agent_reason`。

### 资讯增量采集与配图

定时任务和管理端直接点“抓取资讯”都查最新消息。常规采集将“本次重新回溯”留空。来源表单里原有的“首次回溯”数值为兼容旧客户端保留，调度器不读取它。即使表单里存了 30 天，也不会自动回查 30 天。

| 触发方式 | 后端实际范围 | 如何检查 |
|---|---|---|
| 首次采集、切换来源或更换采编要求 | 从北京时间当天零点至本次任务开始时刻 | `result.window.mode=incremental`，`since` 是零点 |
| 日常定时或手动采集 | 接上同一来源上次有效增量进度，同轮补查最多一个采集周期内迟收录的原文。长时间停机后从当天开始 | `since` 表示新增起点，若有 `overlap_since`，则从该时刻起补查。正常无新增为 `outcome=complete` 且 `added=0` |
| 预览 | 读取当前进度，不上架、不写稿、不推进正式进度 | `POST /admin/news-runs` 传 `{"source_id":"industry","preview":true}` |
| 主动补历史 | 在本次请求中明确传 `backfill_days`。例如传 3 即今天和前两个自然日 | `mode=backfill`。回补独立排队，常规任务优先。相同的待处理请求合并 |
| 重试某次任务 | `POST /admin/runs/{id}/retry` 仅恢复指定任务的时间范围与未核实线索。来源或采编要求已改变时返回 409 | `mode=resume`，`result.retry_of` 指向原任务。不会把旧进度带到下轮定时任务 |

例如每 4 小时一轮，上次截至 03:48，本轮到 07:48。新增从 03:48 开始，补查最早到前一天 23:48，沿用原有去重和人工编辑保护。跨天按发布时间的时区换算，只有日期的稿件按自然日核实，采集时间单独保存。

持续检索受限时，已核实的内容照常保存。任务详情保留原始错误代码，管理端通过已有的 `partial`、`rate_limited` 或 `incomplete_scan` 显示情况。整轮失败或部分完成且没有接收稿件时不推进进度。单个网址失败后已通过其他入口核实时，Pi 可以正常结束本轮。

**任务结果**　`state` 表示任务进程状态，`result.outcome` 表示覆盖范围。部分完成时保留已入库稿件，`reason` 为可识别的状态码，Pi 的说明在 `agent_reason`。查看 `pending_count`、`has_continuation`、`unresolved`、`repair_error` 和 `continuation_stopped` 可区分待核链接、剩余目录、补正失败或预算耗尽。仍有目录待查时，已发现但遗漏的条目可以是 0。RSS 中有明确日期且超出本次范围的条目计入 `feed_outside_window`，不会反复消耗模型调用。

**责任与维护**　[采编 Skill](.pi/skills/industry-news/SKILL.md) 直接维护官方入口、原文核实、时间与主题要求。Pi 按单个来源选择搜索入口、判断相关性、审稿并选图，可分批交付。后端负责调度、日期比较、去重、保存、接口及人工编辑保护。只有实际提交缺陷才触发补正，剩余目录和错误分开记录。需要复核的图片由 [配图 Skill](.pi/skills/news-images/SKILL.md) 批量处理。

**图片顺序**　优先用同篇原文、订阅或原页元数据中 Pi 核实的图片。封面采用第一张可用图，正文采用第二张，只有一张时共用。原图存入媒体库并保留来源地址，同一文件按内容复用。无可用原图时，由 Pi 从 [本地示意图清单](.pi/skills/news-images/illustrations.json) 选择与主题匹配的文件。缺少合适素材时使用无字默认插图。示意图只保存地址，`alt` 标明平台配图。管理端的任务结果 `items[].image_origin` 记录 `source`、`illustration`、`default` 或 `preserved`。

**升级与存量处理**　先备份数据库，停止旧 worker，部署同一版本的 API、worker、Skill 和 assets。执行 `python -m app.storage.db` 后检查 `GET /health/ready` 已包含迁移 `017_news_incremental.sql`，再恢复进程。迁移保留原有定时开关、历史记录与人工选图。客户接口读取旧自动标题卡时优先给出可用的其他已存图片或无字默认图。原稿与人工内容保留。

- `python -m app.jobs.repair_news_images` 只列出待处理的旧自动配图，不联网、不调用 Pi。
- `python -m app.jobs.repair_news_images --apply` 重新核对相应原页并替换自动图片，可能消耗模型和网络额度。复核失败或修复期间有人改稿时保留当前记录。重复执行会跳过已修好的稿件。
- `--include-fallbacks` 可再次检查已使用示意图的文章是否有了原图。`--generic 文章ID` 仅用于人工确认误选站点徽标的未编辑稿件。上述选项默认都只预览。

### 调度和用量

- `GET /admin/collection-health` 返回 `mode`、进程心跳、待处理数、到期目标和采集间隔过长的区域。`scheduled` 表示存在扫描定时任务的进程，`queue_only` 表示只处理已入队任务及必要汇率查询，`offline` 表示没有最近的心跳。
- `GET /admin/collection-settings` 读取当前设置和版本。`PATCH` 同一路径传 `expected_version`，按需设置 `scheduler_enabled` 或 `token_budget`。关闭扫描不会取消已提交任务。重新开启会处理到期目标并产生模型费用。以 `--queue-only` 显式启动的进程始终只处理队列。保持自动调度能力时使用 `python -m app.jobs.worker`。
- `GET /admin/agent-usage?day=YYYY-MM-DD` 查看北京时间当天的总量和分 Skill 统计。日期可省略。`task_records_without_meter` 是未计量的任务记录数，`unreported_calls` 是已观察到但缺少用量的模型调用数。没有计量时 `usage=null`。
- 美元汇率只由独立计划和明确的手动请求触发。报价任务保存原币，跨日继续换算。只有定时汇率任务失败才消耗计划的重试次数，重试不跨北京时间零点。当天已采用美元汇率后，按需补查主表缺少的交叉汇率，保留人工锁定值。预览不触发补查。
- 今日汇率缺失时，读取最近可用记录并返回 `carried_forward=true`、`source_day` 和 `source_version`。此时 `day` 仍是今天，首次写入用 `expected_version=0`。沿用不会创建今日历史或阻止定时采集。参考价用 `fx_day` 和 `cross_rate.day` 分别标明美元与交叉汇率日期。没有任何历史汇率时保留原币金额。
- `token_budget` 为每批模型用量预算，传 `null` 恢复部署配置。`PI_TOKEN_BUDGET` 可选，作为部署上限。两处均未指定时不设额外 Token 上限。按服务商报告的总量在回合之间停止追加调用，包含缓存量，单个回合可能超过剩余预算。自动续查继承之前的消耗。`PI_MAX_FOLLOWUPS` 控制自动续查次数，默认 1。
- 采集间隔不超过报价有效期时按到期时间预留刷新时间。`SUPPLY_REFRESH_LEAD_MINUTES` 默认为 `PI_TIMEOUT` 向上换算的分钟数，最多预留有效期的一半。若主动设置的采集间隔长于有效期，仍保留该间隔，在健康接口的 `interval_exceeds_validity` 提示可能的空档。
- `POST /admin/market-rules` 可传 `{"region":"NEW_MARKET","label":"新增市场","sort":50}` 新增默认停用的区域。现有 `PATCH` 支持名称、排序、规则和启用状态。`DELETE /admin/market-rules/{region}?expected_version=N` 归档并保留历史。通过 `GET /admin/market-rules?include_archived=true` 获取版本，使用 `PATCH` 的 `changes` 将对应区域的 `archived` 改为 false 恢复。新增型号继续使用商品接口。

### 前端对接要点

- 客户端和管理端直接读取 `reference_usd`、`reference_cny`。同一型号和市场下，过期、暂停采集、刷新失败或本次查无报价都会保留上次成功的金额、来源、采集和到期时间。`needs_refresh=true` 时标注“待更新”，`last_verified` 提供相同的报价明细。双币金额按当天采用汇率重新换算。
- 改抓取指令不会清空报价。`rule_version` 是当前规则版本，`quote_rule_version` 是产生所展示报价的版本。试采不会覆盖正式报价。更换型号规格、重命名或归档市场时，原自动报价只在历史中保留。
- 商品列表和详情的 `reference_count`、`global_reference_min_usd` 统计所有可展示的美元参考价。最低价的时效和采集时间见 `global_reference_min_needs_refresh`、`global_reference_min_collected_at`。同价时优先展示无需更新的记录。该汇总不影响货主底价、平台售价或库存。

- 客户和货主的参考价接口共用同一份原币与换算结果。`reference_usd`、`reference_cny` 为单价或区间下限，`reference_usd_max`、`reference_cny_max` 有值时显示上下限。同行展示 `unit`、`condition`、`availability`、`tax_shipping`，避免把售罄或批量报价理解成现货单件成交价。标注 `merchant` 与 `source_role`，链接到 `source_url`。报价日 `source_quoted_at` 和采集时间 `collected_at` 分开显示。
- 显示时同时看 `status`、`refresh_status` 与 `conversion_status`。缺汇率保留原币，显示缺哪一类汇率。仅有询价入口时可以打开原页，金额留空。管理端可从 `evidence.reason` 查看调查说明，`market_sample` 的补充样本须与有效主价区分。
- 资讯列表、详情及任务预览优先显示 `publication_display`。旧响应可用 `published_on ?? (published_at ? beijing(published_at) : "来源未注明")`。仅有日期时原样显示日期，精确时刻才转换为北京时间。不要拿采集时间补发布时间。图片使用 `cover`、`body_image` 和 `image_fallbacks`。
- 资讯列表与详情按 Pi 选图顺序保存可用原图。首张为封面，第二张为正文图，只有一张时两处共用。`image_fallbacks` 依次提供封面、正文图、其余原图和默认图。界面加载失败时跳过已试过的地址。编辑文字会保留备用图，人工更换封面或正文图片后会解除旧备用图关联。

后端将当前任务的返回字段注册为 Pi 的 `submit_result` 工具。工具只接收结果，写入由 worker 在任务有效且非预览时完成。系统按任务隔离会话，格式或引用需要更正时 Pi 可以沿用本轮已经打开的材料。

常规测试离线运行。直接执行 `python -m pytest -s tests/live_research.py` 默认跳过付费采集。确需联网时，在已配置模型和隔离测试库的单次测试进程中设置 `SUPPLY_LIVE=1`，覆盖当日汇率、两区报价和资讯。仅在需要全部启用型号及区域时使用 `SUPPLY_LIVE_ALL=1`，全量测试逐项核对原页、原币、区间及双币换算，漏采、缺价或缺汇率均会报告。两种联网方式都会消耗模型和搜索额度。

在与 worker 使用相同数据库的环境中，`python -m app.agents.usage` 只读统计北京时间当天启动的任务。可追加日期参数 `YYYY-MM-DD`。管理端原有任务详情返回 `result.usage`，同批多区域共享一个 `id`，汇总时只计一次。独立补查的前次记录在 `prior_attempt`，统计命令已包含这些记录。每个 Skill 分列模型回复次数、带用量的回复次数、输入、输出、缓存读取与写入。推理量已包含在输出中。旧记录、模型未回传用量或未写入结果的请求无法追溯。账单以服务商记录为准。

Pi 在提交时可用 `final=true` 结束已完成的工具调用，未交齐的区域继续保留。网页预览压缩后仍可按原文编号查找和展开，后端保留原文回执用于引用核对。

## 双端接口与验收映射

以下均相对同一 API 地址。日期以 Asia/Shanghai 业务日为准。分页使用 `offset`、`limit`，上限 200。金额返回十进制字符串，未知为 JSON null，库存 0 为已知无货。编辑前取最新 `version`，以 `expected_version` 提交。资源首次写入的版本按 GET 结果填写，禁止长期写死示例版本。取消弹窗不调用保存。客户端保留筛选草稿、焦点、滚动、导航和图片加载失败状态。

### 客户

| 验收 | 前台操作 | 调用和显示 |
|---|---|---|
| C01–C02 / T01–T02 | 系列、行情、搜索、筛选、清除与排序 | `GET /v1/series`，`GET /v1/products?q=NVIDIA%20H100&series=Hopper&stock=any&order=asc`。系列「全部」省略 series，库存 all/any/domestic/overseas，排序 default/asc/desc。多词同时匹配，缺价置尾。清除单项仅删除对应参数，重置库存与排序可保留搜索，清除全部时移除过滤并从第一页取。返回数据时间、当日汇率、图片、仓库、平台价及最低美元价 |
| C03 / T04–T05 | 型号详情、参考价 | `GET /v1/products/{sku}`，`GET /v1/products/{sku}/references` 可加 `region`。按接口返回的区域顺序展示，使用 region 作稳定标识。无价显示暂无，一条已知 USD 直接显示，多条取最低且 `starting_at=true`。客户展示 `platform_price_cny`，为空显示暂无平台报价 |
| C04 / T06–T07 | 分类栏、上架资讯、详情 | `GET /v1/news/categories`，`GET /v1/news?category_id=all`，`GET /v1/news/{ident}`。列表首选 cover，正文首选 body_image。加载失败从 image_fallbacks 依次跳过已试 URL，保留 alt。详情下架后返回 404 |
| C05 / T08 | 企业和活动 | `GET /v1/company` 顺序 intro、strengths、credentials、exhibitions、overview。优势显示 cover 加 html，原文保留首图，避免重复渲染。资质数量 counts.credentials。`GET /v1/company/exhibitions` 的 type 可省略或指定国内展会、海外展会、线上活动。`GET /v1/company/{section}/{ident}` 查多条板块详情 |
| C06 / T02 | 我的 | `GET /v1/services` 返回支付结算、开发票、物流、客服、售后五个禁用项与提示。点击不产生业务请求或外部消息 |

### 货主

下表路径统一加 `/admin` 前缀。文件上传使用 multipart 字段 `file`，普通写入用 JSON。动态 `{ident}` 对应返回的 `id`。SKU 为独立稳定键。

| 验收 | 管理动作 | 接口与行为 |
|---|---|---|
| A01 / T01 | 搜索、创建、编辑、库存与报价 | `GET/POST /products`，`GET/PATCH /products/{sku}`，`PUT /products/{sku}/daily-quote`。支持 q 搜索。name、series 必填。地点为 domestic_location 和 overseas_location。创建时默认启用，可在同一事务中保存 owner_floor_cny、platform_price_cny 及两仓库存。参考价下拉按 series 分组，使用 sku 定位。后续用 `PUT /products/{sku}/platform-price` 单独修改或撤销当日对客价。变更底价和 CSV 导入均不改变对客价 |
| A02 / T03 | CSV 样例、粘贴、上传、确认 | `GET /quote-imports/sample`，`POST /quote-imports/preview` 传 content，`POST /quote-imports/file` 上传 UTF-8 CSV。表头 `型号,今日底价,国内仓库存,海外仓库存`，精确匹配显示名。看 changes、errors 和 can_apply。仅有效批次可 `POST /quote-imports/{ident}/apply`，原子提交，重复确认幂等，跨日或并发冲突须重新预览 |
| A03 / T04 | 当天汇率 | `GET/PATCH /fx-schedule`，`POST /fx-runs`，`GET/PUT /fx/{day}`，day 为 YYYY-MM-DD，PUT 即采用。`GET /fx/{day}/history` 查看版本。其他币种通过 `PUT /fx/{day}/cross/{currency}` 传 usd_per_unit 和 source |
| A04–A05 / T04–T05 | 分区录入、区域规则、历史和重采 | `GET/PATCH /products/{sku}/references`，`GET/PATCH /market-rules`，`GET /products/{sku}/references/{region}/history`，`POST /market-runs`。一批改动一个事务，详见下方 |
| A06 / T06、T10 | 抓取、来源、任务和重试 | `GET/POST /news-sources`，`PATCH/DELETE /news-sources/{ident}`，`POST /news-runs`。来源 kind 取 search、page、rss，主动搜索需 instruction，指定页面与订阅需 https URL。`GET /runs`，`GET /runs/{ident}`，`POST /runs/{ident}/retry` 对三类任务通用 |
| A06–A07 / T06–T07 | 资讯列表、新增、查看、编辑、上下架 | `GET /news` 支持 category_id=all、unclassified 或真实分类 ID，visible、order=desc/asc。空时间置尾。`POST /news` 手动新增或导入单篇原稿，按来源条目或地址去重。`GET/PATCH /news/{ident}` 同时编辑 title、category_id、tags、markdown。传空数组清空标签，保存前合并未按回车的标签。`PUT /news/{ident}/visibility` 传 visible 和 expected_version |
| A08–A09 / T07 | 分类、关联数、预览、停用与删除 | `GET/POST /news-categories`，`PATCH/DELETE /news-categories/{ident}`，`GET /news-categories/preview`。total 含下架，点击后用 category_id 查列表。删除传查询参数 expected_version，有关联时另传 target_id 指定其他启用分类。迁移不改变上下架。停用分类保留旧稿，已上架的仍从「全部」可见 |
| A10 / T08 | 企业五个板块 | `GET /company`，`GET /company/{section}`。简介和概况用 `PUT /company/{section}`。优势、资质、参展用 `POST /company/{section}/items` 和 `GET/PATCH/DELETE /company/{section}/items/{ident}`。活动另需 date、type、place。删除在查询串带 expected_version |
| A11 / T08 | Markdown 草稿导入与预览 | `POST /markdown/import` 读取 UTF-8 .md 或 .markdown，`POST /markdown/preview` 传 markdown，优势可传 lift_cover=true。返回安全 html 和 images。导入、预览不发布 |
| A12–A14 / T09 | 上传、图片库、复用、占用、删除 | `GET/POST /media`，返回稳定 url、thumbnail、markdown，上传后即独立保存。支持 PNG/JPEG/WebP/GIF，最大 8 MiB、2500 万像素。`GET /media/{ident}/uses` 查已存引用，`DELETE /media/{ident}` 可附当前草稿 section、title、markdown。移除引用须先保存，无占用才能删除。二进制读取走公开 `GET /media/{ident}`，内置图片在 `/assets/` |

## 参考价和资讯实操

初次迁移只写入十个可编辑的型号、四个初始分类、四条空区域规则、一个启用的行业搜索来源和企业单文空记录。没有样例库存、报价、汇率、新闻或企业资质。库存、底价、对客价跨日保留。底价与对客价分别取最近一次录入值，日期见 `owner_floor_day`（仅货主）和 `platform_price_day`。单独改库存不会更新价格日期。对客价须由货主提供，主动撤销后持续为空，直至重新报价。历史日记录及同日变更保存在 `daily` 和 `audit`。

升级时执行 `python -m app.storage.db` 顺序应用 [全部迁移](migrations)。手动稿使用 `source_id=manual`，每篇生成唯一的 `external_id`，同一稿件重试复用该 ID。仅此类稿件可省略原文链接，读取时 `url` 可为 null。原有地址唯一约束保留。管理表单默认保存下架稿，确认上架后客户才可阅读。参见[接口 32](../docs/frontend-api-guide.md#api-32)。

1. 读 `GET /admin/fx/{day}`，首次可用 `{"expected_version":0,"rate":"7.1200"}` PUT 同一路径。改变汇率仅重算，不联网。USD 原价乘采用汇率得到 CNY，CNY 原价反向除，其他原币先按有来源的交叉汇率换美元。缺率时保留原币，缺少的列留空。
2. 读 `GET /admin/products/h100/references`。初始四个区域键依次是 `CN_MAINLAND`、`NORTH_AMERICA`、`EUROPE`、`APAC_EX_CN`。例如首次 PATCH 同一路径传 `{"changes":{"NORTH_AMERICA":{"expected_version":0,"value":"23900.00"}}}`。以 7.1200 换算应得 170168.00。省略区域保留原值。原值回填保留自动模式，显式 `mode=manual` 可锁定同额。清空已有值传 value 为 null，也可传 `mode=clear`。放弃人工优先时传 `{"changes":{"NORTH_AMERICA":{"expected_version":1,"mode":"auto"}}}`。
3. 读 `GET /admin/market-rules`，只 PATCH 需要改变的区域，例如 `{"changes":{"NORTH_AMERICA":{"expected_version":1,"instruction":"核实美国商家对当前型号单模块的公开美元标价，注明销售单位。","interval_minutes":360,"valid_hours":48}}}`。空规则不调度。保存后仅变更区域升级版本并标记到期，常驻 worker 下次调度时覆盖启用目录。旧版任务迟到不能写入新版，历史记录可查。规则修改可能产生相同价、新价或无报价。
4. 单项手动采集用 `POST /admin/market-runs` 传 `{"sku":"h100","region":"NORTH_AMERICA","preview":true}`。省略 SKU 或区域会扩大至对应的所有启用项。改为 false 才将该次结果作为正式观察记录，手工价和清空模式优先。预览任务不会阻止单独的定时任务。
5. `POST /admin/news-runs` 传 `{"source_id":"industry","preview":true}`。默认来源每 120 分钟到期。正式采编时 Pi 根据启用分类判断主分类，缺乏依据时留待分类。模型判断可发布的新稿站内上架，其余保留待核。图片和历史回补见[资讯增量采集与配图](#资讯增量采集与配图)。编辑使用一份含 `## 摘要` 和 `## 正文` 的 Markdown，正文要有文字和已保存的有效图片。相同来源重抓不覆盖人工内容和展示状态。
6. 三类异步提交返回 HTTP 202 和 `job_id`、`job_ids`。按 ID 读取状态 queued、running、done、failed、cancelled。价格结果看 result.status 为 quoted、missing 或 review_pending；资讯看 outcome、added、duplicates、unresolved 和 continuation，区分已查完、部分完成及失败。preview 仅返回候选，不写公开内容。失败查 reason，配置变化导致取消后按新配置入队。每个任务独立，手动和调度生成的相同在途任务去重。worker 意外退出后，租约超时可重新领取。
7. 已有自动报价时，`status` 标示原报价有效期内 `fresh` 或已过期 `expired`，`refresh_status` 单独表示排队 `queued`、采集中 `running`、失败 `failed` 或本次查无价格 `missing`。新报价成功后替换旧价。无历史报价时，`status` 可以是未配置 `unconfigured`、待采 `awaiting_collection` 或任务状态。手动报价 `manual` 和主动清空 `cleared` 优先，切回 `auto` 才恢复展示自动结果。历史接口保留每次查询的原始凭据与采集时的 `fx_at_collection`。

常见错误包括 `401 {"detail":"admin_required"}`、`404 record_not_found`、`409 stale_version`、`409 no_enabled_target_or_rule`、`422 body_image_required`。分类迁移和媒体占用的 409 返回 `detail.code` 以及候选 targets 或引用 uses。表单校验看 detail 数组的 loc 和 msg，失败保留输入，不静默覆盖。`GET /health/live` 检查进程，`GET /health/ready` 检查库、迁移和默认图。外部模型、搜索与 worker 可用性需额外查看任务回执。

## 部署和恢复

目标 CentOS，4 核、16 GB、10 Mb。建议 PostgreSQL 16 或更新版本，业务角色拥有专用数据库和 schema 的迁移权限。按系统安装的实例名启动 PostgreSQL 并用 `pg_isready` 检查。Linux 使用独立 supply 用户，在 `/opt/agent-backend` 放置完整项目含 .pi、assets、migrations 和两份锁文件。不要复制本机 .runtime、.venv、node_modules 和密钥。用该用户执行 `uv sync --frozen --no-dev` 与 `(cd pi-runtime && npm ci --ignore-scripts)`，确保系统服务 PATH 内有 node。

提供 [API 服务](deploy/supply-api.service)、[worker 服务](deploy/supply-worker@.service)和 [Nginx 登录代理示例](deploy/console-nginx.conf.example)。`/etc/supply/api.env` 配置 `SUPPLY_DSN`、`SUPPLY_ENV`、`SUPPLY_ADMIN_ORIGINS` 和受信代理地址。`/etc/supply/worker.env` 只需原有数据库和模型配置。分别限制文件读取权限。数据库迁移与 worker 不加载 API 登录配置。

### 从旧认证切换

1. 备份数据库、API 版本、配置及网关。确认业务停写窗口并验证恢复演练结果。先在隔离库核对升级。
2. 安装备份好的新版本依赖，使用目标环境变量执行 `uv run --frozen python -m app.storage.db`，核对 `019_admin_access.sql` 已登记。交互式创建首个超级管理员。旧模拟账号和令牌不会自动转成真实管理员。
3. 先将新 API 绑定到私有监听地址，检查 `/health/ready`。停用旧认证包装进程和 `SUPPLY_MOCK_AUTH`，撤下固定管理令牌。切换代理，让会话与业务由同一 API 处理。保留 Cookie、Set-Cookie 和真实 Origin，去掉外部 Authorization。只在可信反向代理处覆盖客户端 IP。共享路径须删除原 `proxy_cookie_path` 改写。
4. 切换前核对 `nginx -t`，验证匿名管理请求为 401、登录为 204、账号查询及页面读取成功、退出后重放旧会话为 401。测试普通账号的权限不足为 403。再按原部署方式恢复业务。不要为验证认证额外启动采集任务。
5. 回退时先关闭管理写入口，保留现场和新数据。应用故障优先切到已验证的兼容版本，新增认证表可保留。旧版本只有固定令牌时继续关闭外部管理入口，禁止将旧模拟登录服务当作生产保护。确需数据库回退，在独立库恢复备份、核对新产生的业务数据并完成补录方案后切换连接。若恢复认证库，先撤销备份时仍有效的会话，再开放入口。不要直接删除原库或手改 migration 记录。

以下为部署主机上的服务维护命令，按需执行。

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
- `node --experimental-strip-types --test tests/web-tools.test.mjs` 覆盖 Pi 工具、原文回执、日期和图片提取。真实联网测试还会核对两端响应、来源网址、价格换算、发布时间、Markdown 配图和实际取图响应。测试数据只写入隔离 schema。
- 发布前需在目标环境验收模型、网络、额度、部署配置与备份恢复。外部站点若不公开当地单价，接口保留来源、调查状态与已有线索，不编造价格或发布日期。
