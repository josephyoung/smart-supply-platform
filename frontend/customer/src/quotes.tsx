import { View, Text } from '@tarojs/components'
import { inventory, money } from '../../shared/format'
import type { Models } from './api'
import { Icon } from './ui'

export function Rate({ rate }: { rate?: string | null }) {
  return (
    <View className="rate">
      <Icon size={14} name="lock" color="#446a64" />
      美元汇率 {rate ?? '暂无'}
    </View>
  )
}
type QuoteProps = { item: Models['Card']; detail?: boolean }

export function Price({ item, detail = false }: QuoteProps) {
  return item.platform_price_cny == null ? (
    <View className="unquoted">暂无平台报价</View>
  ) : (
    <View className="amount">
      <Text className="price">
        <Text className="currency">¥</Text>
        {money(item.platform_price_cny)}
      </Text>
      {!detail && ' / ' + item.unit}
    </View>
  )
}

export function Stocks({ item, detail = false }: QuoteProps) {
  return (
    <View className="stocks">
      {(['domestic', 'overseas'] as const).map((key) => (
        <View key={key} className={'warehouse ' + key}>
          <View className="qty">
            <Icon name={key === 'domestic' ? 'warehouse' : 'globe'} size={16} />
            {key === 'domestic' ? '国内仓' : '海外仓'}
            <Text className="count">{inventory(item[key], detail ? undefined : item.unit)}</Text>
          </View>
          {detail && (
            <View className="place">
              {item[(key + '_location') as 'domestic_location' | 'overseas_location'] || '地点暂无'}
            </View>
          )}
        </View>
      ))}
    </View>
  )
}
