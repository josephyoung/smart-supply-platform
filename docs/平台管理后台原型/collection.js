'use strict'
// 演示数据仅保存在当前页面，手动采集不发起外部请求。
const sources = [{ name: '行业资讯', url: 'https://example.org/news' }]
const runs = []
const schedules = new Map()
let scheduled = true
const beijingTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  dateStyle: 'short',
  timeStyle: 'short',
})
function editSource(source) {
  const name = input(source?.name, { required: true })
  const url = input(source?.url, { type: 'url', required: true })
  openDialog(source ? '编辑来源' : '新增来源', [field('来源名称', name), field('网址', url)], () => {
    if (!name.value.trim()) return
    const values = { name: name.value.trim(), url: url.value }
    if (source) Object.assign(source, values)
    else sources.push(values)
    dialog.close()
    renderSources()
    renderPlans()
  })
}
function renderSources() {
  displayRows(
    $('source-rows'),
    sources.map((source) => {
      const actions = make('div')
      actions.append(
        button('编辑', () => editSource(source), 'link-button'),
        button(
          '删除',
          () =>
            openDialog(
              '删除来源',
              [make('p', source.name)],
              () => {
                sources.splice(sources.indexOf(source), 1)
                schedules.delete(source)
                dialog.close()
                renderSources()
                renderPlans()
              },
              { label: '确认删除', danger: true },
            ),
          'link-button danger-text',
        ),
      )
      return row([[source.name], [source.url], [actions, 'actions']])
    }),
  )
}
$('source-add').onclick = () => editSource()
function targets() {
  return [
    { id: 'fx', name: '美元兑人民币', kind: '汇率' },
    ...regions.map((name, i) => ({ id: 'region-' + i, name, kind: '全球参考价' })),
    ...sources.map((source) => ({ id: source, name: source.name, kind: '资讯' })),
  ]
}
function kindFilter(id, render) {
  let selected = '全部'
  const controls = ['全部', '汇率', '全球参考价', '资讯'].map((kind) =>
    button(kind, () => {
      selected = kind
      render()
    }),
  )
  $(id).append(...controls)
  return (items, reset) => {
    if (reset) selected = '全部'
    for (const control of controls) {
      const active = control.textContent === selected
      control.setAttribute('aria-pressed', active)
      control.classList.toggle('primary', active)
    }
    return items.filter((item) => selected === '全部' || item.kind === selected)
  }
}
const planFilter = kindFilter('plan-filter', renderPlans)
const runFilter = kindFilter('run-filter', () => renderRuns())
function editSchedule(target, plan) {
  const minutes = input(plan.minutes, { type: 'number', required: true, min: 1, step: 1 })
  openDialog('编辑计划 · ' + target.name, [field('采集间隔（分钟）', minutes)], () => {
    plan.minutes = minutes.valueAsNumber
    plan.due = Date.now() + plan.minutes * 60000
    dialog.close()
    renderPlans()
  })
}
function showRuns(target) {
  $('run-search').value = target.name
  $('run-status').value = ''
  renderRuns(true)
  document.querySelector('[data-job-tab="runs"]').click()
}
function renderPlans() {
  $('schedule-state').textContent = scheduled ? '已开启' : '已暂停'
  $('schedule-toggle').textContent = scheduled ? '暂停' : '恢复'
  displayRows(
    $('plan-rows'),
    planFilter(targets()).map((target) => {
      if (!schedules.has(target.id))
        schedules.set(target.id, { enabled: true, minutes: 60, due: Date.now() + 3600000 })
      const plan = schedules.get(target.id)
      const actions = make('div')
      actions.append(
        button('编辑', () => editSchedule(target, plan), 'link-button'),
        button('记录', () => showRuns(target), 'link-button'),
      )
      const enabled = input('', { type: 'checkbox' })
      enabled.checked = plan.enabled
      enabled.setAttribute('aria-label', target.name + '采集')
      enabled.onchange = () => {
        plan.enabled = enabled.checked
        renderPlans()
      }
      const state = make('div', null, 'product-actions')
      state.append(
        enabled,
        button('立即采集', () => {
          runs.unshift({
            name: target.name,
            kind: target.kind,
            time: beijingTime.format(new Date()),
            status: '已完成',
          })
          showRuns(target)
        }),
      )
      const due = !plan.enabled ? '—' : scheduled ? beijingTime.format(plan.due) : '全局已暂停'
      return row([
        [target.name],
        ['每 ' + plan.minutes + ' 分钟'],
        [due],
        [state],
        [actions, 'actions'],
      ])
    }),
  )
}
$('schedule-toggle').onclick = () => {
  const action = scheduled ? '暂停' : '恢复'
  openDialog(
    action + '全部定时',
    [make('p', '各采集目标的启用状态将保留。')],
    () => {
      scheduled = !scheduled
      dialog.close()
      renderPlans()
    },
    { label: '确认' + action },
  )
}
const statusTone = {
  已完成: 'success',
  执行中: 'running',
  排队中: 'queued',
  部分完成: 'warning',
  待复核: 'warning',
  未取得汇率: 'missing',
  未找到新价: 'missing',
  失败: 'error',
  已取消: 'neutral',
}
function runStatus(label) {
  const badge = make('span', label, 'runStatus')
  badge.dataset.tone = statusTone[label] || 'neutral'
  return badge
}
function renderRuns(reset = false) {
  const query = $('run-search').value.trim().toLowerCase()
  const status = $('run-status').value
  const rows = runFilter(runs, reset).filter(
    (run) => run.name.toLowerCase().includes(query) && (!status || status === run.status),
  )
  $('runs-empty').hidden = rows.length > 0
  displayRows(
    $('run-rows'),
    rows.map((run) =>
      row([
        [run.name],
        [run.time],
        [runStatus(run.status)],
        [
          button(
            '详情',
            () =>
              openDialog('任务详情', [
                make('p', run.kind + ' · ' + run.name),
                make('p', run.time),
                runStatus(run.status),
              ]),
            'link-button',
          ),
          'actions',
        ],
      ]),
    ),
  )
}
$('run-reset').onclick = () => {
  $('run-search').value = $('run-status').value = ''
  renderRuns(true)
}
$('run-search').oninput = $('run-status').onchange = () => renderRuns()
$('run-refresh').onclick = () => {
  renderRuns()
  notify('已刷新')
}
function renderCollection() {
  renderSources()
  renderPlans()
  renderRuns()
}
wireTabs('job', 'plans')
renderCollection()
narrowView.addEventListener('change', renderCollection)
