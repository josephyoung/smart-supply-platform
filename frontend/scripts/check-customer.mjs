import { readdir, readFile, stat } from 'node:fs/promises'
import { join } from 'node:path'
import assert from 'node:assert/strict'

for (const target of ['h5', 'weapp']) {
  const root = 'customer/dist/' + target
  const files = await readdir(root, { recursive: true })
  let bytes = 0
  let js = ''
  for (const file of files) {
    const path = join(root, file)
    const meta = await stat(path)
    if (!meta.isFile()) continue
    bytes += meta.size
    if (/\.(js|css|wxss|json|html|wxml)$/.test(file)) {
      const content = await readFile(path, 'utf8')
      assert.doesNotMatch(
        content,
        /\/admin\/|owner_floor_cny|SUPPLY_ADMIN_TOKEN|SupplyConsole|@ant-design|ant-btn|ant-table|__PUBLIC_ORIGIN__/,
        file,
      )
      if (file.endsWith('.js')) js += content
    }
  }
  assert.match(js, /\/health\/ready/)
  for (const endpoint of [
    'series',
    'products',
    'news',
    'news/categories',
    'company',
    'company/exhibitions',
    'services',
  ])
    assert.ok(js.includes('/v1/' + endpoint), target + ' 缺少 ' + endpoint)
  if (target === 'weapp') {
    const app = JSON.parse(await readFile(join(root, 'app.json')))
    assert.deepEqual(
      app.pages,
      ['market', 'product', 'news', 'article', 'company', 'services'].map(
        (p) => 'pages/' + p + '/index',
      ),
    )
    for (const page of app.pages)
      for (const suffix of ['.js', '.json', '.wxml']) assert.ok(files.includes(page + suffix), page)
    assert.ok(files.includes('project.config.json'))
    assert.doesNotMatch(js, /\bBuffer\.from|SupplyConsole|document\.visibilityState/)
    assert.ok(bytes < 2 * 1024 * 1024, '小程序主包需检查体积')
  } else {
    assert.doesNotMatch(js, /127\.0\.0\.1:8010/)
    assert.match(await readFile(join(root, 'index.html'), 'utf8'), /src="\/static\//)
  }
  console.log(target + ' 客户端隔离检查通过，共 ' + bytes + ' 字节')
}
