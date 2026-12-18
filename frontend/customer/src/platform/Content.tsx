import { useMemo, type ReactNode } from 'react'
import { View, Text } from '@tarojs/components'
import { parseDocument } from 'htmlparser2'
import { Photo } from '../ui'
import { ExternalLink } from './index'
import './content.css'

type Node = ReturnType<typeof parseDocument>['children'][number]
type Props = { html: string; fallbacks?: string[]; alt?: string | null }
const allowed = new Set([
  'p',
  'h1',
  'h2',
  'h3',
  'h4',
  'h5',
  'h6',
  'ul',
  'ol',
  'li',
  'strong',
  'em',
  'del',
  'code',
  'pre',
  'blockquote',
  'hr',
  'table',
  'thead',
  'tbody',
  'tr',
  'th',
  'td',
])

// 只解析服务端生成的 HTML。按标签白名单输出跨端节点，图片独立处理预览和失败回退。
export default function Content({ html, fallbacks, alt }: Props) {
  const nodes = useMemo(() => parseDocument(html).children, [html])
  function render(node: Node, i: number): ReactNode {
    if (node.type === 'text') return node.data === '\n' ? null : node.data
    if (node.type !== 'tag') return null
    const { attribs, name, children } = node
    if (name === 'img')
      return (
        <Photo
          key={i}
          src={attribs.src}
          fallbacks={fallbacks}
          mode="widthFix"
          zoom
          className="richPhoto"
          alt={attribs.alt || alt || '配图'}
        />
      )
    if (name === 'br') return <Text key={i}>{'\n'}</Text>
    if (name === 'a') {
      if (
        /^https?:\/\//i.test(attribs.href) &&
        !children.some((n) => n.type === 'tag' && n.name === 'img')
      )
        return (
          <ExternalLink href={attribs.href} key={i}>
            {children.map(render)}
          </ExternalLink>
        )
      return children.map(render)
    }
    if (!allowed.has(name)) return null
    const element = (
      <View className={'rt-' + name} key={i}>
        {children.map(render)}
      </View>
    )
    return name === 'table' ? (
      <View className="tableScroll" key={i}>
        {element}
      </View>
    ) : (
      element
    )
  }
  return <View className="rich">{nodes.map(render)}</View>
}
