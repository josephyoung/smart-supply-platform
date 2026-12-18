import { useRouter } from '@tarojs/taro'
import { View, Text } from '@tarojs/components'
import { ApiError } from '../../../../shared/http'
import { useResource } from '../../../../shared/resource'
import { get } from '../../api'
import { Page, State, back, usePageData } from '../../ui'
import { Tap } from '../../platform'
import Content from '../../platform/Content'
import Byline from '../../Byline'

export default function ArticlePage() {
  const { params } = useRouter()
  return (
    <Page tab="news" title="资讯详情">
      <Article id={params.id ?? ''} />
    </Page>
  )
}
function Article({ id }: { id: string }) {
  const result = useResource(id, async (scope) => {
    if (!/^[1-9]\d*$/.test(id)) throw new ApiError(404)
    return get('/v1/news/{ident}', { params: { ident: Number(id) }, scope })
  })
  usePageData(result.reload)
  const story = result.data
  return (
    <View className="panel article">
      <State
        result={result}
        unavailable={
          <>
            <Text>资讯已下架或不可用</Text>
            <Tap className="again" onClick={() => back('news')}>
              返回资讯列表
            </Tap>
          </>
        }
      />
      {story && (
        <>
          <View className="h1">{story.title}</View>
          <Byline story={story} />
          <Content
            html={story.html}
            alt={story.alt}
            fallbacks={[story.body_image, ...story.image_fallbacks]}
          />
        </>
      )}
    </View>
  )
}
