# 智能供应链平台 · 前端接口文档

**API 1.0.0**　·　2026-12-18　·　客户 H5 / 小程序 / 企微调用方　·　货主 Web 管理端

[页面与接口索引](#index)　·　[请求约定](#connect)　·　[页面联动](#flows)　·　[状态与异常](#errors)　·　[联调验收](#acceptance)　·　[下载 OpenAPI](../agent-backend/openapi.json)　·　[本地启动](../agent-backend/README.md)

本版覆盖 50 条路径上的 **65 个 HTTP 操作**。每个操作提供参数、示例请求、成功状态和返回结构，编号可在前后端沟通时直接引用。成功及错误样例来自本版 FastAPI 与独立 PostgreSQL 测试库。业务数据为演示值，查价回执和超时使用可重复的模拟输入。示例中的地址、日期、价格、UUID、版本号均应替换为联调环境的值。

<a id="connect"></a>

## 1　先接通一条请求

开发服务默认地址为 `http://127.0.0.1:8010`。Swagger 在 [本机 /docs](http://127.0.0.1:8010/docs)，机器契约在 [本机 /openapi.json](http://127.0.0.1:8010/openapi.json)。仓库中的两个原型仍展示样例数据，接入时将读写替换为这里的 API，不能依赖浏览器本地样例值。先请求 `GET /health/ready`，返回 `status=ready` 后再加载业务页面。

| 访问场景 | 接入方式 |
|---|---|
| 客户端 | `/v1/*`、`/media/{ident}`、`/assets/*` 匿名读取。企微机器人可调用同一套只读接口。真实群消息发送由外部项目负责 |
| 管理端 | 当前 FastAPI 1.0.0 的 `/admin/*` 仍使用 Bearer，后文令牌示例仅适用于直接调用现有 API。管理网页使用同源 Cookie，正式鉴权待后端按[登录对接说明](admin-auth.md)实现。开发使用 mock，禁止把长期令牌写入网页或 URL |
| 浏览器与真机 | 后端没有开放跨域中间件。开发可配置同源代理，生产用 HTTPS 网关。真机中的 127.0.0.1 指真机自身，需使用测试域名。转发业务路径及图片路径，注意后端 `/assets/` 与前端静态资源目录重名 |
| 资源 URL | 图片路径以 API 服务源为基准。若网关增加路径前缀，使用明确的图片基址映射 `/media/` 和 `/assets/`，包括渲染后 HTML 内的 img。内置图片由静态挂载提供，不额外计入 OpenAPI |
| 请求 | JSON 使用 UTF-8 与 `Content-Type: application/json`。multipart 表单的文件字段统一叫 `file`，交给浏览器生成 boundary。无请求体时省略 body。查询串用 URLSearchParams 编码中文，路径段逐段编码 |
| 响应 | 直接取 HTTP 响应体。成功返回对象、数组或图片字节，没有统一的 data 包装。错误读 detail。201 为已创建，202 为任务已受理 |
| 日期、数值 | 业务日按 Asia/Shanghai，优先使用商品列表的 day。时间戳按偏移量解析后显示北京时间。金额用十进制字符串传输并保留两位，汇率最多四位。库存用非负整数。未知值用 null，零值必须显示为 0 |
| 版本与保存 | 读取当前实体 version 后，在保存时传 expected_version。PATCH 只传可写字段，省略为保持原值，null 的语义按各接口说明。保存成功使用返回的新版本，409 时保留草稿并获取最新记录。取消和关闭不发保存请求 |
| 分页 | offset 从 0 开始，limit 为 1–200。商品、媒体默认 100，资讯、任务、参考价历史默认 50。有 total 时按总数翻页。仅有 items 或裸数组的分页接口以本页少于 limit 为结束条件 |

### 可以直接放入同源开发环境的调用示例

以下 `api` 用于 JSON 响应。管理网页首先调用 `GET /session` 检查登录状态，具体请求、退出和错误处理见[管理后台登录鉴权对接说明](admin-auth.md)。图片可直接绑定到 img。

```js
async function api(path, { method = 'GET', body, signal } = {}) {
  const form = body instanceof FormData
  const res = await fetch(path, {
    method, signal, credentials: 'same-origin',
    headers: {
      ...(path.startsWith('/admin/') || path === '/session' ? { 'X-Requested-With': 'SupplyConsole' } : {}),
      ...(body === undefined || form ? {} : { 'Content-Type': 'application/json' })
    },
    body: body === undefined || form ? body : JSON.stringify(body)
  })
  if (res.status === 204) return
  const data = await res.json().catch(() => ({ detail: 'invalid_response' }))
  if (!res.ok) {
    throw Object.assign(new Error('请求失败 ' + res.status), {
      status: res.status, detail: data.detail
    })
  }
  return data
}

const catalog = await api('/v1/products?' + new URLSearchParams({
  q: 'H100', stock: 'any', order: 'asc', limit: '20'
}))
const rows = catalog.items
const label = rows[0]?.platform_price_cny ?? '暂无平台报价'
```

<a id="flows"></a>

## 2　页面如何联动

### 2.1　商品、两仓和经营价格

| 客户看见 | 数据字段 | 货主保存动作 |
|---|---|---|
| 型号、系列、规格、简介、产品图 | sku、name、series、specs、intro、unit、image | POST /admin/products 或 PATCH /admin/products/{sku} |
| 国内和海外数量与地点 | domestic、overseas、domestic_location、overseas_location | 商品编辑或 PUT /admin/products/{sku}/daily-quote。CSV 只更新数量与底价 |
| 今日平台价 | platform_price_cny | POST /admin/products 新增时可选填，后续通过 PUT /admin/products/{sku}/platform-price 修改或撤销。缺价显示「暂无平台报价」 |
| 管理员专用的底价 | owner_floor_cny | 商品编辑、当日报价或导入。客户接口剔除此字段。底价和平台价按日独立维护，未配置自动加价 |
| 最低全球参考价 | global_reference_min_usd、reference_count、starting_at | 由后端按有效区域计算。0 个显示「暂无」，1 个显示金额，多于 1 个按 starting_at 显示「起」 |

行情初次并行加载系列和商品。变更查询条件后 offset 回零，取消过时请求。清空搜索只移除 q，移除单个条件只改该值，弹窗重置只重置库存和排序，确认后才请求。清除全部时移除所有过滤条件。按 sku 打开详情，管理端新增或改名后刷新同一份目录，价格页下拉不固定型号数量。保存影响库存或报价时，同步刷新行情列表及当前详情。

**CSV 导入** 支持本地文件、粘贴和样例。按已存在的型号显示名称精确匹配，区分大小写。每行四列，底价必填、非负且至多两位小数，空库存写成未知。以下第二行的海外仓为 0，第三行的海外仓为未知。

```csv
型号,今日底价,国内仓库存,海外仓库存
H100 SXM,114000.00,4,0
H200 SXM,110000.00,0,
```

1. 上传到 `/admin/quote-imports/file` 或把文本提交到 `/admin/quote-imports/preview`。切换成编辑后的文本时，使用新的预览结果。
2. 按 changes 数组的 line 和 name 定位型号。将 before（当前值）和 after（导入后）按今日底价（CNY）、国内仓库存、海外仓库存逐项对照。相同值标注「不变」，null 显示「暂无」，0 保留为 0。对客价保持不变。errors 是带行号的错误。存在任意坏行时禁止整批应用。
3. 只有 can_apply=true 且有 id 才允许确认。应用后按 count 提示成功数并刷新商品。网络中断可复用同一批次 ID。发生版本冲突或过期则必须重新预览。

### 2.2　汇率、全球参考价与抓取规则

切换型号只需重新读取该 SKU 参考价。汇率按日共用，规则按区域共用，手工价按 SKU 与区域维护。可并行加载商品页、今日汇率、规则和当前型号四区报价。首次读取业务日期时可先用商品列表的 day。

| 固定显示顺序 | region 编码 |
|---|---|
| 中国大陆 | CN_MAINLAND |
| 北美 | NORTH_AMERICA |
| 欧洲 | EUROPE |
| 亚太（不含中国大陆） | APAC_EX_CN |

| 从哪里读取 | 写到哪里 | 应取版本 |
|---|---|---|
| 汇率对象 version | PUT /admin/fx/{day} | 根字段 expected_version。无当日汇率时为 0 |
| 管理参考价每行 version | PATCH /admin/products/{sku}/references | changes[区域].expected_version。初始人工版本通常为 0 |
| 区域规则每行 version | PATCH /admin/market-rules | changes[区域].expected_version。各区独立，不能用参考价的人工版本替代 |

参考价响应的 fx_version、rule_version 用于说明当前口径。取价直接使用 reference_usd 和 reference_cny，原始挂牌留在 original_amount 与 original_currency。美元原价乘采用汇率得人民币，人民币原价按同一汇率反算美元。其他币种需有可追踪的交叉汇率。缺失采用汇率时，保留已知原币列，另一列可为 null。保存 7.1200 后 23900 USD 对应 170168.00 CNY，修改为 7.0000 后变成 167300.00 CNY，无需发起网络采集。

**同一弹窗可以分区提交不同动作**。下例仅说明 JSON 结构。修改前必须读各区当前版本。CN_MAINLAND 锁定金额，NORTH_AMERICA 清空，EUROPE 恢复自动，未提交的亚太保持不变。

```json
{
  "changes": {
    "CN_MAINLAND": { "expected_version": 0, "mode": "manual", "value": "23600.00" },
    "NORTH_AMERICA": { "expected_version": 1, "mode": "clear" },
    "EUROPE": { "expected_version": 2, "mode": "auto" }
  }
}
```

弹窗仅提交改动行。mode=manual 要有非负金额，mode=clear 和 auto 不附金额。显式清空会持续挡住自动价，直至恢复自动。恢复时若没有有效候选，价格仍为空。一次提交多区时，任一区版本冲突会使整批回滚。

| 状态字段 | 值 | 界面处理 |
|---|---|---|
| mode | auto / manual / clear | 自动、人工录入、人工清空 |
| status | unconfigured / awaiting_collection | 未配置或停用 / 已配置待采集 |
| status | queued / running | 排队 / 正在处理 |
| status | fresh / manual / cleared | 自动价有效 / 人工价有效 / 人工清空 |
| status | missing / expired / failed | 已查无可信报价 / 已过期 / 采集失败。不能以 0 代替缺价 |
| refresh_status | queued / running / failed / null | 代表另一次刷新进度。上次同版本有效值可能仍在，提示刷新失败时保留后端当前返回值 |
| conversion_status | ok / missing_fx / missing_cross_rate / null | 换算完成 / 缺当日汇率 / 缺其他币种的交叉汇率 / 暂无金额 |

修改规则只提交变化区域。空文本表示未配置。已启用且配置完整的规则会在常驻调度时处理启用目录，手动重采使用 `POST /admin/market-runs`。改版后旧任务不能覆盖新版。新的真实结果可能金额相同、发生变化或查无报价。后台可用 source_url、merchant、source_quoted_at、collected_at、evidence、failure 解释来源。原始报价日期和采集时间分别展示，报价日期可为空。

### 2.3　异步查价与资讯采编

- 两个入口分别是 `POST /admin/market-runs` 和 `POST /admin/news-runs`。点击后先禁用重复提交。服务快速返回 202，job_id 是首个任务，job_ids 才是本次所有任务。重复命中在途任务时可能返回相同 ID。
- 建议每隔 2–5 秒查 `GET /admin/runs/{ident}`，前一个请求结束后再安排下一次。有多个任务时限制并发。页面离开时停轮询，重新进入可从任务列表恢复。前端等待超时可提示稍后查看，不应自行把后端任务改判为失败。
- queued 等待 worker，running 处理中。done、failed、cancelled 为终态。done 时按下表判断结果。failed 可点重试并改用新 ID，cancelled 通常表示配置已变，重新读取配置再提交。长期 queued 时联系后端核查 worker。
- preview=true 仅运行预览，不发布该次结果。独立的定时任务仍可执行。正式任务完成后再刷新对应页面。不要将模型调用参数、内部证据或失败堆栈转发到客户界面。

| 任务 | 读哪些字段 | 完成后处理 |
|---|---|---|
| market | sku、target 区域、version 规则版本、result.status、result.quote、result.reason | quoted 为找到候选，missing 为查毕无价。客户最终金额以重新读取的 references 为准，仍受人工覆盖控制 |
| news | target 来源 ID、result.added、duplicates、article_ids | 合计正式成功任务的新增数，0 也可能是正常无新增。保留原分类、排序和位置，刷新文章列表及分类数量。预览响应查看 result.items |
| 失败或取消 | state、result.reason | agent_timeout 为超时，rate_limited 为限流，missing_model_configuration 为模型配置缺失，configuration_changed 表示配置已变化。不同任务分别显示，避免抹掉部分成功结果 |

### 2.4　资讯、标签、分类与图片

管理端「新增资讯」调用[接口 32](#api-32)，无需采集来源。手动稿默认来源为「本站」，发布时间使用北京时间，原创稿可省略链接。保存后默认下架，确认上架后客户可见。客户和管理端读取文章时，`url=null` 的来源按纯文本展示。

1. 列表默认最新优先。管理筛选的「全部」可传 all，待分类传 unclassified，实际文章的待分类值为 `category_id=null`。已停用分类可保留原归属，选择新分类仅显示启用项。分类预览与客户分类栏共用查询。
2. 获取稿件后用 original_markdown 回填存储原文，检查展示版 markdown 是否补了旧稿缺图。用 `## 摘要`、`## 正文` 组织同一份原文，摘要从同版派生。标题、主分类、标签和 Markdown 一次保存。正文要有文字和至少一张可用的已保存图片。
3. 标签提交时合并尚未按回车的文字。支持中英文逗号、顿号及换行，后端会清理前导井号、去重并保序。可逐项删除或用空数组清空。
4. 上下架需要单独确认，取消不调用写接口。任意保存后采用新版本，再发下一次操作。重复抓取不会覆盖已有标题、标签、正文、分类或上下架状态。
5. 列表先尝试 cover，详情先尝试 body_image。加载失败依次从 image_fallbacks 取未尝试过的 URL，用 Set 记录失败地址，全部失败时停止循环并保留 alt。详情 HTML 已包含正文配图，无需额外插入同一张图。
6. 分类删除有关联时，读取 409 的 detail.count 和 targets，选择启用的其他分类后携带 target_id 重发。迁移包含下架文章。停用或待分类下的上架文章仍出现在「全部」中。

### 2.5　企业看板和图片库

| section | 类型 | 回填和提交 |
|---|---|---|
| intro、overview | 企业简介、业务概况，分别为单文 | GET 板块直接返回对象。PUT 发送 markdown、expected_version |
| strengths | 企业优势，多条 | 支持 title、icon、sort、markdown。客户使用 cover 加已提取首图的 html，若仅渲染 markdown 须自行避免首图重复 |
| credentials | 荣誉资质，多条 | title、sort、markdown。资质总数使用 counts.credentials，点击按 id 加载详情 |
| exhibitions | 参展动态，多条 | title、markdown 以及必填的 date、type、place。type 为国内展会、海外展会、线上活动中的一种，place 可为平台名 |

- 五个板块都可以先导入本地文件或编辑原文，再用预览接口实时显示。实时预览应丢弃已过时的响应。保存时由服务端校验，原始 HTML 作为文字处理。不要把未校验的原始 Markdown 或图标字符串直接当 HTML 插入。
- 上传后将响应 markdown 插入当前编辑器光标位置，核对请求所属草稿，避免晚到的响应写入另一条记录。上传独立持久化。取消正文编辑不会撤销图片上传。同名文件以返回的 UUID 区分。
- 删除前 GET uses 显示已保存用途。DELETE 若有正在编辑的草稿，应附整个草稿正文，网关要保留 DELETE 请求体。409 的 uses 里，draft=true 表示未保存草稿。移除已存引用后须先保存该条内容，再尝试删除。删除企业条目不会删除图片。
- 使用媒体接口返回的路径或内置 `/assets/*.webp`，不要把本地磁盘路径、blob: 或 data: 写入正式内容。

```js
async function uploadImage(file) {
  const form = new FormData()
  form.append('file', file)
  const media = await api('/admin/media', { method: 'POST', body: form })
  return media.markdown
}
```

<a id="errors"></a>

## 3　错误处理

先检查 HTTP 状态，再分辨 `detail` 是字符串、对象还是数组。网关异常也可能返回非 JSON，建议统一做降级提示，避免把服务端原始错误或凭据展示给客户。下面列出最常见的操作分支，校验数组用 loc 定位出错字段。

| HTTP | 代码或字段 | 前端动作 |
|---|---|---|
| 401 | admin_required | 停止管理请求并重新登录。不得回退成客户权限写入 |
| 404 | record_not_found / unknown_or_inactive_product | 清理已失效详情或 SKU 选择，重新读取列表 |
| 409 | stale_version / preview_expired | 保留输入，刷新并比较最新版本，CSV 重新预览 |
| 409 | conflict | 检查型号或分类名称重复等数据库约束，不自动提交覆盖 |
| 409 | category_unavailable / migration_required / no_enabled_target | 更新可用分类。迁移时选目标，无目标先新增或启用 |
| 409 | media_in_use | 展示 detail.uses，区分已存记录和草稿 |
| 409 | no_enabled_target_or_rule / failed_run_required | 检查规则、来源和启用状态，只有失败任务允许重试 |
| 413 | image_too_large / file_too_large | 压缩图片或缩小 Markdown 文件 |
| 422 | 字段数组、line 和 expected，或业务错误字符串 | 校验必填、日期、精度、文件、CSV 表头和引用。正文缺图为 body_image_required，缺正文为 body_text_required |
| 503 | database_unavailable / migrate_first / missing_default_image | 暂停写操作并联系后端，恢复后再读取 |

### 3.1　六个实测错误响应

**401**　`GET /admin/products`

```json
{
  "detail": "admin_required"
}
```

**409**　`PATCH /admin/products/h100`

```json
{
  "detail": "stale_version"
}
```

**422**　`PUT /admin/fx/2026-12-17`

```json
{
  "detail": [
    {
      "type": "greater_than",
      "loc": [
        "body",
        "rate"
      ],
      "msg": "Input should be greater than 0",
      "input": "-1",
      "ctx": {
        "gt": 0
      }
    }
  ]
}
```

**404**　`GET /v1/news/1`

```json
{
  "detail": "record_not_found"
}
```

**409**　`DELETE /admin/news-categories/1fc885cd0a804f9180d11fee86d2df75?expected_version=2`

```json
{
  "detail": {
    "code": "migration_required",
    "count": 1,
    "targets": [
      {
        "id": "compute",
        "name": "算力趋势"
      },
      {
        "id": "nvidia",
        "name": "英伟达动态"
      },
      {
        "id": "customs",
        "name": "海关政策"
      },
      {
        "id": "trade",
        "name": "中美贸易"
      }
    ]
  }
}
```

**409**　`DELETE /admin/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50`

```json
{
  "detail": {
    "code": "media_in_use",
    "uses": [
      {
        "owner": "intro",
        "owner_id": "1",
        "title": "企业简介"
      },
      {
        "owner": "overview",
        "title": "业务概况",
        "draft": true
      }
    ]
  }
}
```

<a id="acceptance"></a>

## 4　双端联调验收

建议使用独立测试库。以下金额和库存仅作验收示例。页内筛选、弹窗取消、编辑器光标、图片加载失败、状态提示和返回滚动位置由前端处理。

| 步骤 | 管理端动作 | 客户端或管理端应看到 |
|---|---|---|
| 1 | 新建第 11 个型号，库存一仓填 0、一仓留空 | 目录与参考价下拉同时出现，0 与未知区分，初始四区无价 |
| 2 | 写底价、库存、地点，再单独录入平台报价 | 客户仅见平台价与库存地点。再改底价，平台价不变 |
| 3 | CSV 混入未知型号，修复后确认两次 | 有坏行时禁止整批应用。同批重复确认只生效一次 |
| 4 | 录三地 23600、23900、24400 USD，第四地空。汇率从 7.1200 改 7.0000 | 列表显示最低 23600 起，北美从 170168.00 变为 167300.00，原价、库存不变 |
| 5 | 配置北美规则，预览单型号，再正式采集 | 两次都能查任务。预览不写当前价格。正式任务尊重手工覆盖。切回自动后以四区接口为准 |
| 6 | 抓取资讯、编辑、下架并重抓 | 人工文稿保留，不重复新增或复活。下架详情直链 404。分类预览和客户一致 |
| 7 | 删除关联分类并迁移到启用分类 | 显示迁移数，原有上下架状态不变，关联数与文章筛选一致 |
| 8 | 企业优势写入两图，上传图同时供简介和草稿复用 | 首图只显示一次。任一已保存引用或提交草稿仍在时拒绝删除 |
| 9 | 去掉管理认证，重开客户页面和五个占位服务 | 管理请求 401，客户可读取公开资料，五个入口只显示提示 |

**补充验收**　在新增型号时一次提交今日底价、对客价和库存，核对只发起一次写入，客户看不到底价。手动新增一篇无外链图文，保存后客户直链返回 404，上架后可以阅读。再对带链接的稿件验证断网重试和重复链接保护。

<a id="index"></a>

## 5　接口索引

客户业务 11 项、管理操作 51 项、公共媒体 1 项、健康检查 2 项。点击操作名称查看参数与实际响应。路径中的 `{ident}` 按资源使用返回的 id，批次、媒体、任务用 UUID，资讯与企业条目用整数，分类与来源用字符串。

**客户 · 行情**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 01 | [商品系列](#api-01) | `GET /v1/series` | 200 |
| 02 | [行情列表与筛选](#api-02) | `GET /v1/products` | 200 |
| 03 | [型号详情](#api-03) | `GET /v1/products/{sku}` | 200 |
| 04 | [单型号区域参考价](#api-04) | `GET /v1/products/{sku}/references` | 200 |

**客户 · 资讯**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 05 | [分类栏](#api-05) | `GET /v1/news/categories` | 200 |
| 06 | [已上架资讯](#api-06) | `GET /v1/news` | 200 |
| 07 | [资讯详情](#api-07) | `GET /v1/news/{ident}` | 200 |

**客户 · 企业与服务**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 08 | [企业看板](#api-08) | `GET /v1/company` | 200 |
| 09 | [参展筛选](#api-09) | `GET /v1/company/exhibitions` | 200 |
| 10 | [企业条目详情](#api-10) | `GET /v1/company/{section}/{ident}` | 200 |
| 11 | [我的服务占位](#api-11) | `GET /v1/services` | 200 |

**货主 · 商品及报价**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 12 | [商品管理与型号选择](#api-12) | `GET /admin/products` | 200 |
| 13 | [新增型号](#api-13) | `POST /admin/products` | 201 |
| 14 | [商品编辑回填](#api-14) | `GET /admin/products/{sku}` | 200 |
| 15 | [编辑商品与库存](#api-15) | `PATCH /admin/products/{sku}` | 200 |
| 16 | [今日底价与两仓库存](#api-16) | `PUT /admin/products/{sku}/daily-quote` | 200 |
| 17 | [受控录入客户报价](#api-17) | `PUT /admin/products/{sku}/platform-price` | 200 |

**货主 · CSV 批量导入**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 18 | [获取导入样例](#api-18) | `GET /admin/quote-imports/sample` | 200 |
| 19 | [粘贴预览](#api-19) | `POST /admin/quote-imports/preview` | 200 |
| 20 | [本地 CSV 预览](#api-20) | `POST /admin/quote-imports/file` | 200 |
| 21 | [确认批量导入](#api-21) | `POST /admin/quote-imports/{ident}/apply` | 200 |

**货主 · 汇率与区域参考价**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 22 | [汇率回填](#api-22) | `GET /admin/fx/{day}` | 200 |
| 23 | [锁定并采用当天汇率](#api-23) | `PUT /admin/fx/{day}` | 200 |
| 24 | [汇率记录](#api-24) | `GET /admin/fx/{day}/history` | 200 |
| 25 | [其他原币兑美元汇率](#api-25) | `PUT /admin/fx/{day}/cross/{currency}` | 200 |
| 26 | [管理端四区明细](#api-26) | `GET /admin/products/{sku}/references` | 200 |
| 27 | [录入、清空或恢复自动](#api-27) | `PATCH /admin/products/{sku}/references` | 200 |
| 28 | [单区域自动采集历史](#api-28) | `GET /admin/products/{sku}/references/{region}/history` | 200 |
| 29 | [区域抓取规则回填](#api-29) | `GET /admin/market-rules` | 200 |
| 30 | [批量修改区域规则](#api-30) | `PATCH /admin/market-rules` | 200 |

**货主 · 资讯管理**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 31 | [已抓取资讯列表](#api-31) | `GET /admin/news` | 200 |
| 32 | [手动新增与单篇资讯导入](#api-32) | `POST /admin/news` | 200 |
| 33 | [查看与编辑回填](#api-33) | `GET /admin/news/{ident}` | 200 |
| 34 | [编辑资讯](#api-34) | `PATCH /admin/news/{ident}` | 200 |
| 35 | [上架与下架](#api-35) | `PUT /admin/news/{ident}/visibility` | 200 |

**货主 · 分类和资讯来源**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 36 | [分类管理](#api-36) | `GET /admin/news-categories` | 200 |
| 37 | [新增分类](#api-37) | `POST /admin/news-categories` | 201 |
| 38 | [修改、排序与启停](#api-38) | `PATCH /admin/news-categories/{ident}` | 200 |
| 39 | [删除和迁移分类](#api-39) | `DELETE /admin/news-categories/{ident}` | 200 |
| 40 | [预览客户分类栏](#api-40) | `GET /admin/news-categories/preview` | 200 |
| 41 | [查看采集来源](#api-41) | `GET /admin/news-sources` | 200 |
| 42 | [新增来源](#api-42) | `POST /admin/news-sources` | 201 |
| 43 | [编辑或停用来源](#api-43) | `PATCH /admin/news-sources/{ident}` | 200 |
| 44 | [删除来源](#api-44) | `DELETE /admin/news-sources/{ident}` | 200 |

**货主 · 采集与任务**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 45 | [触发查价](#api-45) | `POST /admin/market-runs` | 202 |
| 46 | [抓取资讯](#api-46) | `POST /admin/news-runs` | 202 |
| 47 | [任务列表](#api-47) | `GET /admin/runs` | 200 |
| 48 | [查询单任务](#api-48) | `GET /admin/runs/{ident}` | 200 |
| 49 | [重试失败任务](#api-49) | `POST /admin/runs/{ident}/retry` | 202 |

**货主 · 企业看板**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 50 | [看板汇总](#api-50) | `GET /admin/company` | 200 |
| 51 | [读取板块](#api-51) | `GET /admin/company/{section}` | 200 |
| 52 | [保存简介或业务概况](#api-52) | `PUT /admin/company/{section}` | 200 |
| 53 | [新增多条板块条目](#api-53) | `POST /admin/company/{section}/items` | 201 |
| 54 | [条目详情](#api-54) | `GET /admin/company/{section}/items/{ident}` | 200 |
| 55 | [修改条目](#api-55) | `PATCH /admin/company/{section}/items/{ident}` | 200 |
| 56 | [删除条目](#api-56) | `DELETE /admin/company/{section}/items/{ident}` | 200 |

**共享 · Markdown 与媒体**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 57 | [导入本地 Markdown](#api-57) | `POST /admin/markdown/import` | 200 |
| 58 | [预览 Markdown](#api-58) | `POST /admin/markdown/preview` | 200 |
| 59 | [共享上传图片库](#api-59) | `GET /admin/media` | 200 |
| 60 | [上传图片](#api-60) | `POST /admin/media` | 201 |
| 61 | [查询已存占用](#api-61) | `GET /admin/media/{ident}/uses` | 200 |
| 62 | [删除上传图片](#api-62) | `DELETE /admin/media/{ident}` | 200 |
| 63 | [下载已存媒体](#api-63) | `GET /media/{ident}` | 200 |

**运维 · 联通检查**

| 编号 | 操作 | 方法与路径 | 成功 |
|---|---|---|---|
| 64 | [进程存活](#api-64) | `GET /health/live` | 200 |
| 65 | [数据库与迁移就绪](#api-65) | `GET /health/ready` | 200 |

## 6　完整请求和响应

本文的 HTTP 请求行省略主机与通用请求头。管理请求都需 Bearer，由网关或本地联调工具发送。示例中的不同资源来自同一测试流程的不同时点。直接重放写请求前，先取当前 ID、业务日和版本。字段表中「选填」可省略，只有明确支持清空的字段才发送 null。枚举和长度取自服务生成的 OpenAPI。请求体严格校验多余字段，请勿把 GET 返回对象直接用作 PATCH 请求体。响应字段的可空性、格式和嵌套类型详见 [OpenAPI 契约](../agent-backend/openapi.json)。

## 客户 · 行情

<a id="api-01"></a>

### 01　商品系列

`GET /v1/series`　公开读取

按首次出现顺序给出启用商品系列及数量。客户端在最前面加「全部」，选择它时移除 series 参数。

无路径参数、查询参数或请求体。

```http
GET /v1/series HTTP/1.1
```

**成功响应**　`200`　`Items<Series>`　items

```json
{
  "items": [
    {
      "series": "Hopper",
      "count": 5
    },
    {
      "series": "Blackwell",
      "count": 1
    },
    {
      "series": "Ada Lovelace",
      "count": 3
    },
    {
      "series": "Ampere",
      "count": 2
    }
  ]
}
```

[返回索引](#index)

<a id="api-02"></a>

### 02　行情列表与筛选

`GET /v1/products`　公开读取

q 去首尾空白，空白切成多词，忽略大小写，需全部命中 NVIDIA、型号或系列。series 精确匹配。库存 any 表示两仓任一大于 0。排序依据平台报价，缺价置尾，平价保留目录顺序。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 查询 | `q` | string | 选填 | 搜索词，默认 `""` |
| 查询 | `series` | string | 选填 | 商品系列 |
| 查询 | `stock` | all / any / domestic / overseas | 选填 | 库存过滤，默认 `"all"` |
| 查询 | `order` | default / asc / desc | 选填 | 排序方向，默认 `"default"` |
| 查询 | `offset` | integer | 选填 | 跳过记录数，默认 `0`，≥ 0 |
| 查询 | `limit` | integer | 选填 | 每页条数，默认 `100`，1–200 |

```http
GET /v1/products?q=NVIDIA%20H100&series=Hopper&stock=domestic&order=asc&offset=0&limit=10 HTTP/1.1
```

**成功响应**　`200`　`Catalog`　items、total、day、updated_at、fx

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "sku": "h100",
      "name": "H100 SXM",
      "series": "Hopper",
      "intro": "SXM 加速模块示例",
      "unit": "台",
      "specs": {
        "显存": "80 GB"
      },
      "image": "/assets/h100.webp",
      "active": true,
      "domestic": 4,
      "overseas": 0,
      "domestic_location": "深圳",
      "overseas_location": "法兰克福",
      "version": 4,
      "updated": "2026-12-17T11:30:07.125592+08:00",
      "platform_price_cny": "130000.00",
      "global_reference_min_usd": "23600.00",
      "reference_count": 3,
      "starting_at": true
    }
  ],
  "total": 1,
  "day": "2026-12-17",
  "updated_at": "2026-12-17T11:30:08.631326+08:00",
  "fx": {
    "day": "2026-12-17",
    "rate": "7.1200",
    "version": 1,
    "adopted": "2026-12-17T11:30:07.770721+08:00"
  }
}
```

</details>

[返回索引](#index)

<a id="api-03"></a>

### 03　型号详情

`GET /v1/products/{sku}`　公开读取

按稳定 SKU 读取，详情带 fx 和四区 references。停用或不存在返回 404。图片放大沿用 image，返回列表时前端恢复筛选、焦点和位置。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |

```http
GET /v1/products/h100 HTTP/1.1
```

**成功响应**　`200`　`Detail`

<details>
<summary>展开完整响应</summary>

```json
{
  "sku": "h100",
  "name": "H100 SXM",
  "series": "Hopper",
  "intro": "SXM 加速模块示例",
  "unit": "台",
  "specs": {
    "显存": "80 GB"
  },
  "image": "/assets/h100.webp",
  "active": true,
  "domestic": 4,
  "overseas": 0,
  "domestic_location": "深圳",
  "overseas_location": "法兰克福",
  "version": 4,
  "updated": "2026-12-17T11:30:07.125592+08:00",
  "platform_price_cny": "130000.00",
  "global_reference_min_usd": "23600.00",
  "reference_count": 3,
  "starting_at": true,
  "references": [
    {
      "sku": "h100",
      "region": "CN_MAINLAND",
      "label": "中国大陆",
      "mode": "manual",
      "status": "manual",
      "reference_usd": "23600.00",
      "reference_cny": "168032.00",
      "original_amount": "23600.00",
      "original_currency": "USD",
      "cross_rate": null,
      "conversion_status": "ok",
      "adopted_rate": "7.1200",
      "fx_version": 1,
      "rule_version": 1,
      "merchant": null,
      "source_url": null,
      "source_quoted_at": null,
      "collected_at": null,
      "refresh_status": null
    },
    {
      "sku": "h100",
      "region": "NORTH_AMERICA",
      "label": "北美",
      "mode": "auto",
      "status": "fresh",
      "reference_usd": "23900.00",
      "reference_cny": "170168.00",
      "original_amount": "23900.00",
      "original_currency": "USD",
      "cross_rate": null,
      "conversion_status": "ok",
      "adopted_rate": "7.1200",
      "fx_version": 1,
      "rule_version": 2,
      "merchant": "示例商家",
      "source_url": "https://example.com/products/h100",
      "source_quoted_at": null,
      "collected_at": "2026-12-17T11:30:08.631326+08:00",
      "refresh_status": null
    },
    {
      "sku": "h100",
      "region": "EUROPE",
      "label": "欧洲",
      "mode": "manual",
      "status": "manual",
      "reference_usd": "24400.00",
      "reference_cny": "173728.00",
      "original_amount": "24400.00",
      "original_currency": "USD",
      "cross_rate": null,
      "conversion_status": "ok",
      "adopted_rate": "7.1200",
      "fx_version": 1,
      "rule_version": 1,
      "merchant": null,
      "source_url": null,
      "source_quoted_at": null,
      "collected_at": null,
      "refresh_status": null
    },
    {
      "sku": "h100",
      "region": "APAC_EX_CN",
      "label": "亚太（不含中国大陆）",
      "mode": "auto",
      "status": "unconfigured",
      "reference_usd": null,
      "reference_cny": null,
      "original_amount": null,
      "original_currency": null,
      "cross_rate": null,
      "conversion_status": null,
      "adopted_rate": "7.1200",
      "fx_version": 1,
      "rule_version": 1,
      "merchant": null,
      "source_url": null,
      "source_quoted_at": null,
      "collected_at": null,
      "refresh_status": null
    }
  ],
  "fx": {
    "day": "2026-12-17",
    "rate": "7.1200",
    "version": 1,
    "adopted": "2026-12-17T11:30:07.770721+08:00"
  }
}
```

</details>

[返回索引](#index)

<a id="api-04"></a>

### 04　单型号区域参考价

`GET /v1/products/{sku}/references`　公开读取

无 region 时按固定顺序返回四行。指定 region 仍返回数组。缺价时保留该区及状态。列表与详情均不会触发联网。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |
| 查询 | `region` | CN_MAINLAND / NORTH_AMERICA / EUROPE / APAC_EX_CN | 选填 | 区域编码 |

```http
GET /v1/products/h100/references?region=NORTH_AMERICA HTTP/1.1
```

**成功响应**　`200`　`Reference[]`

<details>
<summary>展开完整响应</summary>

```json
[
  {
    "sku": "h100",
    "region": "NORTH_AMERICA",
    "label": "北美",
    "mode": "auto",
    "status": "fresh",
    "reference_usd": "23900.00",
    "reference_cny": "170168.00",
    "original_amount": "23900.00",
    "original_currency": "USD",
    "cross_rate": null,
    "conversion_status": "ok",
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 2,
    "merchant": "示例商家",
    "source_url": "https://example.com/products/h100",
    "source_quoted_at": null,
    "collected_at": "2026-12-17T11:30:08.631326+08:00",
    "refresh_status": null
  }
]
```

</details>

[返回索引](#index)

## 客户 · 资讯

<a id="api-05"></a>

### 05　分类栏

`GET /v1/news/categories`　公开读取

服务端已提供固定的 all，其余为启用且有上架文章的分类。不要再次添加「全部」。

无路径参数、查询参数或请求体。

```http
GET /v1/news/categories HTTP/1.1
```

**成功响应**　`200`　`Items<CategoryName>`　items

```json
{
  "items": [
    {
      "id": "all",
      "name": "全部"
    },
    {
      "id": "1fc885cd0a804f9180d11fee86d2df75",
      "name": "数据中心"
    }
  ]
}
```

[返回索引](#index)

<a id="api-06"></a>

### 06　已上架资讯

`GET /v1/news`　公开读取

按发布时间倒序、空时间在末尾。未筛选和 all 都含待分类、归属已停用分类的上架稿。按指定已停用分类筛选时不返回该分类的稿件。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 查询 | `category_id` | string | 选填 | 主分类 ID |
| 查询 | `offset` | integer | 选填 | 跳过记录数，默认 `0`，≥ 0 |
| 查询 | `limit` | integer | 选填 | 每页条数，默认 `50`，1–200 |

```http
GET /v1/news?category_id=all&offset=0&limit=20 HTTP/1.1
```

**成功响应**　`200`　`Page<Summary>`　items、total

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "id": 1,
      "title": "示例园区扩容计划",
      "category_id": "1fc885cd0a804f9180d11fee86d2df75",
      "category_name": "数据中心",
      "tags": [
        "算力",
        "机房"
      ],
      "source_name": "示例发布方",
      "url": "https://example.com/article/17",
      "published_at": "2026-12-17T09:30:00+08:00",
      "alt": "数据中心现场",
      "summary": "示例园区公布扩容计划。",
      "cover": "/assets/inspection.webp",
      "body_image": "/assets/rack.webp",
      "image_fallbacks": [
        "/assets/inspection.webp",
        "/assets/rack.webp"
      ]
    }
  ],
  "total": 1
}
```

</details>

[返回索引](#index)

<a id="api-07"></a>

### 07　资讯详情

`GET /v1/news/{ident}`　公开读取

列表使用 cover，正文主图使用 body_image。完整内容使用 html 或安全渲染 markdown。下架或不存在按 404 处理，清除前端旧缓存。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | integer | 必填 | 资讯 ID |

```http
GET /v1/news/1 HTTP/1.1
```

**成功响应**　`200`　`Article`

<details>
<summary>展开完整响应</summary>

```json
{
  "id": 1,
  "title": "示例园区扩容计划",
  "category_id": "1fc885cd0a804f9180d11fee86d2df75",
  "category_name": "数据中心",
  "tags": [
    "算力",
    "机房"
  ],
  "source_name": "示例发布方",
  "url": "https://example.com/article/17",
  "published_at": "2026-12-17T09:30:00+08:00",
  "alt": "数据中心现场",
  "summary": "示例园区公布扩容计划。",
  "cover": "/assets/inspection.webp",
  "body_image": "/assets/rack.webp",
  "image_fallbacks": [
    "/assets/inspection.webp",
    "/assets/rack.webp"
  ],
  "markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。",
  "html": "<h2>摘要</h2>\n<p>示例园区公布扩容计划。</p>\n<h2>正文</h2>\n<p><img src=\"/assets/rack.webp\" alt=\"机架\" /></p>\n<p>供联调使用的示例内容。</p>\n"
}
```

</details>

[返回索引](#index)

## 客户 · 企业与服务

<a id="api-08"></a>

### 08　企业看板

`GET /v1/company`　公开读取

依次渲染 intro、strengths、credentials、exhibitions、overview。单文可为空文本，多条为空数组。企业优势首图在 cover，html 已移除该首图。

无路径参数、查询参数或请求体。

```http
GET /v1/company HTTP/1.1
```

**成功响应**　`200`　`Board`　intro、strengths、credentials、exhibitions、overview、counts

<details>
<summary>展开完整响应</summary>

```json
{
  "intro": {
    "html": "<h2>企业简介</h2>\n<p>示例企业简介。</p>\n<p><img src=\"/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50\" alt=\"图片\" /></p>\n",
    "images": [
      "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50"
    ],
    "markdown": "## 企业简介\n\n示例企业简介。\n\n![图片](/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50)",
    "id": 1,
    "section": "intro",
    "title": "企业简介",
    "icon": null,
    "cover": "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
    "sort": 0,
    "version": 2,
    "date": null,
    "type": null,
    "place": null
  },
  "strengths": [
    {
      "html": "<p></p>\n<p>仓储服务示例。</p>\n",
      "images": [
        "/assets/warehouse.webp"
      ],
      "markdown": "![仓库](/assets/warehouse.webp)\n\n仓储服务示例。",
      "id": 3,
      "section": "strengths",
      "title": "配套服务",
      "icon": null,
      "cover": "/assets/warehouse.webp",
      "sort": 1,
      "version": 1,
      "date": null,
      "type": null,
      "place": null
    }
  ],
  "credentials": [
    {
      "html": "<p>示例资质说明。</p>\n",
      "images": [],
      "markdown": "示例资质说明。",
      "id": 4,
      "section": "credentials",
      "title": "示例资质",
      "icon": null,
      "cover": null,
      "sort": 1,
      "version": 1,
      "date": null,
      "type": null,
      "place": null
    }
  ],
  "exhibitions": [
    {
      "html": "<p>活动内容示例。</p>\n",
      "images": [],
      "markdown": "活动内容示例。",
      "id": 5,
      "section": "exhibitions",
      "title": "算力交流会示例",
      "icon": null,
      "cover": null,
      "sort": 0,
      "version": 2,
      "date": "2026-12-17",
      "type": "国内展会",
      "place": "深圳 · 一号馆"
    }
  ],
  "overview": {
    "html": "<p>企业业务概况示例。</p>\n",
    "images": [],
    "markdown": "企业业务概况示例。",
    "id": 2,
    "section": "overview",
    "title": "业务概况",
    "icon": null,
    "cover": null,
    "sort": 0,
    "version": 2,
    "date": null,
    "type": null,
    "place": null
  },
  "counts": {
    "strengths": 1,
    "credentials": 1,
    "exhibitions": 1
  }
}
```

</details>

[返回索引](#index)

<a id="api-09"></a>

### 09　参展筛选

`GET /v1/company/exhibitions`　公开读取

全部活动省略 type。其他选项提交枚举原文。按日期倒序，空列表显示「暂无参展动态」。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 查询 | `type` | 国内展会 / 海外展会 / 线上活动 | 选填 | 活动类型 |

```http
GET /v1/company/exhibitions?type=%E5%9B%BD%E5%86%85%E5%B1%95%E4%BC%9A HTTP/1.1
```

**成功响应**　`200`　`Items<Section>`　items

```json
{
  "items": [
    {
      "html": "<p>活动内容示例。</p>\n",
      "images": [],
      "markdown": "活动内容示例。",
      "id": 5,
      "section": "exhibitions",
      "title": "算力交流会示例",
      "icon": null,
      "cover": null,
      "sort": 0,
      "version": 2,
      "date": "2026-12-17",
      "type": "国内展会",
      "place": "深圳 · 一号馆"
    }
  ]
}
```

[返回索引](#index)

<a id="api-10"></a>

### 10　企业条目详情

`GET /v1/company/{section}/{ident}`　公开读取

使用列表返回的 section 和整数 id。支持优势、资质、参展。简介与业务概况直接读取看板。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `section` | credentials / strengths / exhibitions | 必填 | 企业板块或当前草稿所属板块 |
| 路径 | `ident` | integer | 必填 | 企业条目 ID |

```http
GET /v1/company/exhibitions/5 HTTP/1.1
```

**成功响应**　`200`　`Section`　html、images、markdown、id、section、title、icon、cover、sort、version、date、type、place

```json
{
  "html": "<p>活动内容示例。</p>\n",
  "images": [],
  "markdown": "活动内容示例。",
  "id": 5,
  "section": "exhibitions",
  "title": "算力交流会示例",
  "icon": null,
  "cover": null,
  "sort": 0,
  "version": 2,
  "date": "2026-12-17",
  "type": "国内展会",
  "place": "深圳 · 一号馆"
}
```

[返回索引](#index)

<a id="api-11"></a>

### 11　我的服务占位

`GET /v1/services`　公开读取

根据 items 展示支付结算、开发票、物流、客服和售后。enabled 为 false 时只显示 message，无订单、工单或外部消息请求。

无路径参数、查询参数或请求体。

```http
GET /v1/services HTTP/1.1
```

**成功响应**　`200`　`Items<Service>`　items

```json
{
  "items": [
    {
      "name": "支付结算",
      "enabled": false,
      "message": "支付结算功能暂未开放"
    },
    {
      "name": "开发票",
      "enabled": false,
      "message": "开发票功能暂未开放"
    },
    {
      "name": "物流",
      "enabled": false,
      "message": "物流功能暂未开放"
    },
    {
      "name": "客服",
      "enabled": false,
      "message": "客服功能暂未开放"
    },
    {
      "name": "售后",
      "enabled": false,
      "message": "售后功能暂未开放"
    }
  ]
}
```

[返回索引](#index)

## 货主 · 商品及报价

<a id="api-12"></a>

### 12　商品管理与型号选择

`GET /admin/products`　管理鉴权

按 name 和 series 的组合文本做不区分大小写的子串搜索，支持分页。管理列表包含停用项。参考价选择器按 series 分组，完整加载各页后按 active 过滤，使用 sku 作为值。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 查询 | `q` | string | 选填 | 搜索词，默认 `""` |
| 查询 | `offset` | integer | 选填 | 跳过记录数，默认 `0`，≥ 0 |
| 查询 | `limit` | integer | 选填 | 每页条数，默认 `100`，1–200 |

```http
GET /admin/products?q=H100&offset=0&limit=1 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Inventory`　items、total、day

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "sku": "h100",
      "name": "H100 SXM",
      "series": "Hopper",
      "intro": "SXM 加速模块示例",
      "unit": "台",
      "specs": {
        "显存": "80 GB"
      },
      "image": "/assets/h100.webp",
      "active": true,
      "domestic": 4,
      "overseas": 0,
      "domestic_location": "深圳",
      "overseas_location": "法兰克福",
      "version": 4,
      "updated": "2026-12-17T11:30:07.125592+08:00",
      "platform_price_cny": "130000.00",
      "owner_floor_cny": "114000.00"
    }
  ],
  "total": 3,
  "day": "2026-12-17"
}
```

</details>

[返回索引](#index)

<a id="api-13"></a>

### 13　新增型号

`POST /admin/products`　管理鉴权

name 和 series 去两端空白后必填，型号名禁止英文逗号，忽略大小写查重。sku 可省略自动生成，自定义仅字母、数字、下划线和短横线，最长 80。新建后用返回的 sku 定位。

新增表单固定传 `active=true`。可随型号一次提交今日底价、对客价和两仓库存，任一字段校验失败都不会创建型号。两种价格独立选填，均以人民币计价。已有型号通过[接口 17](#api-17)单独调整或撤销对客价。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `sku` | string | 选填 | 稳定商品编码，`^[A-Za-z0-9_-]{1,80}$` |
| JSON | `name` | string | 必填 | 对应资源的显示名称，1–300 字符 |
| JSON | `series` | string | 必填 | 商品系列，1–300 字符 |
| JSON | `intro` | string | 选填 | 商品简介，默认 `""` |
| JSON | `unit` | string | 选填 | 销售单位，默认 `"台"`，1–300 字符 |
| JSON | `specs` | object | 选填 | 键和值均为文本 |
| JSON | `image` | string | 选填 | 已保存的商品图片路径 |
| JSON | `active` | boolean | 选填 | 是否启用该商品，默认 `true` |
| JSON | `owner_floor_cny` | number 或 string | 选填 | 人民币底价，非负，至多两位小数，≥ 0 |
| JSON | `platform_price_cny` | number 或 string | 选填 | 当日人民币对客价，非负，至多两位小数。省略或传 null 时暂无平台报价 |
| JSON | `domestic` | integer | 选填 | 国内仓数量，0–2147483647 |
| JSON | `overseas` | integer | 选填 | 海外仓数量，0–2147483647 |
| JSON | `domestic_location` | string | 选填 | 国内仓地点，1–300 字符 |
| JSON | `overseas_location` | string | 选填 | 海外仓地点，1–300 字符 |

```http
POST /admin/products HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "name": "H100 SXM 示例款",
  "series": "Hopper",
  "unit": "台",
  "active": true,
  "owner_floor_cny": "83000.00",
  "platform_price_cny": "98900.05",
  "specs": {
    "显存": "80 GB"
  },
  "domestic": 0,
  "overseas": null
}
```

**成功响应**　`201`　`OwnerProduct`

```json
{
  "sku": "27c42d4036b64fb29f27f4a107aed419",
  "name": "H100 SXM 示例款",
  "series": "Hopper",
  "intro": "",
  "unit": "台",
  "specs": {
    "显存": "80 GB"
  },
  "image": null,
  "active": true,
  "domestic": 0,
  "overseas": null,
  "domestic_location": null,
  "overseas_location": null,
  "version": 1,
  "updated": "2026-12-17T11:30:06.811838+08:00",
  "platform_price_cny": "98900.05",
  "owner_floor_cny": "83000.00"
}
```

[返回索引](#index)

<a id="api-14"></a>

### 14　商品编辑回填

`GET /admin/products/{sku}`　管理鉴权

取最新字段及 version。库存、地点、规格和报价来自同一商品。今日底价和对客价独立。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |

```http
GET /admin/products/h100 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`OwnerProduct`

```json
{
  "sku": "h100",
  "name": "H100 SXM",
  "series": "Hopper",
  "intro": "用于数据中心 AI 训练与高性能计算的 SXM 加速模块。",
  "unit": "台",
  "specs": {},
  "image": "/assets/h100.webp",
  "active": true,
  "domestic": null,
  "overseas": null,
  "domestic_location": null,
  "overseas_location": null,
  "version": 1,
  "updated": "2026-12-17T11:30:06.441848+08:00",
  "platform_price_cny": null,
  "owner_floor_cny": null
}
```

[返回索引](#index)

<a id="api-15"></a>

### 15　编辑商品与库存

`PATCH /admin/products/{sku}`　管理鉴权

提交 expected_version 和变动字段，支持同时保存元数据、今日底价及库存。不可更改 sku。已录入底价禁止清空，库存可用 null 表示未知，停用传 active=false。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `owner_floor_cny` | number 或 string | 选填 | 人民币底价，非负，至多两位小数，≥ 0 |
| JSON | `domestic` | integer | 选填 | 国内仓数量，0–2147483647 |
| JSON | `overseas` | integer | 选填 | 海外仓数量，0–2147483647 |
| JSON | `domestic_location` | string | 选填 | 国内仓地点，1–300 字符 |
| JSON | `overseas_location` | string | 选填 | 海外仓地点，1–300 字符 |
| JSON | `name` | string | 选填 | 对应资源的显示名称，1–300 字符 |
| JSON | `series` | string | 选填 | 商品系列，1–300 字符 |
| JSON | `intro` | string | 选填 | 商品简介 |
| JSON | `unit` | string | 选填 | 销售单位，1–300 字符 |
| JSON | `specs` | object | 选填 | 键和值均为文本 |
| JSON | `image` | string | 选填 | 已保存的商品图片路径 |
| JSON | `active` | boolean | 选填 | 是否启用该商品 |

```http
PATCH /admin/products/h100 HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 1,
  "intro": "SXM 加速模块示例",
  "specs": {
    "显存": "80 GB"
  }
}
```

**成功响应**　`200`　`OwnerProduct`

```json
{
  "sku": "h100",
  "name": "H100 SXM",
  "series": "Hopper",
  "intro": "SXM 加速模块示例",
  "unit": "台",
  "specs": {
    "显存": "80 GB"
  },
  "image": "/assets/h100.webp",
  "active": true,
  "domestic": null,
  "overseas": null,
  "domestic_location": null,
  "overseas_location": null,
  "version": 2,
  "updated": "2026-12-17T11:30:06.971086+08:00",
  "platform_price_cny": null,
  "owner_floor_cny": null
}
```

[返回索引](#index)

<a id="api-16"></a>

### 16　今日底价与两仓库存

`PUT /admin/products/{sku}/daily-quote`　管理鉴权

允许只改一仓或一个字段。省略保持原值。库存和地点跨日保留。重新读取商品或采用返回的新 version。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `owner_floor_cny` | number 或 string | 选填 | 人民币底价，非负，至多两位小数，≥ 0 |
| JSON | `domestic` | integer | 选填 | 国内仓数量，0–2147483647 |
| JSON | `overseas` | integer | 选填 | 海外仓数量，0–2147483647 |
| JSON | `domestic_location` | string | 选填 | 国内仓地点，1–300 字符 |
| JSON | `overseas_location` | string | 选填 | 海外仓地点，1–300 字符 |

```http
PUT /admin/products/h100/daily-quote HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 2,
  "owner_floor_cny": "114000.00",
  "domestic": 4,
  "overseas": 0,
  "domestic_location": "深圳",
  "overseas_location": "法兰克福"
}
```

**成功响应**　`200`　`OwnerProduct`

```json
{
  "sku": "h100",
  "name": "H100 SXM",
  "series": "Hopper",
  "intro": "SXM 加速模块示例",
  "unit": "台",
  "specs": {
    "显存": "80 GB"
  },
  "image": "/assets/h100.webp",
  "active": true,
  "domestic": 4,
  "overseas": 0,
  "domestic_location": "深圳",
  "overseas_location": "法兰克福",
  "version": 3,
  "updated": "2026-12-17T11:30:07.046115+08:00",
  "platform_price_cny": null,
  "owner_floor_cny": "114000.00"
}
```

[返回索引](#index)

<a id="api-17"></a>

### 17　受控录入客户报价

`PUT /admin/products/{sku}/platform-price`　管理鉴权

专门维护当天人民币对客价，允许显式传 null 撤销当日报价。不会按底价、参考价自动加价。与商品编辑共用 version。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `platform_price_cny` | number 或 string | 必填 | 对客人民币价，非负，至多两位小数，≥ 0 |

```http
PUT /admin/products/h100/platform-price HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 3,
  "platform_price_cny": "130000.00"
}
```

**成功响应**　`200`　`OwnerProduct`

```json
{
  "sku": "h100",
  "name": "H100 SXM",
  "series": "Hopper",
  "intro": "SXM 加速模块示例",
  "unit": "台",
  "specs": {
    "显存": "80 GB"
  },
  "image": "/assets/h100.webp",
  "active": true,
  "domestic": 4,
  "overseas": 0,
  "domestic_location": "深圳",
  "overseas_location": "法兰克福",
  "version": 4,
  "updated": "2026-12-17T11:30:07.125592+08:00",
  "platform_price_cny": "130000.00",
  "owner_floor_cny": "114000.00"
}
```

[返回索引](#index)

## 货主 · CSV 批量导入

<a id="api-18"></a>

### 18　获取导入样例

`GET /admin/quote-imports/sample`　管理鉴权

content 是含表头的 CSV 字符串，使用目录中的前两个型号生成。数字仅演示，确认前换成真实业务值。

无路径参数、查询参数或请求体。

```http
GET /admin/quote-imports/sample HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`object`　content

```json
{
  "content": "型号,今日底价,国内仓库存,海外仓库存\nH100 SXM,100.00,1,0\nH200 SXM,100.00,1,0"
}
```

[返回索引](#index)

<a id="api-19"></a>

### 19　粘贴预览

`POST /admin/quote-imports/preview`　管理鉴权

提交 content，最多 200 万字符。有效行在 changes，行错误在 errors。表头错误为 HTTP 422，行校验失败可能仍是 200，须检查 can_apply。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `content` | string | 必填 | 粘贴的 CSV 文本，最多 2000000 字符 |

```http
POST /admin/quote-imports/preview HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "content": "型号,今日底价,国内仓库存,海外仓库存\nH200 SXM,110000.00,0,\n"
}
```

**成功响应**　`200`　`Preview-Output`　id、changes、errors、can_apply

```json
{
  "id": "0edb5406-f107-41bc-b340-ab70004b589f",
  "changes": [
    {
      "line": 2,
      "sku": "h200",
      "name": "H200 SXM",
      "before": {
        "domestic": null,
        "overseas": null,
        "owner_floor_cny": null
      },
      "after": {
        "expected_version": 1,
        "owner_floor_cny": "110000.00",
        "domestic": 0,
        "overseas": null
      }
    }
  ],
  "errors": [],
  "can_apply": true
}
```

[返回索引](#index)

<a id="api-20"></a>

### 20　本地 CSV 预览

`POST /admin/quote-imports/file`　管理鉴权

multipart 的 file 上传 UTF-8 CSV，可带 BOM。与粘贴共享校验及确认流程。若编辑了粘贴框中的内容，应重新预览，废弃此前批次 ID。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 表单 | `file` | binary | 必填 | 上传文件本体 |

```http
POST /admin/quote-imports/file HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: multipart/form-data; boundary=<由客户端生成>
```

表单字段 `file` 选择 `prices.csv` 的文件内容。

**成功响应**　`200`　`Preview-Output`　id、changes、errors、can_apply

```json
{
  "id": "2103a8ec-e455-4b06-9268-c4a1e3f4c450",
  "changes": [
    {
      "line": 2,
      "sku": "h200",
      "name": "H200 SXM",
      "before": {
        "domestic": null,
        "overseas": null,
        "owner_floor_cny": null
      },
      "after": {
        "expected_version": 1,
        "owner_floor_cny": "110000.00",
        "domestic": 0,
        "overseas": null
      }
    }
  ],
  "errors": [],
  "can_apply": true
}
```

[返回索引](#index)

<a id="api-21"></a>

### 21　确认批量导入

`POST /admin/quote-imports/{ident}/apply`　管理鉴权

用成功预览的 UUID 确认，空请求体。只允许当天确认，整批原子写入。同一批次重复确认返回相同结果，跨日或版本冲突后须重新预览。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | uuid | 必填 | 预览批次 ID |

```http
POST /admin/quote-imports/0edb5406-f107-41bc-b340-ab70004b589f/apply HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Applied`　id、count、applied

```json
{
  "id": "0edb5406-f107-41bc-b340-ab70004b589f",
  "count": 1,
  "applied": true
}
```

[返回索引](#index)

## 货主 · 汇率与区域参考价

<a id="api-22"></a>

### 22　汇率回填

`GET /admin/fx/{day}`　管理鉴权

day 使用业务日 YYYY-MM-DD。无当天值返回 rate=null、version=0。保存按钮使用该版本。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `day` | date | 必填 | 业务日 |

```http
GET /admin/fx/2026-12-17 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`FX`　day、rate、version、adopted

```json
{
  "day": "2026-12-17",
  "rate": null,
  "version": 0,
  "adopted": null
}
```

[返回索引](#index)

<a id="api-23"></a>

### 23　锁定并采用当天汇率

`PUT /admin/fx/{day}`　管理鉴权

只允许上海当天，1 USD 对应的 CNY 正数，至多四位小数。保存后刷新当前型号参考价和行情，不触发采集。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `day` | date | 必填 | 业务日 |
| JSON | `rate` | number 或 string | 必填 | 每美元折合人民币，最多四位小数 |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |

```http
PUT /admin/fx/2026-12-17 HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 0,
  "rate": "7.1200"
}
```

**成功响应**　`200`　`FX`　day、rate、version、adopted

```json
{
  "day": "2026-12-17",
  "rate": "7.1200",
  "version": 1,
  "adopted": "2026-12-17T11:30:07.770721+08:00"
}
```

[返回索引](#index)

<a id="api-24"></a>

### 24　汇率记录

`GET /admin/fx/{day}/history`　管理鉴权

按业务日和版本倒序返回，adopted 是采用时间。仅查历史，不回滚。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `day` | date | 必填 | 业务日 |
| 查询 | `period` | day / month / year | 可选 | 默认 day，返回当天全部记录。month 返回所选月每天的末次记录，year 返回所选年每月的末次记录。无记录的日期或月份跳过 |

```http
GET /admin/fx/2026-12-17/history HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`FX[]`

```json
[
  {
    "day": "2026-12-17",
    "rate": "7.1200",
    "version": 1,
    "adopted": "2026-12-17T11:30:07.770721+08:00"
  }
]
```

[返回索引](#index)

<a id="api-25"></a>

### 25　其他原币兑美元汇率

`PUT /admin/fx/{day}/cross/{currency}`　管理鉴权

currency 为 USD、CNY 以外的三位大写字母。usd_per_unit 表示一单位原币折合的美元数，正数且最多十位小数，source 必填。此接口按日及币种覆盖，没有 expected_version。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `day` | date | 必填 | 业务日 |
| 路径 | `currency` | string | 必填 | 交叉汇率的原币代码 |
| JSON | `usd_per_unit` | number 或 string | 必填 | 每单位原币折合美元 |
| JSON | `source` | string | 必填 | 汇率来源，1–300 字符 |

```http
PUT /admin/fx/2026-12-17/cross/EUR HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "usd_per_unit": "1.05",
  "source": "货主录入示例"
}
```

**成功响应**　`200`　`CrossRate`　day、currency、usd_per_unit、source

```json
{
  "day": "2026-12-17",
  "currency": "EUR",
  "usd_per_unit": "1.0500000000",
  "source": "货主录入示例"
}
```

[返回索引](#index)

<a id="api-26"></a>

### 26　管理端四区明细

`GET /admin/products/{sku}/references`　管理鉴权

始终返回四行。每行 version 用于人工写入，rule_version 和 fx_version 分别描述规则和汇率。evidence 与 failure 仅供后台核查。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |

```http
GET /admin/products/h100/references HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`OwnerReference[]`

<details>
<summary>展开完整响应</summary>

```json
[
  {
    "sku": "h100",
    "region": "CN_MAINLAND",
    "label": "中国大陆",
    "mode": "manual",
    "status": "manual",
    "reference_usd": "23600.00",
    "reference_cny": "168032.00",
    "original_amount": "23600.00",
    "original_currency": "USD",
    "cross_rate": null,
    "conversion_status": "ok",
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 1,
    "merchant": null,
    "source_url": null,
    "source_quoted_at": null,
    "collected_at": null,
    "refresh_status": null,
    "version": 1,
    "evidence": {},
    "failure": null
  },
  {
    "sku": "h100",
    "region": "NORTH_AMERICA",
    "label": "北美",
    "mode": "auto",
    "status": "fresh",
    "reference_usd": "23900.00",
    "reference_cny": "170168.00",
    "original_amount": "23900.00",
    "original_currency": "USD",
    "cross_rate": null,
    "conversion_status": "ok",
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 2,
    "merchant": "示例商家",
    "source_url": "https://example.com/products/h100",
    "source_quoted_at": null,
    "collected_at": "2026-12-17T11:30:08.631326+08:00",
    "refresh_status": null,
    "version": 0,
    "evidence": {
      "calls": [],
      "quote": {
        "url": "https://example.com/products/h100",
        "unit": "单模块",
        "amount": "23900.00",
        "currency": "USD",
        "evidence": "H100 SXM 80 GB, USD 23,900.00 per module",
        "merchant": "示例商家",
        "condition": null,
        "availability": null,
        "tax_shipping": null,
        "market_evidence": "示例中的北美销售说明",
        "source_quoted_at": null
      },
      "skill": "gpu-reference-price",
      "reason": "示例商家页面中有单模块报价。",
      "status": "quoted",
      "fetch_ms": 0,
      "search_ms": 0,
      "candidates": [],
      "startup_ms": 0,
      "model_wait_ms": 0,
      "pi_elapsed_ms": 0,
      "fx_at_collection": {
        "day": "2026-12-17",
        "rate": "7.1200",
        "adopted": "2026-12-17 11:30:07.770721+08:00",
        "version": 1
      }
    },
    "failure": null
  },
  {
    "sku": "h100",
    "region": "EUROPE",
    "label": "欧洲",
    "mode": "manual",
    "status": "manual",
    "reference_usd": "24400.00",
    "reference_cny": "173728.00",
    "original_amount": "24400.00",
    "original_currency": "USD",
    "cross_rate": null,
    "conversion_status": "ok",
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 1,
    "merchant": null,
    "source_url": null,
    "source_quoted_at": null,
    "collected_at": null,
    "refresh_status": null,
    "version": 1,
    "evidence": {},
    "failure": null
  },
  {
    "sku": "h100",
    "region": "APAC_EX_CN",
    "label": "亚太（不含中国大陆）",
    "mode": "auto",
    "status": "unconfigured",
    "reference_usd": null,
    "reference_cny": null,
    "original_amount": null,
    "original_currency": null,
    "cross_rate": null,
    "conversion_status": null,
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 1,
    "merchant": null,
    "source_url": null,
    "source_quoted_at": null,
    "collected_at": null,
    "refresh_status": null,
    "version": 0,
    "evidence": {},
    "failure": null
  }
]
```

</details>

[返回索引](#index)

<a id="api-27"></a>

### 27　录入、清空或恢复自动

`PATCH /admin/products/{sku}/references`　管理鉴权

changes 是按区域编码索引的变更集。只传改动行，每行携带自己的 expected_version。未改原值回填保持原方式。相同金额也要锁定时显式传 mode=manual。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |
| JSON | `changes` | 区域映射 | 必填 | 按区域为键，至少一项 |
| 各区域 | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| 各区域 | `mode` | manual / clear / auto | 选填 | 价格维护方式，默认 `"manual"` |
| 各区域 | `value` | number 或 string | 选填 | 人工美元价，非负，至多两位小数，≥ 0 |

```http
PATCH /admin/products/h100/references HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "changes": {
    "CN_MAINLAND": {
      "expected_version": 0,
      "value": "23600.00"
    },
    "EUROPE": {
      "expected_version": 0,
      "value": "24400.00"
    }
  }
}
```

**成功响应**　`200`　`OwnerReference[]`

<details>
<summary>展开完整响应</summary>

```json
[
  {
    "sku": "h100",
    "region": "CN_MAINLAND",
    "label": "中国大陆",
    "mode": "manual",
    "status": "manual",
    "reference_usd": "23600.00",
    "reference_cny": "168032.00",
    "original_amount": "23600.00",
    "original_currency": "USD",
    "cross_rate": null,
    "conversion_status": "ok",
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 1,
    "merchant": null,
    "source_url": null,
    "source_quoted_at": null,
    "collected_at": null,
    "refresh_status": null,
    "version": 1,
    "evidence": {},
    "failure": null
  },
  {
    "sku": "h100",
    "region": "NORTH_AMERICA",
    "label": "北美",
    "mode": "auto",
    "status": "awaiting_collection",
    "reference_usd": null,
    "reference_cny": null,
    "original_amount": null,
    "original_currency": null,
    "cross_rate": null,
    "conversion_status": null,
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 2,
    "merchant": null,
    "source_url": null,
    "source_quoted_at": null,
    "collected_at": null,
    "refresh_status": null,
    "version": 0,
    "evidence": {},
    "failure": null
  },
  {
    "sku": "h100",
    "region": "EUROPE",
    "label": "欧洲",
    "mode": "manual",
    "status": "manual",
    "reference_usd": "24400.00",
    "reference_cny": "173728.00",
    "original_amount": "24400.00",
    "original_currency": "USD",
    "cross_rate": null,
    "conversion_status": "ok",
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 1,
    "merchant": null,
    "source_url": null,
    "source_quoted_at": null,
    "collected_at": null,
    "refresh_status": null,
    "version": 1,
    "evidence": {},
    "failure": null
  },
  {
    "sku": "h100",
    "region": "APAC_EX_CN",
    "label": "亚太（不含中国大陆）",
    "mode": "auto",
    "status": "unconfigured",
    "reference_usd": null,
    "reference_cny": null,
    "original_amount": null,
    "original_currency": null,
    "cross_rate": null,
    "conversion_status": null,
    "adopted_rate": "7.1200",
    "fx_version": 1,
    "rule_version": 1,
    "merchant": null,
    "source_url": null,
    "source_quoted_at": null,
    "collected_at": null,
    "refresh_status": null,
    "version": 0,
    "evidence": {},
    "failure": null
  }
]
```

</details>

[返回索引](#index)

<a id="api-28"></a>

### 28　单区域自动采集历史

`GET /admin/products/{sku}/references/{region}/history`　管理鉴权

返回按记录 ID 倒序的数组，包括失败和查毕缺价。evidence 中保留当时的报价证据与汇率快照，人工覆盖不改该历史。这里没有 total。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `sku` | string | 必填 | 稳定商品编码 |
| 路径 | `region` | CN_MAINLAND / NORTH_AMERICA / EUROPE / APAC_EX_CN | 必填 | 区域编码 |
| 查询 | `offset` | integer | 选填 | 跳过记录数，默认 `0`，≥ 0 |
| 查询 | `limit` | integer | 选填 | 每页条数，默认 `50`，1–200 |

```http
GET /admin/products/h100/references/NORTH_AMERICA/history?offset=0&limit=10 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Observation[]`

<details>
<summary>展开完整响应</summary>

```json
[
  {
    "id": 1,
    "sku": "h100",
    "region": "NORTH_AMERICA",
    "rule_version": 2,
    "state": "quoted",
    "evidence": {
      "calls": [],
      "quote": {
        "url": "https://example.com/products/h100",
        "unit": "单模块",
        "amount": "23900.00",
        "currency": "USD",
        "evidence": "H100 SXM 80 GB, USD 23,900.00 per module",
        "merchant": "示例商家",
        "condition": null,
        "availability": null,
        "tax_shipping": null,
        "market_evidence": "示例中的北美销售说明",
        "source_quoted_at": null
      },
      "skill": "gpu-reference-price",
      "reason": "示例商家页面中有单模块报价。",
      "status": "quoted",
      "fetch_ms": 0,
      "search_ms": 0,
      "candidates": [],
      "startup_ms": 0,
      "model_wait_ms": 0,
      "pi_elapsed_ms": 0,
      "fx_at_collection": {
        "day": "2026-12-17",
        "rate": "7.1200",
        "adopted": "2026-12-17 11:30:07.770721+08:00",
        "version": 1
      }
    },
    "collected_at": "2026-12-17T11:30:08.631326+08:00",
    "expires": "2026-12-19T11:30:08.631326+08:00"
  }
]
```

</details>

[返回索引](#index)

<a id="api-29"></a>

### 29　区域抓取规则回填

`GET /admin/market-rules`　管理鉴权

四区分别返回 instruction、enabled、configured、version、interval_minutes、valid_hours 及 due。configured 代表规则文本非空，启用状态另看 enabled。

无路径参数、查询参数或请求体。

```http
GET /admin/market-rules HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Items<Rule>`　items

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "region": "CN_MAINLAND",
      "label": "中国大陆",
      "configured": false,
      "instruction": "",
      "version": 1,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:06.441848+08:00"
    },
    {
      "region": "NORTH_AMERICA",
      "label": "北美",
      "configured": false,
      "instruction": "",
      "version": 1,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:06.441848+08:00"
    },
    {
      "region": "EUROPE",
      "label": "欧洲",
      "configured": false,
      "instruction": "",
      "version": 1,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:06.441848+08:00"
    },
    {
      "region": "APAC_EX_CN",
      "label": "亚太（不含中国大陆）",
      "configured": false,
      "instruction": "",
      "version": 1,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:06.441848+08:00"
    }
  ]
}
```

</details>

[返回索引](#index)

<a id="api-30"></a>

### 30　批量修改区域规则

`PATCH /admin/market-rules`　管理鉴权

changes 内只发需要修改的区域，支持改文本、启停、采集间隔及有效期。清空规则用空字符串。变动区域版本递增并到期，常驻调度会处理，同版回填不升级。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `changes` | 区域映射 | 必填 | 按区域为键，至少一项 |
| 各区域 | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| 各区域 | `instruction` | string | 选填 | 自然语言要求，最多 4000 字符 |
| 各区域 | `enabled` | boolean | 选填 | 启用状态 |
| 各区域 | `interval_minutes` | integer | 选填 | 刷新间隔，分钟，1–43200 |
| 各区域 | `valid_hours` | integer | 选填 | 有效期，小时，1–8760 |

```http
PATCH /admin/market-rules HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "changes": {
    "NORTH_AMERICA": {
      "expected_version": 1,
      "instruction": "核对北美商家该型号单模块公开美元标价，保留原始商品页。",
      "interval_minutes": 360,
      "valid_hours": 48
    }
  }
}
```

**成功响应**　`200`　`Items<Rule>`　items

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "region": "CN_MAINLAND",
      "label": "中国大陆",
      "configured": false,
      "instruction": "",
      "version": 1,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:06.441848+08:00"
    },
    {
      "region": "NORTH_AMERICA",
      "label": "北美",
      "configured": true,
      "instruction": "核对北美商家该型号单模块公开美元标价，保留原始商品页。",
      "version": 2,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:08.212551+08:00"
    },
    {
      "region": "EUROPE",
      "label": "欧洲",
      "configured": false,
      "instruction": "",
      "version": 1,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:06.441848+08:00"
    },
    {
      "region": "APAC_EX_CN",
      "label": "亚太（不含中国大陆）",
      "configured": false,
      "instruction": "",
      "version": 1,
      "interval_minutes": 360,
      "valid_hours": 48,
      "enabled": true,
      "due": "2026-12-17T11:30:06.441848+08:00"
    }
  ]
}
```

</details>

[返回索引](#index)

## 货主 · 资讯管理

<a id="api-31"></a>

### 31　已抓取资讯列表

`GET /admin/news`　管理鉴权

category_id 可选 all、unclassified 或实际分类 ID，含已停用分类。visible 可按展示状态筛选，省略查全部。order=desc 最新优先，asc 最早优先，时间相同按 ID 升序，空时间始终在后。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 查询 | `category_id` | string | 选填 | 主分类 ID |
| 查询 | `visible` | boolean | 选填 | 展示状态 |
| 查询 | `order` | desc / asc | 选填 | 排序方向，默认 `"desc"` |
| 查询 | `offset` | integer | 选填 | 跳过记录数，默认 `0`，≥ 0 |
| 查询 | `limit` | integer | 选填 | 每页条数，默认 `50`，1–200 |

```http
GET /admin/news?category_id=1fc885cd0a804f9180d11fee86d2df75&visible=true&order=desc&offset=0&limit=20 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Page<Managed>`　items、total

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "id": 1,
      "title": "示例园区扩容计划",
      "category_id": "1fc885cd0a804f9180d11fee86d2df75",
      "category_name": "数据中心",
      "tags": [
        "算力",
        "机房"
      ],
      "source_name": "示例发布方",
      "url": "https://example.com/article/17",
      "published_at": "2026-12-17T09:30:00+08:00",
      "alt": "数据中心现场",
      "summary": "示例园区公布扩容计划。",
      "cover": "/assets/inspection.webp",
      "body_image": "/assets/rack.webp",
      "image_fallbacks": [
        "/assets/inspection.webp",
        "/assets/rack.webp"
      ],
      "visible": true,
      "version": 2,
      "updated": "2026-12-17T11:30:09.617011+08:00",
      "source_id": "editorial",
      "external_id": "notice-17",
      "category_enabled": true
    }
  ],
  "total": 1
}
```

</details>

[返回索引](#index)

<a id="api-32"></a>

### 32　手动新增与单篇资讯导入

`POST /admin/news`　管理鉴权

「新增资讯」与原始稿导入共用该接口。「抓取资讯」继续用 POST /admin/news-runs。按来源及条目标识或去掉片段的原始 URL 查重。added=false 表示已存在，保留已有人工编辑和展示状态。

手动新增时固定传 `source_id="manual"`、`visible=false`，每次打开新增表单生成一个独立的 `external_id`。同一表单遇到响应丢失时复用该 ID。只有本次原样重试并确认对应已保存的原稿，才可按保存成功处理。其他重复项提示已有标题并保留输入。使用[上下架接口](#api-35)控制展示。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `title` | string | 必填 | 标题，1–300 字符 |
| JSON | `source_id` | string | 必填 | 来源配置或导入来源标识，1–300 字符 |
| JSON | `external_id` | string | 条件必填 | 来源条目 ID。无 URL 时必填且不可为空白，有 URL 时缺省使用 URL |
| JSON | `url` | uri 或 null | 条件必填 | HTTP 或 HTTPS 地址，1–2083 字符。仅带有效 external_id 的 manual 手动稿可留空 |
| JSON | `source_name` | string | 必填 | 原始发布方名称，1–300 字符 |
| JSON | `published_at` | date-time | 选填 | 发布时间，需带时区 |
| JSON | `category_id` | string | 选填 | 主分类 ID |
| JSON | `tags` | string[] | 选填 | 关键词数组 |
| JSON | `markdown` | string | 必填 | Markdown 原文，1–500000 字符 |
| JSON | `cover` | string | 选填 | 已保存的封面路径 |
| JSON | `alt` | string | 选填 | 图片文字说明，默认 `"资讯配图"` |
| JSON | `visible` | boolean | 选填 | 展示状态，默认 `false` |

```http
POST /admin/news HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

**手动新增原创稿**

```json
{
  "source_id": "manual",
  "external_id": "25134923-5538-42c0-bac7-96675c6cbb63",
  "source_name": "本站",
  "url": null,
  "published_at": "2026-12-18T14:25:00+08:00",
  "visible": false,
  "title": "本周现货到仓",
  "tags": ["仓库", "GPU"],
  "markdown": "## 摘要\n\n国内备货更新\n\n## 正文\n\n仓库现货一览\n\n![仓库](/assets/warehouse.webp)"
}
```

**导入带链接的原稿**

```json
{
  "source_id": "editorial",
  "source_name": "示例发布方",
  "url": "https://example.com/article/17",
  "external_id": "notice-17",
  "published_at": "2026-12-17T09:30:00+08:00",
  "visible": true,
  "category_id": "1fc885cd0a804f9180d11fee86d2df75",
  "tags": [
    "算力",
    "网络"
  ],
  "title": "示例园区发布扩容计划",
  "markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。",
  "cover": "/assets/inspection.webp",
  "alt": "数据中心现场"
}
```

**成功响应**　`200`　`Ingested`

<details>
<summary>展开完整响应</summary>

```json
{
  "id": 1,
  "title": "示例园区发布扩容计划",
  "category_id": "1fc885cd0a804f9180d11fee86d2df75",
  "category_name": "数据中心",
  "tags": [
    "算力",
    "网络"
  ],
  "source_name": "示例发布方",
  "url": "https://example.com/article/17",
  "published_at": "2026-12-17T09:30:00+08:00",
  "alt": "数据中心现场",
  "summary": "示例园区公布扩容计划。",
  "cover": "/assets/inspection.webp",
  "body_image": "/assets/rack.webp",
  "image_fallbacks": [
    "/assets/inspection.webp",
    "/assets/rack.webp"
  ],
  "markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。",
  "html": "<h2>摘要</h2>\n<p>示例园区公布扩容计划。</p>\n<h2>正文</h2>\n<p><img src=\"/assets/rack.webp\" alt=\"机架\" /></p>\n<p>供联调使用的示例内容。</p>\n",
  "visible": true,
  "version": 1,
  "updated": "2026-12-17T11:30:09.436775+08:00",
  "source_id": "editorial",
  "external_id": "notice-17",
  "category_enabled": true,
  "original_markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。",
  "added": true
}
```

</details>

[返回索引](#index)

<a id="api-33"></a>

### 33　查看与编辑回填

`GET /admin/news/{ident}`　管理鉴权

original_markdown 是存储原文，markdown 为展示版本，旧稿缺图时会追加备用图。回填需留意旧稿补图，保存前确保正文有文字和有效图片。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | integer | 必填 | 资讯 ID |

```http
GET /admin/news/1 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Editor`

<details>
<summary>展开完整响应</summary>

```json
{
  "id": 1,
  "title": "示例园区发布扩容计划",
  "category_id": "1fc885cd0a804f9180d11fee86d2df75",
  "category_name": "数据中心",
  "tags": [
    "算力",
    "网络"
  ],
  "source_name": "示例发布方",
  "url": "https://example.com/article/17",
  "published_at": "2026-12-17T09:30:00+08:00",
  "alt": "数据中心现场",
  "summary": "示例园区公布扩容计划。",
  "cover": "/assets/inspection.webp",
  "body_image": "/assets/rack.webp",
  "image_fallbacks": [
    "/assets/inspection.webp",
    "/assets/rack.webp"
  ],
  "markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。",
  "html": "<h2>摘要</h2>\n<p>示例园区公布扩容计划。</p>\n<h2>正文</h2>\n<p><img src=\"/assets/rack.webp\" alt=\"机架\" /></p>\n<p>供联调使用的示例内容。</p>\n",
  "visible": true,
  "version": 1,
  "updated": "2026-12-17T11:30:09.436775+08:00",
  "source_id": "editorial",
  "external_id": "notice-17",
  "category_enabled": true,
  "original_markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。"
}
```

</details>

[返回索引](#index)

<a id="api-34"></a>

### 34　编辑资讯

`PATCH /admin/news/{ident}`　管理鉴权

一并提交标题、主分类、标签和一份 Markdown。category_id=null 表示待分类，tags=[] 表示清空。可保留旧稿已停用分类，禁止给其他稿件新分配已停用分类。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | integer | 必填 | 资讯 ID |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `title` | string | 选填 | 标题，1–300 字符 |
| JSON | `category_id` | string | 选填 | 主分类 ID |
| JSON | `tags` | string[] | 选填 | 关键词数组 |
| JSON | `markdown` | string | 选填 | Markdown 原文 |
| JSON | `cover` | string | 选填 | 已保存的封面路径 |
| JSON | `alt` | string | 选填 | 图片文字说明 |

```http
PATCH /admin/news/1 HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 1,
  "title": "示例园区扩容计划",
  "category_id": "1fc885cd0a804f9180d11fee86d2df75",
  "tags": [
    "算力",
    "机房"
  ],
  "markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。"
}
```

**成功响应**　`200`　`Editor`

<details>
<summary>展开完整响应</summary>

```json
{
  "id": 1,
  "title": "示例园区扩容计划",
  "category_id": "1fc885cd0a804f9180d11fee86d2df75",
  "category_name": "数据中心",
  "tags": [
    "算力",
    "机房"
  ],
  "source_name": "示例发布方",
  "url": "https://example.com/article/17",
  "published_at": "2026-12-17T09:30:00+08:00",
  "alt": "数据中心现场",
  "summary": "示例园区公布扩容计划。",
  "cover": "/assets/inspection.webp",
  "body_image": "/assets/rack.webp",
  "image_fallbacks": [
    "/assets/inspection.webp",
    "/assets/rack.webp"
  ],
  "markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。",
  "html": "<h2>摘要</h2>\n<p>示例园区公布扩容计划。</p>\n<h2>正文</h2>\n<p><img src=\"/assets/rack.webp\" alt=\"机架\" /></p>\n<p>供联调使用的示例内容。</p>\n",
  "visible": true,
  "version": 2,
  "updated": "2026-12-17T11:30:09.617011+08:00",
  "source_id": "editorial",
  "external_id": "notice-17",
  "category_enabled": true,
  "original_markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。"
}
```

</details>

[返回索引](#index)

<a id="api-35"></a>

### 35　上架与下架

`PUT /admin/news/{ident}/visibility`　管理鉴权

确认后传目标 visible 和当前版本。上架校验正文和配图。成功后刷新管理列表、客户列表和分类栏，下架后的客户直链 404。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | integer | 必填 | 资讯 ID |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `visible` | boolean | 必填 | 展示状态 |

```http
PUT /admin/news/1/visibility HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 2,
  "visible": false
}
```

**成功响应**　`200`　`Editor`

<details>
<summary>展开完整响应</summary>

```json
{
  "id": 1,
  "title": "示例园区扩容计划",
  "category_id": "1fc885cd0a804f9180d11fee86d2df75",
  "category_name": "数据中心",
  "tags": [
    "算力",
    "机房"
  ],
  "source_name": "示例发布方",
  "url": "https://example.com/article/17",
  "published_at": "2026-12-17T09:30:00+08:00",
  "alt": "数据中心现场",
  "summary": "示例园区公布扩容计划。",
  "cover": "/assets/inspection.webp",
  "body_image": "/assets/rack.webp",
  "image_fallbacks": [
    "/assets/inspection.webp",
    "/assets/rack.webp"
  ],
  "markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。",
  "html": "<h2>摘要</h2>\n<p>示例园区公布扩容计划。</p>\n<h2>正文</h2>\n<p><img src=\"/assets/rack.webp\" alt=\"机架\" /></p>\n<p>供联调使用的示例内容。</p>\n",
  "visible": false,
  "version": 3,
  "updated": "2026-12-17T11:30:10.179207+08:00",
  "source_id": "editorial",
  "external_id": "notice-17",
  "category_enabled": true,
  "original_markdown": "## 摘要\n\n示例园区公布扩容计划。\n\n## 正文\n\n![机架](/assets/rack.webp)\n\n供联调使用的示例内容。"
}
```

</details>

[返回索引](#index)

## 货主 · 分类和资讯来源

<a id="api-36"></a>

### 36　分类管理

`GET /admin/news-categories`　管理鉴权

含停用分类。total 包含下架稿，published_count 为上架数。点击关联数量时将分类 id 传给管理资讯列表，并清除 visible 过滤。

无路径参数、查询参数或请求体。

```http
GET /admin/news-categories HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Items<Stats>`　items

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "id": "compute",
      "name": "算力趋势",
      "description": "算力基础设施、芯片技术与行业趋势",
      "sort": 10,
      "enabled": true,
      "version": 1,
      "total": 0,
      "published_count": 0
    },
    {
      "id": "1fc885cd0a804f9180d11fee86d2df75",
      "name": "数据中心",
      "description": "数据中心运维和网络建设",
      "sort": 15,
      "enabled": true,
      "version": 2,
      "total": 1,
      "published_count": 1
    },
    {
      "id": "nvidia",
      "name": "英伟达动态",
      "description": "英伟达产品发布、技术进展与公司动态",
      "sort": 20,
      "enabled": true,
      "version": 1,
      "total": 0,
      "published_count": 0
    },
    {
      "id": "customs",
      "name": "海关政策",
      "description": "海关监管、进出口统计与通关政策",
      "sort": 30,
      "enabled": true,
      "version": 1,
      "total": 0,
      "published_count": 0
    },
    {
      "id": "trade",
      "name": "中美贸易",
      "description": "中美贸易政策、出口管制与关税调整",
      "sort": 40,
      "enabled": true,
      "version": 1,
      "total": 0,
      "published_count": 0
    }
  ]
}
```

</details>

[返回索引](#index)

<a id="api-37"></a>

### 37　新增分类

`POST /admin/news-categories`　管理鉴权

名称忽略大小写防重。全部、全部分类、待分类是保留名。描述提供给模型，省略 sort 时在当前最大值后增加 10。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `name` | string | 必填 | 对应资源的显示名称，1–300 字符 |
| JSON | `description` | string | 选填 | 供模型参考的分类描述，默认 `""` |
| JSON | `sort` | integer | 选填 | 排序值，较小的在前，≥ 0 |
| JSON | `enabled` | boolean | 选填 | 启用状态，默认 `true` |

```http
POST /admin/news-categories HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "name": "数据中心",
  "description": "机房和算力网络建设",
  "sort": 50,
  "enabled": true
}
```

**成功响应**　`201`　`Category-Output`　id、name、description、sort、enabled、version

```json
{
  "id": "1fc885cd0a804f9180d11fee86d2df75",
  "name": "数据中心",
  "description": "机房和算力网络建设",
  "sort": 50,
  "enabled": true,
  "version": 1
}
```

[返回索引](#index)

<a id="api-38"></a>

### 38　修改、排序与启停

`PATCH /admin/news-categories/{ident}`　管理鉴权

sort 是非负整数，越小越靠前。停用保留文章归属和展示状态。下次采编使用启用分类及最新描述。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | string | 必填 | 分类 ID |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `name` | string | 选填 | 对应资源的显示名称，1–300 字符 |
| JSON | `description` | string | 选填 | 供模型参考的分类描述 |
| JSON | `sort` | integer | 选填 | 排序值，较小的在前，≥ 0 |
| JSON | `enabled` | boolean | 选填 | 启用状态 |

```http
PATCH /admin/news-categories/1fc885cd0a804f9180d11fee86d2df75 HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 1,
  "description": "数据中心运维和网络建设",
  "sort": 15
}
```

**成功响应**　`200`　`Category-Output`　id、name、description、sort、enabled、version

```json
{
  "id": "1fc885cd0a804f9180d11fee86d2df75",
  "name": "数据中心",
  "description": "数据中心运维和网络建设",
  "sort": 15,
  "enabled": true,
  "version": 2
}
```

[返回索引](#index)

<a id="api-39"></a>

### 39　删除和迁移分类

`DELETE /admin/news-categories/{ident}`　管理鉴权

expected_version 和 target_id 都走查询串。有关联必须选其他已启用分类，全量迁移并保留上下架。无目标时先新增或启用分类。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | string | 必填 | 分类 ID |
| 查询 | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| 查询 | `target_id` | string | 选填 | 迁移到的启用分类 |

```http
DELETE /admin/news-categories/1fc885cd0a804f9180d11fee86d2df75?expected_version=2&target_id=compute HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Migrated`　deleted、migrated

```json
{
  "deleted": true,
  "migrated": 1
}
```

[返回索引](#index)

<a id="api-40"></a>

### 40　预览客户分类栏

`GET /admin/news-categories/preview`　管理鉴权

与客户分类栏共用查询，预览不会改变任何文章。

无路径参数、查询参数或请求体。

```http
GET /admin/news-categories/preview HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Items<CategoryName>`　items

```json
{
  "items": [
    {
      "id": "all",
      "name": "全部"
    },
    {
      "id": "1fc885cd0a804f9180d11fee86d2df75",
      "name": "数据中心"
    }
  ]
}
```

[返回索引](#index)

<a id="api-41"></a>

### 41　查看采集来源

`GET /admin/news-sources`　管理鉴权

返回来源、指令、启用状态、刷新间隔、到期时间和版本。来源控制资料获取，分类控制文章归属。

无路径参数、查询参数或请求体。

```http
GET /admin/news-sources HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Items<Source>`　items

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "id": "708bd5c2dfa24cb08c69abdaf1424fde",
      "name": "示例公告订阅",
      "kind": "rss",
      "url": "https://example.com/feed.xml",
      "instruction": "",
      "enabled": true,
      "interval_minutes": 120,
      "version": 1,
      "due": "2026-12-17T11:30:10.575601+08:00"
    },
    {
      "id": "industry",
      "name": "行业公开动态",
      "kind": "search",
      "url": null,
      "instruction": "搜索近期算力、英伟达、海关政策、中美贸易的官方最新消息，优先原始发布机构。",
      "enabled": true,
      "interval_minutes": 120,
      "version": 1,
      "due": "2026-12-17T11:30:06.441848+08:00"
    }
  ]
}
```

</details>

[返回索引](#index)

<a id="api-42"></a>

### 42　新增来源

`POST /admin/news-sources`　管理鉴权

search 要求非空 instruction，page 和 rss 要求 HTTPS 地址。Atom 也用 rss。只填写允许发送给模型的公开资料。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `name` | string | 必填 | 对应资源的显示名称，1–300 字符 |
| JSON | `kind` | rss / page / search | 必填 | 来源类型 |
| JSON | `url` | uri | 选填 | 来源地址，1–2083 字符 |
| JSON | `instruction` | string | 选填 | 自然语言要求，默认 `""`，最多 3000 字符 |
| JSON | `interval_minutes` | integer | 选填 | 刷新间隔，分钟，默认 `120`，1–43200 |
| JSON | `enabled` | boolean | 选填 | 启用状态，默认 `true` |

```http
POST /admin/news-sources HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "kind": "rss",
  "name": "示例公告订阅",
  "url": "https://example.com/feed.xml",
  "enabled": true,
  "interval_minutes": 120
}
```

**成功响应**　`201`　`Source-Output`　id、name、kind、url、instruction、enabled、interval_minutes、version、due

```json
{
  "id": "708bd5c2dfa24cb08c69abdaf1424fde",
  "name": "示例公告订阅",
  "kind": "rss",
  "url": "https://example.com/feed.xml",
  "instruction": "",
  "enabled": true,
  "interval_minutes": 120,
  "version": 1,
  "due": "2026-12-17T11:30:10.575601+08:00"
}
```

[返回索引](#index)

<a id="api-43"></a>

### 43　编辑或停用来源

`PATCH /admin/news-sources/{ident}`　管理鉴权

改类型时一并补足目标类型需要的字段。成功后 version 增加，到期时间更新。若仅暂停，提交 enabled=false。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | string | 必填 | 来源 ID |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `name` | string | 选填 | 对应资源的显示名称，1–300 字符 |
| JSON | `kind` | rss / page / search | 选填 | 来源类型 |
| JSON | `url` | uri | 选填 | 来源地址，1–2083 字符 |
| JSON | `instruction` | string | 选填 | 自然语言要求 |
| JSON | `interval_minutes` | integer | 选填 | 刷新间隔，分钟 |
| JSON | `enabled` | boolean | 选填 | 启用状态 |

```http
PATCH /admin/news-sources/708bd5c2dfa24cb08c69abdaf1424fde HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 1,
  "enabled": false
}
```

**成功响应**　`200`　`Source-Output`　id、name、kind、url、instruction、enabled、interval_minutes、version、due

```json
{
  "id": "708bd5c2dfa24cb08c69abdaf1424fde",
  "name": "示例公告订阅",
  "kind": "rss",
  "url": "https://example.com/feed.xml",
  "instruction": "",
  "enabled": false,
  "interval_minutes": 120,
  "version": 2,
  "due": "2026-12-17T11:30:10.737380+08:00"
}
```

[返回索引](#index)

<a id="api-44"></a>

### 44　删除来源

`DELETE /admin/news-sources/{ident}`　管理鉴权

expected_version 放查询串。删除配置保留已入库文章。后续采集不会再调度该来源。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | string | 必填 | 来源 ID |
| 查询 | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |

```http
DELETE /admin/news-sources/708bd5c2dfa24cb08c69abdaf1424fde?expected_version=2 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Deleted`　deleted

```json
{
  "deleted": true
}
```

[返回索引](#index)

## 货主 · 采集与任务

<a id="api-45"></a>

### 45　触发查价

`POST /admin/market-runs`　管理鉴权

推荐传 sku 和 region。省略任一个即扩大范围，空对象会遍历启用型号与所有已配置且启用的区域。preview=true 只看候选，默认 false。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `sku` | string | 选填 | 稳定商品编码 |
| JSON | `region` | CN_MAINLAND / NORTH_AMERICA / EUROPE / APAC_EX_CN | 选填 | 区域编码 |
| JSON | `preview` | boolean | 选填 | 仅预览该次任务，默认 `false` |

```http
POST /admin/market-runs HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "sku": "h100",
  "region": "NORTH_AMERICA",
  "preview": false
}
```

**成功响应**　`202`　`Submitted`　job_id、job_ids

```json
{
  "job_id": "76859bb6-0ad7-409f-9890-0c0493e4d014",
  "job_ids": [
    "76859bb6-0ad7-409f-9890-0c0493e4d014"
  ]
}
```

[返回索引](#index)

<a id="api-46"></a>

### 46　抓取资讯

`POST /admin/news-runs`　管理鉴权

按 source_id 触发一个来源，空对象覆盖所有启用来源。默认正式采编，预览传 preview=true。前端按 job_ids 追踪每个来源。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `source_id` | string | 选填 | 来源配置或导入来源标识 |
| JSON | `preview` | boolean | 选填 | 仅预览该次任务，默认 `false` |

```http
POST /admin/news-runs HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "source_id": "industry",
  "preview": true
}
```

**成功响应**　`202`　`Submitted`　job_id、job_ids

```json
{
  "job_id": "d8b7e1dc-db32-4acd-be9b-8a0f445d3fcb",
  "job_ids": [
    "d8b7e1dc-db32-4acd-be9b-8a0f445d3fcb"
  ]
}
```

[返回索引](#index)

<a id="api-47"></a>

### 47　任务列表

`GET /admin/runs`　管理鉴权

按创建时间倒序。只有 items，无 total。示例演示超时任务，reason 为模型或上游错误的标识。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 查询 | `offset` | integer | 选填 | 跳过记录数，默认 `0`，≥ 0 |
| 查询 | `limit` | integer | 选填 | 每页条数，默认 `50`，1–200 |

```http
GET /admin/runs?offset=0&limit=1 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Items<Run>`　items

<details>
<summary>展开完整响应</summary>

```json
{
  "items": [
    {
      "id": "d8b7e1dc-db32-4acd-be9b-8a0f445d3fcb",
      "kind": "news",
      "target": "industry",
      "version": 1,
      "sku": null,
      "preview": true,
      "state": "failed",
      "created": "2026-12-17T11:30:10.900111+08:00",
      "started": "2026-12-17T11:30:10.973593+08:00",
      "finished": "2026-12-17T11:30:11.126459+08:00",
      "attempts": 1,
      "result": {
        "calls": [],
        "reason": "agent_timeout",
        "queued_ms": 73,
        "elapsed_ms": 157,
        "persistence_ms": 79
      }
    }
  ]
}
```

</details>

[返回索引](#index)

<a id="api-48"></a>

### 48　查询单任务

`GET /admin/runs/{ident}`　管理鉴权

用提交返回的任务 UUID 轮询。state 为 done 仍需检查 kind、preview、result.status 或 result.added。不要向客户透出工具参数和证据。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | uuid | 必填 | 任务 ID |

```http
GET /admin/runs/76859bb6-0ad7-409f-9890-0c0493e4d014 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Run`　id、kind、target、version、sku、preview、state、created、started、finished、attempts、result

<details>
<summary>展开完整响应</summary>

```json
{
  "id": "76859bb6-0ad7-409f-9890-0c0493e4d014",
  "kind": "market",
  "target": "NORTH_AMERICA",
  "version": 2,
  "sku": "h100",
  "preview": false,
  "state": "done",
  "created": "2026-12-17T11:30:08.410579+08:00",
  "started": "2026-12-17T11:30:08.482570+08:00",
  "finished": "2026-12-17T11:30:08.633051+08:00",
  "attempts": 1,
  "result": {
    "calls": [],
    "quote": {
      "url": "https://example.com/products/h100",
      "unit": "单模块",
      "amount": "23900.00",
      "currency": "USD",
      "evidence": "H100 SXM 80 GB, USD 23,900.00 per module",
      "merchant": "示例商家",
      "condition": null,
      "availability": null,
      "tax_shipping": null,
      "market_evidence": "示例中的北美销售说明",
      "source_quoted_at": null
    },
    "skill": "gpu-reference-price",
    "reason": "示例商家页面中有单模块报价。",
    "status": "quoted",
    "fetch_ms": 0,
    "queued_ms": 72,
    "search_ms": 0,
    "candidates": [],
    "elapsed_ms": 141,
    "startup_ms": 0,
    "model_wait_ms": 0,
    "pi_elapsed_ms": 0,
    "persistence_ms": 79,
    "fx_at_collection": {
      "day": "2026-12-17",
      "rate": "7.1200",
      "adopted": "2026-12-17 11:30:07.770721+08:00",
      "version": 1
    }
  }
}
```

</details>

[返回索引](#index)

<a id="api-49"></a>

### 49　重试失败任务

`POST /admin/runs/{ident}/retry`　管理鉴权

仅 failed 可重试。按最新规则或来源配置重新入队，保留原任务范围与预览标记。使用响应中的任务 ID 重新轮询。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | uuid | 必填 | 任务 ID |

```http
POST /admin/runs/d8b7e1dc-db32-4acd-be9b-8a0f445d3fcb/retry HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`202`　`Submitted`　job_id、job_ids

```json
{
  "job_id": "8434e435-461e-40aa-a1ab-bc53dd715e6f",
  "job_ids": [
    "8434e435-461e-40aa-a1ab-bc53dd715e6f"
  ]
}
```

[返回索引](#index)

## 货主 · 企业看板

<a id="api-50"></a>

### 50　看板汇总

`GET /admin/company`　管理鉴权

按五个板块返回已保存数据及 counts。简介、概况是对象，其他三个板块是数组。

无路径参数、查询参数或请求体。

```http
GET /admin/company HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Board`　intro、strengths、credentials、exhibitions、overview、counts

<details>
<summary>展开完整响应</summary>

```json
{
  "intro": {
    "html": "<h2>企业简介</h2>\n<p>示例企业简介。</p>\n<p><img src=\"/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50\" alt=\"图片\" /></p>\n",
    "images": [
      "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50"
    ],
    "markdown": "## 企业简介\n\n示例企业简介。\n\n![图片](/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50)",
    "id": 1,
    "section": "intro",
    "title": "企业简介",
    "icon": null,
    "cover": "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
    "sort": 0,
    "version": 2,
    "date": null,
    "type": null,
    "place": null
  },
  "strengths": [
    {
      "html": "<p></p>\n<p>仓储服务示例。</p>\n",
      "images": [
        "/assets/warehouse.webp"
      ],
      "markdown": "![仓库](/assets/warehouse.webp)\n\n仓储服务示例。",
      "id": 3,
      "section": "strengths",
      "title": "配套服务",
      "icon": null,
      "cover": "/assets/warehouse.webp",
      "sort": 1,
      "version": 1,
      "date": null,
      "type": null,
      "place": null
    }
  ],
  "credentials": [
    {
      "html": "<p>示例资质说明。</p>\n",
      "images": [],
      "markdown": "示例资质说明。",
      "id": 4,
      "section": "credentials",
      "title": "示例资质",
      "icon": null,
      "cover": null,
      "sort": 1,
      "version": 1,
      "date": null,
      "type": null,
      "place": null
    }
  ],
  "exhibitions": [
    {
      "html": "<p>活动内容示例。</p>\n",
      "images": [],
      "markdown": "活动内容示例。",
      "id": 5,
      "section": "exhibitions",
      "title": "算力交流会示例",
      "icon": null,
      "cover": null,
      "sort": 0,
      "version": 2,
      "date": "2026-12-17",
      "type": "国内展会",
      "place": "深圳 · 一号馆"
    }
  ],
  "overview": {
    "html": "<p>企业业务概况示例。</p>\n",
    "images": [],
    "markdown": "企业业务概况示例。",
    "id": 2,
    "section": "overview",
    "title": "业务概况",
    "icon": null,
    "cover": null,
    "sort": 0,
    "version": 2,
    "date": null,
    "type": null,
    "place": null
  },
  "counts": {
    "strengths": 1,
    "credentials": 1,
    "exhibitions": 1
  }
}
```

</details>

[返回索引](#index)

<a id="api-51"></a>

### 51　读取板块

`GET /admin/company/{section}`　管理鉴权

intro、overview 返回单个对象。strengths、credentials、exhibitions 返回含 items 和 total 的对象。本例为多条板块。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `section` | credentials / strengths / exhibitions 或 intro / overview | 必填 | 企业板块或当前草稿所属板块 |

```http
GET /admin/company/exhibitions HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Section 或 Page<Section>`　items、total

```json
{
  "items": [
    {
      "html": "<p>活动内容示例。</p>\n",
      "images": [],
      "markdown": "活动内容示例。",
      "id": 5,
      "section": "exhibitions",
      "title": "算力交流会示例",
      "icon": null,
      "cover": null,
      "sort": 0,
      "version": 2,
      "date": "2026-12-17",
      "type": "国内展会",
      "place": "深圳 · 一号馆"
    }
  ],
  "total": 1
}
```

[返回索引](#index)

<a id="api-52"></a>

### 52　保存简介或业务概况

`PUT /admin/company/{section}`　管理鉴权

只支持 intro、overview。提交非空 markdown 和单文 version。正文确认保存后客户下次读取可见。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `section` | intro / overview | 必填 | 企业板块或当前草稿所属板块 |
| JSON | `markdown` | string | 必填 | Markdown 原文 |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |

```http
PUT /admin/company/intro HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 1,
  "markdown": "## 企业简介\n\n示例企业简介。\n\n![图片](/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50)"
}
```

**成功响应**　`200`　`Section`　html、images、markdown、id、section、title、icon、cover、sort、version、date、type、place

```json
{
  "html": "<h2>企业简介</h2>\n<p>示例企业简介。</p>\n<p><img src=\"/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50\" alt=\"图片\" /></p>\n",
  "images": [
    "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50"
  ],
  "markdown": "## 企业简介\n\n示例企业简介。\n\n![图片](/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50)",
  "id": 1,
  "section": "intro",
  "title": "企业简介",
  "icon": null,
  "cover": "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
  "sort": 0,
  "version": 2,
  "date": null,
  "type": null,
  "place": null
}
```

[返回索引](#index)

<a id="api-53"></a>

### 53　新增多条板块条目

`POST /admin/company/{section}/items`　管理鉴权

优势、资质和参展用此接口。标题与 Markdown 必填。参展还须 date、type、place。非参展板块不要传活动元数据。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `section` | credentials / strengths / exhibitions | 必填 | 企业板块或当前草稿所属板块 |
| JSON | `markdown` | string | 必填 | Markdown 原文 |
| JSON | `title` | string | 必填 | 标题，1–300 字符 |
| JSON | `icon` | string | 选填 | 优势图标 |
| JSON | `sort` | integer | 选填 | 排序值，较小的在前，默认 `0` |
| JSON | `date` | date | 选填 | 活动日期 |
| JSON | `type` | 国内展会 / 海外展会 / 线上活动 | 选填 | 活动类型 |
| JSON | `place` | string | 选填 | 地点或平台，1–300 字符 |

```http
POST /admin/company/exhibitions/items HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "title": "算力交流会示例",
  "markdown": "活动内容示例。",
  "type": "国内展会",
  "date": "2026-12-17",
  "place": "深圳"
}
```

**成功响应**　`201`　`Section`　html、images、markdown、id、section、title、icon、cover、sort、version、date、type、place

```json
{
  "html": "<p>活动内容示例。</p>\n",
  "images": [],
  "markdown": "活动内容示例。",
  "id": 5,
  "section": "exhibitions",
  "title": "算力交流会示例",
  "icon": null,
  "cover": null,
  "sort": 0,
  "version": 1,
  "date": "2026-12-17",
  "type": "国内展会",
  "place": "深圳"
}
```

[返回索引](#index)

<a id="api-54"></a>

### 54　条目详情

`GET /admin/company/{section}/items/{ident}`　管理鉴权

用板块和条目 ID 共同定位。编辑取 markdown 和 version，展示取 html。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `section` | credentials / strengths / exhibitions | 必填 | 企业板块或当前草稿所属板块 |
| 路径 | `ident` | integer | 必填 | 企业条目 ID |

```http
GET /admin/company/exhibitions/items/5 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Section`　html、images、markdown、id、section、title、icon、cover、sort、version、date、type、place

```json
{
  "html": "<p>活动内容示例。</p>\n",
  "images": [],
  "markdown": "活动内容示例。",
  "id": 5,
  "section": "exhibitions",
  "title": "算力交流会示例",
  "icon": null,
  "cover": null,
  "sort": 0,
  "version": 1,
  "date": "2026-12-17",
  "type": "国内展会",
  "place": "深圳"
}
```

[返回索引](#index)

<a id="api-55"></a>

### 55　修改条目

`PATCH /admin/company/{section}/items/{ident}`　管理鉴权

传 expected_version 和变动字段。优势或资质按 sort 后按 id，活动先按日期倒序。可选 icon 作为普通文本展示。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `section` | credentials / strengths / exhibitions | 必填 | 企业板块或当前草稿所属板块 |
| 路径 | `ident` | integer | 必填 | 企业条目 ID |
| JSON | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |
| JSON | `markdown` | string | 选填 | Markdown 原文 |
| JSON | `title` | string | 选填 | 标题，1–300 字符 |
| JSON | `icon` | string | 选填 | 优势图标 |
| JSON | `sort` | integer | 选填 | 排序值，较小的在前 |
| JSON | `date` | date | 选填 | 活动日期 |
| JSON | `type` | 国内展会 / 海外展会 / 线上活动 | 选填 | 活动类型 |
| JSON | `place` | string | 选填 | 地点或平台，1–300 字符 |

```http
PATCH /admin/company/exhibitions/items/5 HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "expected_version": 1,
  "place": "深圳 · 一号馆"
}
```

**成功响应**　`200`　`Section`　html、images、markdown、id、section、title、icon、cover、sort、version、date、type、place

```json
{
  "html": "<p>活动内容示例。</p>\n",
  "images": [],
  "markdown": "活动内容示例。",
  "id": 5,
  "section": "exhibitions",
  "title": "算力交流会示例",
  "icon": null,
  "cover": null,
  "sort": 0,
  "version": 2,
  "date": "2026-12-17",
  "type": "国内展会",
  "place": "深圳 · 一号馆"
}
```

[返回索引](#index)

<a id="api-56"></a>

### 56　删除条目

`DELETE /admin/company/{section}/items/{ident}`　管理鉴权

版本在查询串。成功后刷新对应板块和 counts。已上传图片保留。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `section` | credentials / strengths / exhibitions | 必填 | 企业板块或当前草稿所属板块 |
| 路径 | `ident` | integer | 必填 | 企业条目 ID |
| 查询 | `expected_version` | integer | 必填 | 本次编辑依据的版本，≥ 0 |

```http
DELETE /admin/company/exhibitions/items/5?expected_version=2 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Deleted`　deleted

```json
{
  "deleted": true
}
```

[返回索引](#index)

## 共享 · Markdown 与媒体

<a id="api-57"></a>

### 57　导入本地 Markdown

`POST /admin/markdown/import`　管理鉴权

上传 UTF-8 的 .md 或 .markdown 文件，最多 2,000,000 字节。只回填当前草稿，未触发业务保存。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 表单 | `file` | binary | 必填 | 上传文件本体 |

```http
POST /admin/markdown/import HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: multipart/form-data; boundary=<由客户端生成>
```

表单字段 `file` 选择 `intro.md` 的文件内容。

**成功响应**　`200`　`Imported`　html、images、markdown

```json
{
  "html": "<h2>简介</h2>\n<p>企业简介示例</p>\n",
  "images": [],
  "markdown": "## 简介\n\n企业简介示例"
}
```

[返回索引](#index)

<a id="api-58"></a>

### 58　预览 Markdown

`POST /admin/markdown/preview`　管理鉴权

返回安全渲染的 html 与已识别的 images。优势可设置 lift_cover=true，首图从 html 移除，另用 images[0]。预览成功不能替代保存时的校验。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| JSON | `markdown` | string | 必填 | Markdown 原文 |
| JSON | `lift_cover` | boolean | 选填 | 将第一张图片单独提取，默认 `false` |

```http
POST /admin/markdown/preview HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "markdown": "![机房](/assets/rack.webp)\n\n**仓储服务**",
  "lift_cover": true
}
```

**成功响应**　`200`　`Markdown`　html、images

```json
{
  "html": "<p></p>\n<p><strong>仓储服务</strong></p>\n",
  "images": [
    "/assets/rack.webp"
  ]
}
```

[返回索引](#index)

<a id="api-59"></a>

### 59　共享上传图片库

`GET /admin/media`　管理鉴权

只列用户上传的图片。default 为平台默认图。thumbnail 当前与 url 相同，建议列表懒加载。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 查询 | `offset` | integer | 选填 | 跳过记录数，默认 `0`，≥ 0 |
| 查询 | `limit` | integer | 选填 | 每页条数，默认 `100`，1–200 |

```http
GET /admin/media?offset=0&limit=20 HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`MediaLibrary`　items、total、default

```json
{
  "items": [
    {
      "id": "f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
      "name": "demo.webp",
      "mime": "image/webp",
      "created": "2026-12-17T11:30:11.497494+08:00",
      "url": "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
      "thumbnail": "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
      "markdown": "![图片](/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50)"
    }
  ],
  "total": 1,
  "default": "/assets/rack.webp"
}
```

[返回索引](#index)

<a id="api-60"></a>

### 60　上传图片

`POST /admin/media`　管理鉴权

multipart 的 file，PNG、JPEG、GIF、WebP，最多 8 MiB、2500 万像素。校验解码，成功即独立保存。同名上传生成不同 UUID。使用返回的 markdown 插入光标处。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 表单 | `file` | binary | 必填 | 上传文件本体 |

```http
POST /admin/media HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: multipart/form-data; boundary=<由客户端生成>
```

表单字段 `file` 选择 `demo.webp` 的文件内容。

**成功响应**　`201`　`Media`　id、name、mime、created、url、thumbnail、markdown

```json
{
  "id": "f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
  "name": "demo.webp",
  "mime": "image/webp",
  "created": "2026-12-17T11:30:11.497494+08:00",
  "url": "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
  "thumbnail": "/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50",
  "markdown": "![图片](/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50)"
}
```

[返回索引](#index)

<a id="api-61"></a>

### 61　查询已存占用

`GET /admin/media/{ident}/uses`　管理鉴权

items 提供 owner、owner_id、title。当前草稿还未落库，需在删除请求中一并提交。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | uuid | 必填 | 媒体 ID |

```http
GET /admin/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50/uses HTTP/1.1
Authorization: Bearer <管理令牌>
```

**成功响应**　`200`　`Items<Use>`　items

```json
{
  "items": [
    {
      "owner": "intro",
      "owner_id": "1",
      "title": "企业简介"
    }
  ]
}
```

[返回索引](#index)

<a id="api-62"></a>

### 62　删除上传图片

`DELETE /admin/media/{ident}`　管理鉴权

无草稿可空请求体，有草稿直接传 JSON 对象 section、title、markdown。仍有引用返回 409 和使用清单。已存引用须先修改并保存。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | uuid | 必填 | 媒体 ID |
| JSON | `markdown` | string | 必填 | Markdown 原文 |
| JSON | `section` | string | 必填 | 企业板块或当前草稿所属板块 |
| JSON | `title` | string | 选填 | 标题，默认 `"新建草稿"` |

整个请求体可省略。若发送草稿，按表内要求填写。

```http
DELETE /admin/media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50 HTTP/1.1
Authorization: Bearer <管理令牌>
Content-Type: application/json
```

```json
{
  "section": "overview",
  "title": "业务概况",
  "markdown": "不含此图片的草稿。"
}
```

**成功响应**　`200`　`Deleted`　deleted

```json
{
  "deleted": true
}
```

[返回索引](#index)

<a id="api-63"></a>

### 63　下载已存媒体

`GET /media/{ident}`　公开读取

公开二进制接口，使用媒体 UUID，响应以 Content-Type 为准。仅上传可公开的图片，管理令牌无需发送。

| 位置 | 参数 | 类型或枚举 | 必填性 | 用途与限制 |
|---|---|---|---|---|
| 路径 | `ident` | uuid | 必填 | 媒体 ID |

```http
GET /media/f4b480ea-f0b1-41e2-ac95-cbb989efcf50 HTTP/1.1
```

**成功响应**　`200`　`image/*`

```http
HTTP/1.1 200 OK
Content-Type: image/webp
X-Content-Type-Options: nosniff
```

响应体为图片字节流，禁止调用 response.json()。

[返回索引](#index)

## 运维 · 联通检查

<a id="api-64"></a>

### 64　进程存活

`GET /health/live`　公开读取

只确认 API 可响应，供探活使用。

无路径参数、查询参数或请求体。

```http
GET /health/live HTTP/1.1
```

**成功响应**　`200`　`object`　status

```json
{
  "status": "ok"
}
```

[返回索引](#index)

<a id="api-65"></a>

### 65　数据库与迁移就绪

`GET /health/ready`　公开读取

核对迁移版本和默认图，失败时检查数据库、迁移和内置素材。模型与 worker 可用性通过预览任务另验。

无路径参数、查询参数或请求体。

```http
GET /health/ready HTTP/1.1
```

**成功响应**　`200`　`object`　status、revision

```json
{
  "status": "ready",
  "revision": "003_manual_news.sql"
}
```

[返回索引](#index)
