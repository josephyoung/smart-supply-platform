import { useState } from 'react'
import Taro, { useRouter } from '@tarojs/taro'
import { View, Text } from '@tarojs/components'
import { ApiError } from '../../../../shared/http'
import { useResource } from '../../../../shared/resource'
import {
  priceRange,
  visibleQuote,
  quoteNeedsRefresh,
  conditions,
  refreshText,
  beijing,
} from '../../../../shared/format'
import { get, type Models } from '../../api'
import { Page, Photo, State, back, usePageData } from '../../ui'
import { Price, Rate, Stocks } from '../../quotes'
import { Tap } from '../../platform'

export default function ProductPage() {
  const { params } = useRouter()
  return (
    <Page tab="market" title="型号详情">
      <Product sku={params.sku ?? ''} />
    </Page>
  )
}

function Product({ sku }: { sku: string }) {
  const result = useResource(sku, async (scope) => {
    if (!sku) throw new ApiError(404)
    return get('/v1/products/{sku}', { params: { sku }, scope })
  })
  usePageData(result.reload)
  const p = result.data
  return (
    <View className="detailBody">
      <State
        result={result}
        unavailable={
          <>
            <Text>该型号已下架或不存在</Text>
            <Tap className="again" onClick={() => back('market')}>
              返回行情
            </Tap>
          </>
        }
      />
      {p && (
        <>
          <View className="panel primary">
            <Photo src={p.image} alt={p.name} zoom mode="aspectFit" className="productPhoto" />
            <View className="copy">
              <Text className="tag">{p.series}</Text>
              <View className="h1">{p.name}</View>
              <View className="introText">{p.intro || '暂无简介'}</View>
              <View className="quote">
                平台报价
                <Price item={p} detail />
              </View>
              <Stocks item={p} detail />
            </View>
          </View>
          <View className="panel">
            <View className="sectionTitle">
              <Text className="h2">全球参考价</Text>
              <Rate rate={p.fx.rate} />
            </View>
            {p.references.map((item) => (
              <RegionQuote key={JSON.stringify([sku, p.model_revision, item.region])} item={item} />
            ))}
          </View>
          {Object.keys(p.specs).length > 0 && (
            <View className="panel">
              <View className="h2">产品规格</View>
              {Object.entries(p.specs).map(([label, value]) => (
                <View className="row" key={label}>
                  <Text>{label}</Text>
                  <Text className="num">{value}</Text>
                </View>
              ))}
            </View>
          )}
        </>
      )}
    </View>
  )
}

function RegionQuote({ item }: { item: Models['Reference'] }) {
  const [requested, setRequested] = useState<Models['Reference']>()
  const response = useResource(requested === item ? item.region : null, async (scope) => {
    const values = await get('/v1/products/{sku}/references', {
      params: { sku: item.sku },
      query: { region: item.region },
      scope,
    }).catch((e) => {
      if (e instanceof ApiError && e.status === 404) throw new ApiError(502)
      throw e
    })
    const value = values.find((v) => v.sku === item.sku && v.region === item.region)
    if (!value) throw new ApiError(502)
    return value
  })
  const row = visibleQuote(response.data ?? item)
  const original = row.original_currency
  return (
    <View className="row reference">
      <View>
        <View>{row.label}</View>
        {quoteNeedsRefresh(row) && <View className="hint">待更新</View>}
        {refreshText(row) && <View className="hint">{refreshText(row)}</View>}
        <Tap
          className="refresh"
          label={'刷新' + item.label + '参考价'}
          disabled={response.loading}
          onClick={() => (requested === item ? response.reload() : setRequested(item))}
        >
          {response.loading ? '刷新中…' : response.error ? '刷新失败，重试' : '刷新'}
        </Tap>
      </View>
      <View className="num">
        {original && !['USD', 'CNY'].includes(original) && (
          <View>
            {original} {priceRange(row.original_amount, row.original_amount_max)}
          </View>
        )}
        <View>{priceRange(row.reference_usd, row.reference_usd_max, '$')}</View>
        {row.reference_cny != null && (
          <View className="hint">{priceRange(row.reference_cny, row.reference_cny_max, '¥')}</View>
        )}
        {row.conversion_status === 'missing_fx' && <View className="hint">暂无当日汇率</View>}
        {row.conversion_status === 'missing_cross_rate' && <View className="hint">暂无交叉汇率</View>}
        {row.merchant && <View className="hint">{row.merchant}</View>}
        {conditions(row) && <View className="hint">{conditions(row)}</View>}
        {row.source_quoted_at && <View className="hint">报价日 {row.source_quoted_at}</View>}
        {row.collected_at && <View className="hint">采集 {beijing(row.collected_at)}（北京）</View>}
        {row.expires_at && <View className="hint">到期 {beijing(row.expires_at)}（北京）</View>}
        {row.source_url && /^https?:\/\//.test(row.source_url) && (
          <Tap className="copySource" onClick={() => Taro.setClipboardData({ data: row.source_url! })}>
            复制来源链接
          </Tap>
        )}
      </View>
    </View>
  )
}
