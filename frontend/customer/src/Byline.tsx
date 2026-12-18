import { View, Text } from '@tarojs/components'
import { beijing } from '../../shared/format'
import type { Models } from './api'
import './news.css'

export default function Byline({ story }: { story: Models['Summary'] }) {
  return (
    <View className="byline">
      {story.tags.map((t) => (
        <Text className="keyword" key={t}>
          # {t}
        </Text>
      ))}
      <Text>{story.source_name}</Text>
      <Text>发布时间 {beijing(story.published_at)}（北京）</Text>
    </View>
  )
}
