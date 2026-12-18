type ImagePath = string | undefined | null
export function mediaUrl(src: ImagePath, origin: string) {
  if (!src || !/^\/(?:media\/[\w-]+|assets\/[\w.-]+\.webp)$/.test(src)) return ''
  return origin + src
}
export function candidates(paths: ImagePath[], origin: string) {
  return Array.from(new Set(paths.map((p) => mediaUrl(p, origin)).filter(Boolean)))
}
