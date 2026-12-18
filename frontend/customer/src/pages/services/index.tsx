import { useState } from 'react'
import { View, Text } from '@tarojs/components'
import { useResource } from '../../../../shared/resource'
import { get, type Models } from '../../api'
import { Page, Icon, State, usePageData } from '../../ui'
import { Sheet, Tap } from '../../platform'
import type { IconName } from '../../icons'
import './services.css'

const symbols: Record<string, IconName> = {
  支付结算: 'wallet',
  开发票: 'bill',
  物流: 'truck',
  客服: 'support',
  售后: 'service',
}
export default function ServicesPage() {
  return (
    <Page tab="services">
      <Services />
    </Page>
  )
}
function Services() {
  const list = useResource('services', (scope) => get('/v1/services', { scope }))
  usePageData(list.reload)
  const [notice, setNotice] = useState<Models['Service']>()
  return (
    <View className="detailBody">
      <View className="profile">
        <View className="avatar">
          <Icon name="person" size={30} color="white" />
        </View>
        <Text className="h1">我的</Text>
      </View>
      <View className="panel">
        <View className="h2">常用服务</View>
        <State result={list} />
        <View className="shortcuts">
          {list.data?.items.map((item) => (
            <Tap key={item.name} className="shortcut" onClick={() => setNotice(item)}>
              <View className="shortcutIcon">
                <Icon size={23} name={symbols[item.name] ?? 'service'} />
              </View>
              <Text>{item.name}</Text>
            </Tap>
          ))}
        </View>
        {notice && (
          <Sheet title={notice.name} onClose={() => setNotice(undefined)}>
            <View className="notice">{notice.message}</View>
          </Sheet>
        )}
      </View>
    </View>
  )
}
