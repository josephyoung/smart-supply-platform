import { useReducer, useState } from 'react'
import { View, Input, Text } from '@tarojs/components'
import { useResource } from '../../../../shared/resource'
import { beijing, minimum } from '../../../../shared/format'
import { get } from '../../api'
import { Choices, Icon, More, Page, Photo, State, usePageData } from '../../ui'
import { Price, Rate, Stocks } from '../../quotes'
import { defaults, filters, orderNames, stockAndOrder, stockNames, type Filters } from '../../market'
import { Picture, Sheet, Tap } from '../../platform'
import { usePaged } from '../../paging'
import chip from '../../chip.svg'

export default function MarketPage() {
  return (
    <Page tab="market">
      <Market />
    </Page>
  )
}

function Market() {
  const [filter, apply] = useReducer(filters, defaults)
  const { q, series, stock, order } = filter
  const [focus, setFocus] = useState(false)
  const [editing, setEditing] = useState(false)
  const groups = useResource('series', (scope) => get('/v1/series', { scope }))
  const list = usePaged(
    JSON.stringify(filter),
    (offset, limit, scope) =>
      get('/v1/products', {
        query: { q: q.trim() || undefined, series: series || undefined, stock, order, limit, offset },
        scope,
      }),
    18,
    q ? 220 : 0,
  )
  const show = usePageData(groups.reload, list.reload)
  const active = (['series', 'stock', 'order'] as const).filter((key) => filter[key] !== defaults[key])
  const labels = { series, stock: stockNames[stock], order: orderNames[order] }
  const { data } = list
  return (
    <>
      <View className="hero">
        <View className="chip" aria-hidden>
          <Picture url={chip} alt="" mode="aspectFit" />
        </View>
        <View className="headline">
          <View className="h1">算力行情</View>
          <View className="meta">
            <Text className="stamp">
              {data?.updated_at
                ? beijing(data.updated_at) + ' 更新'
                : list.loading
                  ? '正在更新'
                  : '暂无更新时间'}
            </Text>
            <Rate rate={data?.fx.rate} />
          </View>
        </View>
        <View className="search">
          <Icon name="search" size={19} color="#647676" />
          <Input
            className="searchInput"
            value={q}
            confirmType="search"
            placeholder="搜索 GPU 型号或系列"
            placeholderClass="placeholder"
            aria-label="搜索型号或系列"
            focus={focus}
            onBlur={() => setFocus(false)}
            onInput={(e) => apply({ patch: { q: e.detail.value } })}
          />
          {q && (
            <Tap
              className="round"
              label="清除搜索"
              onClick={() => {
                apply({ remove: 'q' })
                setFocus(true)
              }}
            >
              <Icon name="close" color="#647676" />
            </Tap>
          )}
        </View>
      </View>
      <View className="tools">
        <Choices
          selected={series}
          items={[
            { key: '', name: '全部' },
            ...(groups.data?.items ?? []).map((s) => ({ key: s.series, name: s.series })),
          ]}
          onChange={(series) => apply({ patch: { series } })}
        />
        <Tap className={'filters' + (active.length ? ' on' : '')} onClick={() => setEditing(true)}>
          <Icon size={17} name="filter" color={active.length ? '#00886c' : '#172928'} />
          筛选
        </Tap>
      </View>
      {groups.error && <State result={groups} />}
      {active.length > 0 && (
        <View className="activeFilters">
          {active.map((key) => (
            <Tap
              key={key}
              className="picked"
              label={'清除' + labels[key]}
              onClick={() => apply({ remove: key })}
            >
              <Text>{labels[key]}</Text>
              <Icon name="close" size={16} />
            </Tap>
          ))}
          <Tap className="clearAll" onClick={() => apply({ clear: true })}>
            清除筛选
          </Tap>
        </View>
      )}
      <State result={list} />
      {data?.items.length === 0 && (
        <View className="empty">
          <Icon name="search" size={36} />
          <Text>{q || active.length ? '未找到匹配的型号' : '暂无启用的型号'}</Text>
          {(q || active.length > 0) && (
            <Tap className="again" onClick={() => apply({ clear: true })}>
              查看全部型号
            </Tap>
          )}
        </View>
      )}
      <View className="catalog">
        {data?.items.map((item) => (
          <Tap
            key={item.sku}
            id={'model-' + item.sku}
            className="model"
            onClick={() => show('product', 'model-' + item.sku, { sku: item.sku })}
          >
            <Photo
              className="thumb"
              src={item.image}
              alt={item.image ? item.name : '暂无图片'}
              mode="aspectFit"
            />
            <View className="info">
              <View className="name">
                <Text className="h2">{item.name}</Text>
                <Text className="tag">{item.series}</Text>
              </View>
              <Price item={item} />
              <Text className="hint">全球参考价　{minimum(item)}</Text>
              {item.global_reference_min_needs_refresh && (
                <Text className="hint">
                  待更新 · 采集于 {beijing(item.global_reference_min_collected_at)}（北京）
                </Text>
              )}
            </View>
            <Stocks item={item} />
          </Tap>
        ))}
      </View>
      <More list={list} />
      {editing && (
        <FilterSheet
          current={filter}
          close={() => setEditing(false)}
          submit={(value) => {
            apply({ patch: value })
            setEditing(false)
          }}
        />
      )}
    </>
  )
}

type Options = Pick<Filters, 'stock' | 'order'>
function FilterSheet({
  current,
  close,
  submit,
}: {
  current: Options
  close: () => void
  submit: (v: Options) => void
}) {
  const [draft, set] = useState<Options>({ stock: current.stock, order: current.order })
  return (
    <Sheet title="筛选与排序" onClose={close}>
      {(['stock', 'order'] as const).map((field) => (
        <View className="filterBlock" key={field}>
          <View className="h3">{field === 'stock' ? '仓库库存' : '平台报价'}</View>
          <View className="options">
            {Object.entries(field === 'stock' ? stockNames : orderNames).map(([value, label]) => (
              <Tap
                key={value}
                className={'option' + (draft[field] === value ? ' checked' : '')}
                pressed={draft[field] === value}
                onClick={() => set({ ...draft, [field]: value })}
              >
                {label}
              </Tap>
            ))}
          </View>
        </View>
      ))}
      <View className="actions">
        <Tap onClick={() => set(stockAndOrder)}>重置</Tap>
        <Tap className="confirm" onClick={() => submit(draft)}>
          确定
        </Tap>
      </View>
    </Sheet>
  )
}
