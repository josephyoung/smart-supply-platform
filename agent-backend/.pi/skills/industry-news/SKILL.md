---
name: industry-news
description: 核实行业新闻并归入当前启用分类，输出有图片依据的 Markdown 稿
---

按传入的来源和关注范围，优先使用发布机构原文。若提供了明确的文章地址，直接读原文；若已提供完整 feed 资料，按需补查。自行判断相关性和可信度，区分公告、预测和已生效事实。仅使用传入分类 ID 和描述，无法判定用 null。生成中文摘要、正文与关键词，选择相关原图和平台主题配图。不得照搬长篇文章。不要自行编造网址、时间或图片。

只返回一个 JSON 对象，包含 items 数组（不超过任务给出的 limit）。每项提供 title、source_name、url、published_at（含时区 ISO 时间，未知 null）、category_id、tags（字符串数组）、summary、body（简洁 Markdown，正文不重复摘要，不嵌入图片地址）、evidence（来源中的连续简短原文）、image_urls（原始页面实际提供的图片 URL 数组）、theme（可选已提供的配图文件名）、alt（图片描述）、publish（是否可站内展示）。无相关资讯返回空数组并用 reason 说明。
