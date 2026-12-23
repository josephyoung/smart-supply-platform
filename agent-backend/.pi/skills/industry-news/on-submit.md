核对已交稿件的出处、发布时间和图注。若已核实本篇带时区的首次发布时刻，确认已填入 published_at，避免只在说明里写出具体时刻。仅知发布日保留 published_on。只需重交有更正的稿件。还有待查范围时保留具体续查入口。希望立即继续调查时交 request_followup=true。范围查完时用 more=false 并清空 continuation。

若 citations 中 read=false，立即核实是否把官方正文、PDF 或订阅里的内容交给了另一个尚未打开的链接。先打开所提交的文章地址，或用实际读到的同篇官方原文地址重新交付，保留该页的原始证据。

提交 image_urls 前核对同篇原文的主图或正文图。留意 JSON-LD 中的 image、thumbnailUrl、primaryImageOfPage 和通过 @id 引用的 ImageObject。配图应与本篇主题对应，不要把发布机构的站标、通用徽章、默认分享卡或推荐文章缩略图作为原图。确认原文无相关图片时，image_urls 留空并用 image_note 写明判断依据。
