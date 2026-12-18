export function insertMedia(
  text: string,
  selection: { start: number; end: number } | null,
  reference: string,
) {
  const { start, end } = selection ?? { start: text.length, end: text.length }
  return {
    markdown: text.slice(0, start) + reference + text.slice(end),
    cursor: start + reference.length,
  }
}
export function mergeTags(current: string[], draft: string) {
  const tags = new Map<string, string>()
  for (const token of [...current, draft].flatMap((s) => s.split(/[,，、\r\n]/))) {
    const tag = token
      .trim()
      .replace(/^[#＃]+/, '')
      .trim()
    if (tag && !tags.has(tag.toLowerCase())) tags.set(tag.toLowerCase(), tag)
  }
  return Array.from(tags.values())
}
