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

import { usageText } from '../admin/src/tasks/Controls'
test('实测零用量与缺失计量独立显示', () => {
  assert.equal(usageText(null), '暂无计量')
  assert.equal(usageText({ tokens: 0 }), 'tokens 0')
})
