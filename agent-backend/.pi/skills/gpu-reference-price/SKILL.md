---
name: gpu-reference-price
description: 将调研结果交给按商品与区域管理的参考价接口
---

open_sources 可按你选择的型号与市场并行打开 compare-gpu-prices 中的书签。书签不表示在售或匹配当前商品。可配合 web_search 发现其他卖家，使用 get_search_content 在长页面定位料号、规格或数量档。

单区返回一个结果对象。多区可分次提交 {"sku":"输入的 sku","regions":[已完成的区域结果]}，已提交的区域会保留。结果保留 region_id、status、中文 reason，可附 candidates 数组，每项含已读 url 和 reason。

- quoted 提供 quote 对象，含 merchant、url、amount（原币基本单位，最多两位小数）、currency（三位大写代码）、unit、evidence（价格数字原文，保留数量级与分隔符）。可附 condition、availability、tax_shipping、market_evidence、source_quoted_at（来源报价日期 YYYY-MM-DD，未知留空）。
- missing 代表完成调查后未找到符合要求的报价，unavailable 代表工具或网络故障致使调查无法完成。各区分别提交。
- sample 单独交付本次读到的按张或单模组计价的补充参考，missing 时也可填写。字段同 quote，basis 标注起订量、指导价、售罄、日期或待核实事项。区间用 amount 和 amount_max 保留两端，evidence 和 evidence_max 分别引用原文。套件、整机或其他型号的价格放到 candidates 说明，不拆算单价。
- product 为本次型号与规格，convertible_currencies 为平台可换算币种。平台统一换汇。
