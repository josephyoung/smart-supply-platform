import { ApiError } from '../../shared/http'

const labels: Record<string, string> = {
  brand: '品牌',
  published_on: '发布日期',
  publication_note: '发布时间说明',
  backfill_days: '回溯天数',
  prompt_override: '预览提示词',
  token_budget: '每批 Token 预算',
  scheduler_enabled: '全局定时扫描',
  expected_version: '记录版本',
  region: '区域编号',
  label: '区域名',
  at_local: '定时时刻',
  retry_minutes: '重试间隔',
  max_retries: '重试次数',
  name: '名称',
  series: '系列',
  title: '标题',
  markdown: '正文',
  tags: '标签',
  category_id: '主分类',
  rate: '汇率',
  currency: '币种',
  usd_per_unit: '交叉汇率',
  source: '来源',
  source_name: '来源名称',
  published_at: '发布时间',
  url: '网址',
  instruction: '抓取指令',
  interval_minutes: '采集间隔',
  valid_hours: '有效期',
  image: '图片',
  owner_floor_cny: '今日底价',
  platform_price_cny: '对客价',
  domestic: '国内仓库存',
  overseas: '海外仓库存',
  date: '日期',
  place: '地点',
  value: '金额',
  file: '文件',
  unit: '单位',
}
const messages: Record<string, string> = {
  region_already_exists: '区域编号已存在，请使用其他编号或恢复已归档区域。',
  only_one_publication_time: '仅日期和精确时刻只能选择一种。',
  source_not_configured: '请先配置并启用来源。',
  token_budget_reached: '本批模型用量已达预算。',
  stale_version: '版本已更新。请核对最新内容和当前操作。',
  preview_expired: '导入批次已过期，请重新预览。',
  conflict: '名称或编号已存在，请核对后重试。',
  model_contains_comma: '型号不能含英文逗号。',
  floor_cannot_be_cleared: '已录入的今日底价不能清空。',
  invalid_product_image: '请选择图片库中的图片或有效的内置配图。',
  category_unavailable: '分类已停用或不存在，请重新选择。',
  migration_required: '分类仍有关联资讯，请选择迁移目标。',
  no_enabled_target: '请先新增或启用其他分类作为迁移目标。',
  reserved_category_name: '请更换名称，“全部”“全部分类”“待分类”为系统保留名称。',
  media_in_use: '图片仍在使用中，请先解除引用。',
  no_enabled_target_or_rule: '没有可执行的规则或来源，请检查是否启用且已配置。',
  failed_run_required: '任务状态已变化，请刷新后重试。',
  draft_requires_preview: '临时提示词只可用于预览。',

  body_image_required: '正文至少需要一张可用的已保存图片，请上传或从图片库插入。',
  body_text_required: '正文需要包含文字。',
  image_not_saved_or_missing: '图片不存在，请使用图片库或内置配图。',
  cover_not_found: '封面不存在，请重新选择图片。',
  markdown_required: '请填写 Markdown 正文。',
  missing_article_fields: '请检查标题、标签和正文。',
  file_too_large: '文件过大，请缩小后重试。Markdown 文件最多 2 MB。',
  image_too_large: '图片超过 8 MiB，请压缩后上传。',
  unsupported_image: '请使用 PNG、JPEG、WebP 或 GIF 图片，最多 2500 万像素。',
  undecodable_image: '图片无法解码，请检查文件。',
  expected_utf8: '请选择 UTF-8 编码的文件。',
  expected_markdown_file: '请选择 .md 或 .markdown 文件。',
  event_details_required: '请填写活动日期、类型和地点或平台。',
  expected_today_in_Asia_Shanghai: '只可维护北京时间今天的汇率，请核对业务日。',
  expected_other_iso_currency: '请填写 USD、CNY 以外的三位大写币种代码。',
  missing_amount: '请填写人工价。',
  https_url_required: '请填写 HTTPS 网址。',
  search_instruction_required: '请填写搜索指令。',
  invalid_response: '服务返回格式异常，请检查管理会话与网关配置。',
  missing_default_image: '缺少默认图片，请联系管理员。',
  migrate_first: '数据库迁移尚未完成，请联系管理员。',
}
export function explain(e: unknown) {
  if (!(e instanceof ApiError)) return e instanceof Error ? e.message : '操作未成功，请重试'
  if (e.status === 401) return '管理会话已失效，请恢复会话后重试。'
  if (e.status === 403) return '请求被网关拒绝，请核对权限与请求来源。'
  if (e.status === 404) return '记录已失效，请关闭后重新选择。'
  if (e.status === 422 && e.info.line)
    return `第 ${e.info.line} 行表头不符，应为 ${String(e.info.expected)}`
  if (e.fields.length)
    return (
      '请检查以下字段的格式与取值范围　' +
      e.fields
        .map((k) =>
          k
            .split('.')
            .map((part) => labels[part] || part)
            .join(' / '),
        )
        .join('、')
    )
  if (messages[e.code]) return messages[e.code]
  if (e.status === 413) return '文件过大，请缩小后重试。'
  if (e.status === 422) return '请检查必填项、金额精度、文件格式和引用。'
  return e.message
}
