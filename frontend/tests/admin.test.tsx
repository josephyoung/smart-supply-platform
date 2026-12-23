import './dom'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fireEvent, render, waitFor } from '@testing-library/react'
import { Form, Input } from 'antd'
import { ApiError } from '../shared/http'
import { Dialog } from '../admin/src/ui'

test('弹窗提交防重复，版本冲突后保持草稿并显式再次确认，取消不提交', async () => {
  let version = 1
  const saved: string[] = []
  let closed = false
  const modal = render(
    <Dialog
      title="编辑型号"
      close={() => {
        closed = true
      }}
      initial={{ name: '旧名' }}
      submit={async (values: { name: string }) => {
        if (version === 1) throw new ApiError(409, 'stale_version')
        saved.push(values.name)
      }}
      recover={async () => {
        version = 2
      }}
    >
      <Form.Item name="name" label="型号">
        <Input />
      </Form.Item>
    </Dialog>,
  )
  const field = (await modal.findByLabelText('型号')) as HTMLInputElement
  fireEvent.change(field, { target: { value: '新名' } })
  const button = modal.getByRole('button', { name: /保\s*存/ })
  fireEvent.click(button)
  await waitFor(() => assert.equal(version, 2))
  assert.equal(closed, false)
  assert.equal(field.value, '新名')
  assert.ok(modal.getByText(/版本已更新/))
  fireEvent.click(button)
  fireEvent.click(button)
  await waitFor(() => assert.equal(closed, true))
  assert.deepEqual(saved, ['新名'])
  modal.unmount()
})

import { requestScope, type Plan } from '../admin/src/tasks/plans'
test('未选择、目录加载失败或目标已停用时不可扩大采集范围', () => {
  const plans = ['a', 'b'].map(
    (id) => ({ id, kind: 'market', data: { enabled: true, configured: true } }) as Plan,
  )
  const models = [{ sku: 'm1' }, { sku: 'm2' }]
  assert.equal(requestScope('market', plans, models, 'a', undefined), undefined)
  assert.equal(requestScope('market', plans, [], '*', '*'), undefined)
  assert.equal(requestScope('market', plans, models, 'bad', 'm1'), undefined)
  assert.equal(requestScope('market', plans, models, '*', '*')?.count, 4)
  assert.equal(requestScope('market', plans, models, 'b', 'm2')?.sku, 'm2')
  plans[1].data.enabled = false
  assert.equal(requestScope('market', plans, models, 'b', 'm2'), undefined)
})
