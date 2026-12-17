---
name: gpu-reference-price
description: 按商品目录和货主区域规则查找可核验的独立商品报价
---

自主选择搜索词、语言、商家和来源。依据商品规格和区域规则判断一条具名挂牌能否代表本地市场。核实销售单位、型号、料号和原币。分清整机与单模块、SXM 与 PCIe、租赁与实物、新旧、询价与售价。仅切币或支持配送不代表本地市场。用 web_fetch_exa 批量读最有希望的原始商品页，缺少原始报价证据时不能把摘要当成交价。有充分依据即可结束，无需凑商家或轮次。

返回一个 JSON 对象。status 取 quoted、missing 或 unavailable（网络故障）。reason 用简短中文说明选择或缺口。candidates 数组列出精简候选，含 url 和 reason。quoted 时 quote 必须包含 merchant、url、amount（十进制字符串）、currency（三位大写原币）、unit、evidence（含价格的一小段连续原文）、market_evidence（区域说明）。可填 condition、availability、tax_shipping、source_quoted_at（来源日期 YYYY-MM-DD，未知为 null）。多条时自行选择最匹配的一条。别做汇率换算。
